from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from pathlib import Path
from threading import Lock

from .adapters import AgentAdapter, SessionRef, adapters
from .config import index_db_path
from .index_db import SessionIndexDB
from .models import Session, Source
from .utils import boundary_timestamp, is_context_boilerplate, relevance_score, search_tokens, session_matches, short, sort_key, timestamp_value

REFRESH_TTL_SECONDS = 2.5


class SessionStore:
    """Provider-neutral index backed by SQLite FTS5 cache; adapter files remain the source of truth."""

    def __init__(self, roots: dict[str, Path] | None = None, db_path: Path | str | None = None) -> None:
        self.adapters: dict[Source, AgentAdapter] = adapters()
        if roots:
            self.adapters = {source: adapter for source, adapter in self.adapters.items() if source in roots}
            for source, root in roots.items():
                adapter = self.adapters.get(source)
                if adapter is not None and hasattr(adapter, "root"):
                    adapter.root = root  # type: ignore[attr-defined]
        self.roots = {source: getattr(adapter, "root", Path("~").expanduser()) for source, adapter in self.adapters.items()}
        effective_db: Path | str = db_path if db_path is not None else (":memory:" if roots is not None else index_db_path())
        self._db = SessionIndexDB(effective_db)
        self._sessions, self._fingerprints = self._db.load_metadata()
        self._refs: dict[str, SessionRef] = {}
        self._lock = Lock()
        self._last_refresh = 0.0
        self.refresh(force=True)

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

    @staticmethod
    def _strip_messages(session: Session) -> Session:
        return replace(session, messages=[])

    def refresh(self, force: bool = False) -> None:
        with self._lock:
            now = time.monotonic()
            if not force and (now - self._last_refresh) < REFRESH_TTL_SECONDS:
                return
            fresh: dict[str, Session] = {}
            fresh_refs: dict[str, SessionRef] = {}
            fingerprints: dict[str, tuple[tuple[int, int], ...]] = {}
            to_upsert: list[tuple[Session, tuple[tuple[int, int], ...]]] = []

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
                        to_upsert.append((parsed, fingerprint))
                        fresh[key] = self._strip_messages(parsed)
                except (OSError, ValueError, KeyError):
                    continue

            removed_ids = set(self._sessions) - set(fresh)
            if to_upsert:
                self._db.upsert_sessions(to_upsert)
            if removed_ids:
                self._db.delete_sessions(removed_ids)

            self._sessions, self._refs, self._fingerprints = fresh, fresh_refs, fingerprints
            self._last_refresh = time.monotonic()

    def _hydrate_messages(self, sessions: list[Session]) -> list[Session]:
        missing_ids = [item.id for item in sessions if not item.messages and item.messageCount > 0]
        if not missing_ids:
            return sessions
        loaded = self._db.load_messages_batch(missing_ids)
        return [replace(item, messages=loaded[item.id]) if item.id in loaded else item for item in sessions]

    def _ensure_first_prompts(self, page: list[Session]) -> list[Session]:
        missing = [item for item in page if (not item.firstPromptPreview or is_context_boilerplate(item.firstPromptPreview)) and item.messageCount > 0]
        if not missing:
            return page
        loaded = self._db.load_messages_batch(item.id for item in missing if not item.messages)
        updates: dict[str, str] = {}
        result: list[Session] = []
        for item in page:
            if (not item.firstPromptPreview or is_context_boilerplate(item.firstPromptPreview)) and item.messageCount > 0:
                msgs = item.messages or loaded.get(item.id, [])
                first = next(
                    (short(m.content) for m in msgs if m.role == "user" and not is_context_boilerplate(m.content)),
                    "",
                )
                if not first and not is_context_boilerplate(item.promptPreview):
                    first = item.promptPreview
                if first != item.firstPromptPreview:
                    updates[item.id] = first
                    if item.id in self._sessions:
                        self._sessions[item.id] = replace(self._sessions[item.id], firstPromptPreview=first)
                    item = replace(item, firstPromptPreview=first)
            result.append(item)
        if updates:
            self._db.update_first_prompts(updates)
        return result

    def list(self, query: str, source: str, project: str, from_date: str, to_date: str, sort: str, limit: int, offset: int, starred_only: bool = False) -> tuple[list[Session], int]:
        self.refresh()
        sessions = self._filtered(query, source, project, from_date, to_date, starred_only=starred_only)
        tokens = search_tokens(query)
        if sort == "relevance" and tokens:
            sessions = self._hydrate_messages(sessions)
            sessions.sort(key=lambda item: relevance_score(item, tokens), reverse=True)
            page = sessions[offset:offset + limit]
        else:
            effective_sort = "updated_desc" if sort == "relevance" else sort
            sessions.sort(key=lambda item: sort_key(item, effective_sort), reverse=effective_sort.endswith("_desc"))
            page = sessions[offset:offset + limit]
            if tokens:
                page = self._hydrate_messages(page)
        return self._ensure_first_prompts(page), len(sessions)

    def get(self, session_id: str) -> Session | None:
        self.refresh()
        item = self._sessions.get(session_id)
        if not item:
            return None
        if not item.messages and item.messageCount > 0:
            return replace(item, messages=self._db.load_messages(session_id))
        return item

    def starred_ids(self) -> set[str]:
        return self._db.starred_ids()

    def set_starred(self, session_id: str, starred: bool | None = None) -> bool:
        if starred is None:
            current = session_id in self._db.starred_ids()
            starred = not current
        return self._db.set_starred(session_id, starred)

    def import_starred(self, session_ids: list[str]) -> int:
        valid = [sid for sid in session_ids if sid in self._sessions]
        return self._db.import_starred(valid)

    def counts(self, query: str = "", project: str = "", from_date: str = "", to_date: str = "", starred_only: bool = False) -> dict[str, int]:
        self.refresh()
        values = self._filtered(query, "all", project, from_date, to_date, starred_only=starred_only)
        counts = {"all": len(values)}
        counts.update({source: sum(item.source == source for item in values) for source in self.sources})
        return counts

    def starred_count(self, query: str = "", source: str = "all", project: str = "", from_date: str = "", to_date: str = "") -> int:
        starred = self._db.starred_ids()
        if not starred:
            return 0
        if not (query.strip() or project.strip() or from_date or to_date or source != "all"):
            return sum(1 for sid in starred if sid in self._sessions)
        return len(self._filtered(query, source, project, from_date, to_date, starred_only=True))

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

    def _filtered(self, query: str, source: str, project: str, from_date: str, to_date: str, starred_only: bool = False) -> list[Session]:
        project_q = project.casefold().strip()
        start, end = boundary_timestamp(from_date, False), boundary_timestamp(to_date, True)
        sessions = list(self._sessions.values())
        if starred_only:
            starred = self._db.starred_ids()
            sessions = [item for item in sessions if item.id in starred]
        if source in self.adapters:
            sessions = [item for item in sessions if item.source == source]
        if project_q:
            sessions = [item for item in sessions if project_q in " ".join((item.project, item.cwd or "")).casefold()]
        if start is not None:
            sessions = [item for item in sessions if timestamp_value(item.updatedAt) >= start]
        if end is not None:
            sessions = [item for item in sessions if timestamp_value(item.updatedAt) <= end]

        tokens = search_tokens(query)
        if tokens:
            candidate_ids = self._db.fts_candidate_ids(tokens)
            sessions = [item for item in sessions if item.id in candidate_ids]
            # Exact verification on the narrowed candidate set preserves exact token semantics.
            hydrated = self._hydrate_messages(sessions)
            sessions = [self._strip_messages(item) for item in hydrated if session_matches(item, tokens)]
        return sessions
