"""Award availability from the free, anonymous seats.aero MCP server.

Anonymous limits (get_capabilities): cached data only, departures within 60 days,
50 results per page, up to 100 airports per side, 10k requests/day per IP.
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from .config import Config
from .mcp import MCPClient, MCPError
from .models import Leg

log = logging.getLogger(__name__)
URL = "https://seats.aero/mcp"


def search_url(origin: str, dest: str, date: dt.date, cabin: str, program: str) -> str:
    q = {"date": date.isoformat(), "origins": origin, "destinations": dest,
         "applicable_cabin": cabin, "sources": program, "min_seats": 1}
    return "https://seats.aero/search?" + urlencode(q)


class SeatsAero:
    def __init__(self, cfg: Config, workers: int = 4):
        self.cfg = cfg
        self.workers = workers
        self.calls = 0
        self._local = threading.local()
        self._lock = threading.Lock()

    @property
    def client(self) -> MCPClient:
        if not hasattr(self._local, "client"):
            self._local.client = MCPClient(URL)
        return self._local.client

    def _page(self, args: dict) -> dict:
        with self._lock:
            self.calls += 1
        res = self.client.call("get_flights", args)
        if not isinstance(res, dict):
            raise MCPError(f"unexpected get_flights payload: {str(res)[:200]}")
        return res

    def search(self, origins: list[str], dests: list[str], program: str,
               start: dt.date, end: dt.date, max_pages: int) -> list[Leg]:
        args = {
            "origins": origins[:100], "destinations": dests[:100],
            "start_date": start.isoformat(), "end_date": end.isoformat(),
            "cabin": self.cfg.cabin, "max_stops": int(self.cfg.miles.get("max_stops", 1)),
            "programs": [program], "max_results": 50, "sort": "mileage_cost", "offset": 0,
        }
        legs: list[Leg] = []
        for _ in range(max_pages):
            try:
                page = self._page(args)
            except MCPError as e:
                log.warning("seats.aero %s %s->%s failed: %s", program, origins[:3], dests[:3], e)
                break
            for f in page.get("flights", []):
                try:
                    leg = self._to_leg(f)
                except (TypeError, ValueError) as e:
                    log.debug("skip malformed flight %s: %s", f.get("flight_ref"), e)
                    continue
                if leg:
                    legs.append(leg)
            if not page.get("has_more"):
                break
            args["offset"] = page["next_offset"]
        log.info("seats.aero %-14s %3d origins -> %3d dests: %d legs", program, len(origins), len(dests), len(legs))
        return legs

    def _to_leg(self, f: dict) -> Leg | None:
        try:
            date = dt.date.fromisoformat(f["departs_at"][:10])
        except (KeyError, ValueError):
            return None
        o, d = f["origin"], f["destination"]
        return Leg(
            kind="award", program=f.get("mileage_program", "?"),
            origin=o, dest=d, origin_city=self.cfg.city_of(o), dest_city=self.cfg.city_of(d),
            date=date, departs=f.get("departs_at", ""), arrives=f.get("arrives_at", ""),
            flights=f.get("flights", ""), stops=int(f.get("stops", 0)),
            miles=int(f.get("miles_price") or 0), taxes_eur=self.cfg.parse_money(f.get("taxes")),
            seats=f.get("remaining_seats"), carriers=f.get("operating_carriers") or [],
            minutes_old=f.get("minutes_old"),
            url=search_url(o, d, date, self.cfg.cabin, f.get("mileage_program", "")),
        )

    def scan(self, jobs: list[tuple[list[str], list[str]]]) -> list[Leg]:
        """jobs: (origin_cities, dest_cities). Every job is run for every program, in parallel.
        Redeemable programs get the full page budget, signal programs a small one."""
        today = dt.date.today()
        start, end = today + dt.timedelta(days=1), today + dt.timedelta(days=self.cfg.horizon_days)
        max_pages = int(self.cfg.miles.get("max_pages", 40))
        budget = {p: max_pages for p in self.cfg.miles.get("redeemable", [])}
        for p in self.cfg.miles.get("signals", []):
            budget.setdefault(p, max(2, max_pages // 8))
        tasks = []
        for oc, dc in jobs:
            origins = [a for c in oc for a in self.cfg.expand(c)]
            dests = [a for c in dc for a in self.cfg.expand(c)]
            for p, pages in budget.items():
                tasks.append((origins, dests, p, start, end, pages))
        out: list[Leg] = []
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            for legs in ex.map(lambda t: self.search(*t), tasks):
                out += legs
        return dedupe(out)


def dedupe(legs: list[Leg]) -> list[Leg]:
    """Keep the cheapest leg per (program, origin, dest, date, flights)."""
    best: dict[tuple, Leg] = {}
    for l in legs:
        k = (l.program, l.origin, l.dest, l.date, l.flights)
        if k not in best or (l.miles, l.taxes_eur) < (best[k].miles, best[k].taxes_eur):
            best[k] = l
    return list(best.values())
