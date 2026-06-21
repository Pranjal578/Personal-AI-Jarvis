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
    """Create the sessions and commands tables, handling migrations if necessary."""
    with _connect() as conn:
        # Create sessions table
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                title      TEXT NOT NULL,
                created_at TEXT NOT NULL,
                email      TEXT,
                is_pinned  INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        # Create commands table
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS commands (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                text       TEXT    NOT NULL,
                source     TEXT    NOT NULL DEFAULT 'chat',   -- 'chat' | 'voice'
                intent     TEXT,                               -- 'chat' | 'research' | 'system'
                response   TEXT,
                ts         TEXT    NOT NULL
            )
            """
        )
        # Check if session_id column exists, if not add it (migration)
        try:
            conn.execute("SELECT session_id FROM commands LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute("ALTER TABLE commands ADD COLUMN session_id TEXT")
            conn.execute("UPDATE commands SET session_id = 'default' WHERE session_id IS NULL")
            
        # Check if email column exists in sessions, if not add it (migration)
        try:
            conn.execute("SELECT email FROM sessions LIMIT 1")
        except sqlite3.OperationalError:
            conn.execute("ALTER TABLE sessions ADD COLUMN email TEXT")
            
        conn.commit()


def create_session(session_id: str, title: str, email: str | None = None) -> None:
    """Create a new conversation session."""
    created_at = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO sessions (session_id, title, created_at, email, is_pinned) VALUES (?, ?, ?, ?, 0)",
            (session_id, title, created_at, email),
        )
        conn.commit()


def update_session_title(session_id: str, title: str) -> None:
    """Update the title of an existing conversation session."""
    with _connect() as conn:
        conn.execute(
            "UPDATE sessions SET title = ? WHERE session_id = ?",
            (title, session_id),
        )
        conn.commit()


def get_sessions(email: str | None = None) -> list[dict]:
    """Retrieve all sessions for a specific email sorted by pin status and creation date."""
    with _connect() as conn:
        if email is not None:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE email = ? ORDER BY is_pinned DESC, created_at DESC",
                (email,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE email IS NULL ORDER BY is_pinned DESC, created_at DESC"
            ).fetchall()
    return [dict(r) for r in rows]


def toggle_pin_session(session_id: str) -> bool:
    """Toggle the pin status of a session. Returns the new pin status."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT is_pinned FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if not row:
            return False
        new_status = 1 if row["is_pinned"] == 0 else 0
        conn.execute(
            "UPDATE sessions SET is_pinned = ? WHERE session_id = ?",
            (new_status, session_id),
        )
        conn.commit()
        return bool(new_status)


def delete_session(session_id: str) -> None:
    """Delete a session, its commands, and its checkpoints."""
    with _connect() as conn:
        # Delete commands
        conn.execute("DELETE FROM commands WHERE session_id = ?", (session_id,))
        # Delete session
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        # Also clean up checkpointer tables if they exist
        try:
            conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (session_id,))
            conn.execute("DELETE FROM writes WHERE thread_id = ?", (session_id,))
        except sqlite3.OperationalError:
            pass  # tables might not exist yet
        conn.commit()


def cleanup_old_sessions() -> int:
    """
    Delete sessions and associated commands older than 30 days,
    except pinned sessions. Returns count of deleted sessions.
    """
    with _connect() as conn:
        # Find sessions to delete (older than 30 days, not pinned)
        to_delete = conn.execute(
            """
            SELECT session_id FROM sessions 
            WHERE is_pinned = 0 
            AND datetime(created_at) < datetime('now', '-30 days')
            """
        ).fetchall()
        
        count = 0
        for row in to_delete:
            sid = row["session_id"]
            # Delete commands
            conn.execute("DELETE FROM commands WHERE session_id = ?", (sid,))
            # Delete checkpoints
            try:
                conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (sid,))
                conn.execute("DELETE FROM writes WHERE thread_id = ?", (sid,))
            except sqlite3.OperationalError:
                pass
            # Delete session
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (sid,))
            count += 1
        conn.commit()
        return count


def get_session_messages(session_id: str) -> list[dict]:
    """Retrieve all commands/exchanges for a specific session, oldest first."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM commands WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def save_command(
    text: str,
    *,
    session_id: str = "default",
    source: Literal["chat", "voice"] = "chat",
    intent: str | None = None,
    response: str | None = None,
) -> int:
    """Persist a user command under a specific session to the database."""
    ts = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO commands (session_id, text, source, intent, response, ts) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, text, source, intent, response, ts),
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
def get_history(limit: int = 50, email: str | None = None) -> list[dict]:
    """Return the most recent `limit` commands for the given user email, newest first."""
    with _connect() as conn:
        if email is not None:
            rows = conn.execute(
                """
                SELECT c.* FROM commands c
                LEFT JOIN sessions s ON c.session_id = s.session_id
                WHERE s.email = ?
                ORDER BY c.id DESC LIMIT ?
                """,
                (email, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.* FROM commands c
                LEFT JOIN sessions s ON c.session_id = s.session_id
                WHERE s.email IS NULL
                ORDER BY c.id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [dict(r) for r in rows]


def search_history(query: str, limit: int = 20, email: str | None = None) -> list[dict]:
    """Full-text LIKE search over stored command text filtered by email."""
    with _connect() as conn:
        if email is not None:
            rows = conn.execute(
                """
                SELECT c.* FROM commands c
                LEFT JOIN sessions s ON c.session_id = s.session_id
                WHERE s.email = ? AND c.text LIKE ?
                ORDER BY c.id DESC LIMIT ?
                """,
                (email, f"%{query}%", limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT c.* FROM commands c
                LEFT JOIN sessions s ON c.session_id = s.session_id
                WHERE s.email IS NULL AND c.text LIKE ?
                ORDER BY c.id DESC LIMIT ?
                """,
                (f"%{query}%", limit),
            ).fetchall()
    return [dict(r) for r in rows]
