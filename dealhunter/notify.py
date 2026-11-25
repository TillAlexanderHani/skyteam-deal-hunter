"""Telegram + e-mail delivery. Credentials come from environment variables only."""
from __future__ import annotations

import logging
import os
import smtplib
from email.mime.text import MIMEText

import requests

log = logging.getLogger(__name__)


def telegram(messages: list[str]) -> bool:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.info("Telegram not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)")
        return False
    ok = True
    for m in messages:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30, json={
            "chat_id": chat, "text": m, "parse_mode": "HTML", "disable_web_page_preview": True})
        if r.status_code != 200:
            ok = False
            log.warning("Telegram error %s: %s", r.status_code, r.text[:300])
            if "chat not found" in r.text:
                log.warning("-> TELEGRAM_CHAT_ID est faux : envoie un message à ton bot puis lis "
                            "\"chat\":{\"id\":...} sur https://api.telegram.org/bot<TOKEN>/getUpdates")
            elif r.status_code in (401, 404):
                log.warning("-> TELEGRAM_BOT_TOKEN est faux : recopie-le depuis @BotFather")
            break  # same error for every message: no need to retry the others
    return ok


def email(subject: str, body_markdown: str) -> bool:
    host, user, pwd, to = (os.getenv(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "ALERT_EMAIL_TO"))
    if not all((host, user, pwd, to)):
        log.info("E-mail not configured (SMTP_HOST / SMTP_USER / SMTP_PASSWORD / ALERT_EMAIL_TO)")
        return False
    msg = MIMEText(body_markdown, "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    try:
        with smtplib.SMTP_SSL(host, int(os.getenv("SMTP_PORT", "465")), timeout=30) as s:
            s.login(user, pwd)
            s.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("E-mail failed: %s", e)
        return False
