from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from .models import Message, Session, Source
from .utils import short, utc_iso, is_context_boilerplate

def text_from(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = [text_from(item) for item in value]
        return "\n".join(part for part in parts if part).strip()
    if isinstance(value, dict):
        block_type = str(value.get("type", ""))
        if block_type == "tool_use":
            # Claude Code stores tool calls as assistant content blocks. Keep
            # them in the timeline instead of silently dropping the record.
            name = str(value.get("name") or "tool")
            tool_input = value.get("input")
            if isinstance(tool_input, dict):
                command = tool_input.get("command")
                if isinstance(command, str) and command.strip():
                    return f"调用工具 {name}\n\n```text\n{command.strip()}\n```"
                details = json.dumps(tool_input, ensure_ascii=False, indent=2)
                return f"调用工具 {name}\n\n```json\n{details}\n```"
            return f"调用工具 {name}"
        if block_type == "tool_result":
            return text_from(value.get("content") or value.get("output") or value.get("result"))
        if "text" in value:
            return text_from(value["text"])
        if "content" in value:
            return text_from(value["content"])
        # Pi/OpenCode content blocks commonly use these fields.
        for key in ("output", "result", "reasoning", "thinking", "message", "summary"):
            if key in value:
                text = text_from(value[key])
                if text:
                    return text
    return ""

def read_records(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        if path.name.endswith(".zstd"):
            # DeepSeek Harness uses zstd generations by default. Keep the
            # dependency optional and use the local zstd executable when it is
            # available; plain JSONL remains the fast path.
            raw = subprocess.run(["zstd", "-dc", "--", str(path)], check=True, capture_output=True, timeout=30).stdout
            lines = raw.decode("utf-8", "replace").splitlines()
        else:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines:
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                records.append(value)
    except (OSError, subprocess.SubprocessError):
        return []
    return records

def parse_jsonl_session(source: Source, path: Path, key: str) -> Session | None:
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
        nested = record.get("session") if isinstance(record.get("session"), dict) else {}
        cwd = cwd or record.get("cwd") or record.get("working_directory") or payload.get("cwd") or payload.get("working_directory") or nested.get("cwd")
        timestamp = record.get("timestamp") or record.get("created_at") or record.get("createdAt")
        timestamp_text = _epoch_iso(timestamp)
        if timestamp_text is None and isinstance(timestamp, str):
            timestamp_text = timestamp
        if timestamp:
            started = started or timestamp_text
            updated = timestamp_text
        role, content = normalize_record(source, record)
        if not role or not content:
            continue
        messages.append(Message(f"{key}-{index}", role, content, timestamp_text))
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
    first_prompt = _first_user_prompt(messages) or prompt_preview
    response_preview = short(assistant_messages[-1] if assistant_messages else "")
    title = short(prompt_preview, 72) if prompt_preview else Path(cwd).name if cwd else "Untitled session"
    project = Path(cwd).name if cwd else (path.parent.name or "Local")
    return Session(key, source, title, project, cwd, started, updated, len(messages), prompt_preview, response_preview or short(messages[-1].content if messages else ""), response_preview, str(path), messages, firstPromptPreview=first_prompt)


# Kept as a small compatibility wrapper for callers outside the adapter layer.
def _first_user_prompt(messages: list[Message]) -> str:
    for item in messages:
        if item.role == "user" and not is_context_boilerplate(item.content):
            text = short(item.content)
            if text:
                return text
    return ""


def parse_session(source: Source, path: Path, key: str) -> Session | None:
    return parse_jsonl_session(source, path, key)


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def parse_opencode_session(source: Source, path: Path, key: str, storage: Path) -> Session | None:
    info = _json(path)
    if not info:
        return None
    session_id = str(info.get("id") or path.stem)
    created = info.get("time", {}).get("created") if isinstance(info.get("time"), dict) else info.get("createdAt")
    updated = info.get("time", {}).get("updated") if isinstance(info.get("time"), dict) else info.get("updatedAt")
    started = _epoch_iso(created)
    changed = _epoch_iso(updated) or started
    message_dir = storage / "message" / session_id
    messages: list[Message] = []
    if message_dir.exists():
        for message_path in sorted(message_dir.glob("*.json")):
            item = _json(message_path)
            role = str(item.get("role") or item.get("message", {}).get("role") or "")
            if role not in ("user", "assistant", "system", "tool"):
                continue
            timestamp = _epoch_iso(item.get("time", {}).get("created") if isinstance(item.get("time"), dict) else item.get("createdAt"))
            parts: list[str] = []
            part_dir = storage / "part" / session_id / str(item.get("id") or message_path.stem)
            for part_path in sorted(part_dir.glob("*.json")):
                part = _json(part_path)
                text = text_from(part.get("text") or part.get("content") or part.get("reasoning") or part.get("output") or part.get("result"))
                if text:
                    parts.append(text)
            content = "\n".join(parts) or text_from(item.get("content"))
            if content:
                messages.append(Message(f"{key}-{len(messages)}", role, content, timestamp))
    cwd = str(info.get("directory") or info.get("cwd") or "") or None
    project = Path(cwd).name if cwd else "OpenCode"
    title = short(str(info.get("title") or (messages[0].content if messages else "Untitled session")), 72)
    users = [item.content for item in messages if item.role == "user"]
    assistants = [item.content for item in messages if item.role == "assistant"]
    prompt = short(users[-1] if users else "")
    first_prompt = _first_user_prompt(messages) or prompt
    response = short(assistants[-1] if assistants else "")
    if not changed:
        try:
            changed = utc_iso(path.stat().st_mtime)
            started = started or changed
        except OSError:
            pass
    return Session(key, source, title, project, cwd, started, changed, len(messages), prompt, response or (short(messages[-1].content) if messages else ""), response, str(path), messages, firstPromptPreview=first_prompt)


def _epoch_iso(value: Any) -> str | None:
    if value is None:
        return None
    try:
        numeric = float(value)
        # Some event logs use a monotonic sequence for ``time`` rather than a
        # wall-clock timestamp. Treat those values as absent so file mtime can
        # provide a useful session date.
        if numeric < 100_000_000:
            return None
        # OpenCode stores milliseconds; accepting seconds costs nothing.
        if numeric > 10_000_000_000:
            numeric /= 1000
        return utc_iso(numeric)
    except (TypeError, ValueError):
        return str(value) if isinstance(value, str) else None

def normalize_record(source: Source, record: dict[str, Any]) -> tuple[str | None, str]:
    if source == "antigravity-cli":
        return _normalize_antigravity_cli(record)
    record_type = str(record.get("type", "")).lower()
    if source == "claude":
        message = record.get("message") if isinstance(record.get("message"), dict) else {}
        role = message.get("role") or record.get("role")
        if record_type == "system" and not role:
            role = "system"
        content = message.get("content") if message else record.get("content")
        # Claude Code writes tool results as a user-role message because they
        # are fed back into the model. They are machine output, though, and
        # must not be shown as the user's input or used as the prompt/title.
        if role == "user" and (
            _contains_content_block(content, "tool_result") or record.get("toolUseResult") is not None
        ):
            role = "tool"
        return (str(role), text_from(content)) if role in ("user", "assistant", "system", "tool") else (None, "")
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
    if record_type in ("user/message", "assistant/message", "system/message", "tool/call", "tool/result"):
        role = record_type.split("/", 1)[0]
        return role, text_from(record.get("content") or record.get("message") or record.get("data") or record.get("text"))
    if isinstance(record.get("message"), dict):
        message = record["message"]
        role = str(message.get("role", ""))
        if role in ("user", "assistant", "system", "tool"):
            return role, text_from(message.get("content") or message.get("text"))
    role = str(record.get("role", ""))
    if role in ("user", "assistant", "system", "tool"):
        return role, text_from(record.get("content") or record.get("text") or record.get("output"))
    return None, ""


def _contains_content_block(value: Any, block_type: str) -> bool:
    """Return whether a Claude content value contains a block of this type."""
    if isinstance(value, list):
        return any(_contains_content_block(item, block_type) for item in value)
    return isinstance(value, dict) and value.get("type") == block_type


_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)


def _normalize_antigravity_cli(record: dict[str, Any]) -> tuple[str | None, str]:
    """Normalize a single Antigravity CLI transcript.jsonl record."""
    record_type = str(record.get("type", "")).upper()
    if record_type == "USER_INPUT":
        raw = text_from(record.get("content"))
        match = _USER_REQUEST_RE.search(raw)
        return "user", (match.group(1).strip() if match else raw)
    if record_type == "PLANNER_RESPONSE":
        content = text_from(record.get("content"))
        if content:
            return "assistant", content
        tool_calls = record.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            lines = []
            for call in tool_calls:
                if not isinstance(call, dict):
                    continue
                name = str(call.get("name") or "tool")
                args = call.get("args")
                if isinstance(args, dict) and args:
                    details = json.dumps(args, ensure_ascii=False, indent=2)
                    lines.append(f"调用工具 {name}\n\n```json\n{details}\n```")
                else:
                    lines.append(f"调用工具 {name}")
            if lines:
                return "tool", "\n\n".join(lines)
        return None, ""
    if record_type == "GENERIC":
        return "tool", text_from(record.get("content"))
    if record_type in ("SYSTEM_MESSAGE", "ERROR_MESSAGE"):
        return "system", text_from(record.get("content") or record.get("error"))
    return None, ""
