"""Exercise a synthetic paired Rovo snapshot through sync, browsing and search."""

import json
import runpy
import threading

import pytest

from clicodelog import config, conversation, fts, metastore, search_index, sessions, sync
from clicodelog.parsers import rovo
from clicodelog.routes.export import _build_text
from clicodelog.utils import encode_path_id

SID = "32b98e90-4010-4754-a482-b3cda1eb024f"
CWD = "/project/hello world"


def test_rovo_requires_explicit_absolute_directory(monkeypatch, tmp_path):
    """Merely having sessions on disk must not enable the source."""
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / ".rovo" / "sessions"
    root.mkdir(parents=True)
    monkeypatch.delenv("CLICODELOG_ROVO_DIR", raising=False)
    assert "rovo" not in runpy.run_path(config.__file__)["SOURCES"]
    monkeypatch.setenv("CLICODELOG_ROVO_DIR", "relative")
    assert "rovo" not in runpy.run_path(config.__file__)["SOURCES"]
    monkeypatch.setenv("CLICODELOG_ROVO_DIR", str(root))
    assert runpy.run_path(config.__file__)["SOURCES"]["rovo"]["source_dir"] == root


@pytest.fixture
def source(tmp_path, monkeypatch):
    """Keep both source and derived files inside the test directory."""
    root = tmp_path / "sessions"
    folder = root / SID
    folder.mkdir(parents=True)
    for module in (config, conversation, metastore, sessions, sync, fts):
        monkeypatch.setattr(module, "DATA_DIR", tmp_path / "data")
    monkeypatch.setitem(config.SOURCES, "rovo", {
        "name": "Rovo CLI", "source_dir": root, "data_subdir": "rovo"})
    monkeypatch.setattr(fts, "DB_FILE", tmp_path / "fts.db")
    monkeypatch.setattr(fts, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(fts, "_local", threading.local())
    monkeypatch.setattr(metastore, "DB_FILE", tmp_path / "meta.db")
    monkeypatch.setattr(metastore, "_local", threading.local())
    (folder / "metadata.json").write_text(json.dumps({"workspace_path": CWD}))
    (folder / "attachment").write_text("privateattachment")
    _write_context(folder)
    yield folder
    for conn in vars(fts._local).values():
        conn.close()
    if hasattr(metastore._local, "conn"):
        metastore._local.conn.close()


def _write_context(folder, reply="A new printout", **updates):
    """Include fields that would leak through a generic recursive backup."""
    context = {
        "id": SID, "workspace_path": CWD, "prompts": ["Fix tests"],
        "message_history": [
            {"kind": "response", "parts": [{"part_kind": "text", "content": "privatepre"}]},
            {"kind": "request", "parts": [
                {"part_kind": "user-prompt", "content": "privateinjected"},
                {"part_kind": "system-prompt", "content": "privatesystem"},
                {"part_kind": "user-prompt", "content": ["privateattachment"]},
                {"part_kind": "user-prompt", "content": "Fix tests",
                 "timestamp": "2026-09-01T10:00:00Z"}]},
            {"kind": "response", "timestamp": "2026-09-01T10:01:00Z", "parts": [
                {"part_kind": "tool-call", "args": "privateargs"},
                {"part_kind": "thinking", "content": "privatethinking"},
                {"part_kind": "text", "content": {"text": "privateobject"}},
                {"part_kind": "text", "content": reply}]},
            {"kind": "request", "parts": [{"part_kind": "tool-return", "content": "privatetool"}]},
            {"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "privatenext"}]},
            {"kind": "response", "parts": [{"part_kind": "text", "content": "privateanswer"}]},
        ],
    }
    context.update(updates)
    (folder / "session_context.json").write_text(json.dumps(context))


def test_text_export_without_timestamps(source):
    _write_context(source, message_history=[
        {"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "Fix tests"}]},
        {"kind": "response", "parts": [{"part_kind": "text", "content": "All passed"}]},
    ])
    assert sync.sync_data("rovo", silent=True)
    conv = conversation.get_conversation(encode_path_id(CWD), SID, "rovo")
    text, _, _ = _build_text(SID, CWD, conv)
    assert "Fix tests" in text and "All passed" in text
    assert "None" not in text


def test_sync_projects_only_chat_and_reindexes_rewritten_snapshots(source):
    """Full text search and the viewer should agree after growing replacements."""
    assert sync.sync_data("rovo", silent=True)
    path = config.DATA_DIR / "rovo" / f"{SID}.jsonl"
    assert list(path.parent.iterdir()) == [path]
    assert "private" not in path.read_text()
    pid = encode_path_id(CWD)
    row = sessions.get_sessions(pid, "rovo")["sessions"][0]
    assert row["summary"] == "Fix tests"
    assert row["first_timestamp"] == "2026-09-01T10:00:00Z"
    assert row["last_timestamp"] == "2026-09-01T10:01:00Z"
    assert conversation.find_session_path("wrong", SID, "rovo") is None
    conv = conversation.get_conversation(pid, SID, "rovo")
    assert [m["content"] for m in conv["messages"]] == ["Fix tests", "A new printout"]
    assert conv["meta"]["cwd"] == CWD
    assert fts.build_index("rovo")["state"] == "ready"
    hit = fts.search_content("printout", "rovo")[0]["matches"][0]
    assert hit["uuid"] == conv["messages"][1]["uuid"]
    assert not fts.search_content("private", "rovo")

    before = path.stat().st_mtime_ns
    assert sync.sync_data("rovo", silent=True)
    assert path.stat().st_mtime_ns == before
    _write_context(source, "Replacement with a longer answer")
    assert sync.sync_data("rovo", silent=True)
    assert fts.build_index("rovo")["state"] == "ready"
    assert not fts.search_content("printout", "rovo")
    assert fts.search_content("Replacement", "rovo")[0]["match_count"] == 1
    assert conversation.get_conversation(pid, SID, "rovo", limit=1, tail=True)[
        "messages"][0]["content"] == "Replacement with a longer answer"


@pytest.mark.parametrize("problem", ["broken", "missing", "id", "cwd", "metadata-id",
                                     "untyped", "linked", "large", "nonfile", "no-space",
                                     "write-failure", "invalid-unicode", "malformed-history"])
def test_invalid_pair_preserves_previous_backup(source, problem, monkeypatch):
    """A missing or partially written snapshot must not erase history."""
    assert sync.sync_data("rovo", silent=True)
    path = config.DATA_DIR / "rovo" / f"{SID}.jsonl"
    previous = path.read_bytes()
    meta = source / "metadata.json"
    ctx = source / "session_context.json"
    _write_context(source, "changed")
    if problem == "broken":
        ctx.write_text('{"id":')
    elif problem == "missing":
        meta.unlink()
    elif problem == "id":
        _write_context(source, "changed", id="wrong")
    elif problem == "cwd":
        _write_context(source, "changed", workspace_path="/other")
    elif problem == "metadata-id":
        meta.write_text('{"id":"other"}')
    elif problem == "untyped":
        _write_context(source, "changed", prompts=[])
    elif problem == "linked":
        ctx.symlink_to(ctx.rename(source / "elsewhere"))
    elif problem == "large":
        monkeypatch.setattr(rovo, "_CONTEXT_LIMIT", 100)
    elif problem == "nonfile":
        meta.unlink()
        meta.mkdir()
    elif problem == "no-space":
        monkeypatch.setattr(rovo, "has_free_space", lambda *_: (False, 0))
    elif problem == "write-failure":
        monkeypatch.setattr(rovo, "write_json", lambda *_: False)
    elif problem == "invalid-unicode":
        _write_context(source, "\ud800")
    elif problem == "malformed-history":
        _write_context(source, message_history=[None])
    assert sync.sync_data("rovo", silent=True)
    assert path.read_bytes() == previous
    assert search_index.count("rovo") == 1


def test_rovo_ignores_linked_session_and_keeps_history_after_removal(source):
    """A real session is readable before indexing and after Rovo prunes it."""
    elsewhere = source.rename(source.parent.parent / SID)
    source.symlink_to(elsewhere, target_is_directory=True)
    assert sync.sync_data("rovo", silent=True)
    assert not (config.DATA_DIR / "rovo").exists()
    source.unlink()
    elsewhere.rename(source)
    assert sync.sync_data("rovo", silent=True, refresh=False)
    pid = encode_path_id(CWD)
    assert sessions.get_sessions(pid, "rovo")["total"] == 1
    assert conversation.get_conversation(pid, SID, "rovo")["total_messages"] == 2
    source.rename(elsewhere)
    assert sync.sync_data("rovo", silent=True)
    assert search_index.count("rovo") == 1
