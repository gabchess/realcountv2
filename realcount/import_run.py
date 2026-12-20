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
    if dest.exists() and any(dest.iterdir()):
        raise RunError("The destination run folder already exists and is not empty.")
    if dest.resolve() == source.resolve() or source.resolve() in dest.resolve().parents:
        raise RunError("The destination must be outside the source run folder.")
    source_journal = source / JOURNAL
    try:
        read_journal_lines(source_journal)
    except JournalError as exc:
        raise RunError(str(exc)) from None
    before = {name: _sha(source / name) for name in (TARGETS, JOURNAL, STOP) if (source / name).exists()}

    existed = dest.exists()
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        return _fill(source, dest, mode, before, source_journal, existed)
    except BaseException:
        _discard(dest, existed)
        raise


def _discard(dest: Path, existed: bool) -> None:
    """Remove what a failed import wrote, so a retry is not refused as non-empty."""
    for child in dest.iterdir():
        if child.is_file():
            child.unlink()
    if not existed:
        dest.rmdir()


def _fill(source: Path, dest: Path, mode: Mode, before: dict, source_journal: Path, existed: bool) -> dict:
    os.chmod(dest, 0o700)
    for name in (TARGETS, JOURNAL, STOP):
        if (source / name).exists():
            shutil.copyfile(source / name, dest / name)
            os.chmod(dest / name, 0o600)
    if not (dest / JOURNAL).exists():
        (dest / JOURNAL).touch(mode=0o600)
    store = RunStore(dest, default_mode=mode)
    with store.locked():
        store.commit([{"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": "import",
                       "mode": mode.value, "sha256": store.digest(), "count": store.target_count()}])
        stats = {"targets": store.target_count(), "mode": store.mode.value,
                 "journal_lines": store.meta_int("lines")}
    after = {name: _sha(source / name) for name in before}
    if before != after:
        raise RunError("The source run folder changed while it was being read. Nothing was imported.")
    return {"imported": str(dest.name), **stats}
