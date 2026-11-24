"""Markdown report + short alert messages (French)."""
from __future__ import annotations

import datetime as dt
import html

from .anomaly import Anomaly
from .config import Config
from .feeds import FeedItem
from .models import Leg, TripOption, fr_date as d


def n(x: float) -> str:
    """12 500 (French thousands separator)."""
    return f"{x:,.0f}".replace(",", "\u202f")


def cpm_text(v: float | None) -> str:
    if v is None:
        return ""
    if v <= 0:
        return " · le cash coûte moins que les taxes : prends le cash"
    return f" · {v:.1f} c€/mile vs cash"


def booking_steps(cfg: Config, legs: list[Leg]) -> list[str]:
    steps = []
    progs = {l.program for l in legs if l.kind == "award"}
    if "flyingblue" in progs:
        ratio = cfg.miles.get("transfer_ratio", {}).get("flyingblue")
        steps.append("Vérifie le même vol et le même prix en miles sur airfrance.fr ou klm.com (les données seats.aero sont en cache).")
        if ratio:
            pts = sum(l.miles for l in legs if l.program == "flyingblue") / ratio
            steps.append(f"S'il te manque des miles : appelle d'abord Flying Blue pour mettre le billet en attente "
                         f"(jusqu'à 3 jours), puis transfère ~{n(pts)} points Amex (ratio 5:4). Un transfert est définitif.")
    if any(l.kind == "cash" for l in legs):
        steps.append("Partie cash : réserve via le lien Kiwi ou directement chez la compagnie (souvent un peu moins cher).")
    if len({l.origin_city for l in legs}) > 2:
        steps.append("Billets séparés : en cas de retard sur l'un, l'autre n'est pas protégé.")
    return steps


def cpm(award: Leg, cash_index: dict) -> float | None:
    c = cash_index.get((award.origin_city, award.dest_city, award.date))
    if not c or not award.miles:
        return None
    return round(100 * (c - award.taxes_eur) / award.miles, 2)


def cash_index(legs: list[Leg]) -> dict:
    idx: dict[tuple, float] = {}
    for l in legs:
        if l.kind == "cash":
            k = (l.origin_city, l.dest_city, l.date)
            idx[k] = min(idx.get(k, 1e9), l.taxes_eur)
    return idx


def leg_line(l: Leg, idx: dict) -> str:
    extra = cpm_text(cpm(l, idx)) if l.kind == "award" else ""
    time = l.departs[11:16] if len(l.departs) >= 16 else ""
    stops = "direct" if l.stops == 0 else f"{l.stops} escale"
    return (f"{d(l.date)} {time} {l.origin}→{l.dest} {l.flights} ({stops}) — **{l.label()}**{extra}"
            + (f" · [lien]({l.url})" if l.url else ""))


def trip_block(cfg: Config, t: TripOption, idx: dict, i: int) -> str:
    miles = f"{n(t.total_miles)} miles + " if t.total_miles else ""
    lines = [f"**{i}. {cfg.city_name(t.dest_city)} ({t.dest_city})** — {d(t.out[0].date)} → {d(t.back[0].date)}, "
             f"{t.nights} nuits · {miles}{t.total_cash:.0f} € · *score {t.score_eur:.0f} €*"]
    lines += [f"   - Aller : {leg_line(l, idx)}" for l in t.out]
    lines += [f"   - Retour : {leg_line(l, idx)}" for l in t.back]
    lines += [f"   - ⚠️ {note}" for note in t.notes]
    return "\n".join(lines) + "\n"


def markdown(cfg: Config, now: dt.datetime, trips: dict[str, list[TripOption]], anomalies: list[Anomaly],
             signals: list[Leg], feed_items: list[FeedItem], legs: list[Leg], stats: dict) -> str:
    idx = cash_index(legs)
    out = [f"# SkyTeam Deal Hunter — {now:%d/%m/%Y %H:%M} UTC", "",
           f"Base : **{cfg.home}** · cabine : {cfg.cabin} · horizon {cfg.horizon_days} jours · "
           f"score = cash + miles × valeur du mile ({cfg.mile_value('flyingblue')*100:.1f} c€ pour Flying Blue)", ""]
    out += ["## 🚨 Anomalies et erreurs de prix", ""]
    out += [f"- {a.headline()} · [lien]({a.leg.url})" for a in anomalies[:25]] or ["Rien d'anormal sur ce passage."]
    for name, opts in trips.items():
        out += ["", f"## ✈️ {name} — meilleurs aller-retours", ""]
        out += [trip_block(cfg, t, idx, i + 1) for i, t in enumerate(opts)] or ["Aucune combinaison trouvée."]
        if opts:
            out += ["", "**Comment réserver**"] + [f"- {s}" for s in booking_steps(cfg, opts[0].out + opts[0].back)]
    if signals:
        out += ["", "## 🔎 Signaux autres programmes (sièges SkyTeam peut-être réservables avec Flying Blue)", ""]
        out += [f"- {leg_line(l, idx)} · opéré par {', '.join(l.carriers)}" for l in signals[:15]]
    if feed_items:
        out += ["", "## 📰 Bons plans repérés (flux RSS)", ""]
        out += [f"- {'🔥 ' if f.error_fare else ''}[{f.title}]({f.link})" for f in feed_items[:15]]
    out += ["", "---", f"Appels : {stats}. Données seats.aero en cache (vérifie avant de transférer). "
            "Prix cash Kiwi par personne, bagage cabine non garanti sur les low-cost."]
    return "\n".join(out)


def telegram_messages(cfg: Config, trips: dict[str, list[TripOption]], anomalies: list[Anomaly],
                      feed_items: list[FeedItem], legs: list[Leg]) -> list[str]:
    """HTML messages for Telegram (one per section, each < 4000 chars)."""
    idx = cash_index(legs)
    e = html.escape
    msgs = []

    def leg_html(l: Leg) -> str:
        extra = e(cpm_text(cpm(l, idx))) if l.kind == "award" else ""
        return (f"{d(l.date)} {l.departs[11:16]} {l.origin}→{l.dest} {e(l.flights)} — "
                f"<b>{e(l.label())}</b>{extra} <a href=\"{e(l.url)}\">lien</a>")

    if anomalies:
        lines = ["🚨 <b>Anomalies de prix</b>"]
        lines += [f"• {e(a.headline())} <a href=\"{e(a.leg.url)}\">lien</a>" for a in anomalies[:10]]
        msgs.append("\n".join(lines))
    for name, opts in trips.items():
        if not opts:
            continue
        lines = [f"✈️ <b>{e(name)}</b>"]
        for i, t in enumerate(opts, 1):
            miles = f"{n(t.total_miles)} mi + " if t.total_miles else ""
            lines.append(f"\n<b>{i}. {e(cfg.city_name(t.dest_city))}</b> {d(t.out[0].date)}→{d(t.back[0].date)} "
                         f"({t.nights} n) · {miles}{t.total_cash:.0f} €")
            lines += [f"  ↗ {leg_html(l)}" for l in t.out]
            lines += [f"  ↙ {leg_html(l)}" for l in t.back]
            lines += [f"  ⚠️ {e(note)}" for note in t.notes]
        steps = booking_steps(cfg, opts[0].out + opts[0].back)
        if steps:
            lines.append("\n<b>Réserver :</b>\n" + "\n".join(f"• {e(s)}" for s in steps))
        msgs.append("\n".join(lines))
    if feed_items:
        lines = ["📰 <b>Bons plans RSS</b>"]
        lines += [f"• {'🔥 ' if f.error_fare else ''}<a href=\"{e(f.link)}\">{e(f.title)}</a>" for f in feed_items[:10]]
        msgs.append("\n".join(lines))

    out = []
    for m in msgs:  # Telegram hard limit is 4096 chars
        while len(m) > 3900:
            cut = m.rfind("\n", 0, 3900)
            cut = cut if cut > 0 else 3900
            out.append(m[:cut])
            m = m[cut:]
        out.append(m)
    return out
