"""Project Rovo CLI's mutable session snapshots into local, text-only backups.

The source directory also holds attachments and injected context. Never run the
recursive backup over it. Store one JSON record per session so that even a raw
export only contains the fields used by the conversation viewer.
"""

import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path
from typing import Iterator

from ..storage import has_free_space, write_json

_SESSION_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_METADATA_LIMIT = 256 * 1024
_CONTEXT_LIMIT = 32 * 1024 * 1024


def _read_object(path: Path, limit: int) -> dict:
    """Reject links, non-files, oversized snapshots and writes still in progress."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
        raise ValueError("Invalid snapshot file")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    after = path.lstat()
    if (len(raw) != before.st_size or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ino != after.st_ino):
        raise ValueError("Snapshot changed during sync")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    return obj


def _timestamp(value: object) -> str | None:
    """Only retain ISO timestamps, which the date filters can interpret."""
    if isinstance(value, str) and len(value) <= 40:
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return value
        except ValueError:
            pass
    return None


def _messages(context: dict) -> list[dict]:
    """A user-prompt part may be injected context. Accept only exact typed prompts."""
    prompts = context.get("prompts")
    history = context.get("message_history")
    if not isinstance(prompts, list) or not isinstance(history, list):
        return []
    typed = {p for p in prompts if isinstance(p, str)}
    messages = []
    in_dialog = False
    for index, turn in enumerate(history):
        if not isinstance(turn, dict) or not isinstance(turn.get("parts"), list):
            return []
        kind = turn.get("kind")
        if kind == "request":
            role, wanted = "user", "user-prompt"
            # A tool result continues an existing answer. An unrecognized new
            # prompt, however, must not introduce a new answer by itself.
            if any(isinstance(p, dict) and p.get("part_kind") == wanted for p in turn["parts"]):
                in_dialog = False
        elif kind == "response" and in_dialog:
            role, wanted = "assistant", "text"
        else:
            continue

        texts = []
        stamp = _timestamp(turn.get("timestamp"))
        for part in turn["parts"]:
            if not isinstance(part, dict) or part.get("part_kind") != wanted:
                continue
            text = part.get("content")
            if not isinstance(text, str) or not text.strip():
                continue
            if role == "user" and text not in typed:
                continue
            stamp = stamp or _timestamp(part.get("timestamp"))
            texts.append(text)
        if texts:
            in_dialog = True
            message = {"role": role, "content": "\n\n".join(texts), "uuid": f"rovo-{index}"}
            if stamp:
                message["timestamp"] = stamp
            messages.append(message)
    return messages


def _snapshot(folder: Path) -> dict | None:
    """Match the session and workspace before using either half of a pair."""
    metadata = _read_object(folder / "metadata.json", _METADATA_LIMIT)
    context = _read_object(folder / "session_context.json", _CONTEXT_LIMIT)
    if context.get("id") != folder.name or metadata.get("id", folder.name) != folder.name:
        return None
    cwd = context.get("workspace_path") or metadata.get("workspace_path")
    if (not isinstance(cwd, str) or not Path(cwd).is_absolute()
            or metadata.get("workspace_path", cwd) != cwd
            or any(ord(c) < 32 for c in cwd)):
        return None
    messages = _messages(context)
    return {"cwd": cwd, "messages": messages} if messages else None


def sync_rovo(source: Path, dest: Path, stats: dict) -> None:
    """Atomically refresh changed projections and keep the last good backup."""
    try:
        if source.is_symlink() or dest.is_symlink():
            stats["failed"] += 1
            return
        folders = list(source.iterdir())
    except OSError:
        stats["failed"] += 1
        return
    for folder in folders:
        try:
            if (not _SESSION_ID.fullmatch(folder.name) or folder.is_symlink()
                    or not folder.is_dir()):
                continue
            snapshot = _snapshot(folder)
            if not snapshot:
                stats["skipped"] += 1
                continue
            target = dest / f"{folder.name}.jsonl"
            if target.is_symlink():
                stats["failed"] += 1
                continue
            # Reject malformed Unicode before writing anything that SQLite
            # would refuse to index. write_json uses the ASCII representation.
            snapshot["cwd"].encode()
            for message in snapshot["messages"]:
                message["content"].encode()
            data = json.dumps(snapshot).encode()
            previous = target.stat() if target.is_file() else None
            if previous and previous.st_size == len(data) and target.read_bytes() == data:
                stats["skipped"] += 1
            elif not has_free_space(dest, len(data))[0]:
                stats["skipped_no_space"] += 1
            elif write_json(target, snapshot):
                stats["copied"] += 1
                if not previous:
                    # Keep original session ordering on the initial import.
                    stamp = (folder / "session_context.json").stat().st_mtime_ns
                    os.utime(target, ns=(stamp, stamp))
            else:
                stats["failed"] += 1
        except (OSError, ValueError, RecursionError):
            stats["failed"] += 1


def extract_rovo(entry: dict, *, text_cap: int) -> Iterator[tuple]:
    """Index the messages shown in the viewer, including their jump targets."""
    for msg in entry.get("messages", []):
        yield (msg.get("uuid"), msg.get("role"), "text", msg.get("timestamp"),
               msg.get("content", "")[:text_cap], "", None)


def parse_rovo_conversation(session_file: Path, session_id: str) -> dict:
    """Read the same filtered snapshot used by both indexes."""
    with session_file.open() as f:
        record = json.load(f)
    return {"session_id": session_id, "meta": {"cwd": record["cwd"]},
            "messages": record["messages"]}
