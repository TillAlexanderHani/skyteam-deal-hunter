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
        self.interval = float(cfg.weekend.get("interval_s", 5.0))
        self.horizon = int(cfg.weekend.get("horizon_days", 120))
        self._client_obj: MCPClient | None = None

    def _client(self) -> MCPClient:
        if self._client_obj is None:
            self._client_obj = MCPClient(URL, retries=3)
        return self._client_obj

    def _call(self, src: str, dst: str, centre: dt.date):
        return self._client().call("sk_flex_departure_calendar", {
            "origin": src, "destination": dst, "departureDate": centre.isoformat(),
            "currency": "EUR", "sort": "date"})

    def centres(self, today: dt.date) -> list[dt.date]:
        """Each calendar call covers ±30 days around its centre."""
        out, c = [], today + dt.timedelta(days=31)
        while c - dt.timedelta(days=30) <= today + dt.timedelta(days=self.horizon):
            out.append(c)
            c += dt.timedelta(days=61)
        return out

    def todays_centres(self, today: dt.date) -> list[dt.date]:
        """The next two months every run; one further 2-month block in rotation (each one every few
        days), so a 10-month horizon costs the same number of calls as a 4-month one."""
        allc = self.centres(today)
        if len(allc) <= 2 or not self.cfg.weekend.get("rotate_far", True):
            return allc
        far = allc[1:]
        return [allc[0], far[today.toordinal() % len(far)]]

    @property
    def scanned_ranges(self) -> list[tuple[dt.date, dt.date]]:
        today = dt.date.today()
        return [(c - dt.timedelta(days=30), c + dt.timedelta(days=30)) for c in self.todays_centres(today)]

    def _route(self, src: str, dst: str, days: list[int] | None) -> list[Leg]:
        today = dt.date.today()
        last = today + dt.timedelta(days=self.horizon)
        legs: list[Leg] = []
        for centre in self.todays_centres(today):
            if self.breaker.open:
                break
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
            except Exception as e:  # noqa: BLE001 — any failure counts for the breaker
                self.breaker.record(False)
                log.debug("skiplagged %s->%s failed: %s", src, dst, e)
                time.sleep(self.interval)
                continue
            self.breaker.record(True)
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
                    kind="cash", program="cash", origin=src, dest=dst,
                    origin_city=src, dest_city=dst, date=date, taxes_eur=round(price, 2),
                    url=f"https://skiplagged.com/flights/{src}/{dst}/{date.isoformat()}",
                ))
            time.sleep(self.interval)
        return legs

    def scan(self, pairs: list[tuple[str, str, list[int] | None]]) -> list[Leg]:
        """Sequential on purpose: Skiplagged answers 429 to parallel bursts."""
        legs: list[Leg] = []
        for p in pairs:
            if self.breaker.open:
                break
            legs += self._route(*p)
        log.info("skiplagged: %d calls, %d ok, %d failed, %d legs",
                 self.calls, self.breaker.ok, self.breaker.failed, len(legs))
        return legs


    def flight_options(self, src: str, dst: str, date: dt.date, limit: int = 15) -> list[dict]:
        """The day's flights (cheapest first) with airline, times, stops and price. One call."""
        try:
            r = self._client().call("sk_flights_search", {
                "origin": src, "destination": dst, "departureDate": date.isoformat(),
                "currency": "EUR", "sort": "price", "limit": limit, "includeHiddenCity": False})
            flights = r.get("flights") or []
        except Exception as e:  # noqa: BLE001
            log.debug("skiplagged flights %s->%s %s failed: %s", src, dst, date, e)
            return []
        finally:
            time.sleep(self.interval)
        out = []
        for f in flights:
            dep = (f.get("departure") or {}).get("dateTime", "")
            arr = (f.get("arrival") or {}).get("dateTime", "")
            price = (f.get("price") or {}).get("amount")
            if len(dep) < 16 or price is None:
                continue
            out.append({"airline": f.get("airlines", ""), "dep": dep[11:16], "arr": arr[11:16],
                        "arr_date": arr[:10], "stops": int(f.get("layovers") or 0), "price": float(price)})
        return out


def choose_flight(options: list[dict], earliest: str = "08:00", latest: str = "21:00",
                  max_extra_pct: float = 20, max_extra_eur: float = 10) -> tuple[dict | None, dict | None]:
    """Most convenient flight: inside the time window, nonstop if possible, at most ~20 % above the
    cheapest of the day. Returns (chosen, cheapest)."""
    if not options:
        return None, None
    cheapest = min(options, key=lambda o: o["price"])
    budget = cheapest["price"] * (1 + max_extra_pct / 100) + max_extra_eur
    ok = [o for o in options if earliest <= o["dep"] <= latest and o["price"] <= budget]
    if not ok:
        return None, cheapest
    ok.sort(key=lambda o: (o["stops"], o["price"]))
    return ok[0], cheapest
