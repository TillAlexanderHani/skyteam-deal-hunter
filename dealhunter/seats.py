"""Award availability from the free, anonymous seats.aero MCP server.

Anonymous limits (get_capabilities): cached data only, departures within 60 days,
50 results per page, up to 100 airports per side, 10k requests/day per IP.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode

from .config import Config
from .mcp import MCPClient, MCPError
from .models import Leg

log = logging.getLogger(__name__)
URL = "https://seats.aero/mcp"
HORIZON = 59


def search_url(origin: str, dest: str, date: dt.date, cabin: str, program: str) -> str:
    q = {"date": date.isoformat(), "origins": origin, "destinations": dest,
         "applicable_cabin": cabin, "sources": program, "min_seats": 1}
    return "https://seats.aero/search?" + urlencode(q)


class SeatsAero:
    def __init__(self, cfg: Config, workers: int | None = None):
        self.cfg = cfg
        self.workers = workers or int(cfg.awards.get("workers", 6))
        self.calls = 0
        self.truncated = 0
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

    # ------------------------------------------------------------------
    def search(self, origins: list[str], dests: list[str], cabin: str, max_pages: int) -> list[Leg]:
        today = dt.date.today()
        program = self.cfg.awards.get("program", "flyingblue")
        args = {
            "origins": origins[:100], "destinations": dests[:100],
            "start_date": (today + dt.timedelta(days=1)).isoformat(),
            "end_date": (today + dt.timedelta(days=HORIZON)).isoformat(),
            "cabin": cabin, "max_stops": int(self.cfg.awards.get("max_stops", 1)),
            "programs": [program], "max_results": 50, "sort": "mileage_cost", "offset": 0,
        }
        legs: list[Leg] = []
        page: dict = {}
        for _ in range(max_pages):
            try:
                page = self._page(args)
            except MCPError as e:
                log.warning("seats.aero %s %s->%s failed: %s", cabin, origins[:2], dests[:2], e)
                break
            for f in page.get("flights", []):
                try:
                    leg = self._to_leg(f, cabin)
                except (TypeError, ValueError, KeyError):
                    continue
                if leg:
                    legs.append(leg)
            if not page.get("has_more"):
                break
            args["offset"] = page["next_offset"]
        else:
            with self._lock:
                self.truncated += 1
        return legs

    def _to_leg(self, f: dict, cabin: str) -> Leg | None:
        date = dt.date.fromisoformat(f["departs_at"][:10])
        o, d = f["origin"], f["destination"]
        program = f.get("mileage_program", "")
        return Leg(
            kind="award", program=program, cabin=f.get("cabin") or cabin,
            origin=o, dest=d, origin_city=self.cfg.city_of(o), dest_city=self.cfg.city_of(d),
            date=date, departs=f.get("departs_at", ""), arrives=f.get("arrives_at", ""),
            flights=f.get("flights", ""), stops=int(f.get("stops", 0)),
            miles=int(f.get("miles_price") or 0), taxes_eur=self.cfg.parse_money(f.get("taxes")),
            seats=f.get("remaining_seats"), carriers=f.get("operating_carriers") or [],
            minutes_old=f.get("minutes_old"), url=search_url(o, d, date, cabin, program),
        )

    def scan(self, jobs: list[tuple[list[str], list[str], str]]) -> list[Leg]:
        """jobs: (origin airports, destination airports, cabin), run in parallel."""
        max_pages = int(self.cfg.awards.get("max_pages", 30))
        out: list[Leg] = []
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            for legs in ex.map(lambda j: self.search(j[0], j[1], j[2], max_pages), jobs):
                out += legs
        log.info("seats.aero: %d jobs, %d calls, %d truncated, %d legs", len(jobs), self.calls, self.truncated, len(out))
        return dedupe(out)

    # ------------------------------------------------------------------
    def network(self, cache: Path, max_age_days: int = 7) -> list[str]:
        """Airports served by the program from its hubs (seats.aero tracked routes). Cached weekly."""
        try:
            data = json.loads(cache.read_text())
            if (time.time() - data["at"]) < max_age_days * 86400 and data["airports"]:
                return data["airports"]
        except (OSError, ValueError, KeyError):
            pass
        program = self.cfg.awards.get("program", "flyingblue")
        found: set[str] = set()
        for hub in self.cfg.awards.get("network_hubs", ["CDG", "AMS"]):
            offset = 0
            for _ in range(10):
                try:
                    r = self.client.call("list_routes", {"mileage_program": program, "origin": hub,
                                                         "limit": 100, "offset": offset})
                except MCPError as e:
                    log.warning("list_routes %s failed: %s", hub, e)
                    break
                found |= {x["destination_airport"] for x in r.get("routes", [])}
                if not r.get("has_more"):
                    break
                offset = r["next_offset"]
        airports = sorted(found)
        if airports:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"at": time.time(), "airports": airports}))
        log.info("network: %d airports served by %s", len(airports), program)
        return airports


def dedupe(legs: list[Leg]) -> list[Leg]:
    best: dict[tuple, Leg] = {}
    for l in legs:
        k = (l.program, l.cabin, l.origin, l.dest, l.date, l.flights)
        if k not in best or (l.miles, l.taxes_eur) < (best[k].miles, best[k].taxes_eur):
            best[k] = l
    return list(best.values())
