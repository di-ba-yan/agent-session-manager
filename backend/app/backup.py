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


ProgressCallback = Callable[[int, int, int, int, str], None]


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
    on_progress: ProgressCallback | None = None,
) -> BackupSummary:
    """Write a versioned backup archive and return its manifest summary.

    ``files`` contains (source, file, source-root) tuples. The source files are
    copied as-is so a future restore can feed them back to the original tools.
    """
    created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    manifest_files: list[BackupFile] = []
    entries: list[tuple[Source, Path, Path, int]] = []
    for source, path, root in files:
        try:
            entries.append((source, path, root, path.stat().st_size))
        except OSError:
            continue

    total_files = len(entries)
    total_bytes = sum(size for _, _, _, size in entries)
    completed_bytes = 0
    # Session logs are already plain text and can be very large. Storing them
    # without CPU-heavy compression keeps backups responsive and progress
    # updates visible while each file is copied.
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as archive:
        for index, (source, path, root, expected_size) in enumerate(entries, start=1):
            try:
                stat = path.stat()
                archive_name = _archive_path(source, path, root)
                copied_bytes = 0
                with path.open("rb") as source_handle, archive.open(archive_name, "w", force_zip64=True) as destination:
                    remaining = expected_size
                    while remaining and (chunk := source_handle.read(min(1024 * 1024, remaining))):
                        destination.write(chunk)
                        copied_bytes += len(chunk)
                        remaining -= len(chunk)
                        if on_progress:
                            on_progress(index - 1, total_files, completed_bytes + copied_bytes, total_bytes, archive_name)
                completed_bytes += copied_bytes
                archived_size = copied_bytes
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
            if on_progress:
                on_progress(index, total_files, completed_bytes, total_bytes, "")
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
    on_progress: ProgressCallback | None = None,
) -> tuple[Path, BackupSummary]:
    """Create an archive in a temporary file suitable for HTTP streaming."""
    handle = tempfile.NamedTemporaryFile(prefix="session-manager-", suffix=".zip", delete=False)
    target = Path(handle.name)
    handle.close()
    try:
        summary = write_archive(target, files, session_count, session_counts, on_progress)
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
