"""Import one completed turn with python -m clicodelog.import_hexagon RUN_ID."""

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from .config import HEXAGON_IMPORTS


def _message(run_id, role, text, timestamp):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Missing message text")
    return {
        "uuid": f"{run_id}-{role}",
        "timestamp": timestamp,
        "type": role,
        "message": {"role": role, "content": [{"type": "text", "text": text}]},
    }


def import_run(client, run_id: UUID, root: Path = HEXAGON_IMPORTS):
    run_id = UUID(str(run_id))
    run = client.run(str(run_id))
    if run["id"] != str(run_id) or run["state"] != "completed":
        raise ValueError("Expected the requested, completed run")
    output = run.get("output")
    if not isinstance(output, dict) or output.get("role") != "assistant":
        raise ValueError("Missing assistant reply")

    # Use the existing text-block reader. Never copy the full API response.
    records = [
        _message(run_id, "user", run["input"], run["created_at"]),
        _message(run_id, "assistant", output["text"], run["updated_at"]),
    ]
    folder = root / str(UUID(run["session_id"]))
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = folder / f"{run_id}.jsonl"
    data = "".join(json.dumps(record) + "\n" for record in records).encode()
    # Stage outside the sync tree. Publish without replacing an existing log.
    with TemporaryDirectory(dir=root.parent) as tmp:
        staged = Path(tmp) / "turn"
        staged.touch(mode=0o600)
        staged.write_bytes(data)
        try:
            os.link(staged, target)
        except FileExistsError:
            if target.read_bytes() != data:
                raise ValueError("A different transcript exists for this run") from None
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=UUID)
    args = parser.parse_args()
    try:
        from hexagon import Hexagon, HexagonError
    except ImportError:
        parser.error("Install hexagon-agent-sdk in this Python environment first.")
    try:
        import_run(Hexagon.local(timeout=15), args.run_id)
    except (OSError, RuntimeError, KeyError, TypeError, ValueError, HexagonError):
        parser.error("Check the local connection, completed run and import directory.")
    print("Imported one turn. Restart clicodelog to sync it.")


if __name__ == "__main__":
    main()
