"""Check the opt-in importer without an SDK or a control plane."""

from unittest.mock import Mock
from uuid import UUID

import pytest
from clicodelog.import_hexagon import import_run
from clicodelog.scan import scan_session

HEXAGON_RUN = {
    "id": "10000000-0000-4000-8000-000000000001",
    "session_id": "20000000-0000-4000-8000-000000000002",
    "state": "completed",
    "input": "When is shipping free?",
    "created_at": "2026-08-01T10:00:00Z",
    "updated_at": "2026-08-01T10:00:01Z",
    "output": {"role": "assistant", "text": "At 500.", "artifacts": ["private-path"]},
    "origin": {"channel": "private-room"},
}


def test_import_same_turn_twice(tmp_path):
    client = Mock()
    client.run.return_value = HEXAGON_RUN
    run_id = UUID(HEXAGON_RUN["id"])
    path = import_run(client, run_id, tmp_path / "imports")
    assert path == import_run(client, run_id, tmp_path / "imports")
    assert len(path.read_text().splitlines()) == 2
    assert "private-" not in path.read_text()
    assert scan_session(path, "hexagon")["summary"] == HEXAGON_RUN["input"]
    client.run.return_value = dict(HEXAGON_RUN, input="changed")
    with pytest.raises(ValueError):
        import_run(client, run_id, tmp_path / "imports")
    assert "changed" not in path.read_text()


@pytest.mark.parametrize(
    "change",
    [
        {"state": "running"},
        {"output": None},
        {"session_id": "../escape"},
        {"id": "other"},
    ],
)
def test_no_partial_import(tmp_path, change):
    client = Mock()
    client.run.return_value = dict(HEXAGON_RUN, **change)
    with pytest.raises(ValueError):
        import_run(client, UUID(HEXAGON_RUN["id"]), tmp_path / "imports")
    assert not list(tmp_path.iterdir())
