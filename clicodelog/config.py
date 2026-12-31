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

# These sources store one message per line under <project>/<session>.jsonl.
PROJECT_LOGS = ("claude-code", "hexagon")
HEXAGON_IMPORTS = APP_DATA_DIR / "imports" / "hexagon"
if HEXAGON_IMPORTS.is_dir() or (DATA_DIR / "hexagon").is_dir():
    SOURCES["hexagon"] = {
        "name": "Hexagon",
        "source_dir": HEXAGON_IMPORTS,
        "data_subdir": "hexagon",
    }
