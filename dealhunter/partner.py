"""seats.aero Pro (Partner API): Flying Blue award availability up to ~1 year ahead.

The key is read from the SEATS_AERO_API_KEY environment variable (a GitHub secret) and sent in the
Partner-Authorization header. Personal, non-commercial use; ~1,000 calls per day per key, shared by
every project that uses it, so searches are grouped (many airports per call, all cabins at once).
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import time
from urllib.parse import urlencode

import requests

from .config import Config
from .models import Leg
from .seats import search_url

log = logging.getLogger(__name__)
BASE = "https://seats.aero/partnerapi"
CABINS = {"economy": "Y", "premium": "W", "business": "J", "first": "F"}


def available() -> bool:
    return bool(os.getenv("SEATS_AERO_API_KEY"))


class PartnerSeats:
    def __init__(self, cfg: Config, max_calls: int = 150):
        self.cfg = cfg
        self.key = os.getenv("SEATS_AERO_API_KEY", "")
        self.calls = 0
        self.max_calls = max_calls          # budget for this run (the key's daily quota is shared)
        self.http = requests.Session()
        self.http.headers.update({"Partner-Authorization": self.key, "Accept": "application/json",
                                  "User-Agent": "skyteam-deal-hunter/0.1"})

    def _get(self, path: str, params: dict) -> dict | None:
        if self.calls >= self.max_calls:
            log.warning("seats.aero Pro: call budget for this run reached (%d)", self.max_calls)
            return None
        for attempt in range(3):
            self.calls += 1
            try:
                r = self.http.get(f"{BASE}/{path}?{urlencode(params)}", timeout=60)
            except requests.RequestException as e:
                log.warning("seats.aero Pro %s failed: %s", path, e)
                time.sleep(3 * (attempt + 1))
                continue
            if r.status_code == 429:
                time.sleep(10 * (attempt + 1))
                continue
            if r.status_code != 200:
                log.warning("seats.aero Pro %s -> HTTP %s: %s", path, r.status_code, r.text[:200])
                return None
            return r.json()
        return None

    def search_raw(self, origins: list[str], dests: list[str], start: dt.date, end: dt.date,
                   source: str = "flyingblue", max_pages: int = 25, cabins: list[str] | None = None) -> list[dict]:
        """Cached search: one availability object per route/date, all cabins at once."""
        out, skip, cursor = [], 0, None
        seen: set = set()
        for _ in range(max_pages):
            p = {"origin_airport": ",".join(origins), "destination_airport": ",".join(dests),
                 "start_date": start.isoformat(), "end_date": end.isoformat(), "sources": source,
                 "take": 1000, "skip": skip}
            if cabins:
                p["cabins"] = ",".join(cabins)    # only rows with seats in these cabins
            if cursor:
                p["cursor"] = cursor
            data = self._get("search", p)
            if not data:
                break
            rows = data.get("data") or []
            for row in rows:
                if row.get("ID") not in seen:
                    seen.add(row.get("ID"))
                    out.append(row)
            if not data.get("hasMore") or not rows:
                break
            cursor = data.get("cursor", cursor)
            skip += len(rows)
        return out

    def to_legs(self, rows: list[dict], cabins: list[str]) -> list[Leg]:
        legs = []
        for row in rows:
            route = row.get("Route") or {}
            o = route.get("OriginAirport") or row.get("OriginAirport")
            d = route.get("DestinationAirport") or row.get("DestinationAirport")
            try:
                date = dt.date.fromisoformat(str(row.get("Date") or row.get("ParsedDate"))[:10])
            except ValueError:
                continue
            for cabin in cabins:
                c = CABINS[cabin]
                if not row.get(f"{c}Available"):
                    continue
                try:
                    miles = int(float(row.get(f"{c}MileageCost") or 0))
                except (TypeError, ValueError):
                    continue
                if miles <= 0:
                    continue
                taxes_raw = row.get(f"{c}TotalTaxes")
                cur = row.get("TaxesCurrency") or "USD"
                taxes = self.cfg.to_eur((taxes_raw or 0) / 100, cur) if isinstance(taxes_raw, (int, float)) else 0.0
                airlines = [a.strip() for a in str(row.get(f"{c}Airlines") or "").split(",") if a.strip()]
                legs.append(Leg(
                    kind="award", program=row.get("Source") or "flyingblue", cabin=cabin,
                    origin=o, dest=d, origin_city=self.cfg.city_of(o), dest_city=self.cfg.city_of(d),
                    date=date, miles=miles, taxes_eur=round(taxes, 2),
                    stops=0 if row.get(f"{c}Direct") else 1, seats=row.get(f"{c}RemainingSeats"),
                    carriers=airlines, url=search_url(o, d, date, cabin, row.get("Source") or "flyingblue"),
                ))
        return legs

    def scan(self, homes: list[str], far: list[str], cabins: list[str], days: int = 330,
             chunk: int = 25) -> list[Leg]:
        """Both directions between the home airports and the long-haul airports, ~1 year ahead."""
        today = dt.date.today()
        start, end = today + dt.timedelta(days=1), today + dt.timedelta(days=days)
        rows: list[dict] = []
        for i in range(0, len(far), chunk):
            part = far[i:i + chunk]
            rows += self.search_raw(homes, part, start, end, cabins=cabins)
            rows += self.search_raw(part, homes, start, end, cabins=cabins)
        legs = self.to_legs(rows, cabins)
        log.info("seats.aero Pro: %d calls, %d availability rows, %d legs (%s, %d days)",
                 self.calls, len(rows), len(legs), "/".join(cabins), days)
        return legs


def probe(cfg: Config) -> int:
    """Diagnostic for GitHub: shows what the Pro API returns, never the key."""
    if not available():
        print("SEATS_AERO_API_KEY absent : ajoute le secret GitHub.")
        return 1
    ps = PartnerSeats(cfg, max_calls=6)
    today = dt.date.today()
    rows = ps.search_raw(["CDG", "ORY"], ["PPT", "JFK", "NRT"], today + dt.timedelta(days=1),
                         today + dt.timedelta(days=360), max_pages=2)
    print(f"calls={ps.calls} rows={len(rows)}")
    if rows:
        print("fields:", sorted(rows[0].keys()))
        dates = sorted(str(r.get("Date"))[:10] for r in rows)
        print("date range:", dates[0], "->", dates[-1])
        legs = ps.to_legs(rows, ["economy", "premium", "business"])
        far = [l for l in legs if (l.date - today).days > 60]
        print(f"legs={len(legs)} beyond 60 days={len(far)}")
        for l in sorted(far, key=lambda x: (x.cabin, x.miles))[:8]:
            print(f"  {l.date} {l.origin}->{l.dest} {l.cabin} {l.miles} miles + {l.taxes_eur} EUR seats={l.seats} {l.carriers}")
    return 0
