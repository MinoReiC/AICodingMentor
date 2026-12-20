import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DatabaseManager:
    def __init__(self) -> None:
        self.backend_type: str = "uninitialized"
        self._init_storage()

    def _init_storage(self) -> None:
        try:
            with psycopg.connect(settings.database_url, connect_timeout=2) as conn:
                with conn.cursor() as cur:
                    sql_path = Path(__file__).resolve().parents[1] / "db" / "init.sql"
                    cur.execute(sql_path.read_text(encoding="utf-8"))
                conn.commit()
            self.backend_type = "postgresql"
        except Exception:
            self._init_sqlite()
            self.backend_type = "sqlite-fallback"

    def _init_sqlite(self) -> None:
        with sqlite3.connect(settings.sqlite_fallback_path) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(
                '''
                CREATE TABLE IF NOT EXISTS debug_sessions (
                    session_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    language TEXT NOT NULL DEFAULT 'plaintext',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS debug_requests (
                    request_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES debug_sessions(session_id) ON DELETE CASCADE,
                    message TEXT NOT NULL DEFAULT '',
                    code_snippet TEXT NOT NULL DEFAULT '',
                    language TEXT NOT NULL DEFAULT 'plaintext',
                    selected_level TEXT NOT NULL,
                    diagnostics TEXT NOT NULL DEFAULT '[]',
                    terminal_log TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS debug_responses (
                    response_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL UNIQUE REFERENCES debug_requests(request_id) ON DELETE CASCADE,
                    level TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    suggested_code TEXT,
                    refs_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'success',
                    latency_ms INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES debug_sessions(session_id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    level TEXT,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS system_audit_logs (
                    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT,
                    service_stage TEXT NOT NULL,
                    http_status INTEGER NOT NULL,
                    error_code TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rag_documents (
                    document_id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    user_id TEXT,
                    file_name TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    file_size_bytes INTEGER NOT NULL,
                    storage_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                '''
            )
            conn.commit()

    def _pg_conn(self):
        return psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=3)

    def _sq_conn(self):
        conn = sqlite3.connect(settings.sqlite_fallback_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def log_audit(self, request_id: str | None, service_stage: str, http_status: int, error_code: str | None = None) -> None:
        now = utc_now_iso()
        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "INSERT INTO system_audit_logs (request_id, service_stage, http_status, error_code, created_at) VALUES (%s, %s, %s, %s, %s)",
                            (request_id, service_stage, http_status, error_code, now),
                        )
                    conn.commit()
            else:
                with self._sq_conn() as conn:
                    conn.execute(
                        "INSERT INTO system_audit_logs (request_id, service_stage, http_status, error_code, created_at) VALUES (?, ?, ?, ?, ?)",
                        (request_id, service_stage, http_status, error_code, now),
                    )
                    conn.commit()
        except Exception:
            pass

    def get_recent_messages(self, session_id: str, limit: int = 5) -> list[dict[str, Any]]:
        if not settings.enable_history_storage:
            return []
        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT role, content, level FROM conversation_messages WHERE session_id = %s ORDER BY created_at DESC LIMIT %s",
                            (session_id, limit),
                        )
                        rows = cur.fetchall()
            else:
                with self._sq_conn() as conn:
                    cur = conn.execute(
                        "SELECT role, content, level FROM conversation_messages WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
                        (session_id, limit),
                    )
                    rows = [dict(r) for r in cur.fetchall()]
            rows.reverse()
            return rows
        except Exception:
            return []

    def save_debug_turn(
        self,
        *,
        session_id: str,
        title: str,
        language: str,
        request_id: str,
        user_message: str,
        code_snippet: str,
        selected_level: str,
        diagnostics: list[dict[str, Any]],
        terminal_log: str | None,
        response_id: str,
        answer: str,
        suggested_code: str | None,
        references: list[dict[str, Any]],
        latency_ms: int,
        user_msg_id: str,
        assistant_msg_id: str,
        hint_level: str,
    ) -> None:
        if not settings.enable_history_storage:
            return
        now = utc_now_iso()
        diag_str = json.dumps(diagnostics, ensure_ascii=False)
        refs_str = json.dumps(references, ensure_ascii=False)
        prompt_text = user_message.strip() or f"[{selected_level}] Phân tích đoạn mã ({language})"

        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            '''
                            INSERT INTO debug_sessions (session_id, title, language, status, created_at, updated_at)
                            VALUES (%s, %s, %s, 'active', %s, %s)
                            ON CONFLICT (session_id) DO UPDATE SET updated_at = EXCLUDED.updated_at
                            ''',
                            (session_id, title[:250], language, now, now),
                        )
                        cur.execute(
                            '''
                            INSERT INTO debug_requests (request_id, session_id, message, code_snippet, language, selected_level, diagnostics, terminal_log, created_at)
                            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                            ON CONFLICT (request_id) DO NOTHING
                            ''',
                            (request_id, session_id, user_message, code_snippet, language, selected_level, diag_str, terminal_log, now),
                        )
                        cur.execute(
                            '''
                            INSERT INTO debug_responses (response_id, request_id, level, answer, suggested_code, refs_json, status, latency_ms, created_at)
                            VALUES (%s, %s, %s, %s, %s, %s::jsonb, 'success', %s, %s)
                            ''',
                            (response_id, request_id, selected_level, answer, suggested_code, refs_str, latency_ms, now),
                        )
                        cur.execute(
                            "INSERT INTO conversation_messages (message_id, session_id, role, level, content, created_at) VALUES (%s, %s, 'user', %s, %s, %s)",
                            (user_msg_id, session_id, hint_level, prompt_text, now),
                        )
                        cur.execute(
                            "INSERT INTO conversation_messages (message_id, session_id, role, level, content, created_at) VALUES (%s, %s, 'assistant', %s, %s, %s)",
                            (assistant_msg_id, session_id, hint_level, answer, now),
                        )
                    conn.commit()
            else:
                with self._sq_conn() as conn:
                    conn.execute(
                        '''
                        INSERT INTO debug_sessions (session_id, title, language, status, created_at, updated_at)
                        VALUES (?, ?, ?, 'active', ?, ?)
                        ON CONFLICT(session_id) DO UPDATE SET updated_at = excluded.updated_at
                        ''',
                        (session_id, title[:250], language, now, now),
                    )
                    conn.execute(
                        '''
                        INSERT OR IGNORE INTO debug_requests (request_id, session_id, message, code_snippet, language, selected_level, diagnostics, terminal_log, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ''',
                        (request_id, session_id, user_message, code_snippet, language, selected_level, diag_str, terminal_log, now),
                    )
                    conn.execute(
                        '''
                        INSERT INTO debug_responses (response_id, request_id, level, answer, suggested_code, refs_json, status, latency_ms, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, 'success', ?, ?)
                        ''',
                        (response_id, request_id, selected_level, answer, suggested_code, refs_str, latency_ms, now),
                    )
                    conn.execute(
                        "INSERT INTO conversation_messages (message_id, session_id, role, level, content, created_at) VALUES (?, ?, 'user', ?, ?, ?)",
                        (user_msg_id, session_id, hint_level, prompt_text, now),
                    )
                    conn.execute(
                        "INSERT INTO conversation_messages (message_id, session_id, role, level, content, created_at) VALUES (?, ?, 'assistant', ?, ?, ?)",
                        (assistant_msg_id, session_id, hint_level, answer, now),
                    )
                    conn.commit()
        except Exception:
            pass

    def list_sessions(self, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        if not settings.enable_history_storage:
            return []
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT session_id::text, title, language, status, created_at, updated_at FROM debug_sessions ORDER BY updated_at DESC LIMIT %s OFFSET %s",
                        (limit, offset),
                    )
                    rows = cur.fetchall()
            for r in rows:
                r["created_at"] = r["created_at"].isoformat()
                r["updated_at"] = r["updated_at"].isoformat()
            return rows
        with self._sq_conn() as conn:
            cur = conn.execute(
                "SELECT session_id, title, language, status, created_at, updated_at FROM debug_sessions ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
            return [dict(r) for r in cur.fetchall()]

    def get_session_detail(self, session_id: str) -> dict[str, Any] | None:
        if not settings.enable_history_storage:
            return None
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT session_id::text, title, language, status, created_at, updated_at FROM debug_sessions WHERE session_id = %s",
                        (session_id,),
                    )
                    sess = cur.fetchone()
                    if not sess:
                        return None
                    cur.execute(
                        "SELECT message_id::text, role, level, content, created_at FROM conversation_messages WHERE session_id = %s ORDER BY created_at ASC",
                        (session_id,),
                    )
                    msgs = cur.fetchall()
            sess["created_at"] = sess["created_at"].isoformat()
            sess["updated_at"] = sess["updated_at"].isoformat()
            for m in msgs:
                m["created_at"] = m["created_at"].isoformat()
            sess["messages"] = msgs
            return sess
        with self._sq_conn() as conn:
            cur = conn.execute(
                "SELECT session_id, title, language, status, created_at, updated_at FROM debug_sessions WHERE session_id = ?",
                (session_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            sess = dict(row)
            m_cur = conn.execute(
                "SELECT message_id, role, level, content, created_at FROM conversation_messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            )
            sess["messages"] = [dict(m) for m in m_cur.fetchall()]
            return sess

    def delete_session(self, session_id: str) -> bool:
        if not settings.enable_history_storage:
            return False
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM debug_sessions WHERE session_id = %s", (session_id,))
                    deleted = cur.rowcount > 0
                conn.commit()
            return deleted
        with self._sq_conn() as conn:
            cur = conn.execute("DELETE FROM debug_sessions WHERE session_id = ?", (session_id,))
            conn.commit()
            return cur.rowcount > 0

    def insert_rag_document(self, doc: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        doc["created_at"] = now
        doc["updated_at"] = now
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        '''
                        INSERT INTO rag_documents (document_id, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ''',
                        (
                            doc["document_id"],
                            doc["scope"],
                            doc["user_id"],
                            doc["file_name"],
                            doc["file_type"],
                            doc["file_size_bytes"],
                            doc["storage_path"],
                            doc["status"],
                            doc["chunk_count"],
                            doc["error_message"],
                            now,
                            now,
                        ),
                    )
                conn.commit()
        else:
            with self._sq_conn() as conn:
                conn.execute(
                    '''
                    INSERT INTO rag_documents (document_id, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    (
                        doc["document_id"],
                        doc["scope"],
                        doc["user_id"],
                        doc["file_name"],
                        doc["file_type"],
                        doc["file_size_bytes"],
                        doc["storage_path"],
                        doc["status"],
                        doc["chunk_count"],
                        doc["error_message"],
                        now,
                        now,
                    ),
                )
                conn.commit()
        return doc

    def update_rag_document(
        self,
        document_id: str,
        *,
        status: str,
        chunk_count: int = 0,
        error_message: str | None = None,
        file_name: str | None = None,
        file_type: str | None = None,
        file_size_bytes: int | None = None,
        storage_path: str | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        existing = self.get_rag_document(document_id)
        if not existing:
            return None
        new_name = file_name or existing["file_name"]
        new_type = file_type or existing["file_type"]
        new_size = file_size_bytes if file_size_bytes is not None else existing["file_size_bytes"]
        new_path = storage_path or existing["storage_path"]

        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        '''
                        UPDATE rag_documents
                        SET file_name = %s, file_type = %s, file_size_bytes = %s, storage_path = %s,
                            status = %s, chunk_count = %s, error_message = %s, updated_at = %s
                        WHERE document_id = %s
                        ''',
                        (new_name, new_type, new_size, new_path, status, chunk_count, error_message, now, document_id),
                    )
                conn.commit()
        else:
            with self._sq_conn() as conn:
                conn.execute(
                    '''
                    UPDATE rag_documents
                    SET file_name = ?, file_type = ?, file_size_bytes = ?, storage_path = ?,
                        status = ?, chunk_count = ?, error_message = ?, updated_at = ?
                    WHERE document_id = ?
                    ''',
                    (new_name, new_type, new_size, new_path, status, chunk_count, error_message, now, document_id),
                )
                conn.commit()
        return self.get_rag_document(document_id)

    def get_rag_document(self, document_id: str) -> dict[str, Any] | None:
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT document_id::text, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at FROM rag_documents WHERE document_id = %s",
                        (document_id,),
                    )
                    row = cur.fetchone()
            if not row:
                return None
            row["created_at"] = row["created_at"].isoformat()
            row["updated_at"] = row["updated_at"].isoformat()
            return row
        with self._sq_conn() as conn:
            cur = conn.execute(
                "SELECT document_id, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at FROM rag_documents WHERE document_id = ?",
                (document_id,),
            )
            row = cur.fetchone()
            return dict(row) if row else None

    def list_rag_documents(self, *, scope: str, user_id: str | None = None) -> list[dict[str, Any]]:
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    if scope == "USER":
                        cur.execute(
                            "SELECT document_id::text, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at FROM rag_documents WHERE scope = 'USER' AND user_id = %s ORDER BY created_at DESC",
                            (user_id,),
                        )
                    else:
                        cur.execute(
                            "SELECT document_id::text, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at FROM rag_documents WHERE scope = 'GLOBAL' ORDER BY created_at DESC"
                        )
                    rows = cur.fetchall()
            for r in rows:
                r["created_at"] = r["created_at"].isoformat()
                r["updated_at"] = r["updated_at"].isoformat()
            return rows
        with self._sq_conn() as conn:
            if scope == "USER":
                cur = conn.execute(
                    "SELECT document_id, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at FROM rag_documents WHERE scope = 'USER' AND user_id = ? ORDER BY created_at DESC",
                    (user_id,),
                )
            else:
                cur = conn.execute(
                    "SELECT document_id, scope, user_id, file_name, file_type, file_size_bytes, storage_path, status, chunk_count, error_message, created_at, updated_at FROM rag_documents WHERE scope = 'GLOBAL' ORDER BY created_at DESC"
                )
            return [dict(r) for r in cur.fetchall()]

    def delete_rag_document(self, document_id: str) -> bool:
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM rag_documents WHERE document_id = %s", (document_id,))
                    deleted = cur.rowcount > 0
                conn.commit()
            return deleted
        with self._sq_conn() as conn:
            cur = conn.execute("DELETE FROM rag_documents WHERE document_id = ?", (document_id,))
            conn.commit()
            return cur.rowcount > 0


db = DatabaseManager()
