"""每次模型调用记一行，给用量看板用（北京时间按天统计）。"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))

SCHEMA = """
CREATE TABLE IF NOT EXISTS model_calls (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,              -- UTC ISO 时间
  day TEXT NOT NULL,             -- 北京时间日期
  purpose TEXT NOT NULL,         -- chat / autonomy / plan / vision / …
  session TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL,           -- 公开名
  host TEXT NOT NULL DEFAULT '',
  input_tokens INTEGER NOT NULL DEFAULT 0,
  cache_read_tokens INTEGER NOT NULL DEFAULT 0,
  cache_write_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  ms INTEGER NOT NULL DEFAULT 0,
  status INTEGER NOT NULL        -- 返回给 Home 的状态码
);
CREATE INDEX IF NOT EXISTS model_calls_day ON model_calls(day, purpose);
"""


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


def init(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as conn:
        conn.executescript(SCHEMA)


def record(path: Path, *, purpose: str, session: str, model: str, host: str,
           usage: dict[str, int] | None, ms: int, status: int, at: datetime | None = None) -> None:
    at = at or datetime.now(timezone.utc)
    usage = usage or {}
    with closing(connect(path)) as conn, conn:
        conn.execute(
            "INSERT INTO model_calls (at, day, purpose, session, model, host, input_tokens, cache_read_tokens,"
            " cache_write_tokens, output_tokens, ms, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (at.isoformat(), at.astimezone(BEIJING).date().isoformat(), purpose, session, model, host,
             usage.get("input", 0), usage.get("cache_read", 0), usage.get("cache_write", 0), usage.get("output", 0),
             ms, status),
        )
