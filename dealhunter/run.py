"""One full scan: awards + cash + feeds -> history -> optimizer/anomalies -> report + alerts."""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import anomaly, feeds, notify, report
from .config import ROOT, Config
from .kiwi import Kiwi
from .models import Leg
from .optimizer import Optimizer
from .seats import SeatsAero
from .skiplagged import Skiplagged
from .store import Store

log = logging.getLogger("dealhunter")


def _chunks(cities: list[str], cfg: Config, limit: int = 100) -> list[list[str]]:
    """Split city list so that each chunk expands to <= limit airports."""
    out, cur, n = [], [], 0
    for c in cities:
        k = len(cfg.expand(c))
        if cur and n + k > limit:
            out.append(cur)
            cur, n = [], 0
        cur.append(c)
        n += k
    if cur:
        out.append(cur)
    return out


def scan_awards(cfg: Config, sa: SeatsAero) -> list[Leg]:
    home = cfg.home
    dests = sorted({c for t in cfg.trips for c in t.destinations})
    jobs = []
    for chunk in _chunks(dests, cfg):
        jobs += [([home], chunk), (chunk, [home])]
    for t in cfg.trips:
        if t.positioning_hubs:
            for chunk in _chunks(t.destinations, cfg):
                jobs += [(t.positioning_hubs, chunk), (chunk, t.positioning_hubs)]
    return sa.scan(jobs)


def cash_pairs(cfg: Config) -> list[tuple[str, str, list[int] | None]]:
    days: dict[tuple[str, str], set[int]] = defaultdict(set)
    for t in cfg.trips:
        for c in t.destinations:
            days[(cfg.home, c)] |= set(t.out_days)
            days[(c, cfg.home)] |= set(t.back_days)
            # open-jaw returns may leave from another city of the profile: same weekday filter
        for h in t.positioning_hubs:
            days[(cfg.home, h)] |= set(range(7))
            days[(h, cfg.home)] |= set(range(7))
    return [(a, b, sorted(v)) for (a, b), v in days.items()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dealhunter", description="SkyTeam / Flying Blue deal hunter")
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    ap.add_argument("--db", default=str(ROOT / "state" / "history.sqlite"))
    ap.add_argument("--report", default=str(ROOT / "reports" / "latest.md"))
    ap.add_argument("--dry-run", action="store_true", help="n'envoie aucune alerte")
    ap.add_argument("--no-cash", action="store_true", help="saute Kiwi (plus rapide)")
    ap.add_argument("--no-feeds", action="store_true")
    ap.add_argument("--all", action="store_true", help="alerte tout, même ce qui a déjà été envoyé")
    ap.add_argument("--test-telegram", action="store_true", help="envoie un message de test et s'arrête")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.test_telegram:
        ok = notify.telegram(["✅ <b>SkyTeam Deal Hunter</b> est bien connecté. Les alertes arriveront ici."])
        print("Telegram OK" if ok else "Telegram KO (voir l'erreur ci-dessus)")
        return 0 if ok else 1

    cfg = Config(args.config)
    store = Store(args.db)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)

    sa = SeatsAero(cfg)
    cash_calls: dict[str, int] = {}

    def scan_cash() -> list[Leg]:
        out: list[Leg] = []
        if not cfg.cash.get("enabled", True) or args.no_cash:
            return out
        pairs = cash_pairs(cfg)
        for name in cfg.cash.get("sources", ["skiplagged", "kiwi"]):
            src = Skiplagged(cfg) if name == "skiplagged" else Kiwi(cfg)
            out += src.scan(pairs)
            cash_calls[name] = src.calls
        return out

    # Awards (seats.aero) and cash (rate-limited Skiplagged) run side by side.
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_cash = ex.submit(scan_cash)
        legs = scan_awards(cfg, sa)
        legs += f_cash.result()

    feed_items = []
    if cfg.feeds.get("enabled") and not args.no_feeds:
        feed_items = feeds.fetch(cfg.feeds.get("urls", []), cfg.feeds.get("keywords", []))

    # Anomalies are computed against history *before* today's data is stored.
    anomalies = anomaly.detect(cfg, store, legs, now)
    store.record(legs, now)
    store.prune(cfg.history_days)

    opt = Optimizer(cfg)
    top = int(cfg.alerts.get("top_trips", 8))
    trips = {}
    for t in cfg.trips:
        trips[f"{t.name} — 100 % miles Flying Blue"] = opt.best_trips(legs, t, top=top, mode="miles")
        trips[f"{t.name} — meilleur mix cash + miles"] = opt.best_trips(legs, t, top=top, mode="mixed")
    signals = sorted((l for l in legs if l.kind == "award" and l.program in cfg.miles.get("signals", [])
                      and cfg.home in (l.origin_city, l.dest_city)), key=lambda l: (l.miles, l.taxes_eur))
    stats = {"seats.aero": sa.calls, **cash_calls, "legs": len(legs)}

    md = report.markdown(cfg, now, trips, anomalies, signals, feed_items, legs, stats)
    os.makedirs(os.path.dirname(args.report), exist_ok=True)
    with open(args.report, "w") as f:
        f.write(md)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(md)

    # --- only alert what is new or clearly cheaper ---------------------------
    a = cfg.alerts
    imp, resend = float(a.get("min_improvement_pct", 10)), int(a.get("resend_after_days", 7))
    new_trips = {name: [t for t in opts if args.all or store.should_alert(t.key(), t.score_eur, imp, resend, now)]
                 for name, opts in trips.items()}
    new_anoms = [x for x in anomalies if args.all or store.should_alert(x.key(), x.value, imp, resend, now)]
    new_feed = [f for f in feed_items if store.feed_new(f.guid, now) or args.all]

    msgs = report.telegram_messages(cfg, new_trips, new_anoms, new_feed, legs)
    log.info("report: %s | new: %d trips, %d anomalies, %d feed items",
             args.report, sum(map(len, new_trips.values())), len(new_anoms), len(new_feed))
    if msgs and not args.dry_run:
        sent = notify.telegram(msgs)
        sent = notify.email(f"✈️ Deal Hunter : {len(new_anoms)} anomalies, "
                            f"{sum(map(len, new_trips.values()))} voyages", md) or sent
        if sent:
            for opts in new_trips.values():
                for t in opts:
                    store.mark_alerted(t.key(), t.score_eur, now)
            for x in new_anoms:
                store.mark_alerted(x.key(), x.value, now)
    elif args.dry_run:
        print("\n\n".join(msgs) if msgs else "(rien de nouveau à envoyer)")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
