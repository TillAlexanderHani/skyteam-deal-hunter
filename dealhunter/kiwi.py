"""Cash fares from the free Kiwi.com MCP server (one-way, per city pair, by date window)."""
from __future__ import annotations

import datetime as dt
import logging
import os
from concurrent.futures import ThreadPoolExecutor

from .config import Config
from .mcp import MCPClient, MCPError
from .models import Leg
from .skiplagged import Breaker

log = logging.getLogger(__name__)
URL = os.getenv("KIWI_MCP_URL", "https://mcp.kiwi.com")


def _kiwi_days(days: list[int]) -> str:
    # config: 0=Mon..6=Sun ; Kiwi: 0=Sun..6=Sat
    return ",".join(str((d + 1) % 7) for d in sorted(set(days)))


class Kiwi:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.calls = 0
        self.errors = 0
        self.breaker = Breaker("kiwi")

    def _one(self, client: MCPClient, src: str, dst: str, start: dt.date, end: dt.date,
             days: list[int] | None) -> list[Leg]:
        args = {
            "flyFrom": src, "flyTo": dst,
            "departureDate": start.strftime("%d/%m/%Y"), "departureDateTo": end.strftime("%d/%m/%Y"),
            "currency": "EUR", "max_sector_stopovers": int(self.cfg.cash.get("max_stops", 1)),
            "cabinClass": {"economy": "M", "premium": "W", "business": "C", "first": "F"}[self.cfg.cabin],
            "sort": "price",
        }
        if days and len(set(days)) < 7:
            args["fly_days"] = _kiwi_days(days)
        if self.breaker.open:
            return []
        self.calls += 1
        try:
            res = client.call("search-flight", args)
        except MCPError as e:
            self.errors += 1
            self.breaker.record(False)
            log.debug("kiwi %s->%s failed: %s", src, dst, e)
            return []
        self.breaker.record(True)
        if not isinstance(res, dict):
            return []
        legs = []
        for it in res.get("itineraries", []):
            ob = it.get("outbound") or {}
            route = ob.get("route") or []
            if len(route) < 2:
                continue
            segs = ob.get("segments") or []
            legs.append(Leg(
                kind="cash", program="cash", origin=route[0], dest=route[-1],
                origin_city=src, dest_city=dst,
                date=dt.date.fromisoformat(ob["departureTime"][:10]),
                departs=ob["departureTime"].replace("T", " ")[:16],
                arrives=ob.get("arrivalTime", "").replace("T", " ")[:16],
                flights=" ".join(s.get("flightNumber", "") for s in segs),
                stops=int(ob.get("stops", 0)), taxes_eur=float(it.get("price", 0)),
                carriers=sorted({s.get("carrier", "") for s in segs}),
                url=it.get("bookingUrl", ""),
            ))
        return legs

    def scan(self, pairs: list[tuple[str, str, list[int] | None]]) -> list[Leg]:
        """pairs: (from_city, to_city, allowed weekdays or None). Splits the horizon in windows."""
        today = dt.date.today()
        horizon = self.cfg.horizon_days
        win = int(self.cfg.cash.get("window_days", 15))
        jobs = []
        for src, dst, days in pairs:
            s = today + dt.timedelta(days=1)
            while s <= today + dt.timedelta(days=horizon):
                e = min(s + dt.timedelta(days=win - 1), today + dt.timedelta(days=horizon))
                jobs.append((src, dst, s, e, days))
                s = e + dt.timedelta(days=1)

        workers = int(self.cfg.cash.get("workers", 4))
        chunks = [jobs[i::workers] for i in range(workers)]

        def run(chunk):
            try:
                client = MCPClient(URL, retries=1)
            except MCPError as e:
                self.breaker.record(False)
                log.debug("kiwi init failed: %s", e)
                return []
            out = []
            for j in chunk:
                out += self._one(client, *j)
            return out

        legs: list[Leg] = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for part in ex.map(run, [c for c in chunks if c]):
                legs += part
        log.info("kiwi: %d calls, %d errors, %d legs", self.calls, self.errors, len(legs))
        return legs
