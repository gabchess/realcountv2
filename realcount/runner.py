"""Approval-gated, journaled soft-block runner.

The runner never calls X. It decides the next step on a frozen, owner-approved list, records each
write response in an append-only JSONL journal, sets the pace, and stops the run on any refusal.
The caller performs each block or unblock (proven through an agent's X connector; self-serve
X API v2 block writes are Enterprise-only) and reports the response back with record().

Run folder layout (every file 0600):
  targets.csv    the frozen list: seq,id,username
  journal.jsonl  one line per freeze, dispatch, block, unblock or stop
  STOP           kill switch; create it by hand or let the runner write it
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
import random
import time
from typing import Callable, Iterable, Mapping

TARGETS, JOURNAL, STOP = "targets.csv", "journal.jsonl", "STOP"
FIELDS = ("seq", "id", "username")
GUARD_FIELDS = ("mutual", "verified", "protected")
BLOCK_TO_UNBLOCK_S = (5.0, 20.0)
BETWEEN_ACCOUNTS_S = (30.0, 40.0)
UNBLOCK_RETRY_S = 10.0
UNBLOCK_ATTEMPTS = 3
RESPONSE_LIMIT = 2000
PURGE_DAYS = 30
STOP_MARKERS = ("429", "403", "401", "too many requests", "rate limit", "forbidden", "unauthorized",
                "locked", "suspended", "challenge", "captcha", "verify", "restricted", "not permitted")


class RunError(Exception):
    """The request breaks a runner rule. Nothing was written."""


@dataclass(frozen=True)
class Step:
    action: str  # block | unblock | STOP | DONE
    seq: str | None = None
    id: str | None = None
    username: str | None = None
    reason: str | None = None
    wait_s: float = 0.0

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, 0.0) or k == "action"}


def _private_write(path: Path, text: str, mode: str = "w") -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode == "a" else os.O_TRUNC), 0o600)
    with os.fdopen(fd, mode) as handle:
        handle.write(text)
    os.chmod(path, 0o600)


class Runner:
    def __init__(self, directory: Path | str, *, clock: Callable[[], float] = time.time,
                 rng: random.Random | None = None):
        self.dir = Path(directory)
        self.clock = clock
        self.rng = rng or random.Random()

    # files ------------------------------------------------------------------
    def _path(self, name: str) -> Path:
        return self.dir / name

    def _now(self) -> str:
        return datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(timespec="seconds")

    def targets(self) -> list[dict]:
        with open(self._path(TARGETS), newline="") as handle:
            return list(csv.DictReader(handle))

    def journal(self) -> list[dict]:
        path = self._path(JOURNAL)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def _append(self, entry: Mapping) -> None:
        _private_write(self._path(JOURNAL), json.dumps(entry, sort_keys=True) + "\n", "a")

    def _digest(self) -> str:
        return hashlib.sha256(self._path(TARGETS).read_bytes()).hexdigest()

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
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows((i, r["id"], r.get("username") or "") for i, r in enumerate(rows, 1))
        _private_write(self._path(TARGETS), buffer.getvalue())
        digest = self._digest()
        self._append({"at": self._now(), "action": "freeze", "count": len(rows), "sha256": digest})
        return digest

    # state ------------------------------------------------------------------
    def _state(self) -> dict[str, dict[str, str]]:
        state: dict[str, dict[str, str]] = {}
        for e in self.journal():
            if e.get("action") in ("block", "unblock"):
                state.setdefault(e["seq"], {})[e["action"]] = e["status"]
        return state

    def _frozen_ok(self) -> bool:
        frozen = [e for e in self.journal() if e.get("action") == "freeze"]
        return len(frozen) == 1 and frozen[0]["sha256"] == self._digest()

    def stop(self, reason: str) -> Step:
        _private_write(self._path(STOP), f"{self._now()} {reason}\n")
        self._append({"at": self._now(), "action": "stop", "reason": reason[:300]})
        return Step("STOP", reason=reason)

    def _plan(self) -> Step:
        """The next write from the journal alone, ignoring STOP."""
        if not self._frozen_ok():
            return Step("STOP", reason="the frozen list changed or was never frozen")
        state, targets = self._state(), self.targets()
        for t in targets:  # an unblock is never skipped: finish a half-done account first
            st = state.get(t["seq"], {})
            if st.get("block") == "OK" and st.get("unblock") != "OK":
                return Step("unblock", t["seq"], t["id"], t["username"])
        for t in targets:
            if "block" not in state.get(t["seq"], {}):
                return Step("block", t["seq"], t["id"], t["username"])
        return Step("DONE")

    def _pending(self) -> Step | None:
        """A block handed out by next() or record() whose response is not journaled yet."""
        entries = self.journal()
        for i in range(len(entries) - 1, -1, -1):
            e = entries[i]
            if e.get("action") == "dispatch":
                later = entries[i + 1:]
                if any(x.get("action") == e["step"] and x.get("seq") == e["seq"] for x in later):
                    return None
                return Step(e["step"], e["seq"], e.get("id"), e.get("username"))
        return None

    def _dispatch(self, step: Step) -> Step:
        if step.action in ("block", "unblock"):
            pending = self._pending()
            if pending is None or (pending.seq, pending.action) != (step.seq, step.action):
                self._append({"at": self._now(), "action": "dispatch", "step": step.action, "seq": step.seq,
                              "id": step.id, "username": step.username})
        return step

    def _stop_reason(self) -> str:
        return self._path(STOP).read_text().strip()

    def next(self) -> Step:
        """Authorize the next write. While stopped, only a cleanup unblock is handed out."""
        plan = self._plan()
        if plan.action == "STOP" and not self._path(STOP).exists():
            return self.stop(plan.reason)
        if self._path(STOP).exists():
            if plan.action == "unblock":
                return self._dispatch(Step("unblock", plan.seq, plan.id, plan.username,
                                           "cleanup: the run is stopped"))
            pending = self._pending()
            reason = self._stop_reason()
            if pending is not None and pending.action == "block":
                reason += f"; block on seq {pending.seq} was in flight: record its outcome"
            return Step("STOP", reason=reason)
        return self._dispatch(plan)

    def record(self, seq: str, action: str, ok: bool, response: str) -> Step:
        """Journal one write response, even after STOP, and return the next step with its wait."""
        if action not in ("block", "unblock"):
            raise RunError("Record block or unblock.")
        stopped = self._path(STOP).exists()
        plan = self._plan()
        pending = self._pending()
        allowed = {(plan.seq, plan.action)} if plan.action in ("block", "unblock") else set()
        if pending is not None:
            allowed.add((pending.seq, pending.action))
        if stopped and action == "block":
            # After STOP only the outcome of a block already handed out is accepted.
            allowed = {(pending.seq, "block")} if pending is not None and pending.action == "block" else set()
        if (seq, action) not in allowed:
            hint = "STOP" if stopped else plan.action
            raise RunError(f"Expected {hint} {plan.seq or ''}".strip() + f", got {action} {seq}.")
        target = next(t for t in self.targets() if t["seq"] == seq)
        status = "OK" if ok else "FAIL"
        self._append({"at": self._now(), "seq": seq, "id": target["id"], "username": target["username"],
                      "action": action, "status": status, "response": response[:RESPONSE_LIMIT]})
        if not stopped and not ok and any(m in response.lower() for m in STOP_MARKERS):
            self.stop(f"{action} refused on seq {seq}: {response[:200]}")
            return self._after_stop()
        if action == "unblock" and not ok:
            fails = sum(1 for e in self.journal()
                        if e.get("seq") == seq and e.get("action") == "unblock" and e["status"] == "FAIL")
            if fails >= UNBLOCK_ATTEMPTS and not stopped:
                self.stop(f"unblock failed {fails}x on seq {seq}; the account is still blocked")
                return self._after_stop()
            if not stopped:
                return self._then(UNBLOCK_RETRY_S)
        if stopped or self._path(STOP).exists():
            return self._after_stop()
        if action == "block" and ok:
            return self._then(self.rng.uniform(*BLOCK_TO_UNBLOCK_S))
        return self._then(self.rng.uniform(*BETWEEN_ACCOUNTS_S))

    def _after_stop(self) -> Step:
        step = self.next()
        return step

    def _then(self, wait_s: float) -> Step:
        step = self.next()
        return Step(step.action, step.seq, step.id, step.username, step.reason,
                    round(wait_s, 1) if step.action in ("block", "unblock") else 0.0)

    def stats(self) -> dict:
        state = self._state()
        blocked = sum(1 for v in state.values() if v.get("block") == "OK")
        done = sum(1 for v in state.values() if v.get("block") == "OK" and v.get("unblock") == "OK")
        total = len(self.targets()) if self._path(TARGETS).exists() else 0
        return {"targets": total, "done": done,
                "block_failed": sum(1 for v in state.values() if v.get("block") == "FAIL"),
                "blocked_not_unblocked": blocked - done, "remaining": total - len(state),
                "stopped": self._path(STOP).exists()}

    def purge(self, days: int = PURGE_DAYS) -> list[str]:
        """Delete run artifacts once the newest journal line is older than days.

        Refuses while an account is blocked but not yet unblocked."""
        entries = self.journal()
        if not entries:
            return []
        if self.stats()["blocked_not_unblocked"]:
            raise RunError("An account is still blocked. Finish its unblock before purging.")
        pending = self._pending()
        if pending is not None and pending.action == "block":
            raise RunError("A block was handed out and its outcome is not journaled. Record it before purging.")
        newest = max(datetime.fromisoformat(e["at"]) for e in entries)
        if datetime.fromtimestamp(self.clock(), timezone.utc) - newest < timedelta(days=days):
            return []
        removed = []
        for name in (TARGETS, JOURNAL, STOP):
            if self._path(name).exists():
                self._path(name).unlink()
                removed.append(name)
        return removed
