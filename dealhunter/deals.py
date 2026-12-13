"""Turn raw prices into a handful of real deals.

1. Flying Blue award anomalies (long-haul, economy/business): price far below the usual
   saver floor for that distance and cabin, or far below this route's own history.
2. SkyTeam cash round trips far below the route's usual price (+ Flying Blue XP earned).
3. Week-ends from London (2-3 nights) far below the usual price for that destination.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import statistics
from collections import defaultdict

from . import links as L
from . import names
from .config import Config
from .models import Deal, Leg, RoundTrip
from .names import SKYTEAM, n
from .store import Store

log = logging.getLogger(__name__)
CABIN_FR = {"economy": "Économie", "premium": "Premium", "business": "Business", "first": "Première"}


def round_to(x: float, step: int) -> float:
    return step * round(x / step)


# ---------------------------------------------------------------------------
# Distance model: what a saver award usually costs for a given distance and cabin
# ---------------------------------------------------------------------------
def fit_model(points: list[tuple[float, float]]) -> tuple[float, float] | None:
    pts = [(math.log(k), math.log(v)) for k, v in points if k > 0 and v > 0 and math.isfinite(k)]
    if len(pts) < 20:
        return None
    mx = sum(x for x, _ in pts) / len(pts)
    my = sum(y for _, y in pts) / len(pts)
    var = sum((x - mx) ** 2 for x, _ in pts)
    if var == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in pts) / var
    return math.exp(my - b * mx), b


def _best(a: Leg | None, b: Leg) -> Leg:
    return b if a is None or (b.miles, b.taxes_eur) < (a.miles, a.taxes_eur) else a


# ---------------------------------------------------------------------------
# 1. Award anomalies
# ---------------------------------------------------------------------------
def award_deals(cfg: Config, legs: list[Leg], store: Store, today: dt.date) -> list[Deal]:
    aw = cfg.awards
    program = aw.get("program", "flyingblue")
    homes = set(cfg.home_group)
    min_km = float(aw.get("longhaul_min_km", 3000))
    an = aw.get("anomaly", {})
    max_ratio = an.get("max_ratio", {})
    hist_ratio = float(an.get("history_ratio", 0.65))
    min_hist = int(an.get("min_history_days", 7))
    good_cabins = set(an.get("good_deal_cabins", ["business", "first"]))
    good_model = float(an.get("good_deal_max_ratio", 0.65))
    good_route = float(an.get("good_deal_route_ratio", 0.5))

    # daily minimum per (cabin, direction, home city, far city, date)
    daily: dict[tuple, dict[dt.date, Leg]] = defaultdict(dict)
    for l in legs:
        if l.kind != "award" or l.program != program:
            continue
        if l.origin_city in homes and l.dest_city not in homes:
            key = (l.cabin, "out", l.origin_city, l.dest_city)
        elif l.dest_city in homes and l.origin_city not in homes:
            key = (l.cabin, "back", l.dest_city, l.origin_city)
        else:
            continue
        km = cfg.distance_km(key[2], key[3])
        if not math.isfinite(km) or km < min_km:
            continue
        daily[key][l.date] = _best(daily[key].get(l.date), l)

    # fit the saver-floor model per cabin on each route's 25th percentile
    models: dict[str, tuple[float, float]] = {}
    for cabin in {k[0] for k in daily}:
        pts = []
        for k, days in daily.items():
            if k[0] == cabin and len(days) >= 3:
                ms = sorted(l.miles for l in days.values())
                pts.append((cfg.distance_km(k[2], k[3]), ms[len(ms) // 4]))
        models[cabin] = fit_model(pts) or tuple(an.get("fallback_model", {}).get(cabin, [865.7, 0.52]))

    # score every route and remember today's minimum
    flagged: dict[tuple, dict] = {}
    for key, days in daily.items():
        cabin, direction, home, far = key
        km = cfg.distance_km(home, far)
        a, b = models[cabin]
        model = a * km ** b
        floor = min(l.miles for l in days.values())
        hist_a, hist_b = (home, far) if direction == "out" else (far, home)
        usual_hist, n_days = store.usual("award", cabin, hist_a, hist_b, today)
        store.record_min("award", cabin, hist_a, hist_b, floor, today)
        r_model = floor / model
        r_hist = floor / usual_hist if usual_hist and n_days >= min_hist else None
        prices = sorted(l.miles for l in days.values())
        route_med = statistics.median(prices) if len(prices) >= 5 else None
        r_route = floor / route_med if route_med else 1.0
        strong = r_model <= float(max_ratio.get(cabin, 0.5)) or (r_hist is not None and r_hist <= hist_ratio)
        good = (cabin in good_cabins and r_model <= good_model and r_route <= good_route)
        if strong or good:
            usual = max(model, usual_hist or 0, route_med or 0)
            flagged[key] = dict(floor=floor, usual=usual, ratio=floor / usual, r_hist=r_hist, n_days=n_days,
                                strong=strong, r_model=r_model,
                                legs=sorted((l for l in days.values() if l.miles == floor), key=lambda l: l.date))

    # one deal per (cabin, far city): best home for each direction
    deals: list[Deal] = []
    groups: dict[tuple, dict] = defaultdict(dict)
    for (cabin, direction, home, far), info in flagged.items():
        cur = groups[(cabin, far)].get(direction)
        better = cur is None or (info["floor"], home != cfg.home, info["legs"][0].taxes_eur) < \
            (cur[1]["floor"], cur[0] != cfg.home, cur[1]["legs"][0].taxes_eur)
        if better:
            groups[(cabin, far)][direction] = (home, info)

    for (cabin, far), dirs in groups.items():
        out, back = dirs.get("out"), dirs.get("back")
        main_home, main = out or back
        first = main["legs"][0]
        far_name, home_name = cfg.city_name(far), cfg.city_name(main_home)
        carriers = names.airlines(first.carriers)
        if out:
            title = f"{home_name} {'⇄' if back else '→'} {far_name}"
        else:
            title = f"{far_name} → {cfg.city_name(back[0])}"
        title += f" · {CABIN_FR.get(cabin, cabin)} · {carriers}"

        pct = 100 * (1 - main["ratio"])
        since = (f", le plus bas depuis {main['n_days']} j" if main["r_hist"] is not None
                 and main["r_hist"] <= hist_ratio else "")
        tag = "Anomalie — " if main["strong"] else ""
        lines = [f"{tag}{n(main['floor'])} miles + {n(first.taxes_eur)} € l'aller "
                 f"(habituellement ~{n(round_to(main['usual'], 500))}, −{pct:.0f} %{since})"]
        dates = []
        if out:
            dates.append(("Aller " if back else "") + names.date_list([x.date for x in out[1]["legs"]], 6))
        if back:
            b_legs = back[1]["legs"]
            label = "Retour " if out else ""
            extra = (f" ({n(back[1]['floor'])} mi)" if out and back[1]["floor"] != main["floor"] else "")
            dates.append(label + names.date_list([x.date for x in b_legs], 6) + extra)
        lines.append(" — ".join(dates))
        tail = []
        rt = cheapest_return(daily, cabin, far, cfg.home_group)
        if an.get("require_return", False) and not rt:
            continue    # a one-way award with no way back in miles is not a deal
        if rt:
            tail.append(f"Retour en miles possible : A/R dès {n(rt[0])} miles + {n(rt[1])} €")
        else:
            tail.append("Aller simple : pas de retour en miles trouvé (4 à 21 nuits)")
        if main_home != cfg.home:
            via = (f"Eurostar jusqu’{names.a(home_name)}" if out
                   else f"Arrivée {names.a(home_name)}, puis Eurostar")
            lon = daily.get((cabin, "out" if out else "back", cfg.home, far))
            if lon:
                lb = min(lon.values(), key=lambda l: (l.miles, l.taxes_eur))
                via += f" (depuis Londres : {n(lb.miles)} miles + {n(lb.taxes_eur)} €)"
            tail.append(via)
        if tail:
            lines.append(" · ".join(tail))
        links = [("Voir sur seats.aero", first.url)]
        if out and back:
            links = [("Aller", out[1]["legs"][0].url), ("Retour", back[1]["legs"][0].url)]
        deals.append(Deal("awards", f"award|{cabin}|{far}|{main['floor']}", main["floor"], main["ratio"],
                          title, lines, links))
        deals[-1].strong = main["strong"]
        deals[-1].both = bool(out and back)
        if out:   # what the montage needs: the outbound award and any award round trip found
            deals[-1].meta = {"cabin": cabin, "far": far, "home": out[0], "out_date": first.date.isoformat(),
                              "miles": main["floor"], "taxes": first.taxes_eur,
                              "rt": [rt[0], rt[1], rt[2].isoformat(), rt[3].isoformat()] if rt else None}

    # real anomalies first, then deals bookable both ways, then the rest
    deals.sort(key=lambda d: (0 if d.strong else 1, 0 if getattr(d, "both", False) else 1, d.ratio))
    log.info("award anomalies: %d routes flagged, %d deals (models %s)", len(flagged), len(deals),
             {c: (round(a, 1), round(b, 3)) for c, (a, b) in models.items()})
    return deals


def diversify(deals: list[Deal], today: dt.date, far_days: int = 90) -> list[Deal]:
    """Best first, then spread over different months, with one far-ahead weekend early in the list."""
    def month(d: Deal):
        return d.meta.get("d1", "")[:7]
    out, months = [], set()
    far = next((d for d in deals if d.meta.get("d1") and
                (dt.date.fromisoformat(d.meta["d1"]) - today).days > far_days), None)
    for d in deals:
        if len(out) == 1 and far is not None and far not in out:
            out.append(far)
            months.add(month(far))
        if d in out or month(d) in months:
            continue
        out.append(d)
        months.add(month(d))
    return out + [d for d in deals if d not in out]


def cheapest_return(daily, cabin, far, homes, min_n=4, max_n=21):
    """Cheapest out+back combination (any home city of the group), 4-21 nights."""
    best = None
    outs: dict = {}
    backs: dict = {}
    for h in homes:
        for d, l in daily.get((cabin, "out", h, far), {}).items():
            outs[d] = _best(outs.get(d), l)
        for d, l in daily.get((cabin, "back", h, far), {}).items():
            backs[d] = _best(backs.get(d), l)
    for d1, o in outs.items():
        for d2, r in backs.items():
            if min_n <= (d2 - d1).days <= max_n:
                tot = (o.miles + r.miles, o.taxes_eur + r.taxes_eur, d1, d2)
                if best is None or tot[:2] < best[:2]:
                    best = tot
    return best


# ---------------------------------------------------------------------------
# 2. SkyTeam cash round trips
# ---------------------------------------------------------------------------
def xp_of(cfg: Config, rt: RoundTrip) -> tuple[int, int]:
    xp = uxp = 0
    for a, b, carrier, cabin in rt.segments:
        if carrier not in SKYTEAM:
            continue
        pts = cfg.xp_for(cfg.distance_km(a, b), cabin)
        xp += pts
        if carrier in ("AF", "KL"):
            uxp += pts
    return xp, uxp


def cash_deals(cfg: Config, trips: list[RoundTrip], store: Store, today: dt.date, record: bool) -> list[Deal]:
    c = cfg.skyteam_cash
    deal_ratio, error_ratio = float(c.get("deal_ratio", 0.6)), float(c.get("error_ratio", 0.4))
    best: dict[tuple, RoundTrip] = {}
    for t in trips:
        k = (t.cabin, t.origin_city, t.dest_city, t.window)
        if k not in best or t.price_eur < best[k].price_eur:
            best[k] = t
    by_route: dict[tuple, list[RoundTrip]] = defaultdict(list)
    for (cabin, o, d, _), t in best.items():
        by_route[(cabin, o, d)].append(t)

    deals = []
    for (cabin, o, d), ts in by_route.items():
        prices = [t.price_eur for t in ts]
        usual_hist, n_days = store.usual("cash_rt", cabin, o, d, today)
        if record:
            store.record_min("cash_rt", cabin, o, d, statistics.median(prices), today)
        ref = prices + ([usual_hist] if usual_hist else [])
        if len(ref) < 3:
            continue
        usual = statistics.median(ref)
        t = min(ts, key=lambda x: x.price_eur)
        ratio = t.price_eur / usual
        if ratio > deal_ratio:
            continue
        xp, uxp = xp_of(cfg, t)
        tag = "Erreur de prix probable — " if ratio <= error_ratio else ""
        lines = [f"{tag}{n(t.price_eur)} € A/R (habituellement ~{n(round_to(usual, 10))} €, −{100 * (1 - ratio):.0f} %)",
                 f"Ex. {names.day(t.out_date)} → {names.day(t.back_date)} {t.back_date.year}"]
        if xp:
            lines.append(f"≈ {xp} XP Flying Blue" + (f" (dont {uxp} UXP)" if uxp else "") +
                         f" · {t.price_eur / xp:.0f} € par XP")
        title = (f"{cfg.city_name(o)} ⇄ {cfg.city_name(d)} · {CABIN_FR.get(cabin, cabin)} · "
                 f"{names.airlines(t.carriers)}")
        deals.append(Deal("cash", f"cash|{cabin}|{o}|{d}|{t.window}", t.price_eur, ratio, title, lines,
                          [("Réserver sur Kiwi", t.url)]))
    deals.sort(key=lambda x: x.ratio)
    log.info("skyteam cash: %d routes, %d deals", len(by_route), len(deals))
    return deals


# ---------------------------------------------------------------------------
# 3. Week-ends
# ---------------------------------------------------------------------------
def weekend_deals(cfg: Config, legs: list[Leg], store: Store, today: dt.date, record: bool) -> list[Deal]:
    w = cfg.weekend
    home, dests = cfg.home, set(w.get("destinations", []))
    program = cfg.awards.get("program", "flyingblue")
    mv = cfg.mile_value
    outs: dict[str, dict[dt.date, Leg]] = defaultdict(dict)
    backs: dict[str, dict[dt.date, Leg]] = defaultdict(dict)

    def cost(l: Leg) -> float:
        return l.cost_eur(mv) if l.kind == "award" else l.taxes_eur

    for l in legs:
        if l.kind == "award" and (l.program != program or l.cabin != "economy"):
            continue
        if l.origin_city == home and l.dest_city in dests:
            cur = outs[l.dest_city].get(l.date)
            if cur is None or cost(l) < cost(cur):
                outs[l.dest_city][l.date] = l
        elif l.dest_city == home and l.origin_city in dests:
            cur = backs[l.origin_city].get(l.date)
            if cur is None or cost(l) < cost(cur):
                backs[l.origin_city][l.date] = l

    deals = []
    for d in dests:
        combos = []
        for d1, o in outs.get(d, {}).items():
            if d1.weekday() not in w.get("out_days", [3, 4]):
                continue
            for d2, r in backs.get(d, {}).items():
                nights = (d2 - d1).days
                if int(w.get("min_nights", 2)) <= nights <= int(w.get("max_nights", 3)) \
                        and d2.weekday() in w.get("back_days", [6, 0]):
                    combos.append((round(cost(o) + cost(r), 2), d1, d2, o, r))
        if len(combos) < 4:
            continue
        totals = [c[0] for c in combos]
        # "usual" = median of the best price of each weekend (not of every out x back pair)
        per_weekend: dict[dt.date, float] = {}
        for t, d1, _, _, _ in combos:
            per_weekend[d1] = min(per_weekend.get(d1, t), t)
        if len(per_weekend) < 4:
            continue
        usual_hist, _ = store.usual("weekend", "economy", home, d, today)
        usual = statistics.median(list(per_weekend.values()) + ([usual_hist] if usual_hist else []))
        if record:
            store.record_min("weekend", "economy", home, d, statistics.median(list(per_weekend.values())), today)
        total, d1, d2, o, r = min(combos)
        ratio = total / usual
        if total > float(w.get("max_price_eur", 180)) or 100 * (1 - ratio) < float(w.get("min_discount_pct", 30)):
            continue

        lines = [f"{n(total)} € A/R (habituellement ~{n(round_to(usual, 5))} €, −{100 * (1 - ratio):.0f} %)"]
        if o.kind == "award" or r.kind == "award":
            lines.append("dont un trajet en miles Flying Blue")
        deal = Deal("weekend", f"weekend|{d}|{d1}|{d2}", total, ratio,
                    f"{cfg.city_name(d)} · {names.day(d1)} → {names.day(d2)}", lines,
                    [("Aller-retour sur Google Vols", L.google_flights(o.origin, o.dest, d1, d2))])
        deal.meta = {"src": o.origin, "dst": o.dest, "d1": d1.isoformat(), "d2": d2.isoformat(), "price": total}
        deals.append(deal)
    deals.sort(key=lambda x: x.ratio)
    deals = diversify(deals, today, int(w.get("far_days", 90)))
    log.info("weekends: %d deals", len(deals))
    return deals
