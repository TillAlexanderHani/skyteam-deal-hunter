"""MAYDAY: the only cash alert. Flying Blue (SkyTeam) long-haul round trips from London or Bordeaux,
economy, premium economy and business, flagged against the MARKET of each route rather than a
fixed price: the route's usual price (other months of the same scan + the last 30 days of history),
and for premium cabins the usual economy price of the same route.

Kiwi takes one destination per search, so destinations are split across the three daily runs:
each destination is checked in all cabins once a day. A weekly "market" message shows the usual
prices the rules are based on.
"""
from __future__ import annotations

import datetime as dt
import html
import logging
import statistics
import time

from . import links as L
from . import names
from .config import Config
from .kiwi import CABIN, URL, month_windows
from .mcp import MCPClient, MCPError
from .names import SKYTEAM, n
from .skiplagged import Breaker
from .store import Store

log = logging.getLogger(__name__)
CABIN_FR = {"economy": "Économie", "premium": "Premium economy", "business": "Business"}
KIND = "mayday"


class Mayday:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.c = cfg.raw.get("mayday", {})
        self.calls = 0
        self.breaker = Breaker("kiwi-mayday", limit=3, max_consecutive=8)
        self._client: MCPClient | None = None

    # ------------------------------------------------------------------
    def todays_destinations(self, now: dt.datetime) -> list[str]:
        """One third of the destinations per run (05h, 12h, 19h UTC): all of them once a day."""
        dests = list(self.c.get("destinations", []))
        slot = 0 if now.hour < 10 else (1 if now.hour < 16 else 2)
        return [d for i, d in enumerate(dests) if i % 3 == slot]

    def _search(self, dest: str, start: dt.date, end: dt.date, cab: str) -> list[dict]:
        want = CABIN.get(cab, "economy")
        args = {"flyFrom": self.c.get("origins", "LON,BOD"), "flyTo": dest,
                "departureDate": start.strftime("%d/%m/%Y"), "departureDateTo": end.strftime("%d/%m/%Y"),
                "nights_in_dst_from": int(self.c.get("min_nights", 4)),
                "nights_in_dst_to": int(self.c.get("max_nights", 21)),
                "cabinClass": cab, "currency": "EUR", "sort": "price", "max_sector_stopovers": 1,
                "allow_self_transfer": False, "select_airlines": ",".join(sorted(SKYTEAM))}
        self.calls += 1
        try:
            if self._client is None:
                self._client = MCPClient(URL, retries=1)
            res = self._client.call("search-flight", args)
        except MCPError as e:
            self.breaker.record(False)
            log.debug("mayday %s %s failed: %s", dest, cab, e)
            return []
        self.breaker.record(True)
        word = {"economy": "economy", "premium": "premium", "business": "business"}.get(want, want)
        out = []
        for it in (res.get("itineraries", []) if isinstance(res, dict) else []):
            ob, ib = it.get("outbound") or {}, it.get("inbound") or {}
            segs = (ob.get("segments") or []) + (ib.get("segments") or [])
            if not segs or not ib or any(s.get("carrier", "") not in SKYTEAM for s in segs):
                continue
            cabins = [str(s.get("cabinClass", "")).lower() for s in segs]
            if want == "economy":
                if any("premium" in c or "business" in c or "first" in c for c in cabins):
                    continue
            elif any(word not in c for c in cabins):
                continue                      # the whole trip must be in the cabin we pay for
            route = ob.get("route") or []
            out.append({"price": float(it.get("price", 0)), "origin": route[0], "dest": route[-1],
                        "out": dt.date.fromisoformat(ob["departureTime"][:10]),
                        "back": dt.date.fromisoformat(ib["departureTime"][:10]),
                        "carriers": sorted({s.get("carrier", "") for s in segs}),
                        "segments": [(s.get("from", ""), s.get("to", ""), s.get("carrier", "")) for s in segs],
                        "url": it.get("bookingUrl", ""), "window": start.strftime("%Y-%m"), "cabin": want})
        return out

    # ------------------------------------------------------------------
    def usual(self, store: Store, cabin: str, dest: str, today_prices: list[float], today: dt.date):
        """Usual price = median of this scan's other months and the last 30 days of history."""
        hist, _ = store.usual(KIND, cabin, "LONBOD", dest, today)
        ref = list(today_prices) + ([hist] if hist else [])
        return statistics.median(ref) if len(ref) >= 3 else None

    def verdict(self, cabin: str, price: float, usual: float | None, eco: float | None) -> str | None:
        r = self.c.get("rules", {})
        drop = {"economy": r.get("economy_ratio", 0.65), "premium": r.get("premium_ratio", 0.70),
                "business": r.get("business_ratio", 0.60)}[cabin]
        below = usual is not None and price <= drop * usual
        if cabin == "economy":
            return "below_usual" if below else None
        if eco:
            near_eco = r.get("premium_vs_eco", 1.3) if cabin == "premium" else r.get("business_vs_eco", 1.6)
            cap = r.get("premium_cap_vs_eco", 2.0) if cabin == "premium" else r.get("business_cap_vs_eco", 3.0)
            if price <= near_eco * eco:
                return "near_eco"
            if below and price <= cap * eco:
                return "below_usual"
            return None
        return "below_usual" if below else None

    def scan(self, store: Store, now: dt.datetime) -> list[dict]:
        if not self.c.get("enabled", True):
            return []
        today = now.date()
        windows = month_windows(today, int(self.c.get("months_ahead", 10)), int(self.c.get("window_months", 3)))
        interval = float(self.c.get("interval_s", 1.5))
        alerts = []
        for dest in self.todays_destinations(now):
            best: dict[str, list[dict]] = {}
            for cab in ("M", "W", "C"):                 # economy first: it is the yardstick
                cabin = CABIN[cab]
                per_window = []
                for start, end in windows:
                    if self.breaker.open:
                        break
                    trips = self._search(dest, start, end, cab)
                    if trips:
                        per_window.append(min(trips, key=lambda t: t["price"]))
                    time.sleep(interval)
                best[cabin] = per_window
            usual = {}
            for cabin, pw in best.items():
                prices = [t["price"] for t in pw]
                usual[cabin] = self.usual(store, cabin, dest, prices, today)
                if prices:
                    store.record_min(KIND, cabin, "LONBOD", dest, statistics.median(prices), today)
            # premium cabins are compared with the CHEAPEST economy fare found on this route (strict),
            # not with the usual economy price (which peak months inflate)
            eco_low = min((t["price"] for t in best.get("economy", [])), default=None)
            found = []
            for cabin, pw in best.items():
                if not pw:
                    continue
                t = min(pw, key=lambda x: x["price"])
                why = self.verdict(cabin, t["price"], usual[cabin], eco_low)
                log.info("%s %-8s best %5.0f € usual %s cheapest eco %s -> %s", dest, cabin, t["price"],
                         f"{usual[cabin]:.0f}" if usual[cabin] else "-",
                         f"{eco_low:.0f}" if eco_low else "-", why or "no")
                if not why:
                    continue
                key = f"mayday|{cabin}|{dest}|{t['window']}"
                if not store.should_alert(key, t["price"], 10, 7, now):
                    continue
                t.update(why=why, usual=usual[cabin], eco=eco_low, key=key)
                found.append(t)
            if found:   # one alert per destination: the most striking one
                alerts.append(min(found, key=lambda a: a["price"] / (a["usual"] or a["price"])
                                  if a["why"] == "below_usual" else a["price"] / (1.6 * a["eco"])))
        log.info("mayday: %d calls, %d ok, %d failed, %d alerts", self.calls, self.breaker.ok,
                 self.breaker.failed, len(alerts))
        return alerts


def xp(cfg: Config, a: dict) -> int:
    return sum(cfg.xp_for(cfg.distance_km(x, y), a["cabin"]) for x, y, c in a.get("segments", []) if c in SKYTEAM)


def message(cfg: Config, a: dict) -> str:
    e = lambda x: html.escape(str(x), quote=False)  # noqa: E731
    o, d = cfg.city_name(cfg.city_of(a["origin"])), cfg.city_name(a["dest"])
    if a["why"] == "near_eco":
        why = f"presque au prix d'un billet éco (le moins cher en éco : {n(a['eco'])} € sur cette ligne)"
    else:
        pct = 100 * (1 - a["price"] / a["usual"])
        why = f"−{pct:.0f} % sous le prix habituel de cette ligne (~{n(a['usual'])} €)"
    pts = xp(cfg, a)
    gf = L.google_flights(a["origin"], a["dest"], a["out"], a["back"], cabin=a["cabin"], airlines=a["carriers"])
    return (f"<b>MAYDAY · {CABIN_FR[a['cabin']]} · Flying Blue</b>\n"
            f"<b>{e(o)} ⇄ {e(d)} · {n(a['price'])} € A/R</b>\n"
            f"{e(why)}\n"
            f"{e(names.airlines(a['carriers']))} · ex. {e(names.day(a['out']))} → {e(names.day(a['back']))} "
            f"{a['back'].year}" + (f" · ≈ {pts} XP" if pts else "") + "\n"
            f'<a href="{html.escape(gf)}">Google Vols</a> · <a href="{html.escape(a["url"])}">Kiwi</a>')


def market_message(cfg: Config, store: Store, today: dt.date) -> str | None:
    """Weekly recap: the usual round-trip price per destination and cabin (what MAYDAY compares to)."""
    rows = []
    for dest in cfg.raw.get("mayday", {}).get("destinations", []):
        vals = {cab: store.usual(KIND, cab, "LONBOD", dest, today + dt.timedelta(days=1))[0]
                for cab in ("economy", "premium", "business")}
        if any(vals.values()):
            rows.append((cfg.city_name(dest), vals))
    if not rows:
        return None
    fmt = lambda v: f"{n(v)} €" if v else "—"  # noqa: E731
    lines = ["<b>Repères du marché · Flying Blue cash A/R depuis Londres ou Bordeaux</b>",
             "<i>prix habituels (30 derniers jours) : éco / premium / business</i>", ""]
    lines += [f"{html.escape(c)} : {fmt(v['economy'])} / {fmt(v['premium'])} / {fmt(v['business'])}"
              for c, v in sorted(rows)]
    r = cfg.raw.get("mayday", {}).get("rules", {})
    lines += ["", f"MAYDAY si éco −{100 - 100 * r.get('economy_ratio', .65):.0f} %, premium "
                  f"−{100 - 100 * r.get('premium_ratio', .70):.0f} % ou ≤ {r.get('premium_vs_eco', 1.3)} × l'éco, "
                  f"business −{100 - 100 * r.get('business_ratio', .60):.0f} % ou ≤ {r.get('business_vs_eco', 1.6)} × l'éco."]
    return "\n".join(lines)
