from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .store import SessionStore

store = SessionStore()
app = FastAPI(title="Session Manager", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["GET"], allow_headers=["*"])

def public_session(session: Any, include_messages: bool = False) -> dict[str, Any]:
    result = asdict(session)
    result.pop("path", None)
    if not include_messages:
        result.pop("messages", None)
    return result

@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "sources": {name: str(path) for name, path in store.roots.items()}}

@app.get("/api/sessions")
def sessions(
    q: str = Query("", max_length=200), source: str = Query("all"), project: str = Query("", max_length=160),
    from_date: str = Query("", alias="from", max_length=30), to_date: str = Query("", alias="to", max_length=30),
    sort: str = Query("updated_desc"), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    sort = sort if sort in ("updated_desc", "updated_asc", "created_desc", "created_asc") else "updated_desc"
    items, total = store.list(q, source, project, from_date, to_date, sort, limit, offset)
    return {"items": [public_session(item) for item in items], "total": total, "counts": store.counts(q, project, from_date, to_date), "limit": limit, "offset": offset}

@app.get("/api/sessions/{session_id}")
def session_detail(session_id: str) -> dict[str, Any]:
    item = store.get(session_id)
    if not item:
        raise HTTPException(status_code=404, detail="Session not found")
    return public_session(item, include_messages=True)
