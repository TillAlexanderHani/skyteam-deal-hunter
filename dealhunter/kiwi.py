"""SkyTeam-only cash round trips from the free Kiwi.com MCP server, up to ~10 months ahead.

Kiwi starts answering 403 after a few hundred calls from GitHub runners, so calls are
throttled, a circuit breaker stops the source, and destinations rotate across days.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import time

from .config import Config
from .mcp import MCPClient, MCPError
from .models import RoundTrip
from .names import SKYTEAM
from .skiplagged import Breaker

log = logging.getLogger(__name__)
URL = os.getenv("KIWI_MCP_URL", "https://mcp.kiwi.com")
CABIN = {"M": "economy", "W": "premium", "C": "business", "F": "first"}
SEG_CABIN = {"economy": "economy", "premium economy": "premium", "business": "business", "first": "first"}


def month_windows(today: dt.date, months_ahead: int, window: int) -> list[tuple[dt.date, dt.date]]:
    out = []
    y, m = today.year, today.month + 1
    for _ in range(0, months_ahead, window):
        start = dt.date(y + (m - 1) // 12, (m - 1) % 12 + 1, 1)
        em = m + window
        end = dt.date(y + (em - 1) // 12, (em - 1) % 12 + 1, 1) - dt.timedelta(days=1)
        out.append((max(start, today + dt.timedelta(days=1)), end))
        m = em
    return out


class KiwiSkyTeam:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.c = cfg.skyteam_cash
        self.calls = 0
        self.breaker = Breaker("kiwi", limit=3, max_consecutive=8)
        self._client: MCPClient | None = None

    def client(self) -> MCPClient:
        if self._client is None:
            self._client = MCPClient(URL, retries=1)
        return self._client

    def destinations_today(self, today: dt.date) -> list[str]:
        dests = list(self.c.get("destinations", []))
        rot = max(1, int(self.c.get("rotate", 1)))
        k = today.toordinal() % rot
        return [d for i, d in enumerate(dests) if i % rot == k]

    def _one(self, dest: str, start: dt.date, end: dt.date, cab: str) -> list[RoundTrip]:
        args = {
            "flyFrom": self.c.get("origins", "LON"), "flyTo": dest,
            "departureDate": start.strftime("%d/%m/%Y"), "departureDateTo": end.strftime("%d/%m/%Y"),
            "nights_in_dst_from": int(self.c.get("min_nights", 5)),
            "nights_in_dst_to": int(self.c.get("max_nights", 21)),
            "select_airlines": ",".join(sorted(SKYTEAM)), "cabinClass": cab, "currency": "EUR",
            "sort": "price", "max_sector_stopovers": 1, "allow_self_transfer": False,
        }
        self.calls += 1
        try:
            res = self.client().call("search-flight", args)
        except MCPError as e:
            self.breaker.record(False)
            log.debug("kiwi %s %s failed: %s", dest, cab, e)
            return []
        self.breaker.record(True)
        trips = []
        for it in (res.get("itineraries", []) if isinstance(res, dict) else []):
            ob, ib = it.get("outbound") or {}, it.get("inbound") or {}
            segs = (ob.get("segments") or []) + (ib.get("segments") or [])
            carriers = sorted({s.get("carrier", "") for s in segs})
            if not segs or not ib or any(c not in SKYTEAM for c in carriers):
                continue
            route = ob.get("route") or []
            trips.append(RoundTrip(
                cabin=CABIN[cab], origin=route[0], dest=route[-1],
                origin_city=self.cfg.city_of(route[0]), dest_city=dest,
                out_date=dt.date.fromisoformat(ob["departureTime"][:10]),
                back_date=dt.date.fromisoformat(ib["departureTime"][:10]),
                price_eur=float(it.get("price", 0)), carriers=carriers,
                segments=[(s.get("from", ""), s.get("to", ""), s.get("carrier", ""),
                           SEG_CABIN.get(str(s.get("cabinClass", "")).lower(), CABIN[cab])) for s in segs],
                url=it.get("bookingUrl", ""), window=start.strftime("%Y-%m"),
            ))
        return trips

    def scan(self, today: dt.date | None = None) -> list[RoundTrip]:
        today = today or dt.date.today()
        windows = month_windows(today, int(self.c.get("months_ahead", 10)), int(self.c.get("window_months", 2)))
        interval = float(self.c.get("interval_s", 1.5))
        out: list[RoundTrip] = []
        try:
            self.client()
        except MCPError as e:
            log.warning("kiwi unreachable: %s", e)
            return out
        for dest in self.destinations_today(today):
            for cab in self.c.get("cabins", ["M", "C"]):
                for start, end in windows:
                    if self.breaker.open:
                        break
                    out += self._one(dest, start, end, cab)
                    time.sleep(interval)
        log.info("kiwi: %d calls, %d ok, %d failed, %d SkyTeam round trips",
                 self.calls, self.breaker.ok, self.breaker.failed, len(out))
        return out
