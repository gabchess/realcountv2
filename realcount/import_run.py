"""Copy a legacy run folder (targets.csv + journal.jsonl) into a fresh run folder.

The source is only read. The copy keeps the journal bytes exactly and adds one import line that
records the copied list digest and the mode, because legacy run scripts journal no freeze line.
SQLite state is then built from the copied journal.

The copy is built in a private staging folder beside DEST and moved to DEST only when complete, so
a failed import leaves nothing behind and never touches another import's files.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

from .run_policy import Mode
from .run_store import JOURNAL, STOP, TARGETS, JournalError, RunStore, read_journal_lines
from .runner import RunError


def _snapshot(folder: Path) -> dict[str, str | None]:
    """Digest of each run artifact, or None when it is absent, so a new STOP file is noticed too."""
    return {name: _sha(folder / name) if (folder / name).exists() else None for name in (TARGETS, JOURNAL, STOP)}


def _check_sequences(targets: Path) -> None:
    """Sequence numbers must be canonical positive integers ("3", not "03" or " 3"), each used once,
    so raw-text lookups elsewhere match the planner's integer keys. Gaps are allowed."""
    import csv
    try:
        with open(targets, newline="", encoding="utf-8") as handle:
            seqs = [row.get("seq") or "" for row in csv.DictReader(handle)]
    except (UnicodeDecodeError, csv.Error):
        return  # unreadable lists are refused after staging
    ok = all(q.isascii() and q.isdigit() and int(q) >= 1 and q == str(int(q)) for q in seqs)
    if not ok or len(set(seqs)) != len(seqs):
        raise RunError("The source targets.csv sequence numbers must be distinct canonical positive integers "
                       "(no padding or spaces). Nothing was imported.")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_approval(lines: list[tuple[int, dict]], digest: str) -> None:
    """A source that records an approval (freeze or earlier import) must still match that digest."""
    approvals = [e for _, e in lines if e.get("action") in ("freeze", "import")]
    if not approvals:
        return
    freezes = [e for e in approvals if e.get("action") == "freeze"]
    if len(freezes) > 1 or any(e.get("sha256") != digest for e in approvals):
        raise RunError("The source targets.csv digest does not match its approval record; the list changed "
                       "after approval. Nothing was imported.")


def import_journal(source: Path | str, dest: Path | str, mode: Mode | str = Mode.BLOCK_ONLY) -> dict:
    source, dest, mode = Path(source), Path(dest), Mode(mode)
    if not (source / TARGETS).is_file():
        raise RunError("The source run folder has no targets.csv.")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise RunError("The destination run folder already exists and is not empty.")
    if dest.resolve() == source.resolve() or source.resolve() in dest.resolve().parents:
        raise RunError("The destination must be outside the source run folder.")
    source_journal = source / JOURNAL
    try:
        lines = read_journal_lines(source_journal)
    except JournalError as exc:
        raise RunError(str(exc)) from None
    before = _snapshot(source)
    _check_approval(lines, before[TARGETS])
    _check_sequences(source / TARGETS)

    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{dest.name}.import-", dir=dest.parent))
    try:
        stats = _fill(source, staging, mode)
        if stats.pop("unreadable"):
            raise RunError("The source targets.csv is not a readable target list. Nothing was imported.")
        after = _snapshot(source)
        if before != after:
            raise RunError("The source run folder changed while it was being read. Nothing was imported.")
        if dest.exists():
            try:
                dest.rmdir()  # only an empty directory is removed
            except OSError:
                raise RunError("The destination run folder is no longer empty. Nothing was imported.") from None
        try:
            os.rename(staging, dest)  # fails if DEST appeared meanwhile on platforms that refuse it
        except OSError:
            if dest.exists() and any(dest.iterdir()):
                raise RunError("The destination run folder was just created by another import.") from None
            raise
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return {"imported": str(dest.name), **stats}


def _fill(source: Path, staging: Path, mode: Mode) -> dict:
    os.chmod(staging, 0o700)
    for name in (TARGETS, JOURNAL, STOP):
        if (source / name).exists():
            shutil.copyfile(source / name, staging / name)
            os.chmod(staging / name, 0o600)
    if not (staging / JOURNAL).exists():
        (staging / JOURNAL).touch(mode=0o600)
    store = RunStore(staging, default_mode=mode)
    with store.locked():
        store.commit([{"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": "import",
                       "mode": mode.value, "sha256": store.digest(), "count": store.target_count()}])
        return {"targets": store.target_count(), "mode": store.mode.value,
                "journal_lines": store.meta_int("lines"), "unreadable": store.meta("targets_unreadable") == "1"}
