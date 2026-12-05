import re
from datetime import datetime, time, timezone
from .models import Session

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_+-]*\s*")
_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]+\)")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_HEADING_RE = re.compile(r"(?:^|\s)#{1,6}\s+")
_QUOTE_RE = re.compile(r"(?m)^\s{0,3}>\s?")
_EMPHASIS_RE = re.compile(r"(\*\*|__|\*|_|~~)")


def is_context_boilerplate(content: str) -> bool:
    """Return True for injected agent system/context prompts rather than real user input."""
    stripped = content.lstrip()
    if not stripped:
        return True
    prefixes = (
        "<environment_context>",
        "<permissions instructions>",
        "<collaboration_mode>",
        "<INSTRUCTIONS>",
        "<system-reminder>",
        "<local-command-caveat>",
        "<local-command-stdout>",
        "<command-name>",
        "# AGENTS.md instructions",
        "AGENTS.md instructions",
    )
    return stripped.startswith(prefixes)


def strip_markdown(value: str) -> str:
    """Convert markdown text into clean single-line plain text for list previews."""
    if not value:
        return ""
    text = _LINK_RE.sub(r"\1", value)
    text = _FENCE_RE.sub(" ", text)
    text = text.replace("```", " ")
    text = _INLINE_CODE_RE.sub(r"\1", text)
    text = _HEADING_RE.sub(" ", text)
    text = _QUOTE_RE.sub("", text)
    text = _EMPHASIS_RE.sub("", text)
    return " ".join(text.split())


def search_tokens(query: str) -> list[str]:
    """Split query into unique lowercased search tokens."""
    seen: list[str] = []
    for part in query.casefold().split():
        if part and part not in seen:
            seen.append(part)
    return seen


def _session_header_text(session: Session) -> str:
    return " ".join((session.title, session.project, session.cwd or "", session.promptPreview, session.responsePreview)).casefold()


def session_matches(session: Session, tokens: list[str]) -> bool:
    """Return True when every token appears in the session metadata or messages."""
    if not tokens:
        return True
    header = _session_header_text(session)
    message_texts = [m.content.casefold() for m in session.messages]
    for token in tokens:
        if token in header:
            continue
        if any(token in content for content in message_texts):
            continue
        return False
    return True


def _excerpt_around(text: str, token: str, radius: int = 75) -> str:
    cleaned = strip_markdown(text)
    if not cleaned:
        return ""
    idx = cleaned.casefold().find(token)
    if idx < 0:
        return short(cleaned, radius * 2)
    start = max(0, idx - radius // 2)
    end = min(len(cleaned), idx + len(token) + radius)
    snippet = cleaned[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(cleaned):
        snippet = snippet + "…"
    return snippet


def extract_match_info(session: Session, tokens: list[str]) -> tuple[str | None, str | None, int]:
    """Return (matchPreview, matchRole, matchMessageCount) for a matched session."""
    if not tokens:
        return None, None, 0
    matched_messages = [
        m for m in session.messages
        if not m.content.lstrip().startswith("<environment_context>")
        and any(t in m.content.casefold() for t in tokens)
    ]
    count = len(matched_messages)
    for message in matched_messages:
        lowered = message.content.casefold()
        for token in tokens:
            if token in lowered:
                return _excerpt_around(message.content, token), message.role, count
    # Fallback when the match is only in title/project/cwd
    for text, role in ((session.promptPreview, "user"), (session.responsePreview, "assistant")):
        lowered = text.casefold()
        for token in tokens:
            if token in lowered:
                return _excerpt_around(text, token), role, count
    return None, None, count


def relevance_score(session: Session, tokens: list[str]) -> tuple[int, float]:
    """Rank sessions matching in title/prompt higher, breaking ties by recency."""
    title = session.title.casefold()
    project = session.project.casefold()
    prompt = session.promptPreview.casefold()
    score = 0
    for token in tokens:
        if token in title:
            score += 6
        if token in project:
            score += 4
        if token in prompt:
            score += 3
    score += sum(
        1 for m in session.messages
        if not m.content.lstrip().startswith("<environment_context>")
        and any(t in m.content.casefold() for t in tokens)
    )
    return score, timestamp_value(session.updatedAt)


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
