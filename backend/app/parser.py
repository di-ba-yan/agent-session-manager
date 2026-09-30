from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import Message, Session, Source
from .utils import short, utc_iso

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

def read_records(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(value, dict):
                    records.append(value)
    except OSError:
        return []
    return records

def parse_session(source: Source, path: Path, key: str) -> Session | None:
    records = read_records(path)
    if not records:
        return None
    messages: list[Message] = []
    user_messages: list[str] = []
    assistant_messages: list[str] = []
    cwd: str | None = None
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
        if not role or not content:
            continue
        messages.append(Message(f"{key}-{index}", role, content, str(timestamp) if timestamp else None))
        if role == "user" and not content.lstrip().startswith("<environment_context>"):
            user_messages.append(content)
        if role == "assistant":
            assistant_messages.append(content)
    if not updated:
        try:
            updated = utc_iso(path.stat().st_mtime)
            started = updated
        except OSError:
            pass
    prompt_preview = short(user_messages[-1] if user_messages else (messages[-1].content if messages else ""))
    response_preview = short(assistant_messages[-1] if assistant_messages else "")
    title = short(prompt_preview, 72) if prompt_preview else Path(cwd).name if cwd else "Untitled session"
    project = Path(cwd).name if cwd else (path.parent.name or "Local")
    return Session(key, source, title, project, cwd, started, updated, len(messages), prompt_preview, response_preview or short(messages[-1].content if messages else ""), response_preview, str(path), messages)

def normalize_record(source: Source, record: dict[str, Any]) -> tuple[str | None, str]:
    record_type = str(record.get("type", "")).lower()
    if source == "claude":
        message = record.get("message") if isinstance(record.get("message"), dict) else {}
        role = message.get("role") or record.get("role")
        content = message.get("content") if message else record.get("content")
        return (str(role), text_from(content)) if role in ("user", "assistant", "system") else (None, "")
    if record_type in ("user", "assistant", "system"):
        return record_type, text_from(record.get("content") or record.get("message") or record.get("text"))
    if record_type in ("response", "message") and isinstance(record.get("message"), dict):
        message = record["message"]
        return str(message.get("role", "assistant")), text_from(message.get("content"))
    if record_type in ("event_msg", "response_item") and isinstance(record.get("payload"), dict):
        payload = record["payload"]
        event_type = str(payload.get("type", ""))
        if record_type == "response_item" and event_type not in ("message", "output_text"):
            return None, ""
        role = "user" if event_type in ("user_message", "user") else str(payload.get("role", "assistant"))
        return role, text_from(payload.get("message") or payload.get("text") or payload.get("content"))
    return None, ""
