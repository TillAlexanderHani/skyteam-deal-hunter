"""One scan -> a short digest of real deals.

--mode deep  : miles + cash (Skiplagged week-ends, Kiwi SkyTeam). ~15 min, once a day.
--mode quick : miles only, cash re-used from the last deep scan. ~7 min.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
from concurrent.futures import ThreadPoolExecutor

from . import deals as D
from . import links as L
from . import names
from .names import n as n_
from . import digest, notify
from .config import ROOT, Config
from . import partner, promo
from .montage import Montage
from .kiwi import KiwiSkyTeam
from .mayday import Mayday, market_message, message as mayday_message
from .models import Leg, RoundTrip
from .seats import SeatsAero
from .skiplagged import Skiplagged, choose_flight
from .store import Store

log = logging.getLogger("dealhunter")


def longhaul_airports(cfg: Config, network: list[str]) -> tuple[list[str], list[str]]:
    aw = cfg.awards
    min_km = float(aw.get("longhaul_min_km", 3000))
    home_airports = [a for h in cfg.home_group for a in cfg.expand(h)]
    far = [a for a in network if a not in home_airports
           and min_km <= cfg.distance_km("PAR", a) < float("inf")]
    return home_airports, far


def award_jobs(cfg: Config, network: list[str], longhaul: bool = True) -> list[tuple[list[str], list[str], str]]:
    aw = cfg.awards
    homes = cfg.home_group
    _, far = longhaul_airports(cfg, network)
    chunk = int(aw.get("chunk", 15))
    jobs = []
    for cabin in (aw.get("cabins", ["economy", "business"]) if longhaul else []):
        for h in homes:
            origins = cfg.expand(h)
            for i in range(0, len(far), chunk):
                part = far[i:i + chunk]
                jobs += [(origins, part, cabin), (part, origins, cabin)]
    if cfg.weekend.get("enabled", True):
        eu = [a for c in cfg.weekend.get("destinations", []) for a in cfg.expand(c)][:100]
        home = cfg.expand(cfg.home)
        jobs += [(home, eu, "economy"), (eu, home, "economy")]
    log.info("awards: %d long-haul destinations, %d jobs", len(far), len(jobs))
    return jobs


def weekend_pairs(cfg: Config):
    w = cfg.weekend
    return ([(cfg.home, d, list(w.get("out_days", [3, 4]))) for d in w.get("destinations", [])] +
            [(d, cfg.home, list(w.get("back_days", [6, 0]))) for d in w.get("destinations", [])])


def rt_to_dict(t: RoundTrip) -> dict:
    d = t.__dict__.copy()
    d["out_date"], d["back_date"] = t.out_date.isoformat(), t.back_date.isoformat()
    return d


def rt_from_dict(d: dict) -> RoundTrip:
    d = dict(d)
    d["out_date"], d["back_date"] = dt.date.fromisoformat(d["out_date"]), dt.date.fromisoformat(d["back_date"])
    d["segments"] = [tuple(s) for s in d["segments"]]
    return RoundTrip(**d)


JOURS_ABR = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]


def hhmm(t: str) -> str:
    h, m = t.split(":")
    return f"{int(h)}h{m}"


def enrich_weekends(cfg: Config, deals: list) -> None:
    """Pick flights that fit the working day; say which half-days off they would need."""
    wk = cfg.raw.get("work", {})
    workdays, after = set(wk.get("days", [0, 1, 2, 3, 4])), wk.get("after_work", "17:45")
    sk = Skiplagged(cfg)
    for d in deals:
        m = d.meta
        if not m.get("src"):
            continue
        d1, d2 = dt.date.fromisoformat(m["d1"]), dt.date.fromisoformat(m["d2"])
        out_opts = sk.flight_options(m["src"], m["dst"], d1)
        back_opts = sk.flight_options(m["dst"], cfg.home, d2)
        leave, notes = [], []
        friday_ok = wk.get("friday_flexible", True)
        extra = float(wk.get("max_extra_pct", 15))
        if d1.weekday() in workdays and not (d1.weekday() == 4 and friday_ok):
            # Thursday: prefer leaving late afternoon; otherwise the best flight, with a gentle note
            out, _ = choose_flight(out_opts, after, "23:30", extra)
            if not out:
                out, _ = choose_flight(out_opts, "07:00", "23:30", extra)
                if out:
                    notes.append(f"départ {JOURS_ABR[d1.weekday()]} {hhmm(out['dep'])}, à caler avec le travail")
        else:
            # Friday (taken off if needed) or weekend: any reasonable time, cheapest first
            out, _ = choose_flight(out_opts, "07:00", "23:00", extra)
            if out and d1.weekday() in workdays and out["dep"] < after:
                leave.append(f"{JOURS_ABR[d1.weekday()]}")
        win = wk.get("sunday_return", ["11:00", "20:30"]) if d2.weekday() == 6 else wk.get("other_return", ["10:00", "21:00"])
        back, _ = choose_flight(back_opts, win[0], win[1], extra)
        if back and d2.weekday() in workdays:
            leave.append(f"{JOURS_ABR[d2.weekday()]}")
        found = [x["airline"] for x in (out, back) if x and x.get("airline")]
        if not found:
            continue
        kind, badge = names.carrier_badge(found)
        codes = names.airline_codes(found)
        if codes:
            d.links = [("Aller-retour sur Google Vols", L.google_flights(m["src"], m["dst"], d1, d2, airlines=codes))]
        d.lines.insert(1, badge)
        if out and back:
            d.lines.append(f"Aller {JOURS_ABR[d1.weekday()]} {hhmm(out['dep'])} → {hhmm(out['arr'])} · "
                           f"retour {JOURS_ABR[d2.weekday()]} {hhmm(back['dep'])} → {hhmm(back['arr'])}")
            status = ("À poser : " + ", ".join(leave)) if leave else "Compatible boulot"
            d.lines.append(status + (" · " + "; ".join(notes) if notes else ""))
            total = round(out["price"] + back["price"])
            if total > m.get("price", 0) + 5:
                d.lines.append(f"{n_(total)} € avec ces horaires")


def run_mayday(cfg: Config, store: Store, now: dt.datetime, dry_run: bool, stats: dict):
    md = Mayday(cfg)
    for a in md.scan(store, now):
        msg = mayday_message(cfg, a)
        if dry_run:
            print(msg + "\n")
        elif notify.telegram([msg]):
            store.mark_alerted(a["key"], a["price"], now)
    stats["kiwi-mayday"] = md.calls
    # Sunday evening: the usual prices MAYDAY compares to, so the rules can be judged
    if cfg.raw.get("mayday", {}).get("weekly_market", True) and now.weekday() == 6 and now.hour >= 16:
        msg = market_message(cfg, store, now.date())
        if msg:
            print(msg) if dry_run else notify.telegram([msg])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dealhunter", description="SkyTeam / Flying Blue deal hunter")
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    ap.add_argument("--db", default=str(ROOT / "state" / "history.sqlite"))
    ap.add_argument("--report", default=str(ROOT / "reports" / "latest.md"))
    ap.add_argument("--mode", choices=["deep", "quick"], default="deep")
    ap.add_argument("--dry-run", action="store_true", help="n'envoie rien, affiche le message")
    ap.add_argument("--all", action="store_true", help="ignore l'anti-doublon")
    ap.add_argument("--mayday-only", action="store_true", help="seulement la veille premium economy")
    ap.add_argument("--probe-seats", action="store_true", help="diagnostic de l'API seats.aero Pro")
    ap.add_argument("--promo-watch", action="store_true", help="surveille les promos Flying Blue en cours")
    ap.add_argument("--test-telegram", action="store_true", help="envoie un message de test et s'arrête")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("urllib3", "requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.test_telegram:
        ok = notify.telegram(["<b>SkyTeam Deal Hunter</b> est bien connecté. Les deals arriveront ici."])
        print("Telegram OK" if ok else "Telegram KO (voir l'erreur ci-dessus)")
        return 0 if ok else 1

    cfg = Config(args.config)
    if args.probe_seats:
        from .partner import probe
        return probe(cfg)
    store = Store(args.db)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    if args.promo_watch:
        msgs = promo.watch(cfg, store, now.date(), partner.PartnerSeats) if partner.available() else []
        for m in msgs:
            print(m) if args.dry_run else notify.telegram([m])
        store.close()
        return 0
    if args.mayday_only:
        run_mayday(cfg, store, now, args.dry_run, {})
        store.close()
        return 0
    today = now.date()
    deep = args.mode == "deep"

    sa = SeatsAero(cfg)
    network = sa.network(ROOT / "state" / "network.json")
    stats: dict[str, int] = {}

    scanned_ranges: list = []

    def scan_weekend_cash() -> list[Leg]:
        sk = Skiplagged(cfg)
        legs = sk.scan(weekend_pairs(cfg))
        stats["skiplagged"] = sk.calls
        scanned_ranges.extend(sk.scanned_ranges)
        return legs

    def scan_skyteam() -> list[RoundTrip]:
        kw = KiwiSkyTeam(cfg)
        trips = kw.scan(today)
        stats["kiwi"] = kw.calls
        return trips

    promo_msgs: list[str] = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        f_week = ex.submit(scan_weekend_cash) if deep and cfg.weekend.get("enabled", True) else None
        f_sky = ex.submit(scan_skyteam) if deep and cfg.skyteam_cash.get("enabled", True) else None
        if partner.available() and not deep:
            # long-haul awards come from the daily deep scan (seats.aero Pro); quick runs keep weekends
            award_legs = sa.scan(award_jobs(cfg, network, longhaul=False))
        elif partner.available():
            # seats.aero Pro: long-haul awards ~1 year ahead (one call covers all cabins);
            # the free API still serves the 60-day weekend awards
            homes_ap, far = longhaul_airports(cfg, network)
            ps = partner.PartnerSeats(cfg, int(cfg.awards.get("pro_max_calls", 120)))
            award_legs = ps.scan(homes_ap, far, cfg.awards.get("cabins", ["premium", "business"]),
                                 int(cfg.awards.get("pro_days", 330)))
            stats["seats.aero-pro"] = ps.calls
            # other European departures: Flying Blue taxes and surcharges vary a lot with the departure city
            hubs = [h for h in cfg.awards.get("via_hubs", []) if h not in cfg.home_group]
            if hubs:
                ps2 = partner.PartnerSeats(cfg, int(cfg.awards.get("pro_hub_max_calls", 120)))
                award_legs += ps2.scan([a for h in hubs for a in cfg.expand(h)], far,
                                       cfg.awards.get("cabins", ["premium", "business"]),
                                       int(cfg.awards.get("pro_days", 330)))
                stats["seats.aero-pro-hubs"] = ps2.calls
            promo_msgs = promo.detect(cfg, award_legs, store, today)
            award_legs += sa.scan(award_jobs(cfg, network, longhaul=False))
        else:
            award_legs = sa.scan(award_jobs(cfg, network))
        min_ahead = int(cfg.awards.get("min_days_ahead", 0))
        if min_ahead:
            soon = today + dt.timedelta(days=min_ahead)
            award_legs = [l for l in award_legs if l.date >= soon or l.cabin == "economy"]
        stats["seats.aero"] = sa.calls
        week_cash = f_week.result() if f_week else None
        sky = f_sky.result() if f_sky else None

    # cash results are cached so the quick runs can reuse them
    cached_week = [Leg.from_dict(x) for x in (store.get_cache("weekend_cash", max_age_days=8) or [])]
    if week_cash:
        # months not scanned today keep their prices from the last scan that covered them
        fresh = lambda d: any(a <= d <= b for a, b in scanned_ranges)  # noqa: E731
        week_cash = week_cash + [l for l in cached_week if not fresh(l.date) and l.date > today]
        store.put_cache("weekend_cash", [l.to_dict() for l in week_cash], today)
    else:
        week_cash = cached_week
    cached_sky = [rt_from_dict(x) for x in (store.get_cache("skyteam_rt", max_age_days=3) or [])]
    if sky is not None:
        scanned = {t.dest_city for t in sky}
        sky = sky + [t for t in cached_sky if t.dest_city not in scanned]
        store.put_cache("skyteam_rt", [rt_to_dict(t) for t in sky], today)
    else:
        sky = cached_sky if cfg.skyteam_cash.get("enabled", True) else []

    found = {
        "awards": D.award_deals(cfg, award_legs, store, today),
        "cash": D.cash_deals(cfg, sky, store, today, record=deep),
        "weekend": D.weekend_deals(cfg, award_legs + week_cash, store, today, record=deep),
    }
    store.prune(cfg.history_days)

    dg = cfg.digest
    caps = {"awards": int(dg.get("max_awards", 3)), "cash": int(dg.get("max_cash", 3)),
            "weekend": int(dg.get("max_weekends", 3))}
    imp, resend = float(dg.get("min_improvement_pct", 10)), int(dg.get("resend_after_days", 10))
    new = {s: [d for d in found[s] if args.all or store.should_alert(d.key, d.value, imp, resend, now)][:caps[s]]
           for s in found}

    notes = ["Miles : données seats.aero en cache, 60 jours maximum. Vérifie sur airfrance.fr avant de transférer "
             "des points (Amex France → Flying Blue 5:4) ; Flying Blue peut mettre un billet en attente.",
             "Cash SkyTeam : Kiwi, aller-retour, jusqu'à 10 mois. Week-ends : prix les plus bas du jour, "
             "bagage cabine non garanti sur les low-cost."]
    report = digest.markdown({s: found[s][:10] for s in found}, now, stats, notes)
    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w") as f:
        f.write(report)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(report)

    # Flying Blue Promo Rewards: their own Telegram message, sent first (the seats go fast)
    for m in promo_msgs:
        print(m) if args.dry_run else notify.telegram([m])

    # MAYDAY: the only cash alert (Flying Blue, economy/premium/business), its own Telegram messages
    if cfg.raw.get("mayday", {}).get("enabled", True):
        run_mayday(cfg, store, now, args.dry_run, stats)

    # miles: outbound award + best way back (award or cash one-way), valued against the cost of a mile
    if new.get("awards") and cfg.awards.get("montage", True):
        mc = Montage(cfg)
        new["awards"] = mc.apply(new["awards"], 100 * cfg.mile_value,
                                 float(cfg.awards.get("min_cents_per_mile", 1.1)))
        stats["kiwi-montage"] = mc.calls

    # week-ends: airline + flights that fit the working day (7h-17h), only for the few deals sent
    if new.get("weekend"):
        enrich_weekends(cfg, new["weekend"])

    total = sum(map(len, new.values()))
    log.info("mode %s | found %s | new %s | calls %s", args.mode,
             {s: len(v) for s, v in found.items()}, {s: len(v) for s, v in new.items()}, stats)
    if total == 0:
        print("(rien de nouveau à envoyer)")
    else:
        msgs = digest.telegram(new, now)
        if args.dry_run:
            print("\n\n=====\n\n".join(msgs))
        elif notify.telegram(msgs) or notify.email(f"SkyTeam Deal Hunter : {total} deals", report):
            for items in new.values():
                for d in items:
                    store.mark_alerted(d.key, d.value, now)
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
