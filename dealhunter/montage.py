"""Turn a one-way award anomaly into a complete trip, valued against your cost of a mile.

An award anomaly can be the outbound (home -> far) or the return (far -> home). The other way is
either another award (already in the year of seats.aero Pro data, any cabin) or the cheapest one-way
economy cash ticket, inside a smart trip length (Europe 2-21 nights, long haul 7-31 nights). A great
one-way with no easy other way is still sent, with a note. The anomaly leg is valued against the same leg paid in cash.
"""
from __future__ import annotations

import datetime as dt
import logging
import time

from . import names
from .config import Config
from .kiwi import URL as KIWI_URL
from .mcp import MCPClient, MCPError
from .names import n

log = logging.getLogger(__name__)
KIWI_CABIN = {"economy": "M", "premium": "W", "business": "C", "first": "F"}
CABIN_FR = {"economy": "éco", "premium": "premium", "business": "business", "first": "première"}


class Montage:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.calls = 0
        self._k: MCPClient | None = None

    def _kiwi(self, args: dict) -> list[dict]:
        self.calls += 1
        try:
            if self._k is None:
                self._k = MCPClient(KIWI_URL, retries=1)
            res = self._k.call("search-flight", dict(args, currency="EUR", sort="price", max_sector_stopovers=1,
                                                     allow_self_transfer=False))
        except MCPError as e:
            log.debug("montage kiwi failed: %s", e)
            return []
        finally:
            time.sleep(1.5)
        return res.get("itineraries", []) if isinstance(res, dict) else []

    def one_way(self, o: str, d: str, d_from: dt.date, d_to: dt.date, cabin: str = "economy") -> dict | None:
        """Cheapest one-way cash ticket o -> d departing between d_from and d_to."""
        d_from = max(d_from, dt.date.today() + dt.timedelta(days=1))
        if d_to < d_from:
            return None
        its = self._kiwi({"flyFrom": o, "flyTo": d, "departureDate": d_from.strftime("%d/%m/%Y"),
                          "departureDateTo": d_to.strftime("%d/%m/%Y"), "cabinClass": KIWI_CABIN.get(cabin, "M")})
        its = [i for i in its if not i.get("inbound") and i.get("price")]
        if not its:
            return None
        it = min(its, key=lambda x: x["price"])
        ob = it.get("outbound") or {}
        segs = ob.get("segments") or []
        return {"price": float(it["price"]), "date": dt.date.fromisoformat(ob["departureTime"][:10]),
                "carriers": sorted({s.get("carrier", "") for s in segs if s.get("carrier")})}

    def apply(self, deals: list, mile_cost_cents: float, min_cents: float) -> list:
        kept = []
        for d in deals:
            m = getattr(d, "meta", None) or {}
            if not m.get("date"):
                kept.append(d)
                continue
            day = dt.date.fromisoformat(m["date"])
            home, far, out = m["home"], m["far"], m["direction"] == "out"
            cash_home = m.get("cash_home", home)   # e.g. a deal from Paris for Bordeaux: cash way to Bordeaux
            lo, hi = m.get("window", [7, 31])
            cab = CABIN_FR.get(m["cabin"], m["cabin"])
            mv = mile_cost_cents / 100

            # the other way in cash (economy, any airline) inside the trip window
            if out:
                cash = self.one_way(far, cash_home, day + dt.timedelta(days=lo), day + dt.timedelta(days=hi))
            else:
                cash = self.one_way(cash_home, far, day - dt.timedelta(days=hi), day - dt.timedelta(days=lo))
            award = m.get("award_comp")

            options = []   # (cost valued at your mile cost, line)  -- compact, for Telegram
            other = "retour" if out else "aller"
            if award:
                ad = dt.date.fromisoformat(award["date"])
                a_cab = CABIN_FR.get(award["cabin"], award["cabin"])
                miles, taxes = m["miles"] + award["miles"], m["taxes"] + award["taxes"]
                nights = abs((ad - day).days)
                options.append((miles * mv + taxes,
                                f"A/R tout en miles : {n(miles)} mi + {n(taxes)} € "
                                f"({other} {a_cab} {names.day(ad)}, {nights} nuits)"))
            if cash:
                total = m["taxes"] + cash["price"]
                options.append((m["miles"] * mv + total,
                                f"{other.capitalize()} éco cash {n(cash['price'])} € "
                                f"({names.airlines(cash['carriers'])}, {names.day(cash['date'])}) "
                                f"→ {n(m['miles'])} mi + {n(total)} €"))
            options.sort(key=lambda x: x[0])
            if not options:   # a great one-way stays a deal: just say the other way is to be organised
                options = [(0, f"{other.capitalize()} à organiser à part (rien de simple en {lo}-{hi} nuits)")]
            lines = [("↩️ " if i == 0 else "   ou ") + txt for i, (_, txt) in enumerate(options[:2])]

            # what the anomaly leg is worth: the same one-way, same cabin, same day, paid in cash
            o_, d_ = (home, far) if out else (far, home)
            ref = self.one_way(o_, d_, day, day, m["cabin"])
            if ref:
                v = 100 * (ref["price"] - m["taxes"]) / m["miles"]
                if v < min_cents:
                    log.info("montage: drop %s (mile worth %.1f c€ < %.1f)", d.title, v, min_cents)
                    continue
                lines.append(f"💶 1 mile = {v:.1f} c€ ({v / mile_cost_cents:.1f}× ton coût) · "
                             f"ce trajet en cash ~{n(ref['price'])} €".replace(".", ","))
            d.lines.extend(lines)
            kept.append(d)
        log.info("montage: %d Kiwi calls, %d/%d award deals kept", self.calls, len(kept), len(deals))
        return kept
