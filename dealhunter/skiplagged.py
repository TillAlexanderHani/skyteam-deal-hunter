"""Cash fares from the free Skiplagged MCP server.

`sk_flex_departure_calendar` returns the cheapest one-way price for every day in a
61-day window centred on the requested date, so ONE call per route covers the whole
horizon. No flight times are returned: these legs carry a date only.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time

from .config import Config
from .mcp import MCPClient, MCPError
from .models import Leg

log = logging.getLogger(__name__)
URL = "https://mcp.skiplagged.com/mcp"


class Breaker:
    """Stops a source after `limit` failures with no success (e.g. the host blocks CI IPs)."""

    def __init__(self, name: str, limit: int = 3, max_consecutive: int = 10):
        self.name, self.limit, self.max_consecutive = name, limit, max_consecutive
        self.ok = self.failed = self.consecutive = 0
        self.warned = False
        self.lock = threading.Lock()

    @property
    def open(self) -> bool:
        return (self.ok == 0 and self.failed >= self.limit) or self.consecutive >= self.max_consecutive

    def record(self, success: bool):
        with self.lock:
            if success:
                self.ok += 1
                self.consecutive = 0
            else:
                self.failed += 1
                self.consecutive += 1
                if self.open and not self.warned:
                    self.warned = True
                    log.warning("%s: %d failures (%d ok), source disabled for this run",
                                self.name, self.failed, self.ok)


class Skiplagged:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.calls = 0
        self.breaker = Breaker("skiplagged")
        self.interval = float(cfg.cash.get("skiplagged_interval_s", 1.0))
        self._client_obj: MCPClient | None = None

    def _client(self) -> MCPClient:
        if self._client_obj is None:
            self._client_obj = MCPClient(URL, retries=3)
        return self._client_obj

    def _call(self, src: str, dst: str, centre: dt.date):
        return self._client().call("sk_flex_departure_calendar", {
            "origin": src, "destination": dst, "departureDate": centre.isoformat(),
            "currency": "EUR", "sort": "date"})

    def _route(self, src: str, dst: str, days: list[int] | None) -> list[Leg]:
        if self.breaker.open:
            return []
        today = dt.date.today()
        centre = today + dt.timedelta(days=min(30, self.cfg.horizon_days // 2 + 1))
        self.calls += 1
        try:
            try:
                res = self._call(src, dst, centre)
            except MCPError as e:
                if "not recognized" not in str(e):
                    raise
                # city code unknown to Skiplagged: retry with the main airport of the metro
                res = self._call(self.cfg.expand(src)[0], self.cfg.expand(dst)[0], centre)
            points = res["chart"]["points"]
        except (MCPError, KeyError, TypeError, Exception) as e:  # noqa: BLE001
            self.breaker.record(False)
            log.debug("skiplagged %s->%s failed: %s", src, dst, e)
            return []
        self.breaker.record(True)
        legs = []
        last = today + dt.timedelta(days=self.cfg.horizon_days)
        for p in points:
            try:
                date = dt.date.fromisoformat(p["departure"])
                price = float(p["price"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (today < date <= last) or price <= 0:
                continue
            if days and date.weekday() not in days:
                continue
            legs.append(Leg(
                kind="cash", program="cash",
                origin=self.cfg.expand(src)[0] if len(self.cfg.expand(src)) == 1 else src,
                dest=self.cfg.expand(dst)[0] if len(self.cfg.expand(dst)) == 1 else dst,
                origin_city=src, dest_city=dst, date=date, taxes_eur=round(price, 2),
                url=f"https://skiplagged.com/flights/{src}/{dst}/{date.isoformat()}",
            ))
        return legs

    def scan(self, pairs: list[tuple[str, str, list[int] | None]]) -> list[Leg]:
        """Sequential on purpose: Skiplagged answers 429 to parallel bursts."""
        legs: list[Leg] = []
        for p in pairs:
            if self.breaker.open:
                break
            legs += self._route(*p)
            time.sleep(self.interval)
        log.info("skiplagged: %d calls, %d ok, %d failed, %d legs",
                 self.calls, self.breaker.ok, self.breaker.failed, len(legs))
        return legs
