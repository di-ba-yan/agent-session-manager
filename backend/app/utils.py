from datetime import datetime, time, timezone
from .models import Session

def utc_iso(value: float | None) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")

def short(value: str, size: int = 180) -> str:
    value = " ".join(value.split())
    return value if len(value) <= size else value[: size - 1].rstrip() + "…"

def timestamp_value(value: str | None) -> float:
    if not value:
        return 0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0

def boundary_timestamp(value: str, end: bool) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        if len(value) == 10:
            parsed = datetime.combine(parsed.date(), time.max if end else time.min, tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return None

def sort_key(item: Session, sort: str) -> float:
    value = item.startedAt if sort.startswith("created") else item.updatedAt
    return timestamp_value(value)
