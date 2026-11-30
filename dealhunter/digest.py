"""The message: few deals, plain French, easy to scan."""
from __future__ import annotations

import datetime as dt
import html

from .models import Deal
from .names import JOURS, MOIS

SECTIONS = [
    ("awards", "ANOMALIES FLYING BLUE · MILES"),
    ("cash", "PRIX CASSÉS SKYTEAM · CASH"),   # empty when MAYDAY handles cash
    ("weekend", "WEEK-ENDS DEPUIS LONDRES · TOUTES COMPAGNIES"),
]


def _today(now: dt.datetime) -> str:
    return f"{JOURS[now.weekday()]} {now.day} {MOIS[now.month - 1]}"


def telegram(deals: dict[str, list[Deal]], now: dt.datetime, footer: str = "") -> list[str]:
    def e(x: str) -> str:
        return html.escape(x, quote=False)

    blocks = [f"<b>Deal Hunter · Londres</b> · {_today(now)}"]
    for section, title in SECTIONS:
        items = deals.get(section) or []
        if not items:
            continue
        blocks.append(f"<b>{title}</b>")
        for d in items:
            body = [f"<b>{e(d.title)}</b>"] + [e(x) for x in d.lines if x]
            links = " · ".join(f'<a href="{html.escape(u)}">{e(lbl)}</a>' for lbl, u in d.links if u)
            if links:
                body.append(links)
            blocks.append("\n".join(body))
    if footer:
        blocks.append(f"<i>{e(footer)}</i>")
    # split into Telegram-sized messages on block boundaries
    msgs, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) + 2 > 3900:
            msgs.append(cur)
            cur = ""
        cur = f"{cur}\n\n{b}" if cur else b
    if cur:
        msgs.append(cur)
    return msgs


def markdown(deals: dict[str, list[Deal]], now: dt.datetime, stats: dict, notes: list[str]) -> str:
    out = [f"# Deal Hunter · Londres — {_today(now)} {now:%H:%M} UTC", ""]
    for section, title in SECTIONS:
        items = deals.get(section) or []
        out += [f"## {title.capitalize()}", ""]
        if not items:
            out += ["Rien d'exceptionnel aujourd'hui.", ""]
        for d in items:
            out.append(f"**{d.title}**  ")
            out += [f"{x}  " for x in d.lines if x]
            links = " · ".join(f"[{lbl}]({u})" for lbl, u in d.links if u)
            if links:
                out.append(links)
            out.append("")
    out += ["---", *[f"- {x}" for x in notes], f"- Appels : {stats}"]
    return "\n".join(out)
