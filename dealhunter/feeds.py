"""Deal / error-fare RSS feeds (fly4free...). Secret Flying is behind Cloudflare, so it is not used."""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import requests

log = logging.getLogger(__name__)


@dataclass
class FeedItem:
    guid: str
    title: str
    link: str
    published: str
    error_fare: bool


def fetch(urls: list[str], keywords: list[str]) -> list[FeedItem]:
    items: list[FeedItem] = []
    kws = [k.lower() for k in keywords]
    for url in urls:
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 skyteam-deal-hunter"})
            r.raise_for_status()
            root = ET.fromstring(r.content)
        except Exception as e:  # noqa: BLE001 — a dead feed must never break the run
            log.warning("feed %s failed: %s", url, e)
            continue
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
            text = f"{title} {desc}".lower()
            if kws and not any(re.search(rf"\b{re.escape(k)}\b", text) for k in kws):
                continue
            items.append(FeedItem(
                guid=(it.findtext("guid") or it.findtext("link") or title).strip(),
                title=title, link=(it.findtext("link") or "").strip(),
                published=(it.findtext("pubDate") or "").strip(),
                error_fare=bool(re.search(r"error fare|mistake fare|erreur", text)),
            ))
    log.info("feeds: %d matching items", len(items))
    return items
