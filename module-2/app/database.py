import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from time import monotonic
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import settings

logger = logging.getLogger(__name__)
MEMORY_SESSION_TTL_SECONDS = 30 * 60
MAX_MEMORY_TURNS = 5


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SessionOwnershipError(RuntimeError):
    pass


class DatabaseManager:
    def __init__(self) -> None:
        self.backend_type: str = "uninitialized"
        self._memory_lock = RLock()
        self._memory_sessions: dict[tuple[str, str], dict[str, Any]] = {}
        self._init_storage()

    def _init_storage(self) -> None:
        try:
            with psycopg.connect(settings.database_url, connect_timeout=2) as conn:
                with conn.cursor() as cur:
                    sql_path = Path(__file__).resolve().parents[1] / "db" / "init.sql"
                    cur.execute(sql_path.read_text(encoding="utf-8"))
                conn.commit()
            self.backend_type = "postgresql"
        except Exception as error:
            self._init_sqlite()
            self.backend_type = "sqlite-fallback"
            logger.warning("postgres_unavailable_using_sqlite failure_type=%s", type(error).__name__)

    def _init_sqlite(self) -> None:
        with sqlite3.connect(settings.sqlite_fallback_path) as conn:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.executescript(
                '''
                CREATE TABLE IF NOT EXISTS debug_sessions (
                    session_id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL DEFAULT '',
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
            columns = {row[1] for row in conn.execute("PRAGMA table_info(debug_sessions)")}
            if "client_id" not in columns:
                conn.execute("ALTER TABLE debug_sessions ADD COLUMN client_id TEXT NOT NULL DEFAULT ''")
            conn.commit()

    def _pg_conn(self):
        return psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=3)

    def _sq_conn(self):
        conn = sqlite3.connect(settings.sqlite_fallback_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _prune_memory_sessions(self) -> None:
        now = monotonic()
        expired = [
            key
            for key, session in self._memory_sessions.items()
            if session["expires_at"] <= now
        ]
        for key in expired:
            del self._memory_sessions[key]

    def session_owner(self, session_id: str) -> str | None:
        if not settings.enable_history_storage:
            with self._memory_lock:
                self._prune_memory_sessions()
                owners = [client for (client, stored_id) in self._memory_sessions if stored_id == session_id]
                return owners[0] if owners else None
        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute("SELECT client_id FROM debug_sessions WHERE session_id = %s", (session_id,))
                        row = cur.fetchone()
                return row["client_id"] if row else None
            with self._sq_conn() as conn:
                row = conn.execute(
                    "SELECT client_id FROM debug_sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                return row["client_id"] if row else None
        except Exception as error:
            logger.error("session_owner_lookup_failed failure_type=%s", type(error).__name__)
            return None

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
        except Exception as error:
            logger.error("audit_write_failed failure_type=%s", type(error).__name__)

    def get_recent_messages(
        self,
        session_id: str,
        client_id: str,
        limit: int = MAX_MEMORY_TURNS,
    ) -> list[dict[str, Any]]:
        if not settings.enable_history_storage:
            with self._memory_lock:
                self._prune_memory_sessions()
                session = self._memory_sessions.get((client_id, session_id))
                if not session:
                    return []
                session["expires_at"] = monotonic() + MEMORY_SESSION_TTL_SECONDS
                return list(session["messages"])[-limit * 2 :]
        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """SELECT m.role, m.content, m.level
                               FROM conversation_messages m
                               JOIN debug_sessions s ON s.session_id = m.session_id
                               WHERE m.session_id = %s AND s.client_id = %s
                               ORDER BY m.created_at DESC LIMIT %s""",
                            (session_id, client_id, limit * 2),
                        )
                        rows = cur.fetchall()
            else:
                with self._sq_conn() as conn:
                    cur = conn.execute(
                        """SELECT m.role, m.content, m.level
                           FROM conversation_messages m
                           JOIN debug_sessions s ON s.session_id = m.session_id
                           WHERE m.session_id = ? AND s.client_id = ?
                           ORDER BY m.created_at DESC LIMIT ?""",
                        (session_id, client_id, limit * 2),
                    )
                    rows = [dict(r) for r in cur.fetchall()]
            rows.reverse()
            return rows
        except Exception as error:
            logger.error("history_read_failed failure_type=%s", type(error).__name__)
            return []

    def get_last_request_snippet(
        self,
        session_id: str,
        client_id: str,
    ) -> str | None:
        if not settings.enable_history_storage:
            with self._memory_lock:
                self._prune_memory_sessions()
                session = self._memory_sessions.get((client_id, session_id))
                if not session:
                    return None
                return session.get("last_snippet")
        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """SELECT r.code_snippet
                               FROM debug_requests r
                               JOIN debug_sessions s ON s.session_id = r.session_id
                               WHERE r.session_id = %s AND s.client_id = %s
                               ORDER BY r.created_at DESC LIMIT 1""",
                            (session_id, client_id),
                        )
                        row = cur.fetchone()
                return row["code_snippet"] if row else None
            with self._sq_conn() as conn:
                row = conn.execute(
                    """SELECT r.code_snippet
                       FROM debug_requests r
                       JOIN debug_sessions s ON s.session_id = r.session_id
                       WHERE r.session_id = ? AND s.client_id = ?
                       ORDER BY r.created_at DESC LIMIT 1""",
                    (session_id, client_id),
                ).fetchone()
                return row["code_snippet"] if row else None
        except Exception as error:
            logger.error("last_snippet_read_failed failure_type=%s", type(error).__name__)
            return None

    def save_debug_turn(
        self,
        *,
        session_id: str,
        client_id: str,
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
        prompt_text = user_message.strip() or f"[{selected_level}] Phân tích đoạn mã ({language})"
        if not settings.enable_history_storage:
            now = utc_now_iso()
            with self._memory_lock:
                self._prune_memory_sessions()
                other_owner = next(
                    (
                        owner
                        for owner, stored_id in self._memory_sessions
                        if stored_id == session_id and owner != client_id
                    ),
                    None,
                )
                if other_owner:
                    raise SessionOwnershipError("Session belongs to another client.")
                key = (client_id, session_id)
                session = self._memory_sessions.get(key)
                if session is None:
                    session = {
                        "session_id": session_id,
                        "client_id": client_id,
                        "title": title[:250],
                        "language": language,
                        "status": "active",
                        "created_at": now,
                        "updated_at": now,
                        "messages": [],
                    }
                    self._memory_sessions[key] = session
                session["updated_at"] = now
                session["expires_at"] = monotonic() + MEMORY_SESSION_TTL_SECONDS
                session["last_snippet"] = code_snippet
                session["messages"].extend(
                    [
                        {"role": "user", "level": hint_level, "content": prompt_text, "created_at": now},
                        {"role": "assistant", "level": hint_level, "content": answer, "created_at": now},
                    ]
                )
                session["messages"] = session["messages"][-MAX_MEMORY_TURNS * 2 :]
            return
        now = utc_now_iso()
        diag_str = json.dumps(diagnostics, ensure_ascii=False)
        refs_str = json.dumps(references, ensure_ascii=False)

        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            '''
                            INSERT INTO debug_sessions (session_id, client_id, title, language, status, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, 'active', %s, %s)
                            ON CONFLICT (session_id) DO UPDATE SET updated_at = EXCLUDED.updated_at
                            WHERE debug_sessions.client_id = EXCLUDED.client_id
                            ''',
                            (session_id, client_id, title[:250], language, now, now),
                        )
                        if cur.rowcount != 1:
                            raise SessionOwnershipError("Session belongs to another client.")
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
                    cursor = conn.execute(
                        '''
                        INSERT INTO debug_sessions (session_id, client_id, title, language, status, created_at, updated_at)
                        VALUES (?, ?, ?, ?, 'active', ?, ?)
                        ON CONFLICT(session_id) DO UPDATE SET updated_at = excluded.updated_at
                        WHERE debug_sessions.client_id = excluded.client_id
                        ''',
                        (session_id, client_id, title[:250], language, now, now),
                    )
                    if cursor.rowcount != 1:
                        raise SessionOwnershipError("Session belongs to another client.")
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
        except SessionOwnershipError:
            raise
        except Exception as error:
            logger.error("history_write_failed request_id=%s failure_type=%s", request_id, type(error).__name__)

    def list_sessions(
        self,
        client_id: str,
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        if not settings.enable_history_storage:
            return []
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT session_id::text, title, language, status, created_at, updated_at FROM debug_sessions WHERE client_id = %s ORDER BY updated_at DESC LIMIT %s OFFSET %s",
                        (client_id, limit, offset),
                    )
                    rows = cur.fetchall()
            for r in rows:
                r["created_at"] = r["created_at"].isoformat()
                r["updated_at"] = r["updated_at"].isoformat()
            return rows
        with self._sq_conn() as conn:
            cur = conn.execute(
                "SELECT session_id, title, language, status, created_at, updated_at FROM debug_sessions WHERE client_id = ? ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (client_id, limit, offset),
            )
            return [dict(r) for r in cur.fetchall()]

    def get_session_detail(self, session_id: str, client_id: str) -> dict[str, Any] | None:
        if not settings.enable_history_storage:
            return None
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT session_id::text, title, language, status, created_at, updated_at FROM debug_sessions WHERE session_id = %s AND client_id = %s",
                        (session_id, client_id),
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
                "SELECT session_id, title, language, status, created_at, updated_at FROM debug_sessions WHERE session_id = ? AND client_id = ?",
                (session_id, client_id),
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

    def delete_session(self, session_id: str, client_id: str) -> bool:
        if not settings.enable_history_storage:
            with self._memory_lock:
                self._prune_memory_sessions()
                return self._memory_sessions.pop((client_id, session_id), None) is not None
        if self.backend_type == "postgresql":
            with self._pg_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM debug_sessions WHERE session_id = %s AND client_id = %s",
                        (session_id, client_id),
                    )
                    deleted = cur.rowcount > 0
                conn.commit()
            return deleted
        with self._sq_conn() as conn:
            cur = conn.execute(
                "DELETE FROM debug_sessions WHERE session_id = ? AND client_id = ?",
                (session_id, client_id),
            )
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

    def _ensure_sqlite_mistake_schema(self, conn) -> None:
        conn.execute(
            '''
            CREATE TABLE IF NOT EXISTS user_mistake_stats (
                client_id TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'plaintext',
                error_category TEXT NOT NULL,
                occurrence_count INTEGER NOT NULL DEFAULT 1,
                last_error_type TEXT,
                last_seen_at TEXT NOT NULL,
                PRIMARY KEY (client_id, language, error_category)
            )
            '''
        )
        try:
            conn.execute("ALTER TABLE debug_requests ADD COLUMN error_category TEXT")
        except Exception:
            pass

    def _ensure_pg_mistake_schema(self, conn) -> None:
        if getattr(self, "_pg_mistake_schema_ready", False):
            return
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE debug_requests ADD COLUMN IF NOT EXISTS error_category VARCHAR(50)")
            cur.execute(
                '''
                CREATE TABLE IF NOT EXISTS user_mistake_stats (
                    client_id VARCHAR(120) NOT NULL,
                    language VARCHAR(50) NOT NULL DEFAULT 'plaintext',
                    error_category VARCHAR(50) NOT NULL,
                    occurrence_count INT NOT NULL DEFAULT 1,
                    last_error_type VARCHAR(120),
                    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (client_id, language, error_category)
                )
                '''
            )
            cur.execute(
                '''
                CREATE INDEX IF NOT EXISTS idx_user_mistake_stats_client_count
                    ON user_mistake_stats(client_id, occurrence_count DESC, last_seen_at DESC)
                '''
            )
        conn.commit()
        self._pg_mistake_schema_ready = True

    def record_user_mistake(
        self,
        *,
        client_id: str,
        language: str,
        error_category: str | None,
        error_type: str | None = None,
    ) -> None:
        normalized_cat = (error_category or "").strip().upper()
        if not normalized_cat or normalized_cat == "UNKNOWN":
            return
        normalized_lang = (language or "plaintext").strip().lower() or "plaintext"
        normalized_err = (error_type or "")[:120] or None
        now = utc_now_iso()

        if not settings.enable_history_storage:
            store = getattr(self, "_memory_mistakes", None)
            if store is None:
                store = {}
                self._memory_mistakes = store
            with self._memory_lock:
                client_map = store.setdefault(client_id, {})
                key = (normalized_lang, normalized_cat)
                existing = client_map.get(key)
                if existing:
                    existing["count"] = int(existing["count"]) + 1
                    existing["last_error_type"] = normalized_err or existing.get("last_error_type")
                    existing["last_seen_at"] = now
                else:
                    client_map[key] = {
                        "language": normalized_lang,
                        "error_category": normalized_cat,
                        "count": 1,
                        "last_error_type": normalized_err,
                        "last_seen_at": now,
                    }
            return

        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    self._ensure_pg_mistake_schema(conn)
                    with conn.cursor() as cur:
                        cur.execute(
                            '''
                            INSERT INTO user_mistake_stats
                                (client_id, language, error_category, occurrence_count, last_error_type, last_seen_at)
                            VALUES (%s, %s, %s, 1, %s, %s)
                            ON CONFLICT (client_id, language, error_category)
                            DO UPDATE SET
                                occurrence_count = user_mistake_stats.occurrence_count + 1,
                                last_error_type = COALESCE(EXCLUDED.last_error_type, user_mistake_stats.last_error_type),
                                last_seen_at = EXCLUDED.last_seen_at
                            ''',
                            (client_id, normalized_lang, normalized_cat, normalized_err, now),
                        )
                    conn.commit()
            else:
                with self._sq_conn() as conn:
                    self._ensure_sqlite_mistake_schema(conn)
                    conn.execute(
                        '''
                        INSERT INTO user_mistake_stats
                            (client_id, language, error_category, occurrence_count, last_error_type, last_seen_at)
                        VALUES (?, ?, ?, 1, ?, ?)
                        ON CONFLICT (client_id, language, error_category)
                        DO UPDATE SET
                            occurrence_count = occurrence_count + 1,
                            last_error_type = COALESCE(excluded.last_error_type, last_error_type),
                            last_seen_at = excluded.last_seen_at
                        ''',
                        (client_id, normalized_lang, normalized_cat, normalized_err, now),
                    )
                    conn.commit()
        except Exception as error:
            logger.error("mistake_record_failed failure_type=%s", type(error).__name__)

    def get_top_user_mistakes(self, client_id: str, limit: int = 5) -> list[dict[str, Any]]:
        if not settings.enable_history_storage:
            store = getattr(self, "_memory_mistakes", {})
            with self._memory_lock:
                items = list(store.get(client_id, {}).values())
            items.sort(key=lambda r: (int(r.get("count") or 0), str(r.get("last_seen_at") or "")), reverse=True)
            return items[:limit]

        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    self._ensure_pg_mistake_schema(conn)
                    with conn.cursor() as cur:
                        cur.execute(
                            '''
                            SELECT language, error_category, occurrence_count AS count, last_error_type, last_seen_at
                            FROM user_mistake_stats
                            WHERE client_id = %s
                            ORDER BY occurrence_count DESC, last_seen_at DESC
                            LIMIT %s
                            ''',
                            (client_id, limit),
                        )
                        rows = cur.fetchall()
                for row in rows:
                    row["last_seen_at"] = row["last_seen_at"].isoformat()
                return rows
            with self._sq_conn() as conn:
                self._ensure_sqlite_mistake_schema(conn)
                cur = conn.execute(
                    '''
                    SELECT language, error_category, occurrence_count AS count, last_error_type, last_seen_at
                    FROM user_mistake_stats
                    WHERE client_id = ?
                    ORDER BY occurrence_count DESC, last_seen_at DESC
                    LIMIT ?
                    ''',
                    (client_id, limit),
                )
                return [dict(r) for r in cur.fetchall()]
        except Exception as error:
            logger.error("mistake_read_failed failure_type=%s", type(error).__name__)
            return []

    def clear_user_mistakes(self, client_id: str) -> int:
        if not settings.enable_history_storage:
            store = getattr(self, "_memory_mistakes", {})
            with self._memory_lock:
                removed = len(store.pop(client_id, {}))
            return removed

        try:
            if self.backend_type == "postgresql":
                with self._pg_conn() as conn:
                    self._ensure_pg_mistake_schema(conn)
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM user_mistake_stats WHERE client_id = %s", (client_id,))
                        deleted = cur.rowcount
                    conn.commit()
                return deleted
            with self._sq_conn() as conn:
                self._ensure_sqlite_mistake_schema(conn)
                cur = conn.execute("DELETE FROM user_mistake_stats WHERE client_id = ?", (client_id,))
                conn.commit()
                return cur.rowcount
        except Exception as error:
            logger.error("mistake_clear_failed failure_type=%s", type(error).__name__)
            return 0


db = DatabaseManager()
