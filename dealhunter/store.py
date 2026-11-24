"""SQLite history: daily minimum per route/date, sent alerts, seen feed items."""
from __future__ import annotations

import datetime as dt
import sqlite3
import statistics
from pathlib import Path

from .models import Leg

SCHEMA = """
CREATE TABLE IF NOT EXISTS obs (
  run_day TEXT, kind TEXT, program TEXT, origin_city TEXT, dest_city TEXT, travel_date TEXT,
  miles INTEGER, cash_eur REAL,
  PRIMARY KEY (run_day, kind, program, origin_city, dest_city, travel_date)
);
CREATE TABLE IF NOT EXISTS runs (run_at TEXT PRIMARY KEY, run_day TEXT);
CREATE TABLE IF NOT EXISTS alerts (key TEXT PRIMARY KEY, value REAL, sent_at TEXT);
CREATE TABLE IF NOT EXISTS feed_seen (guid TEXT PRIMARY KEY, seen_at TEXT);
"""


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.commit()
        self.db.close()

    # --- price history -----------------------------------------------------
    def record(self, legs: list[Leg], now: dt.datetime):
        day = now.date().isoformat()
        best: dict[tuple, tuple[int, float]] = {}
        for l in legs:
            k = (l.kind, l.program, l.origin_city, l.dest_city, l.date.isoformat())
            v = (l.miles, l.taxes_eur)
            if k not in best or v < best[k]:
                best[k] = v
        for (kind, prog, o, d, td), (miles, cash) in best.items():
            self.db.execute(
                """INSERT INTO obs VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT DO UPDATE SET miles=MIN(miles, excluded.miles), cash_eur=MIN(cash_eur, excluded.cash_eur)""",
                (day, kind, prog, o, d, td, miles, cash))
        self.db.execute("INSERT OR REPLACE INTO runs VALUES (?,?)", (now.isoformat(timespec="seconds"), day))
        self.db.commit()

    def baseline(self, kind: str, program: str, o: str, d: str, before_day: str) -> tuple[float | None, int]:
        """Median of the daily route minimum (over all travel dates), excluding today. Returns (median, n_days)."""
        rows = self.db.execute(
            f"""SELECT run_day, MIN({'miles' if kind == 'award' else 'cash_eur'}) FROM obs
                WHERE kind=? AND program=? AND origin_city=? AND dest_city=? AND run_day < ?
                GROUP BY run_day""", (kind, program, o, d, before_day)).fetchall()
        vals = [r[1] for r in rows if r[1]]
        return (statistics.median(vals) if vals else None), len(vals)

    def prune(self, keep_days: int):
        cutoff = (dt.date.today() - dt.timedelta(days=keep_days)).isoformat()
        self.db.execute("DELETE FROM obs WHERE run_day < ?", (cutoff,))
        self.db.execute("DELETE FROM runs WHERE run_day < ?", (cutoff,))
        self.db.execute("DELETE FROM feed_seen WHERE seen_at < ?", (cutoff,))
        self.db.commit()

    # --- alert dedup ---------------------------------------------------------
    def should_alert(self, key: str, value: float, min_improvement_pct: float, resend_days: int,
                     now: dt.datetime) -> bool:
        row = self.db.execute("SELECT value, sent_at FROM alerts WHERE key=?", (key,)).fetchone()
        if not row:
            return True
        prev, sent = row
        if value <= prev * (1 - min_improvement_pct / 100):
            return True
        return (now - dt.datetime.fromisoformat(sent)).days >= resend_days

    def mark_alerted(self, key: str, value: float, now: dt.datetime):
        self.db.execute("INSERT OR REPLACE INTO alerts VALUES (?,?,?)", (key, value, now.isoformat(timespec="seconds")))

    def feed_new(self, guid: str, now: dt.datetime) -> bool:
        cur = self.db.execute("INSERT OR IGNORE INTO feed_seen VALUES (?,?)", (guid, now.date().isoformat()))
        return cur.rowcount == 1
