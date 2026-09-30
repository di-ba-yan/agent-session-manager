from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

Source = Literal["codex", "claude"]


def utc_iso(value: float | None) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")


def text_from(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "\n".join(text_from(item) for item in value).strip()
    if isinstance(value, dict):
        if "text" in value:
            return text_from(value["text"])
        if "content" in value:
            return text_from(value["content"])
    return ""


def short(value: str, size: int = 180) -> str:
    value = " ".join(value.split())
    return value if len(value) <= size else value[: size - 1].rstrip() + "…"


@dataclass(slots=True)
class Message:
    id: str
    role: str
    content: str
    timestamp: str | None


@dataclass(slots=True)
class Session:
    id: str
    source: Source
    title: str
    project: str
    cwd: str | None
    startedAt: str | None
    updatedAt: str | None
    messageCount: int
    preview: str
    path: str
    messages: list[Message]


class SessionStore:
    """A small file-backed index. The source files remain the single source of truth."""

    def __init__(self) -> None:
        self.roots = {
            "codex": Path(os.getenv("CODEX_HOME", "~/.codex")).expanduser(),
            "claude": Path(os.getenv("CLAUDE_HOME", "~/.claude")).expanduser(),
        }
        self._sessions: dict[str, Session] = {}
        self._fingerprints: dict[str, tuple[int, int]] = {}
        self._lock = Lock()
        self.refresh()

    def _files(self) -> list[tuple[Source, Path]]:
        result: list[tuple[Source, Path]] = []
        codex_root = self.roots["codex"] / "sessions"
        claude_root = self.roots["claude"] / "projects"
        for source, root in (("codex", codex_root), ("claude", claude_root)):
            if not root.exists():
                continue
            try:
                for path in root.rglob("*.jsonl"):
                    if path.is_file():
                        result.append((source, path))
            except OSError:
                continue
        return result

    @staticmethod
    def _key(source: Source, path: Path) -> str:
        return hashlib.sha1(f"{source}:{path}".encode()).hexdigest()[:16]

    def refresh(self) -> None:
        with self._lock:
            fresh: dict[str, Session] = {}
            fingerprints: dict[str, tuple[int, int]] = {}
            for source, path in self._files():
                try:
                    stat = path.stat()
                    key = self._key(source, path)
                    fingerprint = (stat.st_mtime_ns, stat.st_size)
                    fingerprints[key] = fingerprint
                    if self._fingerprints.get(key) == fingerprint and key in self._sessions:
                        fresh[key] = self._sessions[key]
                        continue
                    session = parse_session(source, path, key)
                    if session:
                        fresh[key] = session
                except (OSError, ValueError):
                    continue
            self._sessions = fresh
            self._fingerprints = fingerprints

    def list(self, query: str, source: str, limit: int, offset: int) -> tuple[list[Session], int]:
        self.refresh()
        query = query.casefold().strip()
        sessions = list(self._sessions.values())
        if source in ("codex", "claude"):
            sessions = [item for item in sessions if item.source == source]
        if query:
            sessions = [
                item for item in sessions
                if query in " ".join((item.title, item.project, item.cwd or "", item.preview)).casefold()
                or any(query in message.content.casefold() for message in item.messages)
            ]
        sessions.sort(key=lambda item: item.updatedAt or "", reverse=True)
        return sessions[offset : offset + limit], len(sessions)

    def get(self, session_id: str) -> Session | None:
        self.refresh()
        return self._sessions.get(session_id)

    def counts(self, query: str = "") -> dict[str, int]:
        self.refresh()
        query = query.casefold().strip()
        values = list(self._sessions.values())
        if query:
            values = [
                item for item in values
                if query in " ".join((item.title, item.project, item.cwd or "", item.preview)).casefold()
                or any(query in message.content.casefold() for message in item.messages)
            ]
        return {
            "all": len(values),
            "codex": sum(item.source == "codex" for item in values),
            "claude": sum(item.source == "claude" for item in values),
        }


def parse_session(source: Source, path: Path, key: str) -> Session | None:
    records: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                    if isinstance(value, dict):
                        records.append(value)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return None
    if not records:
        return None

    messages: list[Message] = []
    cwd: str | None = None
    title = "Untitled session"
    started: str | None = None
    updated: str | None = None
    for index, record in enumerate(records):
        payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
        cwd = cwd or record.get("cwd") or record.get("working_directory") or payload.get("cwd") or payload.get("working_directory")
        timestamp = record.get("timestamp") or record.get("created_at") or record.get("createdAt")
        if timestamp:
            started = started or str(timestamp)
            updated = str(timestamp)
        role, content = normalize_record(source, record)
        if role and content:
            messages.append(Message(f"{key}-{index}", role, content, str(timestamp) if timestamp else None))
            if title == "Untitled session" and role == "user":
                title = short(content, 72)
    if not updated:
        try:
            updated = utc_iso(path.stat().st_mtime)
            started = updated
        except OSError:
            pass
    if title == "Untitled session" and cwd:
        title = Path(cwd).name or cwd
    preview = short(next((message.content for message in reversed(messages) if message.role == "assistant"), messages[-1].content if messages else ""))
    project = Path(cwd).name if cwd else (path.parent.name or "Local")
    return Session(key, source, title, project, cwd, started, updated, len(messages), preview, str(path), messages)


def normalize_record(source: Source, record: dict[str, Any]) -> tuple[str | None, str]:
    record_type = str(record.get("type", "")).lower()
    if source == "claude":
        role = record.get("message", {}).get("role") if isinstance(record.get("message"), dict) else None
        role = role or record.get("role")
        content = record.get("message", {}).get("content") if isinstance(record.get("message"), dict) else record.get("content")
        if role in ("user", "assistant", "system"):
            return role, text_from(content)
        return None, ""
    # Codex rollout records use a few schemas across CLI versions.
    if record_type in ("user", "assistant", "system"):
        content = record.get("content") or record.get("message") or record.get("text")
        return record_type, text_from(content)
    if record_type in ("response", "message") and isinstance(record.get("message"), dict):
        message = record["message"]
        return str(message.get("role", "assistant")), text_from(message.get("content"))
    if record_type == "event_msg" and isinstance(record.get("payload"), dict):
        payload = record["payload"]
        event_type = str(payload.get("type", ""))
        if event_type in ("user_message", "user"):
            return "user", text_from(payload.get("message") or payload.get("text") or payload.get("content"))
        return str(payload.get("role", "assistant")), text_from(payload.get("message") or payload.get("text") or payload.get("content"))
    if record_type == "response_item" and isinstance(record.get("payload"), dict):
        payload = record["payload"]
        if payload.get("type") in ("message", "output_text"):
            return str(payload.get("role", "assistant")), text_from(payload.get("content") or payload.get("text"))
    return None, ""


store = SessionStore()
app = FastAPI(title="Session Manager", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


def public_session(session: Session, include_messages: bool = False) -> dict[str, Any]:
    result = asdict(session)
    result.pop("path", None)
    if not include_messages:
        result.pop("messages", None)
    return result


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "sources": {name: str(path) for name, path in store.roots.items()}}


@app.get("/api/sessions")
def sessions(
    q: str = Query("", max_length=200),
    source: str = Query("all"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    items, total = store.list(q, source, limit, offset)
    counts = store.counts(q)
    return {"items": [public_session(item) for item in items], "total": total, "counts": counts, "limit": limit, "offset": offset}


@app.get("/api/sessions/{session_id}")
def session_detail(session_id: str) -> dict[str, Any]:
    item = store.get(session_id)
    if not item:
        raise HTTPException(status_code=404, detail="Session not found")
    return public_session(item, include_messages=True)
