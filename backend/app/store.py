from __future__ import annotations

import hashlib
from pathlib import Path
from threading import Lock

from .adapters import AgentAdapter, SessionRef, adapters
from .models import Session, Source
from .utils import boundary_timestamp, relevance_score, search_tokens, session_matches, sort_key, timestamp_value


class SessionStore:
    """Provider-neutral index; adapter files remain the source of truth."""

    def __init__(self, roots: dict[str, Path] | None = None) -> None:
        self.adapters: dict[Source, AgentAdapter] = adapters()
        if roots:
            self.adapters = {source: adapter for source, adapter in self.adapters.items() if source in roots}
            for source, root in roots.items():
                adapter = self.adapters.get(source)
                if adapter is not None and hasattr(adapter, "root"):
                    adapter.root = root  # type: ignore[attr-defined]
        self.roots = {source: getattr(adapter, "root", Path("~").expanduser()) for source, adapter in self.adapters.items()}
        self._sessions: dict[str, Session] = {}
        self._refs: dict[str, SessionRef] = {}
        self._fingerprints: dict[str, tuple[tuple[int, int], ...]] = {}
        self._lock = Lock()
        self.refresh()

    @property
    def sources(self) -> tuple[Source, ...]:
        return tuple(self.adapters)

    def _refs_all(self) -> list[SessionRef]:
        result: list[SessionRef] = []
        for adapter in self.adapters.values():
            try:
                result.extend(adapter.discover())
            except OSError:
                continue
        return result

    @staticmethod
    def _key(source: Source, path: Path) -> str:
        return hashlib.sha1(f"{source}:{path}".encode()).hexdigest()[:16]

    def refresh(self) -> None:
        with self._lock:
            fresh: dict[str, Session] = {}
            fresh_refs: dict[str, SessionRef] = {}
            fingerprints: dict[str, tuple[tuple[int, int], ...]] = {}
            for ref in self._refs_all():
                try:
                    key = self._key(ref.source, ref.path)
                    adapter = self.adapters[ref.source]
                    fingerprint = adapter.fingerprint(ref)
                    fingerprints[key] = fingerprint
                    fresh_refs[key] = ref
                    if self._fingerprints.get(key) == fingerprint and key in self._sessions:
                        fresh[key] = self._sessions[key]
                        continue
                    parsed = adapter.parse(ref, key)
                    if parsed:
                        fresh[key] = parsed
                except (OSError, ValueError, KeyError):
                    continue
            self._sessions, self._refs, self._fingerprints = fresh, fresh_refs, fingerprints

    def list(self, query: str, source: str, project: str, from_date: str, to_date: str, sort: str, limit: int, offset: int) -> tuple[list[Session], int]:
        self.refresh()
        sessions = self._filtered(query, source, project, from_date, to_date)
        tokens = search_tokens(query)
        if sort == "relevance" and tokens:
            sessions.sort(key=lambda item: relevance_score(item, tokens), reverse=True)
        else:
            effective_sort = "updated_desc" if sort == "relevance" else sort
            sessions.sort(key=lambda item: sort_key(item, effective_sort), reverse=effective_sort.endswith("_desc"))
        return sessions[offset:offset + limit], len(sessions)

    def get(self, session_id: str) -> Session | None:
        self.refresh()
        return self._sessions.get(session_id)

    def counts(self, query: str = "", project: str = "", from_date: str = "", to_date: str = "") -> dict[str, int]:
        self.refresh()
        values = self._filtered(query, "all", project, from_date, to_date)
        counts = {"all": len(values)}
        counts.update({source: sum(item.source == source for item in values) for source in self.sources})
        return counts

    def top_projects(self, source: str = "all", from_date: str = "", to_date: str = "", limit: int = 12) -> list[dict[str, object]]:
        """Aggregate most active projects for quick filtering."""
        values = self._filtered("", source, "", from_date, to_date)
        stats: dict[str, tuple[int, float]] = {}
        for item in values:
            name = (item.project or "").strip()
            if not name:
                continue
            count, latest = stats.get(name, (0, 0.0))
            stats[name] = (count + 1, max(latest, timestamp_value(item.updatedAt)))
        ranked = sorted(stats.items(), key=lambda entry: (entry[1][0], entry[1][1]), reverse=True)
        return [{"name": name, "count": count} for name, (count, _) in ranked[:limit]]

    def backup_files(self, query: str = "", source: str = "all", project: str = "", from_date: str = "", to_date: str = "") -> tuple[list[tuple[Source, Path, Path]], int, dict[str, int]]:
        # Reusing the current index avoids reparsing every agent log for a
        # small filtered backup. An unfiltered backup still discovers files
        # directly so malformed or newly created source files are included.
        has_filters = bool(query.strip() or project.strip() or from_date or to_date or source != "all")
        refs = list(self._refs.values()) if has_filters else self._refs_all()
        matched = self._filtered(query, source, project, from_date, to_date)
        if has_filters:
            selected = {Path(item.path) for item in matched}
            refs = [ref for ref in refs if ref.path in selected]
        files: list[tuple[Source, Path, Path]] = []
        for ref in refs:
            for path in ref.related_files:
                files.append((ref.source, path, ref.root))
        session_counts = {"all": len(matched)}
        session_counts.update({item_source: sum(item.source == item_source for item in matched) for item_source in self.sources})
        return files, len(matched), session_counts

    def _filtered(self, query: str, source: str, project: str, from_date: str, to_date: str) -> list[Session]:
        query, project = query.casefold().strip(), project.casefold().strip()
        start, end = boundary_timestamp(from_date, False), boundary_timestamp(to_date, True)
        sessions = list(self._sessions.values())
        if source in self.adapters:
            sessions = [item for item in sessions if item.source == source]
        if project:
            sessions = [item for item in sessions if project in " ".join((item.project, item.cwd or "")).casefold()]
        if start is not None:
            sessions = [item for item in sessions if timestamp_value(item.updatedAt) >= start]
        if end is not None:
            sessions = [item for item in sessions if timestamp_value(item.updatedAt) <= end]
        tokens = search_tokens(query)
        if tokens:
            sessions = [item for item in sessions if session_matches(item, tokens)]
        return sessions
