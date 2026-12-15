from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlparse

from .config import source_roots
from .models import Session, Source
from .parser import parse_jsonl_session, parse_opencode_session
from .utils import short


@dataclass(frozen=True, slots=True)
class SessionRef:
    source: Source
    path: Path
    root: Path
    files: tuple[Path, ...] = ()

    @property
    def related_files(self) -> tuple[Path, ...]:
        return self.files or (self.path,)


class AgentAdapter(Protocol):
    source: Source
    label: str
    color: str

    def discover(self) -> list[SessionRef]: ...
    def parse(self, ref: SessionRef, key: str) -> Session | None: ...

    def fingerprint(self, ref: SessionRef) -> tuple[tuple[int, int], ...]: ...


class JsonlAdapter:
    def __init__(self, source: Source, label: str, color: str, root: Path, patterns: tuple[str, ...], subdir: str | None = None) -> None:
        self.source, self.label, self.color, self.root = source, label, color, root
        self.patterns, self.subdir = patterns, subdir

    def discover(self) -> list[SessionRef]:
        base = self.root / self.subdir if self.subdir else self.root
        seen: set[Path] = set()
        result: list[SessionRef] = []
        for pattern in self.patterns:
            try:
                paths = base.glob(pattern)
            except OSError:
                continue
            for path in paths:
                if not path.is_file() or path in seen:
                    continue
                seen.add(path)
                result.append(SessionRef(self.source, path, base))
        return result

    def parse(self, ref: SessionRef, key: str) -> Session | None:
        return parse_jsonl_session(self.source, ref.path, key)

    @staticmethod
    def fingerprint(ref: SessionRef) -> tuple[tuple[int, int], ...]:
        values = []
        for path in ref.related_files:
            try:
                stat = path.stat()
                values.append((stat.st_mtime_ns, stat.st_size))
            except OSError:
                values.append((0, 0))
        return tuple(values)


class OpenCodeAdapter(JsonlAdapter):
    def __init__(self, root: Path) -> None:
        super().__init__("opencode", "OpenCode", "blue", root, ())

    def discover(self) -> list[SessionRef]:
        storage = self.root / "storage" if (self.root / "storage").is_dir() else self.root
        session_dir = storage / "session"
        result: list[SessionRef] = []
        if not session_dir.exists():
            return result
        try:
            paths = session_dir.glob("**/*.json")
        except OSError:
            return result
        for path in paths:
            if not path.is_file():
                continue
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(value, dict) or not value.get("id"):
                continue
            session_id = str(value["id"])
            files = [path]
            for message in (storage / "message" / session_id).glob("*.json"):
                files.append(message)
                message_id = message.stem
                files.extend((storage / "part" / session_id / message_id).glob("*.json"))
            result.append(SessionRef(self.source, path, storage, tuple(files)))
        return result

    def parse(self, ref: SessionRef, key: str) -> Session | None:
        return parse_opencode_session(ref.source, ref.path, key, ref.root)


class DeepSeekAdapter(JsonlAdapter):
    def discover(self) -> list[SessionRef]:
        # A session directory can retain several immutable format generations.
        # Index only the highest one, otherwise one logical session appears
        # several times in the UI.
        grouped: dict[Path, tuple[tuple[int, int], SessionRef]] = {}
        for ref in super().discover():
            generation = 0
            match = re.search(r"\.v(\d+)\.jsonl", ref.path.name)
            if match:
                generation = int(match.group(1))
            score = (generation, int(ref.path.suffix != ".zstd"))
            current = grouped.get(ref.path.parent)
            if current is None or score > current[0]:
                grouped[ref.path.parent] = (score, ref)
        return [item[1] for item in grouped.values()]


class AntigravityCliAdapter(JsonlAdapter):
    def __init__(self, root: Path) -> None:
        super().__init__(
            "antigravity-cli",
            "Antigravity CLI",
            "emerald",
            root,
            ("brain/*/.system_generated/logs/transcript.jsonl",),
        )
        self._metadata: dict[str, tuple[str, str | None]] = {}

    def discover(self) -> list[SessionRef]:
        self._metadata = self._load_metadata()
        refs: list[SessionRef] = []
        for ref in super().discover():
            full_path = ref.path.with_name("transcript_full.jsonl")
            if full_path.is_file():
                # Keep transcript.jsonl as ref.path so session IDs stay stable,
                # while tracking transcript_full.jsonl for fingerprinting and backups.
                refs.append(SessionRef(ref.source, ref.path, ref.root, (ref.path, full_path)))
            else:
                refs.append(ref)
        return refs

    def parse(self, ref: SessionRef, key: str) -> Session | None:
        full_path = ref.path.with_name("transcript_full.jsonl")
        session = parse_jsonl_session(self.source, full_path, key) if full_path.is_file() else None
        if not session:
            session = parse_jsonl_session(self.source, ref.path, key)
        if not session:
            return None
        session.path = str(ref.path)
        conversation_id = ref.path.parents[2].name
        title, cwd = self._metadata.get(conversation_id, ("", None))
        if cwd:
            session.cwd = cwd
            session.project = Path(cwd).name or cwd
        elif session.project in ("logs", ".system_generated"):
            session.project = "Antigravity CLI"
        if title:
            session.title = short(title, 72)
        return session

    def _load_metadata(self) -> dict[str, tuple[str, str | None]]:
        db_path = self.root / "conversation_summaries.db"
        if not db_path.is_file():
            return {}
        metadata: dict[str, tuple[str, str | None]] = {}
        try:
            with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0) as conn:
                rows = conn.execute(
                    "SELECT conversation_id, title, workspace_uris FROM conversation_summaries"
                ).fetchall()
        except (OSError, sqlite3.Error):
            return {}
        for conversation_id, title, workspace_uris in rows:
            cwd = _first_workspace_path(workspace_uris)
            metadata[str(conversation_id)] = (str(title or "").strip(), cwd)
        return metadata


def _first_workspace_path(workspace_uris: str | None) -> str | None:
    if not workspace_uris:
        return None
    try:
        uris = json.loads(workspace_uris)
    except ValueError:
        return None
    if not isinstance(uris, list):
        return None
    for item in uris:
        if not isinstance(item, str):
            continue
        parsed = urlparse(item)
        if parsed.scheme == "file" and parsed.path:
            return unquote(parsed.path)
    return None


def _adapter_roots() -> dict[str, Path]:
    roots = source_roots()
    # Pi has used both ~/.pi/agent/sessions and ~/.pi/sessions over time. The
    # adapter handles both layouts from one configurable root.
    return roots


def adapters() -> dict[Source, AgentAdapter]:
    roots = _adapter_roots()
    return {
        "codex": JsonlAdapter("codex", "Codex", "orange", roots["codex"], ("sessions/**/*.jsonl",)),
        "claude": JsonlAdapter("claude", "Claude Code", "violet", roots["claude"], ("projects/**/*.jsonl",)),
        "pi": JsonlAdapter("pi", "Pi Agent", "teal", roots["pi"], ("agent/sessions/**/*.jsonl", "sessions/**/*.jsonl")),
        "opencode": OpenCodeAdapter(roots["opencode"]),
        "deepseek-harness": DeepSeekAdapter(
            "deepseek-harness", "DeepSeek Harness", "cyan", roots["deepseek-harness"],
            ("session*.jsonl*", "**/session*.jsonl*", "sessions/**/*.jsonl*", "runs/**/*.jsonl*"),
        ),
        "antigravity-cli": AntigravityCliAdapter(roots["antigravity-cli"]),
    }
