"""SQLite history: daily route minimums, cached cash legs, sent alerts."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import statistics
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS hist (
  run_day TEXT, kind TEXT, cabin TEXT, a TEXT, b TEXT, value REAL,
  PRIMARY KEY (run_day, kind, cabin, a, b)
);
CREATE TABLE IF NOT EXISTS cache (name TEXT PRIMARY KEY, run_day TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS alerts (key TEXT PRIMARY KEY, value REAL, sent_at TEXT);
DROP TABLE IF EXISTS obs;
DROP TABLE IF EXISTS runs;
DROP TABLE IF EXISTS feed_seen;
"""


class Store:
    """`hist` keeps, per run day, the cheapest price seen on a route (all travel dates mixed):
    kind = award (miles) | cash_rt (EUR, round trip) | weekend (EUR, round trip)."""

    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.commit()
        self.db.close()

    # --- price history -----------------------------------------------------
    def record_min(self, kind: str, cabin: str, a: str, b: str, value: float, day: dt.date):
        self.db.execute(
            """INSERT INTO hist VALUES (?,?,?,?,?,?)
               ON CONFLICT DO UPDATE SET value = MIN(value, excluded.value)""",
            (day.isoformat(), kind, cabin, a, b, value))

    def usual(self, kind: str, cabin: str, a: str, b: str, before: dt.date) -> tuple[float | None, int]:
        """Median of the daily route minimum over previous days -> (value, n_days)."""
        rows = self.db.execute(
            "SELECT value FROM hist WHERE kind=? AND cabin=? AND a=? AND b=? AND run_day < ?",
            (kind, cabin, a, b, before.isoformat())).fetchall()
        vals = [r[0] for r in rows if r[0]]
        return (statistics.median(vals) if vals else None), len(vals)

    def prune(self, keep_days: int):
        cutoff = (dt.date.today() - dt.timedelta(days=keep_days)).isoformat()
        self.db.execute("DELETE FROM hist WHERE run_day < ?", (cutoff,))
        self.db.execute("DELETE FROM alerts WHERE sent_at < ?", (cutoff,))
        self.db.commit()

    # --- cached results of the slow daily scans ------------------------------
    def put_cache(self, name: str, payload, day: dt.date):
        self.db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (name, day.isoformat(), json.dumps(payload)))
        self.db.commit()

    def get_cache(self, name: str, max_age_days: int = 2):
        row = self.db.execute("SELECT run_day, payload FROM cache WHERE name=?", (name,)).fetchone()
        if not row or (dt.date.today() - dt.date.fromisoformat(row[0])).days > max_age_days:
            return None
        return json.loads(row[1])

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
        self.db.commit()
