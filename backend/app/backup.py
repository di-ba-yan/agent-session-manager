from __future__ import annotations

import json
import tempfile
import zipfile
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict

from .models import Source


class BackupFile(TypedDict):
    source: Source
    path: str
    size: int
    modifiedAt: str


class BackupSummary(TypedDict):
    createdAt: str
    sessionCount: int
    sessionCounts: dict[str, int]
    files: list[BackupFile]


def _iso_timestamp(value: float) -> str:
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")


def _archive_path(source: Source, path: Path, root: Path) -> str:
    """Return a stable, platform-independent path inside the archive."""
    relative = path.relative_to(root).as_posix()
    return f"{source}/{relative}"


def write_archive(
    target: Path,
    files: Iterable[tuple[Source, Path, Path]],
    session_count: int,
    session_counts: dict[str, int],
    on_file: Callable[[], None] | None = None,
) -> BackupSummary:
    """Write a versioned backup archive and return its manifest summary.

    ``files`` contains (source, file, source-root) tuples. The source files are
    copied as-is so a future restore can feed them back to the original tools.
    """
    created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    manifest_files: list[BackupFile] = []
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for source, path, root in files:
            try:
                stat = path.stat()
                archive_name = _archive_path(source, path, root)
                archive.write(path, archive_name)
                archived_size = archive.getinfo(archive_name).file_size
            except (OSError, ValueError):
                # A session may disappear while the archive is being created.
                # Skipping it keeps the backup usable and avoids failing all files.
                continue
            manifest_files.append({
                "source": source,
                "path": archive_name,
                "size": archived_size,
                "modifiedAt": _iso_timestamp(stat.st_mtime),
            })
            if on_file:
                on_file()
        summary: BackupSummary = {
            "createdAt": created_at,
            "sessionCount": session_count,
            "sessionCounts": session_counts,
            "files": manifest_files,
        }
        archive.writestr(
            "manifest.json",
            json.dumps({"format": "session-manager-backup", "version": 1, **summary}, ensure_ascii=False, indent=2) + "\n",
        )
    return summary


def temporary_archive(
    files: Iterable[tuple[Source, Path, Path]],
    session_count: int,
    session_counts: dict[str, int],
    on_file: Callable[[], None] | None = None,
) -> tuple[Path, BackupSummary]:
    """Create an archive in a temporary file suitable for HTTP streaming."""
    handle = tempfile.NamedTemporaryFile(prefix="session-manager-", suffix=".zip", delete=False)
    target = Path(handle.name)
    handle.close()
    try:
        summary = write_archive(target, files, session_count, session_counts, on_file)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target, summary


def stream_file(path: Path, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(chunk_size):
                yield chunk
    finally:
        path.unlink(missing_ok=True)
