import os
from pathlib import Path
from typing import TypedDict

class SourceRoots(TypedDict):
    codex: Path
    claude: Path

def source_roots() -> SourceRoots:
    return {
        "codex": Path(os.getenv("CODEX_HOME", "~/.codex")).expanduser(),
        "claude": Path(os.getenv("CLAUDE_HOME", "~/.claude")).expanduser(),
    }
