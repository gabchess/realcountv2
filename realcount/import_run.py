"""Copy a legacy run folder (targets.csv + journal.jsonl) into a fresh run folder.

The source is only read. The copy keeps the journal bytes exactly and adds one import line that
records the copied list digest and the mode, because legacy run scripts journal no freeze line.
SQLite state is then built from the copied journal.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import shutil

from .run_policy import Mode
from .run_store import JOURNAL, STOP, TARGETS, JournalError, RunStore, read_journal_lines
from .runner import RunError


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def import_journal(source: Path | str, dest: Path | str, mode: Mode | str = Mode.BLOCK_ONLY) -> dict:
    source, dest, mode = Path(source), Path(dest), Mode(mode)
    if not (source / TARGETS).is_file():
        raise RunError("The source run folder has no targets.csv.")
    if dest.resolve() == source.resolve() or source.resolve() in dest.resolve().parents:
        raise RunError("The destination must be outside the source run folder.")
    source_journal = source / JOURNAL
    try:
        read_journal_lines(source_journal)
    except JournalError as exc:
        raise RunError(str(exc)) from None
    before = {name: _sha(source / name) for name in (TARGETS, JOURNAL, STOP) if (source / name).exists()}
    lines = read_journal_lines(source_journal)
    freezes = [e for _, e in lines if e.get("action") == "freeze"]
    if freezes and (len(freezes) != 1 or freezes[0].get("sha256") != before[TARGETS]):
        raise RunError("The source targets.csv digest does not match its freeze record; the list changed after "
                       "approval. Nothing was imported.")

    if dest.exists():
        if any(dest.iterdir()):
            raise RunError("The destination run folder already exists and is not empty.")
    else:
        try:
            dest.mkdir(mode=0o700)  # exclusive: a concurrent import of the same DEST fails here
        except FileExistsError:
            raise RunError("The destination run folder was just created by another import.") from None
    written: dict[str, str] = {}
    try:
        return _fill(source, dest, mode, before, written)
    except BaseException:
        _discard(dest, written)
        raise


def _discard(dest: Path, written: dict[str, str]) -> None:
    """Remove only the files this attempt wrote and did not change since, so a retry is not refused
    as non-empty and another import's files are never deleted."""
    for name, digest in written.items():
        path = dest / name
        if path.is_file() and _sha(path) == digest:
            path.unlink()
    if dest.is_dir() and not any(dest.iterdir()):
        dest.rmdir()


def _fill(source: Path, dest: Path, mode: Mode, before: dict, written: dict[str, str]) -> dict:
    os.chmod(dest, 0o700)
    for name in (TARGETS, JOURNAL, STOP):
        if (source / name).exists():
            shutil.copyfile(source / name, dest / name)
            os.chmod(dest / name, 0o600)
            written[name] = _sha(dest / name)
    if not (dest / JOURNAL).exists():
        (dest / JOURNAL).touch(mode=0o600)
        written[JOURNAL] = _sha(dest / JOURNAL)
    store = RunStore(dest, default_mode=mode)
    with store.locked():
        store.commit([{"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": "import",
                       "mode": mode.value, "sha256": store.digest(), "count": store.target_count()}])
        stats = {"targets": store.target_count(), "mode": store.mode.value,
                 "journal_lines": store.meta_int("lines")}
    for child in dest.iterdir():
        if child.is_file():
            written[child.name] = _sha(child)
    after = {name: _sha(source / name) for name in before}
    if before != after:
        raise RunError("The source run folder changed while it was being read. Nothing was imported.")
    return {"imported": str(dest.name), **stats}
