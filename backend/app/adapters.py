from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .config import source_roots
from .models import Session, Source
from .parser import parse_jsonl_session, parse_opencode_session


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
    }
