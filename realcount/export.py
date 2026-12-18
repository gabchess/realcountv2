"""Public exports: masked, id-free static JSON for the web demo and case study.

Handles are masked here, at export time, and ids are dropped, so raw handles never reach the web.
assert_public() refuses any payload that still carries a handle, an id or a local path.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Iterable, Mapping

from . import signals

MASK = "\u2022" * 5
BRT = timezone(timedelta(hours=-3), "BRT")
RECENT_STEPS = 12
PACE_TEXT = "30 to 40 s between accounts"
_HANDLE = re.compile(r"@[A-Za-z0-9_]{2,}")
_ID = re.compile(r"(?<![0-9.])[0-9]{8,}(?![0-9.])")
_PATH = re.compile(r"/(home|Users|root|workspace)/")
AUDIT_FIELDS = ("owner_handle", "snapshot_utc", "scoring", "total_audited", "inactive_60", "likely_bot",
                "likely_bot_and_inactive_60", "flagged", "not_flagged", "mutuals", "verified", "protected",
                "flagged_guarded", "removal_pool", "recency", "flag_counts")


class LeakError(ValueError):
    """A public payload still carries a handle, an id or a local path."""


def mask_handle(handle: object) -> str:
    text = str(handle or "").lstrip("@")
    return "@" + (text[0] + MASK + text[-1] if len(text) >= 2 else MASK)


def assert_public(payload: object, owner_handle: str | None = None) -> None:
    allowed = {"@" + owner_handle.lstrip("@")} if owner_handle else set()

    def walk(value: object) -> None:
        if isinstance(value, Mapping):
            for k, v in value.items():
                walk(k)
                walk(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v)
        elif isinstance(value, str):
            if any(m not in allowed for m in _HANDLE.findall(value)):
                raise LeakError("A handle would be published unmasked.")
            if _ID.search(value) or _PATH.search(value):
                raise LeakError("An account id or a local path would be published.")
    walk(payload)


def audit_snapshot(summary: Mapping, owner_handle: str, approved: int | None = None) -> dict:
    """AuditSnapshot for the web: the summary's aggregate fields, the owner handle and, once a list
    is frozen, its size. flagged_kept = flagged - approved: guarded accounts plus any left off by hand."""
    snap = {k: summary.get(k) for k in AUDIT_FIELDS}
    snap["owner_handle"] = owner_handle.lstrip("@")
    snap["approved_for_removal"] = approved
    snap["flagged_kept"] = None if approved is None else summary["flagged"] - approved
    assert_public(snap, snap["owner_handle"])
    return snap


def _local(at: str, tz: timezone) -> str:
    return datetime.fromisoformat(at).astimezone(tz).strftime("%H:%M")


def run_snapshot(targets: list[Mapping], journal: Iterable[Mapping], *, stop_reason: str | None,
                 updated_at: str, tz: timezone = BRT) -> dict:
    """RunSnapshot: progress plus the last RECENT_STEPS finished accounts, masked."""
    by_seq: dict[str, dict] = {}
    for e in journal:
        if e.get("action") in ("block", "unblock"):
            by_seq.setdefault(e["seq"], {}).setdefault(e["action"], []).append(e)
    steps, failed = [], 0
    handles = {t["seq"]: t.get("username") for t in targets}
    for seq, acts in by_seq.items():
        block = next((e for e in acts.get("block", ()) if e["status"] == "OK"), None)
        unblock = next((e for e in acts.get("unblock", ()) if e["status"] == "OK"), None)
        if block is None:
            failed += 1
            continue
        if unblock is None and not acts.get("unblock"):
            continue  # in flight: block done, unblock pending
        last = unblock or acts["unblock"][-1]
        wait = (datetime.fromisoformat(last["at"]) - datetime.fromisoformat(block["at"])).total_seconds()
        steps.append({"seq": int(seq), "handle_masked": mask_handle(handles.get(seq)), "wait_s": round(wait),
                      "done_at_brt": _local(last["at"], tz),
                      "result": "removed" if unblock else "check_needed"})
    steps.sort(key=lambda s: s["seq"])
    done = sum(s["result"] == "removed" for s in steps)
    # Blocked and not yet unblocked, including a block whose unblock has not been recorded at all.
    still_blocked = sum(1 for acts in by_seq.values()
                        if any(e["status"] == "OK" for e in acts.get("block", ()))
                        and not any(e["status"] == "OK" for e in acts.get("unblock", ())))
    state = ("stopped" if stop_reason else "idle" if not by_seq
             else "done" if len(by_seq) == len(targets) and done + failed == len(targets) else "running")
    snap = {"state": state, "list_size": len(targets), "done": done, "failed": failed,
            "blocked_not_unblocked": still_blocked,
            "stop_reason": stop_reason, "pace_text": PACE_TEXT, "updated_at": updated_at,
            "recent": list(reversed(steps[-RECENT_STEPS:]))}
    assert_public(snap)
    return snap


def scoring_rules() -> dict:
    """The constants the browser scorer reads, generated from realcount.signals."""
    return {"version": signals.SCORING_VERSION, "module": signals.MANAGED_BY,
            "threshold": signals.THRESHOLD, "min_dimensions": signals.MIN_DIMENSIONS,
            "lexicon": list(signals.LEXICON),
            "signals": [{"code": s.code, "label": s.label, "dimension": s.dimension}
                        for s in signals.SIGNALS if s.code != "ring_member"]}


def write_json(path: Path | str, payload: object) -> None:
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

FOLLOWING_PACE_TEXT = "up to 50 unfollows / 15 min"
FOLLOWING_AUDIT_FIELDS = (
    "owner_handle", "snapshot_utc", "inactive_days", "total_following",
    "active", "confirmed_inactive", "unresolved_post", "buckets",
    "within_inactive", "guardrail_scenarios",
)


def following_snapshot(summary: Mapping, owner_handle: str, approved: int | None = None) -> dict:
    """FollowingSnapshot for the web: aggregate counts only, zero handles or account ids."""
    snap = {k: summary.get(k) for k in FOLLOWING_AUDIT_FIELDS}
    snap["owner_handle"] = owner_handle.lstrip("@")
    snap["approved_for_unfollow"] = approved
    assert_public(snap, snap["owner_handle"])
    return snap


def unfollow_run_snapshot(
    targets: list[Mapping],
    journal: Iterable[Mapping],
    *,
    stop_reason: str | None,
    updated_at: str,
    tz: timezone = BRT,
) -> dict:
    """Following unfollow run progress plus the last RECENT_STEPS finished accounts, masked."""
    handles = {str(t["seq"]): t.get("username") for t in targets}
    entries: dict[str, Mapping] = {}
    for e in journal:
        if e.get("action") == "unfollow" and e.get("seq") is not None:
            entries[str(e["seq"])] = e
    steps, done, failed = [], 0, 0
    for seq, e in sorted(entries.items(), key=lambda kv: int(kv[0])):
        ok = e.get("status") == "OK"
        if ok:
            done += 1
        else:
            failed += 1
        steps.append({
            "seq": int(seq),
            "handle_masked": mask_handle(handles.get(seq)),
            "done_at_brt": _local(e["at"], tz),
            "result": "unfollowed" if ok else "failed",
        })
    state = (
        "stopped" if stop_reason
        else "idle" if not entries
        else "done" if len(entries) == len(targets)
        else "running"
    )
    snap = {
        "state": state,
        "list_size": len(targets),
        "done": done,
        "failed": failed,
        "stop_reason": stop_reason,
        "pace_text": FOLLOWING_PACE_TEXT,
        "updated_at": updated_at,
        "recent": list(reversed(steps[-RECENT_STEPS:])),
    }
    assert_public(snap)
    return snap
