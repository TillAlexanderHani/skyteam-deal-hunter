from __future__ import annotations

import json
import math
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_AIRPORTS: dict | None = None


def airports() -> dict:
    global _AIRPORTS
    if _AIRPORTS is None:
        _AIRPORTS = json.loads((ROOT / "data" / "airports.json").read_text())["airports"]
    return _AIRPORTS


@dataclass
class Trip:
    name: str
    destinations: list[str]
    out_days: list[int]
    back_days: list[int]
    min_nights: int
    max_nights: int
    openjaw_km: float = 0
    positioning_hubs: list[str] = field(default_factory=list)
    min_connection_hours: float = 4


class Config:
    def __init__(self, path: str | Path | None = None):
        path = Path(path or ROOT / "config.toml")
        self.raw = tomllib.loads(path.read_text())
        g = self.raw["general"]
        self.home: str = g["home"]
        self.cabin: str = g.get("cabin", "economy")
        self.horizon_days: int = min(int(g.get("horizon_days", 59)), 59)
        self.history_days: int = int(g.get("history_days", 45))
        self.miles = self.raw["miles"]
        self.cash = self.raw.get("cash", {})
        self.alerts = self.raw.get("alerts", {})
        self.feeds = self.raw.get("feeds", {})
        self.fx: dict[str, float] = self.raw.get("fx", {"EUR": 1.0})
        self.metros: dict[str, list[str]] = self.raw.get("metros", {})
        self.trips = [Trip(**t) for t in self.raw.get("trip", [])]
        self._airport_city = {a: city for city, aps in self.metros.items() for a in aps}

    # --- airports / cities -------------------------------------------------
    def expand(self, city: str) -> list[str]:
        return list(self.metros.get(city, [city]))

    def city_of(self, airport: str) -> str:
        return self._airport_city.get(airport, airport)

    def coords(self, code: str):
        ap = airports().get(self.expand(code)[0])
        return (ap[0], ap[1]) if ap else None

    def distance_km(self, a: str, b: str) -> float:
        if a == b:
            return 0.0
        ca, cb = self.coords(a), self.coords(b)
        if not ca or not cb:
            return math.inf
        la1, lo1, la2, lo2 = map(math.radians, (*ca, *cb))
        h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
        return 6371 * 2 * math.asin(math.sqrt(h))

    def city_name(self, code: str) -> str:
        ap = airports().get(self.expand(code)[0])
        return ap[2] if ap else code

    # --- money -------------------------------------------------------------
    def to_eur(self, amount: float, currency: str) -> float:
        return amount * self.fx.get(currency.upper(), 1.0)

    def parse_money(self, text: str | None) -> float:
        """'$53.30 USD' / '€44.41' / '12.5 GBP' -> EUR."""
        if not text:
            return 0.0
        m = re.search(r"(\d[\d,]*(?:\.\d+)?)", text)
        if not m:
            return 0.0
        amount = float(m.group(1).replace(",", ""))
        cur = re.search(r"\b([A-Z]{3})\b", text)
        if cur:
            code = cur.group(1)
        elif "€" in text:
            code = "EUR"
        elif "£" in text:
            code = "GBP"
        else:
            code = "USD"
        return round(self.to_eur(amount, code), 2)

    def mile_value(self, program: str) -> float:
        return float(self.miles.get("value_eur", {}).get(program, 0.01))
