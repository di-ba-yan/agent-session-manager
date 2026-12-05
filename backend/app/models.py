from dataclasses import dataclass
# Provider identifiers are intentionally open ended.  A new agent should not
# require a change to the shared session model.
Source = str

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
    firstPromptPreview: str = ""
