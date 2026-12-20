"""SQLite conversation memory, tasks/reminders, pending confirmations, and action logs."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryStore:
    """Thread-safe SQLite storage for NOVA JARVIS."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT 'en',
                    source TEXT NOT NULL DEFAULT 'desktop',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_conv_session ON conversations(session_id, id);

                CREATE TABLE IF NOT EXISTS tasks_reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    due_at TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pending_actions (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS action_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS preferences (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def health_check(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT 1;").fetchone()
            return True
        except sqlite3.Error:
            return False

    def add_message(
        self,
        *,
        session_id: str,
        role: str,
        content: str,
        language: str = "en",
        source: str = "desktop",
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO conversations (session_id, role, content, language, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, content, language, source, _utc_now()),
            )
            return int(cur.lastrowid)

    def get_history(self, session_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if session_id:
                rows = conn.execute(
                    """
                    SELECT id, session_id, role, content, language, source, created_at
                    FROM conversations
                    WHERE session_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (session_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, session_id, role, content, language, source, created_at
                    FROM conversations
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def add_task(self, title: str, due_at: Optional[str] = None) -> Dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks_reminders (title, due_at, status, created_at)
                VALUES (?, ?, 'pending', ?)
                """,
                (title, due_at, now),
            )
            task_id = int(cur.lastrowid)
        return {"id": task_id, "title": title, "due_at": due_at, "status": "pending", "created_at": now}

    def list_tasks(self, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    """
                    SELECT id, title, due_at, status, created_at
                    FROM tasks_reminders
                    WHERE status = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, title, due_at, status, created_at
                    FROM tasks_reminders
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def complete_task(self, task_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE tasks_reminders SET status = 'completed' WHERE id = ?",
                (task_id,),
            )
            return cur.rowcount > 0

    def create_pending_action(
        self,
        *,
        session_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        reason: str = "",
    ) -> str:
        action_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pending_actions (id, session_id, tool_name, arguments_json, reason, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (action_id, session_id, tool_name, json.dumps(arguments, ensure_ascii=False), reason, _utc_now()),
            )
        return action_id

    def get_pending_action(self, action_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pending_actions WHERE id = ?",
                (action_id,),
            ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["arguments"] = json.loads(data.pop("arguments_json"))
        return data

    def resolve_pending_action(self, action_id: str, new_status: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE pending_actions
                SET status = ?, resolved_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (new_status, _utc_now(), action_id),
            )
            return cur.rowcount > 0

    def log_action(
        self,
        *,
        session_id: str,
        tool_name: str,
        status: str,
        verified: bool,
        details: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO action_logs (session_id, tool_name, status, verified, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, tool_name, status, int(verified), details, _utc_now()),
            )

    def get_recent_actions(self, session_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if session_id:
                rows = conn.execute(
                    """
                    SELECT id, session_id, tool_name, status, verified, details, created_at
                    FROM action_logs
                    WHERE session_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (session_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, session_id, tool_name, status, verified, details, created_at
                    FROM action_logs
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        result: List[Dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["verified"] = bool(item["verified"])
            result.append(item)
        return result

    def set_preference(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO preferences (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, _utc_now()),
            )

    def get_preference(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM preferences WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def list_preferences(self) -> Dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM preferences ORDER BY key ASC").fetchall()
        return {str(r["key"]): str(r["value"]) for r in rows}

    def search_messages(
        self,
        query: str,
        session_id: Optional[str] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        like = f"%{query}%"
        with self._connect() as conn:
            if session_id:
                rows = conn.execute(
                    """
                    SELECT id, session_id, role, content, language, source, created_at
                    FROM conversations
                    WHERE session_id = ? AND content LIKE ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (session_id, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, session_id, role, content, language, source, created_at
                    FROM conversations
                    WHERE content LIKE ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (like, limit),
                ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_latest_pending_action(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM pending_actions
                WHERE session_id = ? AND status = 'pending'
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["arguments"] = json.loads(data.pop("arguments_json"))
        return data

    def clear_session(self, session_id: str) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE session_id = ?", (session_id,))
            return int(cur.rowcount)
