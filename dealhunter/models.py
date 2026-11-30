from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field


@dataclass
class Leg:
    """One bookable one-way option (award or cash)."""
    kind: str                 # "award" | "cash"
    program: str              # mileage program, or "cash"
    origin: str               # airport code (or city code for date-only cash legs)
    dest: str
    origin_city: str          # city key (e.g. LON)
    dest_city: str
    date: dt.date
    departs: str = ""         # "YYYY-MM-DD HH:MM" local, "" when unknown
    arrives: str = ""
    flights: str = ""
    stops: int = 0
    miles: int = 0
    taxes_eur: float = 0.0    # award taxes, or full cash price
    seats: int | None = None
    url: str = ""
    carriers: list[str] = field(default_factory=list)
    minutes_old: int | None = None
    cabin: str = "economy"

    def cost_eur(self, mile_value: float) -> float:
        return round(self.taxes_eur + self.miles * mile_value, 2)

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["date"] = self.date.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Leg":
        d = dict(d)
        d["date"] = dt.date.fromisoformat(d["date"])
        return cls(**d)


@dataclass
class RoundTrip:
    """A cash round trip (Kiwi), SkyTeam only."""
    cabin: str                # economy | business
    origin: str
    dest: str
    origin_city: str
    dest_city: str
    out_date: dt.date
    back_date: dt.date
    price_eur: float
    carriers: list[str]
    segments: list[tuple[str, str, str, str]]   # (from, to, carrier, cabin)
    url: str = ""
    window: str = ""          # "2027-03" first month of the search window


@dataclass
class Deal:
    """What ends up in the digest."""
    section: str              # "awards" | "cash" | "weekend"
    key: str                  # stable id for de-duplication
    value: float              # number compared for "cheaper than last alert"
    ratio: float              # price / usual (lower = better)
    title: str
    lines: list[str]
    links: list[tuple[str, str]] = field(default_factory=list)   # (label, url)
    strong: bool = False      # a real anomaly (vs a good deal)
    meta: dict = field(default_factory=dict)
