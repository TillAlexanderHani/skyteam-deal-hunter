"""Outbound in miles + the best way back, valued against your cost of a mile.

For an award anomaly leaving home: the way back is either an award return (already in the year
of seats.aero Pro data) or the cheapest one-way economy cash ticket 4-21 days later (any airline).
Both are compared with a cash round trip in the same cabin, which gives the real value of each
mile. Deals worth less than what a mile costs you are dropped.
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

    def one_way_back(self, far: str, home: str, d1: dt.date) -> dict | None:
        its = self._kiwi({"flyFrom": far, "flyTo": home, "departureDate": (d1 + dt.timedelta(days=4)).strftime("%d/%m/%Y"),
                          "departureDateTo": (d1 + dt.timedelta(days=21)).strftime("%d/%m/%Y"), "cabinClass": "M"})
        if not its:
            return None
        it = min(its, key=lambda x: x.get("price", 1e9))
        ob = it.get("outbound") or {}
        segs = ob.get("segments") or []
        return {"price": float(it["price"]), "date": dt.date.fromisoformat(ob["departureTime"][:10]),
                "carriers": sorted({s.get("carrier", "") for s in segs})}

    def cash_one_way(self, home: str, far: str, d1: dt.date, cabin: str) -> float | None:
        its = self._kiwi({"flyFrom": home, "flyTo": far, "departureDate": d1.strftime("%d/%m/%Y"),
                          "departureDateTo": d1.strftime("%d/%m/%Y"), "cabinClass": KIWI_CABIN.get(cabin, "W")})
        prices = [float(i["price"]) for i in its if not i.get("inbound") and i.get("price")]
        return min(prices) if prices else None

    def cash_round_trip(self, home: str, far: str, d1: dt.date, cabin: str) -> float | None:
        its = self._kiwi({"flyFrom": home, "flyTo": far, "departureDate": d1.strftime("%d/%m/%Y"),
                          "departureDateTo": d1.strftime("%d/%m/%Y"),
                          "returnDate": (d1 + dt.timedelta(days=4)).strftime("%d/%m/%Y"),
                          "returnDateTo": (d1 + dt.timedelta(days=21)).strftime("%d/%m/%Y"),
                          "cabinClass": KIWI_CABIN.get(cabin, "W")})
        prices = [float(i["price"]) for i in its if i.get("inbound") and i.get("price")]
        return min(prices) if prices else None

    def apply(self, deals: list, mile_cost_cents: float, min_cents: float) -> list:
        kept = []
        for d in deals:
            m = getattr(d, "meta", None) or {}
            if not m.get("out_date"):
                kept.append(d)
                continue
            d1 = dt.date.fromisoformat(m["out_date"])
            cab = CABIN_FR.get(m["cabin"], m["cabin"])
            cash_rt = self.cash_round_trip(m["home"], m["far"], d1, m["cabin"])
            values = []
            if m.get("rt"):
                miles, taxes = m["rt"][0], m["rt"][1]
                if cash_rt:
                    v = 100 * (cash_rt - taxes) / miles
                    values.append(v)
                    d.lines.append(f"Tout en miles : {n(miles)} miles + {n(taxes)} € l'A/R, contre ~{n(cash_rt)} € "
                                   f"en {cab} cash → ton mile vaut {v:.1f} c€")
            back = self.one_way_back(m["far"], m["home"], d1)
            if back:
                total_cash = m["taxes"] + back["price"]
                line = (f"Montage : aller {cab} en miles + retour éco cash {n(back['price'])} € "
                        f"({names.airlines(back['carriers'])}, {names.day(back['date'])}) = {n(m['miles'])} miles "
                        f"+ {n(total_cash)} €")
                # honest comparison: the SAME trip paid in cash (one-way in this cabin + the same return)
                out_cash = self.cash_one_way(m["home"], m["far"], d1, m["cabin"])
                if out_cash:
                    v = 100 * (out_cash - m["taxes"]) / m["miles"]
                    values.append(v)
                    line += (f" · le même voyage en cash : ~{n(out_cash + back['price'])} € "
                             f"(aller {cab} seul ~{n(out_cash)} €) → ton mile vaut {v:.1f} c€")
                d.lines.append(line)
            best = max(values) if values else None
            if best is not None and best < min_cents:
                log.info("montage: drop %s (mile worth %.1f c€ < %.1f)", d.title, best, min_cents)
                continue
            if best is not None:
                d.lines.append(f"{'Très bon' if best >= 2 * mile_cost_cents else 'Bon'} plan : "
                               f"{best / mile_cost_cents:.1f} × ce que te coûte un mile ({mile_cost_cents:.1f} c€)")
            kept.append(d)
        log.info("montage: %d Kiwi calls, %d/%d award deals kept", self.calls, len(kept), len(deals))
        return kept
