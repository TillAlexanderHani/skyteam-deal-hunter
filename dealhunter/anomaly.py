"""Price anomaly detection: absolute thresholds + drop vs route median history."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from .config import Config
from .models import Leg, fr_date
from .store import Store


@dataclass
class Anomaly:
    leg: Leg
    level: str               # "seuil" | "baisse" | "promo" | "erreur"
    value: float             # miles or EUR
    baseline: float | None
    drop_pct: float | None

    def key(self) -> str:
        return f"anomaly|{self.leg.route_key()}|{self.leg.date}"

    def headline(self) -> str:
        unit = "miles" if self.leg.kind == "award" else "€"
        tag = {"seuil": "Prix plancher", "baisse": "Grosse baisse", "promo": "Promo Reward probable",
               "erreur": "ERREUR DE PRIX PROBABLE"}[self.level]
        base = (f" (habituel ~{self.baseline:,.0f} {unit}, -{self.drop_pct:.0f} %)".replace(",", "\u202f")
                if self.baseline and self.drop_pct else "")
        return f"{tag} : {self.leg.origin}→{self.leg.dest} le {fr_date(self.leg.date)} — {self.leg.label()}{base}"


def detect(cfg: Config, store: Store, legs: list[Leg], now: dt.datetime) -> list[Anomaly]:
    a = cfg.alerts
    redeemable = set(cfg.miles.get("redeemable", []))
    award_max = a.get("award_max_miles", {})
    cash_max = float(a.get("cash_max_eur", 0))
    drop = float(a.get("drop_pct", 40))
    err = float(a.get("error_fare_pct", 65))
    min_hist = int(a.get("min_history_runs", 4))
    today = now.date().isoformat()

    # cheapest leg per route+date, only for things you can actually use
    best: dict[tuple, Leg] = {}
    for l in legs:
        if l.kind == "award" and l.program not in redeemable:
            continue
        if cfg.home not in (l.origin_city, l.dest_city):
            continue
        k = (l.route_key(), l.date)
        val = l.miles if l.kind == "award" else l.taxes_eur
        if k not in best or val < (best[k].miles if l.kind == "award" else best[k].taxes_eur):
            best[k] = l

    found: list[Anomaly] = []
    baselines: dict[str, tuple] = {}
    for (rk, _), l in best.items():
        val = float(l.miles if l.kind == "award" else l.taxes_eur)
        if val <= 0:
            continue
        if rk not in baselines:
            baselines[rk] = store.baseline(l.kind, l.program, l.origin_city, l.dest_city, today)
        med, n = baselines[rk]
        if med and n >= min_hist:
            pct = 100 * (1 - val / med)
            if pct >= err:
                found.append(Anomaly(l, "erreur", val, med, pct))
                continue
            if pct >= drop:
                found.append(Anomaly(l, "promo" if l.program == "flyingblue" else "baisse", val, med, pct))
                continue
        if l.kind == "award" and val <= award_max.get(l.program, 0):
            found.append(Anomaly(l, "seuil", val, med, None))
        elif l.kind == "cash" and cash_max and val <= cash_max:
            found.append(Anomaly(l, "seuil", val, med, None))

    # one anomaly per route (the cheapest date), strongest first
    per_route: dict[str, Anomaly] = {}
    for an in found:
        rk = an.leg.route_key()
        if rk not in per_route or an.value < per_route[rk].value:
            per_route[rk] = an
    order = {"erreur": 0, "promo": 1, "baisse": 2, "seuil": 3}
    return sorted(per_route.values(), key=lambda x: (order[x.level], -(x.drop_pct or 0), x.value))
