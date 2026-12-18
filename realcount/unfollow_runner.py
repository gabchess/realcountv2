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
from .x_api import XError

FIELDS = ("seq", "id", "username")
DEFAULT_DAILY_CAP = 500
DEFAULT_PACE_S = 18.0  # 50 unfollows / 15 min = 18 s per request
DEFAULT_MAX_429_RETRIES = 3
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


def _append_private(path: Path, line: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(path, 0o600)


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

    def _path(self, name: str) -> Path:
        return self.dir / name

    def _append(self, entry: dict) -> None:
        _append_private(self._path(JOURNAL), json.dumps(entry, ensure_ascii=True))

    def freeze(self, rows: Iterable[Mapping], expected_count: int) -> str:
        """Freeze owner-approved unfollow targets into targets.csv (0600) and return sha256."""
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
            uid = str(row.get("id", "")).strip()
            username = str(row.get("username", "")).strip()
            if not uid or not uid.isdigit():
                raise RunError(f"Row {idx} has an invalid numeric id.")
            if uid in seen:
                raise RunError(f"Duplicate target id {uid} in approved list.")
            seen.add(uid)
            writer.writerow({"seq": str(idx), "id": uid, "username": username})
        text = buf.getvalue()
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        _write_private(self._path(TARGETS), text)
        self._append({"at": self.clock(), "action": "freeze", "count": len(items), "sha256": digest})
        return digest

    def targets(self) -> list[dict]:
        path = self._path(TARGETS)
        if not path.exists():
            raise RunError("No frozen targets.csv in run folder.")
        text = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        frozen = [e for e in self.journal() if e.get("action") == "freeze"]
        if frozen and frozen[0].get("sha256") != digest:
            raise RunError("targets.csv digest does not match the frozen journal entry.")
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

    def stop(self, reason: str) -> UnfollowStep:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_private(self._path(STOP), reason.strip() + "\n")
        self._append({"at": self.clock(), "action": "stop", "reason": reason[:RESPONSE_LIMIT]})
        return UnfollowStep("STOP", reason=reason)

    def next(self) -> UnfollowStep:
        stop_file = self._path(STOP)
        if stop_file.exists():
            return UnfollowStep("STOP", reason=stop_file.read_text(encoding="utf-8").strip() or "STOP file present")
        completed = self._completed()
        for target in self.targets():
            if target["seq"] not in completed:
                return UnfollowStep("unfollow", seq=target["seq"], id=target["id"], username=target["username"])
        return UnfollowStep("DONE")

    def record(self, seq: str, ok: bool, response: str, *, status_code: int | None = None) -> UnfollowStep:
        """Journal one unfollow result and return the next step (auto-stops on 401/403/lock/challenge)."""
        targets = {t["seq"]: t for t in self.targets()}
        seq = str(seq)
        if seq not in targets:
            raise RunError(f"Unknown sequence {seq}.")
        if seq in self._completed():
            raise RunError(f"Sequence {seq} is already recorded.")
        target = targets[seq]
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
        self._append(entry)

        hard_stop = (not ok) and (
            status_code in HARD_STOP_STATUSES or _is_hard_stop_text(str(response))
        )
        if hard_stop and not self._path(STOP).exists():
            self.stop(f"unfollow refused on seq {seq}: {str(response)[:200]}")
            return self.next()
        if self._path(STOP).exists():
            return self.next()
        nxt = self.next()
        if nxt.action == "unfollow":
            return UnfollowStep(nxt.action, nxt.seq, nxt.id, nxt.username, nxt.reason, round(self.pace_s, 1))
        return nxt

    def stats(self) -> dict:
        completed = self._completed()
        total = len(self.targets()) if self._path(TARGETS).exists() else 0
        done = sum(1 for v in completed.values() if v == "OK")
        failed = sum(1 for v in completed.values() if v == "FAIL")
        return {
            "targets": total,
            "done": done,
            "failed": failed,
            "remaining": max(0, total - len(completed)),
            "stopped": self._path(STOP).exists(),
        }

    def purge(self, days: int = PURGE_DAYS) -> list[str]:
        """Delete run artifacts once the newest journal line is older than days."""
        entries = self.journal()
        if not entries:
            return []
        newest = max(datetime.fromisoformat(e["at"]) for e in entries)
        if datetime.now(timezone.utc) - newest < timedelta(days=days):
            raise RunError(f"Newest journal entry is under {days} days old.")
        removed = []
        for name in (TARGETS, JOURNAL, STOP):
            path = self._path(name)
            if path.exists():
                path.unlink()
                removed.append(name)
        return removed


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
    sleep_fn: Callable[[float], None] = time.sleep,
    time_fn: Callable[[], float] = time.time,
) -> dict:
    """Execute frozen unfollows with dry-run default, 429 backoff, daily cap, and 401/403 hard-stop.

    When live=False (default), plans and counts up to daily_cap targets without calling X or writing
    to the journal.
    """
    if daily_cap < 1:
        raise RunError("daily_cap must be at least 1.")

    if not live:
        stop_file = runner._path(STOP)
        if stop_file.exists():
            return {
                "mode": "dry_run",
                "state": "stopped",
                "reason": stop_file.read_text(encoding="utf-8").strip(),
                "would_unfollow": 0,
                **runner.stats(),
            }
        completed = runner._completed()
        pending = [t for t in runner.targets() if t["seq"] not in completed]
        planned = pending[:daily_cap]
        return {
            "mode": "dry_run",
            "state": "done" if not pending else "ready",
            "would_unfollow": len(planned),
            "daily_cap": daily_cap,
            **runner.stats(),
        }

    succeeded_this_run = 0
    rate_limit_waits = 0

    while True:
        step = runner.next()
        if step.action == "STOP":
            return {
                "mode": "live",
                "state": "stopped",
                "reason": step.reason,
                "succeeded_this_run": succeeded_this_run,
                "rate_limit_waits": rate_limit_waits,
                **runner.stats(),
            }
        if step.action == "DONE":
            return {
                "mode": "live",
                "state": "done",
                "succeeded_this_run": succeeded_this_run,
                "rate_limit_waits": rate_limit_waits,
                **runner.stats(),
            }
        if succeeded_this_run >= daily_cap:
            runner._append({
                "at": runner.clock(),
                "action": "cap_reached",
                "daily_cap": daily_cap,
                "succeeded_this_run": succeeded_this_run,
            })
            return {
                "mode": "live",
                "state": "cap_reached",
                "daily_cap": daily_cap,
                "succeeded_this_run": succeeded_this_run,
                "rate_limit_waits": rate_limit_waits,
                **runner.stats(),
            }

        retries = 0
        while True:
            try:
                client.unfollow(owner_id, step.id)
                nxt = runner.record(step.seq, True, "unfollowed", status_code=200)
                succeeded_this_run += 1
                if nxt.action == "unfollow" and nxt.wait_s > 0 and succeeded_this_run < daily_cap:
                    sleep_fn(nxt.wait_s)
                break
            except XError as exc:
                if exc.status in HARD_STOP_STATUSES or _is_hard_stop_text(str(exc)):
                    runner.record(step.seq, False, str(exc), status_code=exc.status)
                    return {
                        "mode": "live",
                        "state": "stopped",
                        "reason": str(exc),
                        "succeeded_this_run": succeeded_this_run,
                        "rate_limit_waits": rate_limit_waits,
                        **runner.stats(),
                    }
                if exc.status == 429:
                    retries += 1
                    wait_s = _rate_limit_wait(exc, time_fn())
                    runner._append({
                        "at": runner.clock(),
                        "action": "rate_limit",
                        "seq": step.seq,
                        "attempt": retries,
                        "wait_s": round(wait_s, 1),
                    })
                    if retries > max_rate_limit_retries:
                        reason = f"429 persisted after {max_rate_limit_retries} retries on seq {step.seq}"
                        runner.stop(reason)
                        return {
                            "mode": "live",
                            "state": "stopped",
                            "reason": reason,
                            "succeeded_this_run": succeeded_this_run,
                            "rate_limit_waits": rate_limit_waits,
                            **runner.stats(),
                        }
                    rate_limit_waits += 1
                    sleep_fn(wait_s)
                    continue
                # Non-429, non-hard-stop failure: record FAIL and move on
                runner.record(step.seq, False, str(exc), status_code=exc.status)
                break
