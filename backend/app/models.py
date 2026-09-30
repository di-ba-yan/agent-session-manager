from dataclasses import dataclass
from typing import Literal

Source = Literal["codex", "claude"]

@dataclass(slots=True)
class Message:
    id: str
    role: str
    content: str
    timestamp: str | None

@dataclass(slots=True)
class Session:
    id: str
    source: Source
    title: str
    project: str
    cwd: str | None
    startedAt: str | None
    updatedAt: str | None
    messageCount: int
    promptPreview: str
    preview: str
    responsePreview: str
    path: str
    messages: list[Message]
