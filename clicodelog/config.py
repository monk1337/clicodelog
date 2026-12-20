import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).parent

APP_DATA_DIR = Path.home() / ".clicodelog"
DATA_DIR = APP_DATA_DIR / "data"
PROJECT_META_FILE = APP_DATA_DIR / "project_meta.json"

SYNC_INTERVAL = 3600  # seconds

SOURCES = {
    "claude-code": {
        "name": "Claude Code",
        "source_dir": Path.home() / ".claude" / "projects",
        "data_subdir": "claude-code",
    },
    "codex": {
        "name": "OpenAI Codex",
        "source_dir": Path.home() / ".codex" / "sessions",
        "data_subdir": "codex",
    },
    "gemini": {
        "name": "Google Gemini",
        "source_dir": Path.home() / ".gemini" / "tmp",
        "data_subdir": "gemini",
    },
}


# Rovo snapshots can include injected workplace context. Only import on request.
_rovo_dir = os.environ.get("CLICODELOG_ROVO_DIR")
if _rovo_dir and Path(_rovo_dir).is_absolute():
    SOURCES["rovo"] = {
        "name": "Rovo CLI",
        "source_dir": Path(_rovo_dir),
        "data_subdir": "rovo",
    }
