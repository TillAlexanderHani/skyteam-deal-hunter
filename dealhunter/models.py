from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

JOURS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def fr_date(date: dt.date) -> str:
    return f"{JOURS[date.weekday()]} {date:%d/%m}"


@dataclass
class Leg:
    """One bookable one-way option (award or cash)."""
    kind: str                 # "award" | "cash"
    program: str              # mileage program, or "cash"
    origin: str               # airport code
    dest: str                 # airport code
    origin_city: str          # city key (e.g. LON)
    dest_city: str
    date: dt.date
    departs: str = ""         # "YYYY-MM-DD HH:MM" local
    arrives: str = ""
    flights: str = ""
    stops: int = 0
    miles: int = 0
    taxes_eur: float = 0.0    # award taxes, or full cash price
    seats: int | None = None
    url: str = ""
    carriers: list[str] = field(default_factory=list)
    minutes_old: int | None = None

    @property
    def cash_eur(self) -> float:
        return self.taxes_eur

    def cost_eur(self, mile_value: float) -> float:
        return round(self.taxes_eur + self.miles * mile_value, 2)

    def label(self) -> str:
        if self.kind == "award":
            return f"{self.miles:,} miles {self.program} + {self.taxes_eur:.0f} €".replace(",", "\u202f")
        return f"{self.taxes_eur:.0f} € cash"

    def route_key(self) -> str:
        return f"{self.kind}|{self.program}|{self.origin_city}|{self.dest_city}"


@dataclass
class TripOption:
    profile: str
    dest_city: str
    out: list[Leg]            # 1 leg, or 2 legs when positioning
    back: list[Leg]
    score_eur: float
    notes: list[str] = field(default_factory=list)
    mode: str = "mixed"

    @property
    def nights(self) -> int:
        return (self.back[0].date - self.out[-1].date).days

    def key(self) -> str:
        return f"{self.profile}|{self.mode}|{self.dest_city}|{self.out[0].date}|{self.back[0].date}"

    @property
    def total_miles(self) -> int:
        return sum(l.miles for l in self.out + self.back)

    @property
    def total_cash(self) -> float:
        return round(sum(l.taxes_eur for l in self.out + self.back), 2)
