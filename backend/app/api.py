from dataclasses import asdict
from datetime import datetime, timezone
from threading import Lock, Thread
from uuid import uuid4
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .backup import stream_file, temporary_archive
from .store import SessionStore
from .utils import extract_match_info, search_tokens, short, strip_markdown

store = SessionStore()
backup_jobs: dict[str, dict[str, Any]] = {}
backup_jobs_lock = Lock()
app = FastAPI(title="Session Manager", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["GET", "POST"], allow_headers=["*"])

def public_session(session: Any, include_messages: bool = False, tokens: list[str] | None = None, starred_ids: set[str] | None = None) -> dict[str, Any]:
    result = asdict(session)
    result.pop("path", None)
    result["starred"] = session.id in starred_ids if starred_ids is not None else False
    if not include_messages:
        result.pop("messages", None)
        result["promptPreview"] = short(strip_markdown(result.get("promptPreview", "")))
        result["firstPromptPreview"] = short(strip_markdown(result.get("firstPromptPreview", "")))
        result["responsePreview"] = short(strip_markdown(result.get("responsePreview", "")))
        if tokens:
            match_preview, match_role, match_count = extract_match_info(session, tokens)
            result["matchPreview"] = match_preview
            result["matchRole"] = match_role
            result["matchCount"] = match_count
    return result

@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "sources": {name: str(path) for name, path in store.roots.items()}}


@app.get("/api/providers")
def providers() -> list[dict[str, Any]]:
    return [
        {"id": source, "name": adapter.label, "color": adapter.color, "enabled": True}
        for source, adapter in store.adapters.items()
    ]

@app.get("/api/sessions")
def sessions(
    q: str = Query("", max_length=200), source: str = Query("all"), project: str = Query("", max_length=160),
    from_date: str = Query("", alias="from", max_length=30), to_date: str = Query("", alias="to", max_length=30),
    sort: str = Query("updated_desc"), starred: bool = Query(False),
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    if source != "all" and source not in store.adapters:
        raise HTTPException(status_code=400, detail="Invalid session source")
    sort = sort if sort in ("updated_desc", "updated_asc", "created_desc", "created_asc", "relevance") else "updated_desc"
    tokens = search_tokens(q)
    items, total = store.list(q, source, project, from_date, to_date, sort, limit, offset, starred_only=starred)
    starred_ids = store.starred_ids()
    return {
        "items": [public_session(item, tokens=tokens, starred_ids=starred_ids) for item in items],
        "total": total,
        "counts": store.counts(q, project, from_date, to_date, starred_only=starred),
        "starredCount": store.starred_count(q, source, project, from_date, to_date),
        "projects": store.top_projects(source, from_date, to_date, limit=30),
        "limit": limit,
        "offset": offset,
    }

@app.get("/api/sessions/{session_id}")
def session_detail(session_id: str) -> dict[str, Any]:
    item = store.get(session_id)
    if not item:
        raise HTTPException(status_code=404, detail="Session not found")
    return public_session(item, include_messages=True, starred_ids=store.starred_ids())


@app.post("/api/sessions/{session_id}/star")
def toggle_session_star(session_id: str, payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    if not store.get(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    desired = payload.get("starred") if isinstance(payload, dict) and isinstance(payload.get("starred"), bool) else None
    is_starred = store.set_starred(session_id, desired)
    return {"id": session_id, "starred": is_starred, "starredCount": store.starred_count()}


@app.post("/api/starred/import")
def import_starred(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    raw_ids = payload.get("ids") if isinstance(payload, dict) else None
    if not isinstance(raw_ids, list):
        raise HTTPException(status_code=400, detail="Expected ids list")
    ids = [str(item) for item in raw_ids if isinstance(item, str)]
    imported = store.import_starred(ids)
    return {"imported": imported, "starredCount": store.starred_count()}


def _run_backup(job_id: str, q: str, source: str, project: str, from_date: str, to_date: str) -> None:
    try:
        with backup_jobs_lock:
            backup_jobs[job_id]["phase"] = "packing"
        files, session_count, session_counts = store.backup_files(q, source, project, from_date, to_date)
        total_bytes = 0
        for _, path, _ in files:
            try:
                total_bytes += path.stat().st_size
            except OSError:
                continue
        with backup_jobs_lock:
            backup_jobs[job_id].update({"total": len(files), "completedBytes": 0, "totalBytes": total_bytes, "currentFile": ""})

        def on_progress(completed: int, total: int, completed_bytes: int, total_bytes: int, current_file: str) -> None:
            with backup_jobs_lock:
                backup_jobs[job_id].update({
                    "completed": completed,
                    "total": total,
                    "completedBytes": completed_bytes,
                    "totalBytes": total_bytes,
                    "currentFile": current_file,
                })

        archive_path, _ = temporary_archive(files, session_count, session_counts, on_progress)
        with backup_jobs_lock:
            backup_jobs[job_id].update({"phase": "ready", "path": archive_path, "completed": len(files), "total": len(files), "completedBytes": total_bytes, "totalBytes": total_bytes, "currentFile": "", "filename": f"session-manager-backup-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.zip"})
    except Exception as error:
        with backup_jobs_lock:
            backup_jobs[job_id].update({"phase": "error", "error": str(error)})


@app.post("/api/backups")
def create_backup(
    q: str = Query("", max_length=200), source: str = Query("all"), project: str = Query("", max_length=160),
    from_date: str = Query("", alias="from", max_length=30), to_date: str = Query("", alias="to", max_length=30),
) -> dict[str, str]:
    if source != "all" and source not in store.adapters:
        raise HTTPException(status_code=400, detail="Invalid session source")
    job_id = uuid4().hex
    with backup_jobs_lock:
        backup_jobs[job_id] = {"phase": "queued", "completed": 0, "total": 0, "completedBytes": 0, "totalBytes": 0, "currentFile": ""}
    Thread(target=_run_backup, args=(job_id, q, source, project, from_date, to_date), daemon=True).start()
    return {"id": job_id}


@app.get("/api/backups/{job_id}")
def backup_status(job_id: str) -> dict[str, Any]:
    with backup_jobs_lock:
        job = backup_jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Backup not found")
        result = {"id": job_id, **{key: value for key, value in job.items() if key != "path"}}
    if result["phase"] == "ready":
        result["downloadUrl"] = f"/api/backups/{job_id}/download"
    return result


@app.get("/api/backups/{job_id}/download")
def download_backup(job_id: str) -> StreamingResponse:
    with backup_jobs_lock:
        job = backup_jobs.get(job_id)
        if not job or job.get("phase") != "ready":
            raise HTTPException(status_code=404, detail="Backup is not ready")
        archive_path = job["path"]
        filename = job["filename"]
    try:
        archive_size = archive_path.stat().st_size
    except OSError as error:
        raise HTTPException(status_code=404, detail="Backup file is unavailable") from error

    def stream_and_forget():
        try:
            yield from stream_file(archive_path)
        finally:
            with backup_jobs_lock:
                backup_jobs.pop(job_id, None)

    return StreamingResponse(stream_and_forget(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{filename}"', "Content-Length": str(archive_size)})


@app.get("/api/backup")
def backup(
    q: str = Query("", max_length=200), source: str = Query("all"), project: str = Query("", max_length=160),
    from_date: str = Query("", alias="from", max_length=30), to_date: str = Query("", alias="to", max_length=30),
) -> StreamingResponse:
    """Download a portable archive of all or currently filtered sessions."""
    if source != "all" and source not in store.adapters:
        raise HTTPException(status_code=400, detail="Invalid session source")
    files, session_count, session_counts = store.backup_files(q, source, project, from_date, to_date)
    archive_path, _ = temporary_archive(files, session_count, session_counts)
    try:
        archive_size = archive_path.stat().st_size
    except OSError:
        archive_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Unable to create backup")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"session-manager-backup-{stamp}.zip"
    return StreamingResponse(
        stream_file(archive_path),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(archive_size),
        },
    )
