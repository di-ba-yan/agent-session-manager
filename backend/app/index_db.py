from __future__ import annotations

import json
import sqlite3
import zlib
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Iterable

from .models import Message, Session
from .utils import timestamp_value

SCHEMA_VERSION = "1"


def _pack_messages(messages: list[Message]) -> bytes:
    payload = json.dumps(
        [{"id": m.id, "role": m.role, "content": m.content, "timestamp": m.timestamp} for m in messages],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return zlib.compress(payload, level=1)


def _unpack_messages(blob: bytes) -> list[Message]:
    if not blob:
        return []
    raw = json.loads(zlib.decompress(blob).decode("utf-8"))
    return [Message(id=m["id"], role=m["role"], content=m["content"], timestamp=m.get("timestamp")) for m in raw]


def _fts_body(session: Session) -> str:
    parts = [session.promptPreview, session.responsePreview]
    parts.extend(m.content for m in session.messages if not m.content.lstrip().startswith("<environment_context>"))
    return "\n".join(p for p in parts if p)


def _escape_fts_token(token: str) -> str:
    return '"' + token.replace('"', '""') + '"'


class SessionIndexDB:
    """SQLite + FTS5 (trigram) persistent cache for parsed sessions."""

    def __init__(self, db_path: Path | str) -> None:
        self.path = Path(db_path) if str(db_path) != ":memory:" else Path(":memory:")
        if str(db_path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            row = self._conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            if not row or row["value"] != SCHEMA_VERSION:
                self._conn.executescript(
                    """
                    DROP TABLE IF EXISTS sessions;
                    DROP TABLE IF EXISTS sessions_fts;
                    CREATE TABLE sessions (
                        id TEXT PRIMARY KEY,
                        source TEXT NOT NULL,
                        title TEXT NOT NULL,
                        project TEXT NOT NULL,
                        cwd TEXT,
                        started_at TEXT,
                        updated_at TEXT,
                        started_ts REAL NOT NULL,
                        updated_ts REAL NOT NULL,
                        message_count INTEGER NOT NULL,
                        prompt_preview TEXT NOT NULL,
                        first_prompt_preview TEXT NOT NULL DEFAULT '',
                        preview TEXT NOT NULL,
                        response_preview TEXT NOT NULL,
                        path TEXT NOT NULL,
                        fingerprint TEXT NOT NULL,
                        messages_blob BLOB NOT NULL
                    );
                    CREATE INDEX idx_sessions_source ON sessions(source);
                    CREATE INDEX idx_sessions_updated ON sessions(updated_ts DESC);
                    CREATE VIRTUAL TABLE sessions_fts USING fts5(
                        id UNINDEXED,
                        title,
                        project,
                        cwd,
                        body,
                        tokenize='trigram'
                    );
                    INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?);
                    """
                    .replace("?", f"'{SCHEMA_VERSION}'")
                )
            cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(sessions)").fetchall()}
            if "first_prompt_preview" not in cols:
                self._conn.execute("ALTER TABLE sessions ADD COLUMN first_prompt_preview TEXT NOT NULL DEFAULT ''")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS starred_sessions (
                    session_id TEXT PRIMARY KEY,
                    starred_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def load_metadata(self) -> tuple[dict[str, Session], dict[str, tuple[tuple[int, int], ...]]]:
        """Load cached session headers and file fingerprints without decompressing messages."""
        sessions: dict[str, Session] = {}
        fingerprints: dict[str, tuple[tuple[int, int], ...]] = {}
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, source, title, project, cwd, started_at, updated_at,
                       message_count, prompt_preview, first_prompt_preview, preview, response_preview,
                       path, fingerprint
                FROM sessions
                """
            ).fetchall()
        for row in rows:
            sid = row["id"]
            sessions[sid] = Session(
                id=sid,
                source=row["source"],
                title=row["title"],
                project=row["project"],
                cwd=row["cwd"],
                startedAt=row["started_at"],
                updatedAt=row["updated_at"],
                messageCount=row["message_count"],
                promptPreview=row["prompt_preview"],
                preview=row["preview"],
                responsePreview=row["response_preview"],
                path=row["path"],
                messages=[],
                firstPromptPreview=row["first_prompt_preview"] or "",
            )
            fp_raw = json.loads(row["fingerprint"])
            fingerprints[sid] = tuple((int(pair[0]), int(pair[1])) for pair in fp_raw)
        return sessions, fingerprints

    def load_messages(self, session_id: str) -> list[Message]:
        with self._lock:
            row = self._conn.execute("SELECT messages_blob FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return []
        return _unpack_messages(row["messages_blob"])

    def load_messages_batch(self, session_ids: Iterable[str]) -> dict[str, list[Message]]:
        ids = list(session_ids)
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, messages_blob FROM sessions WHERE id IN ({placeholders})",
                ids,
            ).fetchall()
        return {row["id"]: _unpack_messages(row["messages_blob"]) for row in rows}

    def upsert_sessions(self, entries: list[tuple[Session, tuple[tuple[int, int], ...]]]) -> None:
        if not entries:
            return
        with self._lock:
            for session, fp in entries:
                fp_json = json.dumps([[m, s] for m, s in fp])
                blob = _pack_messages(session.messages)
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO sessions (
                        id, source, title, project, cwd, started_at, updated_at,
                        started_ts, updated_ts, message_count, prompt_preview, first_prompt_preview,
                        preview, response_preview, path, fingerprint, messages_blob
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session.id,
                        session.source,
                        session.title,
                        session.project,
                        session.cwd,
                        session.startedAt,
                        session.updatedAt,
                        timestamp_value(session.startedAt),
                        timestamp_value(session.updatedAt),
                        session.messageCount,
                        session.promptPreview,
                        session.firstPromptPreview,
                        session.preview,
                        session.responsePreview,
                        session.path,
                        fp_json,
                        blob,
                    ),
                )
                self._conn.execute("DELETE FROM sessions_fts WHERE id = ?", (session.id,))
                self._conn.execute(
                    "INSERT INTO sessions_fts (id, title, project, cwd, body) VALUES (?, ?, ?, ?, ?)",
                    (session.id, session.title, session.project, session.cwd or "", _fts_body(session)),
                )
            self._conn.commit()

    def update_first_prompts(self, mapping: dict[str, str]) -> None:
        if not mapping:
            return
        with self._lock:
            for sid, text in mapping.items():
                self._conn.execute(
                    "UPDATE sessions SET first_prompt_preview = ? WHERE id = ?",
                    (text, sid),
                )
            self._conn.commit()

    def delete_sessions(self, session_ids: Iterable[str]) -> None:
        ids = list(session_ids)
        if not ids:
            return
        placeholders = ",".join("?" for _ in ids)
        with self._lock:
            self._conn.execute(f"DELETE FROM sessions WHERE id IN ({placeholders})", ids)
            self._conn.execute(f"DELETE FROM sessions_fts WHERE id IN ({placeholders})", ids)
            self._conn.commit()

    def fts_candidate_ids(self, tokens: list[str]) -> set[str]:
        """Return candidate session IDs matching all tokens via FTS5 trigram or LIKE fallback."""
        if not tokens:
            return set()
        long_tokens = [t for t in tokens if len(t) >= 3]
        short_tokens = [t for t in tokens if len(t) < 3]

        with self._lock:
            if long_tokens:
                match_expr = " AND ".join(_escape_fts_token(t) for t in long_tokens)
                try:
                    rows = self._conn.execute(
                        "SELECT id FROM sessions_fts WHERE sessions_fts MATCH ?",
                        (match_expr,),
                    ).fetchall()
                    candidates = {row["id"] for row in rows}
                except sqlite3.OperationalError:
                    candidates = self._like_candidates(tokens)
            else:
                candidates = self._like_candidates(short_tokens)

            if long_tokens and short_tokens and candidates:
                placeholders = ",".join("?" for _ in candidates)
                like_clauses = " AND ".join(
                    "(title LIKE ? OR project LIKE ? OR cwd LIKE ? OR body LIKE ?)" for _ in short_tokens
                )
                params: list[str] = list(candidates)
                for token in short_tokens:
                    pat = f"%{token}%"
                    params.extend((pat, pat, pat, pat))
                rows = self._conn.execute(
                    f"SELECT id FROM sessions_fts WHERE id IN ({placeholders}) AND {like_clauses}",
                    params,
                ).fetchall()
                candidates = {row["id"] for row in rows}
        return candidates

    def _like_candidates(self, tokens: list[str]) -> set[str]:
        if not tokens:
            return set()
        clauses = " AND ".join(
            "(title LIKE ? OR project LIKE ? OR cwd LIKE ? OR body LIKE ?)" for _ in tokens
        )
        params: list[str] = []
        for token in tokens:
            pat = f"%{token}%"
            params.extend((pat, pat, pat, pat))
        rows = self._conn.execute(f"SELECT id FROM sessions_fts WHERE {clauses}", params).fetchall()
        return {row["id"] for row in rows}

    def starred_ids(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute("SELECT session_id FROM starred_sessions").fetchall()
        return {row["session_id"] for row in rows}

    def set_starred(self, session_id: str, starred: bool) -> bool:
        with self._lock:
            if starred:
                now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                self._conn.execute(
                    "INSERT OR REPLACE INTO starred_sessions (session_id, starred_at) VALUES (?, ?)",
                    (session_id, now),
                )
            else:
                self._conn.execute("DELETE FROM starred_sessions WHERE session_id = ?", (session_id,))
            self._conn.commit()
        return starred

    def import_starred(self, session_ids: Iterable[str]) -> int:
        ids = [sid for sid in session_ids if sid]
        if not ids:
            return 0
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with self._lock:
            for sid in ids:
                self._conn.execute(
                    "INSERT OR IGNORE INTO starred_sessions (session_id, starred_at) VALUES (?, ?)",
                    (sid, now),
                )
            self._conn.commit()
        return len(ids)
