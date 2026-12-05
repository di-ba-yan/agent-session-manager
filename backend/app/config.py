import os
from pathlib import Path


def _path(name: str, default: str) -> Path:
    return Path(os.getenv(name, default)).expanduser()


def source_roots() -> dict[str, Path]:
    """Return configurable roots without making the rest of the app source aware."""
    opencode_default = Path(os.getenv("XDG_DATA_HOME", "~/.local/share")).expanduser() / "opencode"
    return {
        "codex": _path("CODEX_HOME", "~/.codex"),
        "claude": _path("CLAUDE_HOME", "~/.claude"),
        "pi": _path("PI_HOME", "~/.pi"),
        "opencode": Path(os.getenv("OPENCODE_HOME", str(opencode_default))).expanduser(),
        "deepseek-harness": Path(os.getenv("DEEPSEEK_HARNESS_HOME", os.getenv("DSH_HOME", "~/.dsh"))).expanduser(),
        "antigravity-cli": _path("ANTIGRAVITY_CLI_HOME", "~/.gemini/antigravity-cli"),
    }
