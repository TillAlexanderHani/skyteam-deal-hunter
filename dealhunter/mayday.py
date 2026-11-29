"""MAYDAY: premium economy and business long-haul round trips at unbeatable prices, from London or
Bordeaux, on SkyTeam airlines only (they credit Flying Blue). Sent as its own Telegram message.

Kiwi takes one destination per search (several origins are fine), so destinations are split
between the two quick runs of the day: every destination is checked once a day.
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


class Mayday:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.c = cfg.raw.get("mayday", {})
        self.calls = 0
        self.breaker = Breaker("kiwi-mayday", limit=3, max_consecutive=8)
        self._client: MCPClient | None = None

    def threshold(self, km: float, cabin: str = "premium") -> float:
        key = "business_thresholds" if cabin in ("business", "first") else "thresholds"
        default = [[7000, 1200], [10000, 1700], [99999, 2200]] if key == "business_thresholds" \
            else [[7000, 850], [10000, 1050], [99999, 1300]]
        for max_km, price in self.c.get(key, default):
            if km <= max_km:
                return float(price)
        return 0.0

    def todays_destinations(self, now: dt.datetime) -> list[str]:
        dests = list(self.c.get("destinations", []))
        half = (now.date().toordinal() * 2 + (1 if now.hour >= 16 else 0)) % 2
        return [d for i, d in enumerate(dests) if i % 2 == half]

    def _search(self, dest: str, start: dt.date, end: dt.date, cab: str = "W") -> list[dict]:
        want = CABIN.get(cab, "premium")
        args = {"flyFrom": self.c.get("origins", "LON,BOD"), "flyTo": dest,
                "departureDate": start.strftime("%d/%m/%Y"), "departureDateTo": end.strftime("%d/%m/%Y"),
                "nights_in_dst_from": int(self.c.get("min_nights", 4)),
                "nights_in_dst_to": int(self.c.get("max_nights", 21)),
                "cabinClass": cab, "currency": "EUR", "sort": "price", "max_sector_stopovers": 1,
                "allow_self_transfer": False}
        if self.c.get("skyteam_only", True):
            args["select_airlines"] = ",".join(sorted(SKYTEAM))
        self.calls += 1
        try:
            if self._client is None:
                self._client = MCPClient(URL, retries=1)
            res = self._client.call("search-flight", args)
        except MCPError as e:
            self.breaker.record(False)
            log.debug("mayday %s failed: %s", dest, e)
            return []
        self.breaker.record(True)
        out = []
        for it in (res.get("itineraries", []) if isinstance(res, dict) else []):
            ob, ib = it.get("outbound") or {}, it.get("inbound") or {}
            segs = (ob.get("segments") or []) + (ib.get("segments") or [])
            if not segs or not ib:
                continue
            # the whole trip must really be in the wanted cabin, on airlines that credit Flying Blue
            word = "premium" if want == "premium" else want
            if any(word not in str(s.get("cabinClass", "")).lower() for s in segs):
                continue
            if self.c.get("skyteam_only", True) and any(s.get("carrier", "") not in SKYTEAM for s in segs):
                continue
            route = ob.get("route") or []
            out.append({"price": float(it.get("price", 0)), "origin": route[0], "dest": route[-1],
                        "out": dt.date.fromisoformat(ob["departureTime"][:10]),
                        "back": dt.date.fromisoformat(ib["departureTime"][:10]),
                        "carriers": sorted({s.get("carrier", "") for s in segs}), "url": it.get("bookingUrl", ""),
                        "window": start.strftime("%Y-%m"), "cabin": want})
        return out

    def scan(self, store: Store, now: dt.datetime) -> list[dict]:
        if not self.c.get("enabled", True):
            return []
        today = now.date()
        windows = month_windows(today, int(self.c.get("months_ahead", 10)), int(self.c.get("window_months", 3)))
        interval = float(self.c.get("interval_s", 1.5))
        alerts = []
        for dest in self.todays_destinations(now):
            for cab in self.c.get("cabins", ["W"]):
                per_window = []
                for start, end in windows:
                    if self.breaker.open:
                        break
                    trips = self._search(dest, start, end, cab)
                    if trips:
                        per_window.append(min(trips, key=lambda t: t["price"]))
                    time.sleep(interval)
                if not per_window:
                    continue
                best = min(per_window, key=lambda t: t["price"])
                km = self.cfg.distance_km(self.cfg.city_of(best["origin"]), dest)
                limit = self.threshold(km, best["cabin"])
                usual = statistics.median(t["price"] for t in per_window) if len(per_window) >= 3 else None
                log.info("mayday %s %s: best %.0f € (%s, %s), limit %.0f, usual %s", dest, best["cabin"],
                         best["price"], best["origin"], "/".join(best["carriers"]), limit,
                         f"{usual:.0f}" if usual else "-")
                cheap_abs = limit and best["price"] <= limit
                cheap_rel = usual and best["price"] <= float(self.c.get("route_ratio", 0.6)) * usual
                if not (cheap_abs or cheap_rel):
                    continue
                key = f"mayday|{best['cabin']}|{dest}|{best['window']}"
                if not store.should_alert(key, best["price"], 10, 7, now):
                    continue
                best.update(km=km, limit=limit, usual=usual, key=key)
                alerts.append(best)
        log.info("mayday: %d calls, %d ok, %d failed, %d alerts", self.calls, self.breaker.ok, self.breaker.failed,
                 len(alerts))
        return alerts


def message(cfg: Config, a: dict) -> str:
    e = lambda x: html.escape(str(x), quote=False)  # noqa: E731
    o, d = cfg.city_name(cfg.city_of(a["origin"])), cfg.city_name(a["dest"])
    why = []
    if a.get("limit") and a["price"] <= a["limit"]:
        why.append(f"sous mon seuil de {n(a['limit'])} € pour cette distance")
    if a.get("usual"):
        why.append(f"les autres mois ~{n(a['usual'])} €")
    gf = L.google_flights(a["origin"], a["dest"], a["out"], a["back"], cabin=a["cabin"], airlines=a["carriers"])
    cabin = "Business" if a["cabin"] == "business" else "Premium economy"
    return (f"<b>MAYDAY · {cabin} · Flying Blue</b>\n"
            f"<b>{e(o)} ⇄ {e(d)}</b> · <b>{n(a['price'])} € A/R</b>\n"
            f"{e(names.airlines(a['carriers']))} · ex. {e(names.day(a['out']))} → {e(names.day(a['back']))} "
            f"{a['back'].year}\n"
            + (f"{e(' · '.join(why))}\n" if why else "")
            + f'<a href="{html.escape(gf)}">Google Vols</a> · <a href="{html.escape(a["url"])}">Kiwi</a>')
