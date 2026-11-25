from __future__ import annotations

import json
import math
import re
import tomllib
from pathlib import Path

from . import names

ROOT = Path(__file__).resolve().parent.parent
_AIRPORTS: dict | None = None


def airports() -> dict:
    global _AIRPORTS
    if _AIRPORTS is None:
        _AIRPORTS = json.loads((ROOT / "data" / "airports.json").read_text())["airports"]
    return _AIRPORTS


class Config:
    def __init__(self, path: str | Path | None = None):
        path = Path(path or ROOT / "config.toml")
        self.raw = tomllib.loads(path.read_text())
        g = self.raw["general"]
        self.home: str = g["home"]
        self.nearby: list[str] = g.get("nearby", [])
        self.history_days: int = int(g.get("history_days", 60))
        self.awards: dict = self.raw.get("awards", {})
        self.skyteam_cash: dict = self.raw.get("skyteam_cash", {})
        self.weekend: dict = self.raw.get("weekend", {})
        self.digest: dict = self.raw.get("digest", {})
        self.xp: dict = self.raw.get("xp", {})
        self.fx: dict[str, float] = self.raw.get("fx", {"EUR": 1.0})
        self.metros: dict[str, list[str]] = self.raw.get("metros", {})
        self._airport_city = {a: c for c, aps in self.metros.items() for a in aps}

    @property
    def home_group(self) -> list[str]:
        return [self.home] + [c for c in self.nearby if c != self.home]

    @property
    def mile_value(self) -> float:
        return float(self.awards.get("mile_value_eur", 0.011))

    # --- airports / cities -------------------------------------------------
    def expand(self, city: str) -> list[str]:
        return list(self.metros.get(city, [city]))

    def city_of(self, airport: str) -> str:
        return self._airport_city.get(airport, airport)

    def coords(self, code: str):
        for ap in self.expand(code):
            a = airports().get(ap)
            if a:
                return a[0], a[1]
        return None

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
        return names.city(code, ap[2] if ap else None)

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

    # --- Flying Blue XP ------------------------------------------------------
    def xp_for(self, km: float, cabin: str) -> int:
        miles = km / 1.609
        bands = self.xp.get("bands_miles", [2000, 3500, 5000])
        table = self.xp.get(cabin) or self.xp.get("economy") or [5, 8, 10, 12]
        idx = sum(1 for b in bands if miles >= b)
        return int(table[min(idx, len(table) - 1)])
