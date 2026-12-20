"""Approval-gated, journaled Following unfollow runner for DELETE /2/users/:id/following/:target.

Follows the same private-journal and kill-switch guarantees as realcount.runner:
  targets.csv    frozen, owner-approved list: seq,id,username (0600)
  journal.jsonl  append-only log of freeze, unfollow, rate_limit, cap, stop (0600)
  STOP           kill switch; written automatically on 401/403/lock/challenge or by hand

Supports both step-by-step journaling (freeze / next / record / stats / stop) and direct
execution via execute_unfollows() with dry-run default, 429 backoff, daily-cap clean exit,
and immediate hard-stop on 401/403/lock/challenge.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import time
from typing import Callable, Iterable, Mapping

from .runner import PURGE_DAYS, RESPONSE_LIMIT, RunError, STOP, TARGETS, JOURNAL
from .run_policy import Mode
from .run_store import RunStore
from .x_api import LiveError, XError, user_id

FIELDS = ("seq", "id", "username")
DEFAULT_DAILY_CAP = 500
DEFAULT_PACE_S = 18.0  # 50 unfollows / 15 min = 18 s per request
DEFAULT_MAX_429_RETRIES = 3
DEFAULT_MAX_TRANSIENT_RETRIES = 3
TRANSIENT_RETRY_S = 60.0
MAX_BACKOFF_S = 900.0
HARD_STOP_STATUSES = frozenset({401, 403})
HARD_STOP_MARKERS = (
    "401", "403", "unauthorized", "forbidden", "locked", "account is locked",
    "challenge", "suspended", "not permitted", "revoked",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_private(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, 0o600)


def x_user_id(value: object, label: str) -> str:
    """Validate an X user id with the shared X API rule (1-19 digits, no leading zero)."""
    try:
        return user_id(str(value).strip() if value is not None else value)
    except LiveError:
        raise RunError(f"{label} is not a valid numeric X user id.") from None


def _utc_day(at: str) -> str:
    return datetime.fromisoformat(at).astimezone(timezone.utc).date().isoformat()


def is_transient(exc: XError) -> bool:
    """Transport failures (no status) and 5xx responses: the write outcome is unknown or temporary."""
    return exc.status is None or exc.status >= 500


def _is_hard_stop_text(text: str) -> bool:
    lower = text.lower()
    return any(marker in lower for marker in HARD_STOP_MARKERS)


@dataclass(frozen=True)
class UnfollowStep:
    action: str  # "unfollow" | "DONE" | "STOP"
    seq: str | None = None
    id: str | None = None
    username: str | None = None
    reason: str | None = None
    wait_s: float = 0.0

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


class UnfollowRunner:
    """Journaled, approval-gated Following unfollow state machine."""

    def __init__(self, run_dir: Path | str, *, pace_s: float = DEFAULT_PACE_S,
                 clock: Callable[[], str] = _now):
        self.dir = Path(run_dir)
        self.pace_s = float(pace_s)
        self.clock = clock
        self.store = RunStore(self.dir, serialize=lambda e: json.dumps(e, ensure_ascii=True),
                              default_mode=Mode.UNFOLLOW)

    def _path(self, name: str) -> Path:
        return self.dir / name

    def _append(self, entry: dict) -> None:
        with self.store.locked():
            self.store.commit([entry])

    def stopped(self) -> bool:
        return self._path(STOP).exists()

    def freeze(self, rows: Iterable[Mapping], expected_count: int) -> str:
        """Freeze owner-approved unfollow targets into targets.csv (0600) and return sha256.

        Guardrails (mutual, verified, protected) are applied earlier, when
        `pipeline following audit` writes candidates.csv. freeze() checks ids, duplicates and the
        typed approval count, not guardrails, so review the approved list before freezing it.
        """
        if self._path(TARGETS).exists():
            raise RunError("targets.csv already exists. Start a new run folder for a new list.")
        items = list(rows)
        if len(items) != expected_count:
            raise RunError(f"Approval count {expected_count} does not match {len(items)} rows.")
        if not items:
            raise RunError("Nothing to freeze.")
        seen: set[str] = set()
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for idx, row in enumerate(items, 1):
            uid = x_user_id(row.get("id"), f"Row {idx} id")
            username = str(row.get("username", "")).strip()
            if uid in seen:
                raise RunError(f"Duplicate target id {uid} in approved list.")
            seen.add(uid)
            writer.writerow({"seq": str(idx), "id": uid, "username": username})
        text = buf.getvalue()
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        _write_private(self._path(TARGETS), text)
        with self.store.locked():
            self.store.commit([{"at": self.clock(), "action": "freeze", "count": len(items), "sha256": digest,
                                "mode": Mode.UNFOLLOW.value}], before=self.store._rebuild_locked)
        return digest

    def targets(self) -> list[dict]:
        """The frozen list. Requires exactly one freeze record whose sha256 matches targets.csv."""
        path = self._path(TARGETS)
        if not path.exists():
            raise RunError("No frozen targets.csv in run folder.")
        with self.store.locked():
            freezes = self.store.meta_int("freeze_count")
            imported = freezes == 0 and self.store.meta("imported") == "1"
            if freezes != 1 and not imported:
                raise RunError("Expected exactly one freeze record in journal.jsonl; the list is not approved.")
            text = path.read_text(encoding="utf-8")
            if self.store.meta("frozen_sha256") != hashlib.sha256(text.encode("utf-8")).hexdigest():
                raise RunError("targets.csv digest does not match the frozen journal entry.")
            recorded = self.store.meta("mode")
            if recorded is not None and recorded != Mode.UNFOLLOW.value:
                raise RunError(f"This run is recorded as {recorded}; it is not an unfollow run.")
            return list(csv.DictReader(io.StringIO(text)))

    def journal(self) -> list[dict]:
        path = self._path(JOURNAL)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _completed(self) -> dict[str, str]:
        """Map seq -> final status ('OK' or 'FAIL') for attempted unfollows."""
        state: dict[str, str] = {}
        for e in self.journal():
            if e.get("action") == "unfollow" and e.get("seq") is not None:
                state[str(e["seq"])] = str(e["status"])
        return state

    def _next_open(self) -> dict | None:
        """The first target in seq order with no recorded unfollow, by primary-key lookups."""
        s_ = self.store
        seq = s_.meta_int("next_block", 1)
        total = s_.target_count()
        while 0 < seq <= total:
            if s_.state(seq)["block_status"] is None:
                return s_.target(seq)
            seq += 1
            s_.db.execute("BEGIN IMMEDIATE")
            s_.set_meta("next_block", seq)
            s_.db.execute("COMMIT")
        return None

    def attempts_today(self) -> int:
        """DELETE attempts journaled on the current UTC day: recorded unfollows (OK or FAIL) plus
        429 and transient retries, which also reach X."""
        today = _utc_day(self.clock())
        return sum(1 for e in self.journal()
                   if e.get("action") in ("unfollow", "rate_limit", "transient_error")
                   and _utc_day(str(e["at"])) == today)

    def stop(self, reason: str) -> UnfollowStep:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_private(self._path(STOP), reason.strip() + "\n")
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_private(self._path(STOP), reason.strip() + "\n")
        self._append({"at": self.clock(), "action": "stop", "reason": reason[:RESPONSE_LIMIT]})
        return UnfollowStep("STOP", reason=reason)

    def next(self) -> UnfollowStep:
        with self.store.locked():
            if self.stopped():
                reason = self._path(STOP).read_text(encoding="utf-8").strip() or "STOP file present"
                return UnfollowStep("STOP", reason=reason)
            self.targets()
            target = self._next_open()
            if target is not None:
                return UnfollowStep("unfollow", seq=target["seq"], id=target["id"], username=target["username"])
            return UnfollowStep("DONE")

    def record(self, seq: str, ok: bool, response: str, *, status_code: int | None = None) -> UnfollowStep:
        """Journal one unfollow result and return the next step (auto-stops on 401/403/lock/challenge).

        Only the next pending sequence is accepted, and nothing is recorded once STOP exists."""
        with self.store.locked():
            if self.stopped():
                raise RunError("STOP is present; no further unfollow results are recorded.")
            self.targets()
            seq = str(seq)
            target = self.store.target(seq) if seq.isdigit() else None
            if target is None:
                raise RunError(f"Unknown sequence {seq}.")
            if self.store.state(seq)["block_status"] is not None:
                raise RunError(f"Sequence {seq} is already recorded.")
            expected_target = self._next_open()
            expected = expected_target["seq"] if expected_target else None
            if seq != expected:
                raise RunError(f"Out of order: expected sequence {expected}, got {seq}.")
            entry = {
                "at": self.clock(),
                "action": "unfollow",
                "seq": seq,
                "id": target["id"],
                "username": target["username"],
                "status": "OK" if ok else "FAIL",
                "response": str(response)[:RESPONSE_LIMIT],
            }
            if status_code is not None:
                entry["http_status"] = status_code
            self.store.commit([entry])

            hard_stop = (not ok) and (
                status_code in HARD_STOP_STATUSES or _is_hard_stop_text(str(response))
            )
            if hard_stop and not self.stopped():
                self.stop(f"unfollow refused on seq {seq}: {str(response)[:200]}")
            nxt = self.next()
            if nxt.action == "unfollow":
                return UnfollowStep(nxt.action, nxt.seq, nxt.id, nxt.username, nxt.reason, round(self.pace_s, 1))
            return nxt

    def stats(self) -> dict:
        with self.store.locked():
            total = len(self.targets()) if self._path(TARGETS).exists() else 0
            done = self.store.meta_int("unfollow_done")
            failed = self.store.meta_int("unfollow_failed")
            return {
                "targets": total,
                "done": done,
                "failed": failed,
                "remaining": max(0, total - done - failed),
                "stopped": self._path(STOP).exists(),
            }

    def purge(self, days: int = PURGE_DAYS) -> list[str]:
        """Delete run artifacts once the newest journal line is older than days.

        Also removes the derived SQLite state, its sidecars, the sync marker and the lock file, so no
        copy of the target list stays behind."""
        removed = []
        with self.store.locked():
            entries = self.store.journal()
            if not entries:
                return []
            newest = max(datetime.fromisoformat(e["at"]) for e in entries)
            if datetime.now(timezone.utc) - newest < timedelta(days=days):
                raise RunError(f"Newest journal entry is under {days} days old.")
            self.store.db.close()
            self.store.db = None
            removed = []
            for name in (TARGETS, JOURNAL, STOP, "state.sqlite", "state.sqlite-wal", "state.sqlite-shm",
                         ".run-sync"):
                path = self._path(name)
                if path.exists():
                    path.unlink()
                    removed.append(name)
        if not removed:
            return []
        # The lock file stays: unlinking it would let two processes lock different inodes of the same path.
        return [n for n in removed if n in (TARGETS, JOURNAL, STOP)]


def _rate_limit_wait(exc: XError, now_ts: float) -> float:
    if exc.retry_after and exc.retry_after > 0:
        return min(float(exc.retry_after), MAX_BACKOFF_S)
    if exc.reset and exc.reset > now_ts:
        return min(float(exc.reset - now_ts) + 1.0, MAX_BACKOFF_S)
    return 60.0


def execute_unfollows(
    runner: UnfollowRunner,
    client,
    owner_id: str,
    *,
    live: bool = False,
    daily_cap: int = DEFAULT_DAILY_CAP,
    max_rate_limit_retries: int = DEFAULT_MAX_429_RETRIES,
    max_transient_retries: int = DEFAULT_MAX_TRANSIENT_RETRIES,
    sleep_fn: Callable[[float], None] = time.sleep,
    time_fn: Callable[[], float] = time.time,
) -> dict:
    """Execute frozen unfollows with dry-run default, 429 backoff, a per-UTC-day cap, and hard stops.

    The daily cap counts every DELETE attempt journaled today (UTC), across invocations.
    The STOP kill switch is checked before every write, including after each backoff sleep.
    Transient failures (transport, 5xx) are retried with pacing; if they persist the run stops
    without marking the target failed, so a later run retries it.
    When live=False (default), plans up to the remaining daily allowance without calling X.
    """
    if daily_cap < 1:
        raise RunError("daily_cap must be at least 1.")
    owner_id = x_user_id(owner_id, "Owner id")
    runner.targets()  # refuse an unfrozen or tampered list before any planning or write
    remaining_today = max(0, daily_cap - runner.attempts_today())

    if not live:
        if runner.stopped():
            return {
                "mode": "dry_run",
                "state": "stopped",
                "reason": runner._path(STOP).read_text(encoding="utf-8").strip(),
                "would_unfollow": 0,
                **runner.stats(),
            }
        completed = runner._completed()
        pending = [t for t in runner.targets() if t["seq"] not in completed]
        planned = pending[:remaining_today]
        return {
            "mode": "dry_run",
            "state": "done" if not pending else "cap_reached" if not planned else "ready",
            "would_unfollow": len(planned),
            "daily_cap": daily_cap,
            "attempts_today": runner.attempts_today(),
            "remaining_today": remaining_today,
            **runner.stats(),
        }

    succeeded_this_run = 0
    rate_limit_waits = 0

    def result(state: str, **extra) -> dict:
        return {
            "mode": "live",
            "state": state,
            "succeeded_this_run": succeeded_this_run,
            "rate_limit_waits": rate_limit_waits,
            "daily_cap": daily_cap,
            "attempts_today": runner.attempts_today(),
            **extra,
            **runner.stats(),
        }

    def stopped_result() -> dict:
        return result("stopped", reason=runner._path(STOP).read_text(encoding="utf-8").strip() or "STOP file present")

    while True:
        step = runner.next()
        if step.action == "STOP":
            return result("stopped", reason=step.reason)
        if step.action == "DONE":
            return result("done")
        if runner.attempts_today() >= daily_cap:
            runner._append({
                "at": runner.clock(),
                "action": "cap_reached",
                "daily_cap": daily_cap,
                "attempts_today": runner.attempts_today(),
            })
            return result("cap_reached")

        rate_retries = 0
        transient_retries = 0
        while True:
            if runner.stopped():
                return stopped_result()
            try:
                client.unfollow(owner_id, step.id)
            except XError as exc:
                hard = exc.status in HARD_STOP_STATUSES or _is_hard_stop_text(str(exc))
                if hard:
                    if not runner.stopped():
                        runner.record(step.seq, False, str(exc), status_code=exc.status)
                    return result("stopped", reason=str(exc))
                if exc.status == 429 or is_transient(exc):
                    limited = exc.status == 429
                    if limited:
                        rate_retries += 1
                        tries, limit = rate_retries, max_rate_limit_retries
                        wait_s = _rate_limit_wait(exc, time_fn())
                    else:
                        transient_retries += 1
                        tries, limit = transient_retries, max_transient_retries
                        wait_s = max(runner.pace_s, TRANSIENT_RETRY_S)
                    runner._append({
                        "at": runner.clock(),
                        "action": "rate_limit" if limited else "transient_error",
                        "seq": step.seq,
                        "attempt": tries,
                        "wait_s": round(wait_s, 1),
                    })
                    if tries > limit:
                        kind = "429" if limited else "transient errors"
                        reason = f"{kind} persisted after {limit} retries on seq {step.seq}"
                        runner.stop(reason)
                        return result("stopped", reason=reason)
                    if limited:
                        rate_limit_waits += 1
                    sleep_fn(wait_s)
                    continue  # the loop top rechecks STOP before retrying
                # Definite non-retryable failure (for example 404): record FAIL, pace, move on.
                if runner.stopped():
                    return stopped_result()
                runner.record(step.seq, False, str(exc), status_code=exc.status)
                sleep_fn(runner.pace_s)
                break
            if runner.stopped():
                # STOP arrived while the write was in flight: keep the outcome, make no further write.
                runner._append({
                    "at": runner.clock(), "action": "unfollow", "seq": step.seq, "id": step.id,
                    "username": step.username, "status": "OK", "response": "unfollowed", "http_status": 200,
                })
                succeeded_this_run += 1
                return stopped_result()
            nxt = runner.record(step.seq, True, "unfollowed", status_code=200)
            succeeded_this_run += 1
            if nxt.action == "unfollow" and nxt.wait_s > 0:
                sleep_fn(nxt.wait_s)
            break
