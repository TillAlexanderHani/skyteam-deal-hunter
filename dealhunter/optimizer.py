"""Round-trip optimizer: mixes cash and miles, open-jaw and positioning flights."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from .config import Config, Trip
from .models import Leg, TripOption

PER_DAY = 3  # chains kept per (city, date)


def _ts(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(s[:16])
    except (ValueError, TypeError):
        return None


class Optimizer:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.redeemable = set(cfg.miles.get("redeemable", []))

    def usable(self, l: Leg) -> bool:
        return l.kind == "cash" or l.program in self.redeemable

    def cost(self, l: Leg) -> float:
        return l.cost_eur(self.cfg.mile_value(l.program)) if l.kind == "award" else l.taxes_eur

    # ------------------------------------------------------------------
    def _chains(self, legs: list[Leg], trip: Trip, outbound: bool, mode: str = "mixed"):
        """Returns {city: {date: [(cost, [legs], notes)]}} for the given direction."""
        home = self.cfg.home
        dests = set(trip.destinations)
        hubs = set(trip.positioning_hubs)
        res: dict[str, dict[dt.date, list]] = defaultdict(lambda: defaultdict(list))

        direct, pos_cash, pos_award = [], defaultdict(list), []
        for l in legs:
            if not self.usable(l):
                continue
            main_ok = mode == "mixed" or l.kind == "award"
            if main_ok and outbound and l.origin_city == home and l.dest_city in dests:
                direct.append(l)
            elif main_ok and not outbound and l.dest_city == home and l.origin_city in dests:
                direct.append(l)
            if hubs:
                if outbound and l.kind == "cash" and l.origin_city == home and l.dest_city in hubs:
                    pos_cash[l.dest_city].append(l)
                elif not outbound and l.kind == "cash" and l.dest_city == home and l.origin_city in hubs:
                    pos_cash[l.origin_city].append(l)
                elif l.kind == "award" and outbound and l.origin_city in hubs and l.dest_city in dests:
                    pos_award.append(l)
                elif l.kind == "award" and not outbound and l.dest_city in hubs and l.origin_city in dests:
                    pos_award.append(l)

        for l in direct:
            city = l.dest_city if outbound else l.origin_city
            res[city][l.date].append((self.cost(l), [l], []))

        gap = dt.timedelta(hours=trip.min_connection_hours)
        for a in pos_award:
            hub = a.origin_city if outbound else a.dest_city
            city = a.dest_city if outbound else a.origin_city
            best = None
            for c in pos_cash.get(hub, []):
                if outbound:
                    arr, dep = _ts(c.arrives), _ts(a.departs)
                    timed = arr and dep and len(c.arrives) >= 16
                    ok = (arr + gap <= dep <= arr + dt.timedelta(hours=36)) if timed \
                        else c.date == a.date - dt.timedelta(days=1)   # no times: fly the day before
                else:
                    arr, dep = _ts(a.arrives), _ts(c.departs)
                    timed = arr and dep and len(c.departs) >= 16
                    ok = (arr + gap <= dep <= arr + dt.timedelta(hours=36)) if timed \
                        else c.date == a.date + dt.timedelta(days=1)   # no times: fly the day after
                if ok and (best is None or c.taxes_eur < best.taxes_eur):
                    best = c
            if best:
                chain = [best, a] if outbound else [a, best]
                when = "" if len(best.departs) >= 16 else (" la veille" if outbound else " le lendemain")
                note = (f"Positionnement : billet séparé {best.origin_city}→{best.dest_city}{when} "
                        f"(pas de protection en cas de retard)")
                key_date = chain[0].date
                res[city][key_date].append((self.cost(a) + best.taxes_eur, chain, [note]))

        for city in res:
            for d in res[city]:
                res[city][d] = sorted(res[city][d], key=lambda x: x[0])[:PER_DAY]
        return res

    # ------------------------------------------------------------------
    def best_trips(self, legs: list[Leg], trip: Trip, top: int = 10, per_city: int = 2,
                   mode: str = "mixed") -> list[TripOption]:
        """mode="mixed": any mix of cash and miles. mode="miles": every main flight paid in miles
        (cash is only allowed for positioning flights)."""
        outs = self._chains(legs, trip, outbound=True, mode=mode)
        backs = self._chains(legs, trip, outbound=False, mode=mode)
        options: list[TripOption] = []
        for city in trip.destinations:
            back_cities = [c for c in trip.destinations
                           if c == city or (trip.openjaw_km and self.cfg.distance_km(city, c) <= trip.openjaw_km)]
            for out_date, out_chs in outs.get(city, {}).items():
                if out_date.weekday() not in trip.out_days:
                    continue
                arrive_date = out_chs[0][1][-1].date
                best_for_date: dict[dt.date, TripOption] = {}
                for bc in back_cities:
                    for back_date, back_chs in backs.get(bc, {}).items():
                        nights = (back_date - arrive_date).days
                        if not (trip.min_nights <= nights <= trip.max_nights):
                            continue
                        if back_date.weekday() not in trip.back_days:
                            continue
                        oc, ob = out_chs[0][0], back_chs[0][0]
                        o_legs, b_legs = out_chs[0][1], back_chs[0][1]
                        notes = out_chs[0][2] + back_chs[0][2]
                        if bc != city:
                            notes.append(f"Open-jaw : arrivée {self.cfg.city_name(city)}, retour depuis "
                                         f"{self.cfg.city_name(bc)} ({self.cfg.distance_km(city, bc):.0f} km)")
                        opt = TripOption(trip.name, city, o_legs, b_legs, round(oc + ob, 2), notes, mode)
                        cur = best_for_date.get(back_date)
                        if cur is None or opt.score_eur < cur.score_eur:
                            best_for_date[back_date] = opt
                options.extend(best_for_date.values())

        options.sort(key=lambda o: o.score_eur)
        picked, count = [], defaultdict(int)
        for o in options:
            if count[o.dest_city] >= per_city:
                continue
            count[o.dest_city] += 1
            picked.append(o)
            if len(picked) >= top:
                break
        for o in picked:
            self._annotate(o)
        return picked

    def _annotate(self, o: TripOption):
        legs = o.out + o.back
        if any(l.program == "flyingblue" for l in legs):
            fb = [l for l in legs if l.program == "flyingblue"]
            if any(l.stops for l in fb):
                o.notes.append("Flying Blue : une escale gratuite (stopover) est possible sur un aller-retour "
                               "— réservation par téléphone uniquement")
