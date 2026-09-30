from __future__ import annotations

import hashlib
from pathlib import Path
from threading import Lock

from .config import SourceRoots, source_roots
from .models import Session, Source
from .parser import parse_session
from .utils import boundary_timestamp, sort_key, timestamp_value

class SessionStore:
    """File-backed session index. Source JSONL files remain the source of truth."""
    def __init__(self, roots: SourceRoots | None = None) -> None:
        self.roots = roots or source_roots()
        self._sessions: dict[str, Session] = {}
        self._fingerprints: dict[str, tuple[int, int]] = {}
        self._lock = Lock()
        self.refresh()

    def _files(self) -> list[tuple[Source, Path]]:
        result: list[tuple[Source, Path]] = []
        for source, folder in (("codex", self.roots["codex"] / "sessions"), ("claude", self.roots["claude"] / "projects")):
            if not folder.exists():
                continue
            try:
                result.extend((source, path) for path in folder.rglob("*.jsonl") if path.is_file())
            except OSError:
                continue
        return result

    def backup_files(
        self,
        query: str = "",
        source: str = "all",
        project: str = "",
        from_date: str = "",
        to_date: str = "",
    ) -> tuple[list[tuple[Source, Path, Path]], int, dict[str, int]]:
        """Return source files and counts for a backup request.

        With no filters every discovered JSONL file is included, even if a
        malformed record prevents it from appearing in the session index. A
        filtered backup contains the source files of matching indexed sessions.
        """
        self.refresh()
        all_files = self._files()
        matched = self._filtered(query, source, project, from_date, to_date)
        has_filters = bool(query.strip() or project.strip() or from_date or to_date or source != "all")
        if has_filters:
            selected = {Path(item.path) for item in matched}
            all_files = [(item_source, path) for item_source, path in all_files if path in selected]
        roots = {"codex": self.roots["codex"] / "sessions", "claude": self.roots["claude"] / "projects"}
        files = [(item_source, path, roots[item_source]) for item_source, path in all_files]
        session_counts = {
            "all": len(matched),
            "codex": sum(item.source == "codex" for item in matched),
            "claude": sum(item.source == "claude" for item in matched),
        }
        return files, len(matched), session_counts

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
                    parsed = parse_session(source, path, key)
                    if parsed:
                        fresh[key] = parsed
                except (OSError, ValueError):
                    continue
            self._sessions, self._fingerprints = fresh, fingerprints

    def list(self, query: str, source: str, project: str, from_date: str, to_date: str, sort: str, limit: int, offset: int) -> tuple[list[Session], int]:
        self.refresh()
        sessions = self._filtered(query, source, project, from_date, to_date)
        sessions.sort(key=lambda item: sort_key(item, sort), reverse=sort.endswith("_desc"))
        return sessions[offset:offset + limit], len(sessions)

    def get(self, session_id: str) -> Session | None:
        self.refresh()
        return self._sessions.get(session_id)

    def counts(self, query: str = "", project: str = "", from_date: str = "", to_date: str = "") -> dict[str, int]:
        self.refresh()
        values = self._filtered(query, "all", project, from_date, to_date)
        return {"all": len(values), "codex": sum(item.source == "codex" for item in values), "claude": sum(item.source == "claude" for item in values)}

    def _filtered(self, query: str, source: str, project: str, from_date: str, to_date: str) -> list[Session]:
        query, project = query.casefold().strip(), project.casefold().strip()
        start, end = boundary_timestamp(from_date, False), boundary_timestamp(to_date, True)
        sessions = list(self._sessions.values())
        if source in ("codex", "claude"):
            sessions = [item for item in sessions if item.source == source]
        if project:
            sessions = [item for item in sessions if project in " ".join((item.project, item.cwd or "")).casefold()]
        if start is not None:
            sessions = [item for item in sessions if timestamp_value(item.updatedAt) >= start]
        if end is not None:
            sessions = [item for item in sessions if timestamp_value(item.updatedAt) <= end]
        if query:
            sessions = [item for item in sessions if query in " ".join((item.title, item.project, item.cwd or "", item.promptPreview, item.responsePreview)).casefold() or any(query in message.content.casefold() for message in item.messages)]
        return sessions
