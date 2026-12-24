"""Flying Blue Promo Rewards: spot them from seats.aero Pro data, then chase the dates.

Flying Blue publishes its Promo Rewards at the start of each month (−20 % to −50 % on some
destinations, for travel over a given period). Nobody gets the list of dates, and the promo seats
go fast. So we watch the market instead of a web page:

1. detect (daily deep scan): for every line (cabin, direction, European city, far city), the dates
   priced at <= 80 % of the line's own 12-month median. A promo shows up as a sudden jump in such
   dates (or a new lower price level) compared with the previous scan.
2. watch (every few hours while a promo is live): re-read only the promo lines (a few calls) and
   send the NEW dates at the promo price as soon as they appear, with the seats left.
"""
from __future__ import annotations

import datetime as dt
import html
import logging
import statistics
from collections import defaultdict

from . import names
from .config import Config
from .models import Leg
from .names import n

log = logging.getLogger(__name__)
CABIN_FR = {"economy": "éco", "premium": "premium", "business": "business", "first": "première"}
STATE, WATCH = "promo_state", "promo_watch"


def _lines(cfg: Config, legs: list[Leg], homes: set[str], min_km: float) -> dict[tuple, dict[dt.date, Leg]]:
    daily: dict[tuple, dict[dt.date, Leg]] = defaultdict(dict)
    for l in legs:
        if l.kind != "award":
            continue
        if l.origin_city in homes and l.dest_city not in homes:
            key = (l.cabin, "out", l.origin_city, l.dest_city)
        elif l.dest_city in homes and l.origin_city not in homes:
            key = (l.cabin, "back", l.dest_city, l.origin_city)
        else:
            continue
        if cfg.distance_km(key[2], key[3]) < min_km:
            continue
        cur = daily[key].get(l.date)
        if cur is None or (l.miles, l.taxes_eur) < (cur.miles, cur.taxes_eur):
            daily[key][l.date] = l
    return daily


def _k(key: tuple) -> str:
    return "|".join(key)


def find(cfg: Config, legs: list[Leg], store, today: dt.date) -> list[dict]:
    """Probable promos, best first: {cabin, far, miles, taxes, pct, ways: [(direction, home, dates)]}."""
    pc = cfg.raw.get("promo", {})
    if not pc.get("enabled", True):
        return []
    ratio = float(pc.get("price_ratio", 0.80))
    min_dates = int(pc.get("min_dates", 4))
    # a promo is only worth a message if the price itself is good, not just lower than usual
    caps = {"economy": 25000, "premium": 45000, "business": 70000, "first": 90000}
    caps.update({k: int(v) for k, v in pc.get("max_miles", {}).items()})
    homes = set(cfg.home_group) | set(cfg.awards.get("via_hubs", []))
    daily = _lines(cfg, legs, homes, float(cfg.awards.get("longhaul_min_km", 3000)))
    prev = store.get_cache(STATE, max_age_days=10) or {}
    state, found = {}, defaultdict(list)
    for key, days in daily.items():
        if len(days) < 15:
            continue
        typical = statistics.median(l.miles for l in days.values())
        cheap = {d: l for d, l in days.items() if l.miles <= min(ratio * typical, caps.get(key[0], 70000))}
        low = min((l.miles for l in cheap.values()), default=0)
        state[_k(key)] = [len(cheap), low, typical]
        p = prev.get(_k(key))
        if p is None or len(cheap) < min_dates:
            continue       # a line seen for the first time is a baseline, never a promo
        if len(cheap) > 0.4 * len(days):
            continue       # most of the year at this price: that is the line's normal level, not a promo
        jump = len(cheap) >= max(2 * p[0], p[0] + min_dates)
        lower = bool(p[1]) and low <= 0.9 * p[1] and p[0] >= 1
        if jump or lower:
            found[(key[0], key[3])].append((key, typical, cheap))
    store.put_cache(STATE, state, today)
    if not prev:
        log.info("promo: baseline of %d lines saved (no alert on the first scan)", len(state))
        return []

    mv = cfg.mile_value
    watch = store.get_cache(WATCH, max_age_days=30) or []
    items = []
    max_alerts = int(pc.get("max_alerts", 3))
    for (cabin, far), lines in sorted(found.items(), key=lambda x: -sum(len(c) for _, _, c in x[1]))[:max_alerts]:
        _, typical, cheap = min(lines, key=lambda x: min(l.miles * mv + l.taxes_eur for l in x[2].values()))
        best = min(cheap.values(), key=lambda l: l.miles * mv + l.taxes_eur)
        pct = 100 * (1 - best.miles / typical)
        ways = [(key[1], key[2], sorted(ch)) for key, _, ch in sorted(lines, key=lambda x: (x[0][1], x[0][2]))]
        items.append({"cabin": cabin, "far": far, "miles": best.miles, "taxes": best.taxes_eur, "pct": pct,
                      "ways": ways})
        for key, typ, ch in lines:
            watch = [w for w in watch if w["key"] != _k(key)]
            watch.append({"v": 3, "key": _k(key), "level": int(ratio * typ),
                          "until": (today + dt.timedelta(days=12)).isoformat(),
                          "seen": sorted(d.isoformat() for d in ch)})
    store.put_cache(WATCH, watch, today)
    log.info("promo: %d lines compared, %d destinations look like a promo", len(state), len(found))
    return items


def detect(cfg: Config, legs: list[Leg], store, today: dt.date) -> list[str]:
    """Telegram: all probable promos in one message, in their own style."""
    items = find(cfg, legs, store, today)
    blocks = []
    for it in items:
        txt = [f"<b>{html.escape(cfg.city_name(it['far']))}</b> ({CABIN_FR.get(it['cabin'], it['cabin'])}) · "
               f"{n(it['miles'])} mi + {n(it['taxes'])} € · <i>−{it['pct']:.0f} %</i>"]
        for direction, home, dates in it["ways"][:3]:
            # always in the order of travel: "Londres → Seattle" or "Seattle → Londres"
            far_name = cfg.city_name(it["far"])
            way = (f"{cfg.city_name(home)} → {far_name}" if direction == "out"
                   else f"{far_name} → {cfg.city_name(home)}")
            txt.append(f"<code>{html.escape(way)} : {names.date_list(dates, 6)}</code>")
        blocks.append("\n".join(txt))
    return ["🟣 <b>PROMOS FLYING BLUE PROBABLES</b>\n\n" + "\n\n".join(blocks)] if blocks else []



def watch(cfg: Config, store, today: dt.date, partner_cls) -> list[str]:
    """Re-read only the lines of a live promo and report the new dates at the promo price."""
    items = [w for w in (store.get_cache(WATCH, max_age_days=30) or [])
             if w.get("v") == 3 and w["until"] >= today.isoformat()]
    if not items:
        log.info("promo watch: nothing to watch")
        return []
    ps = partner_cls(cfg, int(cfg.raw.get("promo", {}).get("watch_max_calls", 40)))
    msgs = []
    for w in items:
        cabin, direction, home, far = w["key"].split("|")
        h_ap, f_ap = cfg.expand(home), cfg.expand(far)
        o, d = (h_ap, f_ap) if direction == "out" else (f_ap, h_ap)
        rows = ps.search_raw(o, d, today + dt.timedelta(days=1), today + dt.timedelta(days=330),
                             max_pages=3, cabins=[cabin])
        cap = {"economy": 25000, "premium": 45000, "business": 70000, "first": 90000}
        cap.update({k: int(v) for k, v in cfg.raw.get("promo", {}).get("max_miles", {}).items()})
        legs = [l for l in ps.to_legs(rows, [cabin]) if l.miles <= min(w["level"], cap.get(cabin, 70000))]
        best: dict[dt.date, Leg] = {}
        for l in legs:
            if l.date not in best or l.miles < best[l.date].miles:
                best[l.date] = l
        new = sorted(d_ for d_ in best if d_.isoformat() not in w["seen"])
        if new:
            way = (f"{cfg.city_name(home)} → {cfg.city_name(far)}" if direction == "out"
                   else f"{cfg.city_name(far)} → {cfg.city_name(home)}")
            low = min((best[x] for x in new), key=lambda l: l.miles)
            msgs.append(f"<b>{html.escape(way)}</b> ({CABIN_FR.get(cabin, cabin)}) · dès {n(low.miles)} mi + "
                        f"{n(low.taxes_eur)} €\n<code>{names.date_list(new, 8)}</code>")
        w["seen"] = sorted(set(w["seen"]) | {x.isoformat() for x in best})
    store.put_cache(WATCH, items, today)
    log.info("promo watch: %d lines, %d calls, %d new alerts", len(items), ps.calls, len(msgs))
    return ["🟣 <b>PROMO FLYING BLUE · nouvelles dates</b>\n\n" + "\n\n".join(msgs)] if msgs else []
