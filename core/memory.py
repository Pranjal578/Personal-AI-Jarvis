"""
core/memory.py
──────────────
SQLite-backed command history logger.

Tables:
  commands  — every user input with timestamp, source, and classified intent.

Usage:
  from core.memory import init_db, save_command, get_history
  init_db()
  save_command("Open Chrome", source="voice", intent="system")
  rows = get_history(limit=20)
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

# ── Database path ─────────────────────────────────────────────────────────────
_DB_PATH = Path(__file__).parent.parent / "data" / "history.db"


def _connect() -> sqlite3.Connection:
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


# ── Public API ────────────────────────────────────────────────────────────────

def init_db() -> None:
    """Create the commands table if it doesn't exist yet."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS commands (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                text      TEXT    NOT NULL,
                source    TEXT    NOT NULL DEFAULT 'chat',   -- 'chat' | 'voice'
                intent    TEXT,                               -- 'chat' | 'research' | 'system'
                response  TEXT,
                ts        TEXT    NOT NULL
            )
            """
        )
        conn.commit()


def save_command(
    text: str,
    *,
    source: Literal["chat", "voice"] = "chat",
    intent: str | None = None,
    response: str | None = None,
) -> int:
    """
    Persist a user command to the database.

    Returns the row id of the newly inserted record.
    """
    ts = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO commands (text, source, intent, response, ts) VALUES (?, ?, ?, ?, ?)",
            (text, source, intent, response, ts),
        )
        conn.commit()
        return cur.lastrowid  # type: ignore[return-value]


def update_response(row_id: int, response: str, intent: str | None = None) -> None:
    """Attach the agent's response (and optionally intent) to an existing row."""
    with _connect() as conn:
        conn.execute(
            "UPDATE commands SET response = ?, intent = COALESCE(?, intent) WHERE id = ?",
            (response, intent, row_id),
        )
        conn.commit()


def get_history(limit: int = 50) -> list[dict]:
    """
    Return the most recent `limit` commands, newest first.

    Each dict has keys: id, text, source, intent, response, ts.
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM commands ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def search_history(query: str, limit: int = 20) -> list[dict]:
    """Full-text LIKE search over stored command text."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM commands WHERE text LIKE ? ORDER BY id DESC LIMIT ?",
            (f"%{query}%", limit),
        ).fetchall()
    return [dict(r) for r in rows]
