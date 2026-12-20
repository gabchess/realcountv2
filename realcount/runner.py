"""Approval-gated, journaled follower-removal runner.

The runner never calls X. It decides the next step on a frozen, owner-approved list, records each
write response in an append-only JSONL journal, sets the pace, and stops the run on any refusal.
The caller performs each block or unblock (proven through an agent's X connector; self-serve
X API v2 block writes are Enterprise-only) and reports the response back with record().

State lives in realcount.run_store (SQLite derived from the journal, under a run lock) and every
response is classified by realcount.run_policy. Three modes:
  soft_block  block, then unblock (default; the original runner)
  block_only  block and leave blocked (bot followers)
  unfollow    used by realcount.unfollow_runner

Run folder layout (every file 0600):
  targets.csv    the frozen list: seq,id,username
  journal.jsonl  one line per freeze, dispatch, block, unblock or stop
  STOP           kill switch; create it by hand or let the runner write it
  state.sqlite   derived state; rebuilt from journal.jsonl whenever it is missing or stale
"""
from __future__ import annotations

import csv
import io

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pathlib import Path
import random
import time
from typing import Callable, Iterable, Mapping

from .run_policy import (EXIT_CODES, MAX_CONSECUTIVE_429, UNBLOCK_ATTEMPTS, Mode, Outcome, classify,
                         daily_cap_reset, retry_after_seconds)
from .run_store import JOURNAL, STOP, TARGETS, RunStore, journal_response, private_write

FIELDS = ("seq", "id", "username")
GUARD_FIELDS = ("mutual", "verified", "protected")
BLOCK_TO_UNBLOCK_S = (5.0, 20.0)
BETWEEN_ACCOUNTS_S = (30.0, 40.0)
BLOCK_ONLY_NEXT_S = (11.0, 13.0)
UNBLOCK_RETRY_S = 10.0
RESPONSE_LIMIT = 2000
PURGE_DAYS = 30
WRITES = ("block", "unblock")


class RunError(Exception):
    """The request breaks a runner rule. Nothing was written."""


@dataclass(frozen=True)
class Step:
    action: str  # block | unblock | STOP | DONE | DAILY_CAP | SKIPPED_IN_CELL
    seq: str | None = None
    id: str | None = None
    username: str | None = None
    reason: str | None = None
    wait_s: float = 0.0
    step: str | None = None
    reset: str | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, 0.0) or k == "action"}

    @property
    def exit_code(self) -> int:
        return EXIT_CODES.get(self.action, 0)


class Runner:
    def __init__(self, directory: Path | str, *, clock: Callable[[], float] = time.time,
                 rng: random.Random | None = None, mode: Mode | str | None = None):
        self.dir = Path(directory)
        self.clock = clock
        self.rng = rng or random.Random()
        self.requested_mode = Mode(mode) if mode is not None else None
        self.store = RunStore(self.dir, default_mode=self.requested_mode or Mode.SOFT_BLOCK)

    # files ------------------------------------------------------------------
    def _path(self, name: str) -> Path:
        return self.dir / name

    def _now(self) -> str:
        return datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(timespec="seconds")

    def targets(self) -> list[dict]:
        return self.store.targets()

    def journal(self) -> list[dict]:
        return self.store.journal()

    @property
    def mode(self) -> Mode:
        with self.store.locked():
            return self.store.mode

    def _stopped(self) -> bool:
        return self._path(STOP).exists()

    # freeze -----------------------------------------------------------------
    def freeze(self, rows: Iterable[Mapping], approved_count: int) -> str:
        """Write the owner-approved list once. Kept accounts are refused, never silently dropped."""
        if self._path(TARGETS).exists():
            raise RunError("This run already has a frozen list. Start a new run folder.")
        rows = list(rows)
        if approved_count != len(rows) or not rows:
            raise RunError(f"Approval count {approved_count} does not match the {len(rows)} listed accounts.")
        ids = [str(r["id"]) for r in rows]
        if len(set(ids)) != len(ids):
            raise RunError("The list repeats an account.")
        for r in rows:
            missing = [k for k in GUARD_FIELDS if k not in r or str(r[k]).strip() == ""]
            if missing:
                raise RunError("Every row needs mutual, verified and protected columns. Missing: "
                               + ", ".join(missing) + ". Unknown guard fields are never approved.")
            if any(str(r[k]).strip().lower() not in ("false", "0") for k in GUARD_FIELDS):
                raise RunError("Only rows with mutual, verified and protected all false can be approved.")
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = self.requested_mode or Mode.SOFT_BLOCK
        with self.store.locked():
            private_write(self._path(TARGETS), _csv(rows))
            digest = self.store.digest()
            entry = {"at": self._now(), "action": "freeze", "count": len(rows), "sha256": digest}
            if mode is not Mode.SOFT_BLOCK:
                entry["mode"] = mode.value
            self.store.commit([entry], before=self.store._rebuild_locked)
        return digest

    # state ------------------------------------------------------------------
    def _frozen_ok(self) -> bool:
        s = self.store
        if not self._path(TARGETS).exists():
            return False
        if s.meta("targets_unreadable") == "1":
            return False
        freezes = s.meta_int("freeze_count")
        if freezes == 0 and s.meta("imported") == "1":
            return s.meta("frozen_sha256") == s.digest()
        return freezes == 1 and s.meta("frozen_sha256") == s.digest()

    def _refuse_unfollow(self) -> None:
        if self.store.mode is Mode.UNFOLLOW:
            raise RunError("This is an unfollow run. Use pipeline following next|record|stats instead.")

    def _plan(self) -> Step:
        """The next write from stored state, ignoring STOP."""
        if self.store.mode is Mode.UNFOLLOW:
            raise RunError("This is an unfollow run. Use pipeline following next|record instead.")
        if not self._frozen_ok():
            return Step("STOP", reason="the frozen list changed or was never frozen")
        s = self.store
        if s.mode is not Mode.BLOCK_ONLY:
            head = s.followup_head()
            if head is not None:
                t = s.target(head)
                return Step("unblock", t["seq"], t["id"], t["username"])
        seq = s.meta_int("next_block", 1)
        total = s.max_seq()
        while 0 < seq <= total:
            st = s.state(seq)
            if s.target(seq) is not None and (
                    st["block_status"] is None or (st["block_status"] == "FAIL" and st["block_retry"])):
                t = s.target(seq)
                return Step("block", t["seq"], t["id"], t["username"])
            seq += 1
            s.db.execute("BEGIN IMMEDIATE")
            s.set_meta("next_block", seq)
            s.db.execute("COMMIT")
        return Step("DONE")

    def _pending(self) -> Step | None:
        """A block handed out by next() or record() whose response is not journaled yet."""
        p = self.store.pending()
        return Step(p["action"], p["seq"], p["id"], p["username"]) if p else None

    def _dispatch_entries(self, step: Step) -> list[dict]:
        if step.action in WRITES:
            pending = self._pending()
            if pending is None or (pending.seq, pending.action) != (step.seq, step.action):
                return [{"at": self._now(), "action": "dispatch", "step": step.action, "seq": step.seq,
                         "id": step.id, "username": step.username}]
        return []

    def _stop_entries(self, reason: str) -> Step:
        if not self._stopped():
            private_write(self._path(STOP), f"{self._now()} {reason}\n")
        self.store.commit([{"at": self._now(), "action": "stop", "reason": reason[:300]}])
        return Step("STOP", reason=reason)

    def stop(self, reason: str) -> Step:
        """Pull the kill switch. STOP is written first, so it lands even if the journal cannot be replayed."""
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.store.lock_only():
            private_write(self._path(STOP), f"{self._now()} {reason}\n")
        with self.store.locked():
            self.store.commit([{"at": self._now(), "action": "stop", "reason": reason[:300]}])
        return Step("STOP", reason=reason)

    def _stop_reason(self) -> str:
        return self._path(STOP).read_text().strip()

    def _next(self) -> Step:
        plan = self._plan()
        if plan.action == "STOP" and not self._stopped():
            return self._stop_entries(plan.reason)
        if self._stopped():
            if plan.action == "unblock":
                step = Step("unblock", plan.seq, plan.id, plan.username, "cleanup: the run is stopped")
                self.store.commit(self._dispatch_entries(step))
                return step
            pending = self._pending()
            reason = self._stop_reason()
            if pending is not None and pending.action == "block":
                reason += f"; block on seq {pending.seq} was in flight: record its outcome"
            return Step("STOP", reason=reason)
        self.store.commit(self._dispatch_entries(plan))
        return plan

    def next(self) -> Step:
        """Authorize the next write. While stopped, only a cleanup unblock is handed out."""
        with self.store.locked():
            return self._next()

    def record(self, seq: str, action: str, ok: bool, response: str) -> Step:
        """Journal one write response, even after STOP, and return the next step with its wait."""
        if action not in WRITES:
            raise RunError("Record block or unblock.")
        with self.store.locked():
            return self._record(str(seq), action, ok, response)

    def _record(self, seq: str, action: str, ok: bool, response: str) -> Step:
        stopped = self._stopped()
        plan = self._plan()
        pending = self._pending()
        allowed = {(plan.seq, plan.action)} if plan.action in WRITES else set()
        if pending is not None:
            allowed.add((pending.seq, pending.action))
        if stopped and action == "block":
            # After STOP only the outcome of a block already handed out is accepted.
            allowed = {(pending.seq, "block")} if pending is not None and pending.action == "block" else set()
        if stopped and action == "unblock" and self.store.mode is Mode.BLOCK_ONLY:
            allowed = {(pending.seq, "unblock")} if pending is not None and pending.action == "unblock" else set()
        if (seq, action) not in allowed:
            hint = "STOP" if stopped else plan.action
            raise RunError(f"Expected {hint} {plan.seq or ''}".strip() + f", got {action} {seq}.")
        target = self.store.target(seq)
        status = "OK" if ok else "FAIL"
        response = str(response)
        self.store.commit([{"at": self._now(), "seq": seq, "id": target["id"], "username": target["username"],
                            "action": action, "status": status, "response": journal_response(response, RESPONSE_LIMIT)}])
        outcome = Outcome.OK if ok else classify(response, ok=False, mode=self.store.mode)

        if not stopped and outcome is Outcome.HARD_STOP:
            self._stop_entries(f"{action} refused on seq {seq}: {response[:200]}")
            return self._next()
        if outcome is Outcome.SKIPPED_IN_CELL:
            self.store.commit([{"at": self._now(), "action": "note", "message":
                                f"same-cell connector skip on seq {seq} {action} (not an X 429); "
                                "retry in a fresh cell"}])
            if stopped:
                return self._next()
            return Step("SKIPPED_IN_CELL", seq, step=action)
        if outcome is Outcome.DAILY_CAP:
            reset = daily_cap_reset(response)
            self.store.commit([{"at": self._now(), "action": "note", "message":
                                f"24h daily cap reached on seq {seq} {action}; reset={reset}"}])
            if stopped:
                return self._next()
            return Step("DAILY_CAP", seq, step=action, reset=reset)
        if outcome is Outcome.RATE_LIMIT_15M:
            if not stopped and self.store.meta_int("consecutive_429") >= MAX_CONSECUTIVE_429:
                self._stop_entries(f"{MAX_CONSECUTIVE_429} consecutive 429 rate-limit responses (possible 24h cap) "
                                   f"on seq {seq} @{target['username']}: {response[:300]}")
                return self._next()
            wait_s = retry_after_seconds(response, now=self.clock(), rng=self.rng)
            self.store.commit([{"at": self._now(), "action": "note",
                                "message": f"429 backoff {int(wait_s)}s on seq {seq} {action}"}])
            if stopped or self._stopped():
                return self._next()
            return self._then(wait_s)
        if action == "unblock" and not ok:
            fails = self.store.state(seq)["unblock_fails"]
            if fails >= UNBLOCK_ATTEMPTS and not stopped:
                self._stop_entries(f"unblock failed {fails}x on seq {seq}; the account is still blocked")
                return self._next()
            if not stopped:
                return self._then(UNBLOCK_RETRY_S)
        if stopped or self._stopped():
            return self._next()
        if action == "block" and ok:
            if self.store.mode is Mode.BLOCK_ONLY:
                return self._then(self.rng.uniform(*BLOCK_ONLY_NEXT_S))
            return self._then(self.rng.uniform(*BLOCK_TO_UNBLOCK_S))
        return self._then(self.rng.uniform(*BETWEEN_ACCOUNTS_S))

    def _then(self, wait_s: float) -> Step:
        step = self._next()
        return Step(step.action, step.seq, step.id, step.username, step.reason,
                    round(wait_s, 1) if step.action in WRITES else 0.0, step.step, step.reset)

    def stats(self) -> dict:
        with self.store.locked():
            self._refuse_unfollow()
            s = self.store
            total = s.target_count() if self._path(TARGETS).exists() else 0
            blocked = s.meta_int("block_ok")
            failed = s.meta_int("block_failed")
            if s.mode is Mode.BLOCK_ONLY:
                return {"mode": Mode.BLOCK_ONLY.value, "targets": total, "done": blocked,
                        "soft_blocked": s.meta_int("unblock_OK"), "left_blocked": blocked - s.meta_int("unblock_OK"),
                        "block_failed": failed, "blocked_not_unblocked": 0,
                        "remaining": total - blocked - failed, "stopped": self._stopped()}
            done = s.meta_int("unblock_OK")
            return {"targets": total, "done": done, "block_failed": failed,
                    "blocked_not_unblocked": blocked - done, "remaining": total - blocked - failed,
                    "stopped": self._stopped()}

    def purge(self, days: int = PURGE_DAYS) -> list[str]:
        """Delete run artifacts once the newest journal line is older than days.

        Refuses while an account is blocked but not yet unblocked, except in block_only mode,
        where a blocked account that stays blocked is the finished state."""
        removed = []
        with self.store.locked():
            self._refuse_unfollow()
            entries = self.store.journal()
            if not entries:
                return []
            blocked_not_unblocked = self.store.meta_int("block_ok") - self.store.meta_int("unblock_OK")
            if self.store.mode is not Mode.BLOCK_ONLY and blocked_not_unblocked:
                raise RunError("An account is still blocked. Finish its unblock before purging.")
            pending = self._pending()
            if pending is not None and pending.action == "block":
                raise RunError("A block was handed out and its outcome is not journaled. Record it before purging.")
            newest = max(datetime.fromisoformat(e["at"]) for e in entries)
            if datetime.fromtimestamp(self.clock(), timezone.utc) - newest < timedelta(days=days):
                return []
            self.store.db.close()
            self.store.db = None
            removed = []
            for name in (TARGETS, JOURNAL, STOP, "state.sqlite", "state.sqlite-wal", "state.sqlite-shm",
                         ".run-sync"):
                if self._path(name).exists():
                    self._path(name).unlink()
                    removed.append(name)
        if not removed:
            return []
        # The lock file stays: unlinking it would let two processes lock different inodes of the same path.
        return [n for n in removed if n in (TARGETS, JOURNAL, STOP)]


def _csv(rows: list[Mapping]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(FIELDS)
    writer.writerows((i, r["id"], r.get("username") or "") for i, r in enumerate(rows, 1))
    return buffer.getvalue()
