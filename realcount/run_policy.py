"""Outcome classification and step decisions for journaled runs.

Pure functions only: no files, no clock reads except the timestamp passed in, no X calls.
The run store applies what these functions decide.

Outcomes follow the live removal run script: a refusal (401/403, lock, suspension, challenge)
stops the run; a same-cell connector skip is not an X 429 and leaves the target retryable; a
24-hour cap ends the batch cleanly; a 15-minute 429 backs off and stops only after three in a row.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
import random
import re


class Mode(str, Enum):
    BLOCK_ONLY = "block_only"  # block and leave blocked (bot followers)
    SOFT_BLOCK = "soft_block"  # block, then unblock (the original runner)
    UNFOLLOW = "unfollow"      # DELETE /2/users/:id/following/:target


class Outcome(str, Enum):
    OK = "OK"
    HARD_STOP = "HARD_STOP"
    RATE_LIMIT_15M = "RATE_LIMIT_15M"
    DAILY_CAP = "DAILY_CAP"
    SKIPPED_IN_CELL = "SKIPPED_IN_CELL"
    TARGET_GONE = "TARGET_GONE"
    TRANSIENT = "TRANSIENT"


# Exit codes shared by the CLI and the live run script.
EXIT_CODES = {"STOP": 3, "DONE": 4, "DAILY_CAP": 5, "SKIPPED_IN_CELL": 8}

HARD_STOP_MARKERS = ("403", "401", "forbidden", "unauthorized", "locked", "suspended", "challenge",
                     "captcha", "verify", "restricted", "not permitted")
# Unfollow keeps its own refusal words (for example a revoked grant).
UNFOLLOW_HARD_STOP_MARKERS = ("401", "403", "unauthorized", "forbidden", "locked", "account is locked",
                              "challenge", "suspended", "not permitted", "revoked")
RATE_LIMIT_MARKERS = ("429", "too many requests", "rate limit")
SAME_CELL_SKIP_MARKERS = ("already returned a rate-limit error earlier in this cell",)
TARGET_GONE_MARKERS = ("cannot block an account that is not active", "could not find user",
                       "user not found", "account is suspended", "no user matches")
DAILY_CAP_MARKERS = ("24 hours", '"limit_window":"24h"', "per 24h")
DAILY_CAP_WAIT_S = 3600

MAX_CONSECUTIVE_429 = 3
UNBLOCK_ATTEMPTS = 3
DEFAULT_BACKOFF_S = 900

_IN_SECONDS = re.compile(r"\bin\s+(\d+)\s+seconds?\b", re.I)
_RESETS_AT = re.compile(r"resets?\s+at\s+(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)", re.I)
_RETRY_AFTER = re.compile(r"retry[_-]?after[\"']?\s*[:=]\s*(\d+)", re.I)
_UNIX_RESET = re.compile(r"(?:x-rate-limit-)?reset[\"']?\s*[:=]\s*(\d{10})", re.I)


def is_same_cell_skip(response: str) -> bool:
    low = (response or "").lower()
    return "skipped" in low and any(m in low for m in SAME_CELL_SKIP_MARKERS)


def is_rate_limited(response: str) -> bool:
    """An X 429 or a same-cell skip: either way the write did not happen and the target stays retryable."""
    low = (response or "").lower()
    return is_same_cell_skip(response) or any(m in low for m in RATE_LIMIT_MARKERS)


def is_daily_cap(response: str) -> bool:
    low = (response or "").lower()
    if any(m in low for m in DAILY_CAP_MARKERS):
        return True
    m = _IN_SECONDS.search(response or "")
    return bool(m and int(m.group(1)) > DAILY_CAP_WAIT_S)


def daily_cap_reset(response: str) -> str | None:
    m = _RESETS_AT.search(response or "")
    return m.group(1) if m else None


def classify(response: str, status: int | None = None, *, ok: bool | None = None,
             mode: Mode = Mode.SOFT_BLOCK) -> Outcome:
    """Classify one write response. ok=False marks a failure reported without an HTTP status."""
    if ok is True or (ok is None and status is not None and 200 <= status < 300):
        return Outcome.OK
    text = response or ""
    low = text.lower()
    if mode is Mode.UNFOLLOW:
        if status in (401, 403) or any(m in low for m in UNFOLLOW_HARD_STOP_MARKERS):
            return Outcome.HARD_STOP
        if status == 429 or any(m in low for m in RATE_LIMIT_MARKERS):
            return Outcome.DAILY_CAP if is_daily_cap(text) else Outcome.RATE_LIMIT_15M
        if status is None or status >= 500:
            return Outcome.TRANSIENT
        return Outcome.TARGET_GONE
    if any(m in low for m in HARD_STOP_MARKERS) or status in (401, 403):
        return Outcome.HARD_STOP
    if is_same_cell_skip(text):
        return Outcome.SKIPPED_IN_CELL
    if any(m in low for m in RATE_LIMIT_MARKERS) or status == 429:
        return Outcome.DAILY_CAP if is_daily_cap(text) else Outcome.RATE_LIMIT_15M
    if any(m in low for m in TARGET_GONE_MARKERS):
        return Outcome.TARGET_GONE
    return Outcome.TRANSIENT


def retry_after_seconds(response: str, *, now: float, rng: random.Random) -> float:
    """Seconds to wait after a 15-minute 429, from the reset named in the response; default about 900 s."""
    text = response or ""
    m = _IN_SECONDS.search(text)
    if m:
        return max(5, min(int(m.group(1)) + rng.randint(4, 10), 1800))
    m = _RESETS_AT.search(text)
    if m:
        delta = int(datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp() - now)
        if 0 <= delta <= 1800:
            return max(5, delta + rng.randint(4, 10))
    m = _RETRY_AFTER.search(text)
    if m:
        return max(15, min(int(m.group(1)) + 10, 1800))
    m = _UNIX_RESET.search(text)
    if m:
        delta = int(m.group(1)) - int(now)
        if 0 < delta <= 1800:
            return delta + 10
    return DEFAULT_BACKOFF_S + rng.randint(10, 30)


def consecutive_429s(responses: list[str]) -> int:
    """Trailing X 429 failures, ignoring same-cell skips. responses are FAIL responses, newest last."""
    n = 0
    for response in reversed(responses):
        if is_same_cell_skip(response):
            continue
        if any(m in (response or "").lower() for m in RATE_LIMIT_MARKERS):
            n += 1
        else:
            break
    return n
