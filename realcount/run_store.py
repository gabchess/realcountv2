"""Locked, O(1) state for a journaled run.

journal.jsonl stays the append-only audit log, in its existing line format. state.sqlite holds
only state derived from it: the frozen targets, one row per target updated in place, and meta
counters, so next, record and stats read a constant number of rows however long the journal is.

Every mutation runs under the run folder's lock (the OwnerFiles fcntl.flock primitive) and writes
its journal line and its SQLite change in one critical section. The journal line is appended
first; if SQLite then fails, the new journal tail is cut back, so neither side keeps a change the
other lost. If the process dies between the two, the SQLite commit never happened and the next
open replays the journal.

Files (0600): targets.csv, journal.jsonl, STOP, state.sqlite (+ -wal, -shm), .run.lock, .run-sync.
"""
from __future__ import annotations

from contextlib import contextmanager
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Callable, Mapping

from .live_budget import OwnerFiles, _safe
from .run_policy import Mode, is_rate_limited
from .x_api import LiveError

TARGETS, JOURNAL, STOP = "targets.csv", "journal.jsonl", "STOP"
STATE, LOCK, SYNC = "state.sqlite", ".run.lock", ".run-sync"
SCHEMA_VERSION = "1"
PENDING_FOLLOWUP_INDEX = ("CREATE INDEX IF NOT EXISTS pending_followup ON target_state (seq) "
                         "WHERE block_status = 'OK' AND COALESCE(followup_status, '') <> 'OK'")
TARGET_FIELDS = ("seq", "id", "username")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS targets (
  seq INTEGER PRIMARY KEY, id TEXT NOT NULL, username TEXT NOT NULL, guards TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS target_state (
  seq INTEGER PRIMARY KEY,
  block_status TEXT,          -- last block (or unfollow) status: OK | FAIL | NULL
  block_retry INTEGER NOT NULL DEFAULT 0,  -- the last block FAIL was a rate limit or same-cell skip
  followup_status TEXT,       -- last unblock status
  attempts INTEGER NOT NULL DEFAULT 0,
  unblock_fails INTEGER NOT NULL DEFAULT 0,
  last_at TEXT,
  pending_action TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class JournalError(Exception):
    """The journal cannot be replayed as written (torn or corrupt line). Nothing was changed."""


class RunLock(OwnerFiles):
    """The OwnerFiles lock, pointed at one run folder: <run_dir>/.run.lock."""

    def __init__(self, run_dir: Path):
        self.directory = Path(run_dir)
        self.store = self.directory / TARGETS
        self.lock = self.directory / LOCK
        self.money = self.directory / STATE

    def check(self):
        """OwnerFiles checks, plus the run files this store reads and writes."""
        super().check()
        for name in (JOURNAL, STOP, SYNC):
            path = self.directory / name
            _safe(path)
            if path.exists() and not path.is_file():
                raise LiveError("Expected a regular run file.")

    @contextmanager
    def locked(self, blocking: bool = False):
        try:
            with (self._blocking_lock() if blocking else super().locked()):
                yield
        except LiveError as exc:
            if "holds this owner's lock" in str(exc):
                raise LiveError("lock held: another process is using this run folder") from None
            raise

    @contextmanager
    def _blocking_lock(self):
        """Same checks as OwnerFiles.locked(), but waits for the holder instead of refusing."""
        self.check()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.check()
        with self.lock.open("a+b") as handle:
            os.chmod(self.lock, 0o600)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            if os.name == "nt":
                import msvcrt
                import time
                while True:
                    handle.seek(0)  # lock the same byte as OwnerFiles.locked()
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError:
                        time.sleep(0.05)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            self.check()
            try:
                yield
            finally:
                if os.name == "nt":
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def journal_response(response: str, limit: int) -> str:
    """The stored response text, at most limit characters.

    Replay classifies the stored text, so when truncation would change that classification, the
    deciding marker is kept at the end: a same-cell skip stays a skip, a refusal stays a refusal,
    and a rate limit stays retryable."""
    from .run_policy import HARD_STOP_MARKERS, RATE_LIMIT_MARKERS, Outcome, classify
    text = str(response)
    if len(text) <= limit:
        return text
    head = text[:limit]
    full, kept = classify(text, ok=False), classify(head, ok=False)
    if full is kept or full not in (Outcome.SKIPPED_IN_CELL, Outcome.HARD_STOP, Outcome.RATE_LIMIT_15M,
                                    Outcome.DAILY_CAP):
        return head
    low = text.lower()
    if full is Outcome.SKIPPED_IN_CELL:
        marker = " skipped already returned a rate-limit error earlier in this cell"
    elif full is Outcome.HARD_STOP:
        marker = " " + next(m for m in HARD_STOP_MARKERS if m in low)
    else:
        marker = " " + next((m for m in RATE_LIMIT_MARKERS if m in low), "429")
    return head[:limit - len(marker)] + marker


def private_write(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, 0o600)


def read_journal_lines(path: Path) -> list[tuple[int, dict]]:
    """Parse the journal. Returns (end byte offset, entry) per line; refuses torn or corrupt lines."""
    if not path.exists():
        return []
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise JournalError("The last journal line is torn (no final newline). Repair it before continuing.")
    out, offset = [], 0
    for number, raw in enumerate(data.splitlines(keepends=True), 1):
        offset += len(raw)
        if not raw.strip():
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            raise JournalError(f"Journal line {number} is not valid JSON. Repair it before continuing.") from None
        if not isinstance(entry, dict):
            raise JournalError(f"Journal line {number} is not a JSON object. Repair it before continuing.")
        out.append((offset, entry))
    return out


class RunStore:
    def __init__(self, run_dir: Path | str, *, serialize: Callable[[Mapping], str] | None = None,
                 default_mode: Mode = Mode.SOFT_BLOCK):
        self.dir = Path(run_dir)
        self.lock = RunLock(self.dir)
        self.serialize = serialize or (lambda e: json.dumps(e, sort_keys=True))
        self.default_mode = Mode(default_mode)
        self.db: sqlite3.Connection | None = None
        self.depth = 0
        self.fault: Callable[[str], None] | None = None  # test hook: called at named points

    # paths and locking ------------------------------------------------------
    def path(self, name: str) -> Path:
        return self.dir / name

    @contextmanager
    def lock_only(self):
        """Hold the run lock without opening or replaying derived state. Reuses the lock if this store holds it."""
        if self.depth:
            yield
            return
        with self.lock.locked(blocking=True):
            yield

    @contextmanager
    def locked(self):
        """Hold the run lock. Nested calls in the same store reuse the outer lock."""
        if self.depth:
            self.depth += 1
            try:
                yield
            finally:
                self.depth -= 1
            return
        with self.lock.locked():
            self.depth = 1
            try:
                self._open()
                yield
            finally:
                self.depth = 0
                if self.db is not None:
                    self.db.close()
                    self.db = None

    def _open(self) -> None:
        fresh = not self.path(STATE).exists()
        self.db = sqlite3.connect(self.path(STATE), isolation_level=None)
        os.chmod(self.path(STATE), 0o600)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(_SCHEMA)
        self.db.execute(PENDING_FOLLOWUP_INDEX)
        if fresh or self._meta("schema") != SCHEMA_VERSION or self._stale():
            self._rebuild_locked()

    def _stale(self) -> bool:
        journal = self.path(JOURNAL)
        size = journal.stat().st_size if journal.exists() else 0
        sync = self.path(SYNC)
        synced = sync.read_text().strip() if sync.exists() else None
        if self._meta("journal_bytes") != str(size) or synced != str(size):
            return True
        # The cached targets must come from the targets.csv that is on disk now.
        targets = self.path(TARGETS)
        digest = self.digest() if targets.exists() else None
        return self._meta("targets_sha256") != digest

    # meta -------------------------------------------------------------------
    def _meta(self, key: str, default: str | None = None) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def meta(self, key: str, default: str | None = None) -> str | None:
        return self._meta(key, default)

    def meta_int(self, key: str, default: int = 0) -> int:
        value = self._meta(key)
        return int(value) if value not in (None, "") else default

    def set_meta(self, key: str, value) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, "" if value is None else str(value)))

    def add_meta(self, key: str, delta: int) -> None:
        self.set_meta(key, self.meta_int(key) + delta)

    @property
    def mode(self) -> Mode:
        """The recorded mode. A frozen run without a mode line predates modes and is soft_block."""
        stored = self._meta("mode")
        if stored:
            return Mode(stored)
        if self.meta_int("freeze_count"):
            return Mode.SOFT_BLOCK
        return self.default_mode

    # targets ----------------------------------------------------------------
    def target_count(self) -> int:
        return self.meta_int("targets")

    def max_seq(self) -> int:
        """Highest seq in the list; equals the count unless an imported list has gaps."""
        return self.meta_int("max_seq", self.target_count())

    def target(self, seq) -> dict | None:
        try:
            seq = int(seq)
        except (TypeError, ValueError):
            return None
        row = self.db.execute("SELECT seq, id, username FROM targets WHERE seq=?", (seq,)).fetchone()
        return {"seq": str(row[0]), "id": row[1], "username": row[2]} if row else None

    def state(self, seq) -> dict:
        row = self.db.execute(
            "SELECT block_status, block_retry, followup_status, attempts, unblock_fails, last_at, pending_action "
            "FROM target_state WHERE seq=?", (int(seq),)).fetchone()
        keys = ("block_status", "block_retry", "followup_status", "attempts", "unblock_fails", "last_at",
                "pending_action")
        return dict(zip(keys, row)) if row else dict.fromkeys(keys)

    def targets(self) -> list[dict]:
        path = self.path(TARGETS)
        if not path.exists():
            return []
        with open(path, newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def digest(self) -> str:
        return hashlib.sha256(self.path(TARGETS).read_bytes()).hexdigest()

    def journal(self) -> list[dict]:
        return [entry for _, entry in read_journal_lines(self.path(JOURNAL))]

    # replay -----------------------------------------------------------------
    def rebuild(self) -> None:
        """Replay journal.jsonl into SQLite from scratch."""
        with self.locked():
            self._rebuild_locked()

    def _rebuild_locked(self) -> None:
        lines = read_journal_lines(self.path(JOURNAL))
        db = self.db
        own = not db.in_transaction
        if own:
            db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("DELETE FROM targets")
            db.execute("DELETE FROM target_state")
            db.execute("DELETE FROM meta")
            self.set_meta("schema", SCHEMA_VERSION)
            self._load_targets()
            offset = 0
            for offset, entry in lines:
                self._apply(entry)
            size = self.path(JOURNAL).stat().st_size if self.path(JOURNAL).exists() else 0
            self.set_meta("journal_bytes", size)
            if own:
                db.execute("COMMIT")
        except BaseException:
            if own:
                db.execute("ROLLBACK")
            raise
        if own:
            self._mark_synced(size)

    def _load_targets(self) -> None:
        self.db.execute("DELETE FROM meta WHERE key='targets_unreadable'")
        rows = []
        try:
            loaded = self.targets()
            for t in loaded:
                guards = {k: v for k, v in t.items() if k not in TARGET_FIELDS}
                rows.append((int(t["seq"]), t.get("id", ""), t.get("username", ""),
                             json.dumps(guards, sort_keys=True)))
        except (ValueError, csv.Error, KeyError, TypeError):
            # An unreadable list loads as empty and is flagged, so no caller mistakes it for a finished run.
            rows = []
            self.set_meta("targets_unreadable", "1")
        self.db.executemany("INSERT INTO targets VALUES (?,?,?,?)", rows)
        self.db.executemany("INSERT INTO target_state (seq) VALUES (?)", [(r[0],) for r in rows])
        self.set_meta("targets", len(rows))
        self.set_meta("max_seq", max((r[0] for r in rows), default=0))
        targets = self.path(TARGETS)
        self.set_meta("targets_sha256", self.digest() if targets.exists() else None)
        self.set_meta("next_block", 1 if rows else 0)
        self.set_meta("next_followup", 1 if rows else 0)

    def _mark_synced(self, size: int) -> None:
        private_write(self.path(SYNC), f"{size}\n")

    # applying entries -------------------------------------------------------
    def _apply(self, e: Mapping) -> None:
        action = e.get("action")
        self.add_meta("lines", 1)
        if "at" in e:
            self.set_meta("last_at", e["at"])
        if action == "freeze":
            self.add_meta("freeze_count", 1)
            self.set_meta("frozen_sha256", e.get("sha256"))
            if e.get("mode"):
                self.set_meta("mode", e["mode"])
            return
        if action == "mode":
            self.set_meta("mode", e.get("mode"))
            return
        if action == "import":
            self.set_meta("imported", "1")
            self.set_meta("frozen_sha256", e.get("sha256"))
            if e.get("mode"):
                self.set_meta("mode", e["mode"])
            return
        if action == "dispatch":
            self.set_meta("pending_seq", e.get("seq"))
            self.set_meta("pending_step", e.get("step"))
            self.set_meta("pending_id", e.get("id"))
            self.set_meta("pending_username", e.get("username"))
            if e.get("seq") is not None and self.target(e["seq"]):
                self.db.execute("UPDATE target_state SET pending_action=? WHERE seq=?", (e.get("step"), int(e["seq"])))
            return
        if action == "stop":
            self.add_meta("stops", 1)
            return
        if action in ("block", "unblock", "unfollow"):
            self._apply_result(e, action)
            if self._meta("pending_seq") == str(e.get("seq")) and self._meta("pending_step") == action:
                self._clear_pending()
            self._recount_429(e)
            return
        # note and bookkeeping lines (rate_limit, transient_error, cap) change no target

    def _clear_pending(self) -> None:
        seq = self._meta("pending_seq")
        if seq is not None and self.target(seq):
            self.db.execute("UPDATE target_state SET pending_action=NULL WHERE seq=?", (int(seq),))
        for key in ("pending_seq", "pending_step", "pending_id", "pending_username"):
            self.db.execute("DELETE FROM meta WHERE key=?", (key,))

    def pending(self) -> dict | None:
        seq = self._meta("pending_seq")
        if seq is None:
            return None
        return {"action": self._meta("pending_step"), "seq": seq, "id": self._meta("pending_id"),
                "username": self._meta("pending_username")}

    def _recount_429(self, e: Mapping) -> None:
        if e.get("status") != "FAIL":
            self.set_meta("consecutive_429", 0)
            return
        response = str(e.get("response", ""))
        from .run_policy import is_same_cell_skip, RATE_LIMIT_MARKERS
        if is_same_cell_skip(response):
            return
        if any(m in response.lower() for m in RATE_LIMIT_MARKERS):
            self.add_meta("consecutive_429", 1)
        else:
            self.set_meta("consecutive_429", 0)

    def _apply_result(self, e: Mapping, action: str) -> None:
        target = self.target(e.get("seq"))
        if target is None:
            return
        seq, status = int(target["seq"]), e.get("status")
        st = self.state(seq)
        if action == "unfollow":
            if st["block_status"] is None:
                self.add_meta("unfollow_done" if status == "OK" else "unfollow_failed", 1)
            else:
                self.add_meta("unfollow_done", (status == "OK") - (st["block_status"] == "OK"))
                self.add_meta("unfollow_failed", (status == "FAIL") - (st["block_status"] == "FAIL"))
            self.db.execute("UPDATE target_state SET block_status=?, attempts=attempts+1, last_at=? WHERE seq=?",
                            (status, e.get("at"), seq))
            self.next_open_seq("unfollow")
            return
        if action == "block":
            before = self._block_bucket(st)
            retry = int(status == "FAIL" and is_rate_limited(str(e.get("response", ""))))
            after = self._block_bucket({"block_status": status, "block_retry": retry})
            self._move("block", before, after)
            self.db.execute("UPDATE target_state SET block_status=?, block_retry=?, attempts=attempts+1, last_at=? "
                            "WHERE seq=?", (status, retry, e.get("at"), seq))
            self.next_open_seq("block")
            return
        before = st["followup_status"]
        self._move("unblock", before, status)
        real_fail = status == "FAIL" and not is_rate_limited(str(e.get("response", "")))
        fails = st["unblock_fails"] + real_fail
        self.db.execute("UPDATE target_state SET followup_status=?, unblock_fails=?, attempts=attempts+1, last_at=? "
                        "WHERE seq=?", (status, fails, e.get("at"), seq))

    @staticmethod
    def _block_bucket(st: Mapping) -> str:
        if st["block_status"] == "OK":
            return "ok"
        if st["block_status"] == "FAIL" and not st["block_retry"]:
            return "failed"
        return "open"

    def _move(self, kind: str, before, after) -> None:
        if before == after:
            return
        if before is not None:
            self.add_meta(f"{kind}_{before}", -1)
        if after is not None:
            self.add_meta(f"{kind}_{after}", 1)

    def next_open_seq(self, kind: str) -> int | None:
        """The lowest seq at or after the cursor that still needs a block (or unfollow), by one indexed lookup.

        kind "block": never attempted, or last failed with a rate limit or same-cell skip.
        kind "unfollow": never attempted. The cursor moves forward once, in one commit."""
        cursor = self.meta_int("next_block", 1)
        if kind == "unfollow":
            where = "s.block_status IS NULL"
        else:
            where = "(s.block_status IS NULL OR (s.block_status = 'FAIL' AND s.block_retry = 1))"
        row = self.db.execute(f"SELECT s.seq FROM target_state s WHERE s.seq >= ? AND {where} "
                              "ORDER BY s.seq LIMIT 1", (cursor,)).fetchone()
        found = row[0] if row else None
        new_cursor = found if found is not None else self.max_seq() + 1
        if new_cursor != cursor and self.db.in_transaction:  # replay: the open transaction commits it
            self.set_meta("next_block", new_cursor)
        elif new_cursor != cursor:
            self.db.execute("BEGIN IMMEDIATE")
            self.set_meta("next_block", new_cursor)
            self.db.execute("COMMIT")
        return found

    def followup_head(self) -> int | None:
        """The lowest seq that is blocked but not yet unblocked, from the partial index (one row read).

        Reading target_state itself, rather than a stored head, keeps every outstanding unblock after a
        replay of an imported journal that blocked several accounts without unblocking them."""
        row = self.db.execute(
            "SELECT seq FROM target_state WHERE block_status = 'OK' AND COALESCE(followup_status, '') <> 'OK' "
            "ORDER BY seq LIMIT 1").fetchone()
        return row[0] if row else None

    # mutations --------------------------------------------------------------
    def commit(self, entries: list[Mapping], *, before: Callable[[], None] | None = None) -> None:
        """Append journal entries and apply them, atomically with respect to crashes and failures."""
        journal = self.path(JOURNAL)
        size_before = journal.stat().st_size if journal.exists() else 0
        self.db.execute("BEGIN IMMEDIATE")
        appended = False
        try:
            if before is not None:
                before()
            if entries:
                fd = os.open(journal, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                appended = True
                with os.fdopen(fd, "a", encoding="utf-8") as handle:
                    for entry in entries:
                        handle.write(self.serialize(entry) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(journal, 0o600)
            self._point("after_append")
            for entry in entries:
                self._apply(entry)
            size = journal.stat().st_size if journal.exists() else 0
            self.set_meta("journal_bytes", size)
            self._point("before_commit")
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            if appended:
                with open(journal, "r+b") as handle:
                    handle.truncate(size_before)
                    handle.flush()
                    os.fsync(handle.fileno())
            raise
        self._mark_synced(journal.stat().st_size if journal.exists() else 0)

    def _point(self, name: str) -> None:
        if self.fault is not None:
            self.fault(name)
