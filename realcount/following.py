"""Classify accounts the owner follows by posting inactivity (>N days) and guardrails.

Input is an X API v2 following snapshot:
  {"fetched_at": ISO time, "users": [...], "posts": [{"id", "created_at"}]}
or a raw multi-page response envelope:
  {"fetched_at": ISO time, "pages": [{"data": [...], "includes": {"tweets": [...]}}]}

No network and no writes. Summaries carry aggregate counts only, never handles or ids.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Mapping

from . import audit, signals

DEFAULT_INACTIVE_DAYS = 30
VERIFIED_ACTIVE_TYPES = frozenset({"blue", "business", "government"})
INACTIVITY_BUCKETS = ("lt30", "active", "inactive_le30", "31_90", "91_180", "181_365", "365plus",
                      "zero_tweet", "unresolved_post")


@dataclass(frozen=True)
class Guardrails:
    """Configurable protection rules for selecting Following unfollow candidates.

    Any enabled guardrail fails closed: if the field was not observed (None), the account is kept.
    """
    protect_mutuals: bool = True
    protect_verified: bool = False
    protect_protected: bool = False
    include_unresolved: bool = False


def is_mutual_following(user: Mapping) -> bool | None:
    """On a Following list, a mutual follows the owner back (followed_by in connection_status)."""
    status = user.get("connection_status")
    if not isinstance(status, (list, tuple)) or not all(isinstance(v, str) for v in status):
        return None
    return "followed_by" in status


def is_verified_account(user: Mapping) -> bool | None:
    """True when verified is True or verified_type is blue/business/government; None if unobserved."""
    vtype = user.get("verified_type")
    if isinstance(vtype, str) and vtype in VERIFIED_ACTIVE_TYPES:
        return True
    verified = audit.observed_bool(user.get("verified"))
    if verified is not None:
        return verified
    if isinstance(vtype, str) and vtype == "none":
        return False
    return None


def normalize_snapshot(payload: Mapping) -> dict:
    """Accept either a flat snapshot {fetched_at, users, posts} or raw {fetched_at, pages: [...]}."""
    fetched_at = payload["fetched_at"]
    if "users" in payload:
        return {
            "fetched_at": fetched_at,
            "users": list(payload["users"]),
            "posts": list(payload.get("posts", ())),
        }
    if "pages" not in payload:
        raise ValueError("Following snapshot must contain 'users' or 'pages'.")
    users: list[dict] = []
    seen_ids: set[str] = set()
    posts: dict[str, str] = {}
    for page in payload["pages"]:
        includes = page.get("includes") or {}
        for post in includes.get("posts", includes.get("tweets", ())):
            if isinstance(post, Mapping) and post.get("id") and post.get("created_at"):
                posts[str(post["id"])] = str(post["created_at"])
        for row in page.get("data", ()):
            uid = str(row["id"])
            if uid not in seen_ids:
                seen_ids.add(uid)
                users.append(dict(row))
    return {
        "fetched_at": fetched_at,
        "users": users,
        "posts": [{"id": pid, "created_at": ts} for pid, ts in posts.items()],
    }


def _resolved_post_time(user: Mapping, post_times: Mapping[str, str]) -> str | None:
    """Return API-confirmed last post timestamp, or None when unresolved."""
    if isinstance(user.get("last_post_at"), str):
        return user["last_post_at"]
    post_id = user.get("most_recent_post_id")
    if isinstance(post_id, str) and post_id.isdigit() and post_id in post_times:
        return post_times[post_id]
    return None


def _snowflake_days(user: Mapping, as_of: datetime) -> float | None:
    post_id = user.get("most_recent_post_id")
    if not isinstance(post_id, str) or not post_id.isdigit():
        return None
    dt = audit.snowflake_time(post_id)
    return round((as_of - dt).total_seconds() / 86400, 1)


def classify_account(
    user: Mapping,
    post_times: Mapping[str, str],
    as_of: datetime,
    *,
    inactive_days: int = DEFAULT_INACTIVE_DAYS,
) -> dict:
    """Classify one followed account. Returns a private row (contains id and username)."""
    if inactive_days < 1:
        raise ValueError("inactive_days must be at least 1.")
    metrics = user.get("public_metrics") or {}
    posts = audit.post_count(metrics)
    last_post_at = _resolved_post_time(user, post_times)
    last_dt = signals.timestamp(last_post_at)
    days_since = round((as_of - last_dt).total_seconds() / 86400, 1) if last_dt is not None else None

    if last_dt is not None and days_since is not None:
        if days_since <= inactive_days:
            status = "active"
            # lt30 names the default 30-day threshold; other thresholds get a neutral label.
            bucket = "lt30" if inactive_days == DEFAULT_INACTIVE_DAYS else "active"
        else:
            status = "inactive_post"
            if days_since <= 30:
                # Only reachable when inactive_days < 30: inactive, yet no older than 30 days.
                bucket = "inactive_le30"
            elif days_since <= 90:
                bucket = "31_90"
            elif days_since <= 180:
                bucket = "91_180"
            elif days_since <= 365:
                bucket = "181_365"
            else:
                bucket = "365plus"
    elif posts == 0 and not user.get("most_recent_post_id"):
        status = "zero_tweet"
        bucket = "zero_tweet"
    else:
        status = "unresolved_post"
        bucket = "unresolved_post"

    confirmed_inactive = status in ("inactive_post", "zero_tweet")
    return {
        "id": str(user["id"]),
        "username": user.get("username"),
        "status": status,
        "bucket": bucket,
        "confirmed_inactive": confirmed_inactive,
        "last_post_at": last_post_at,
        "days_since_last_post": days_since,
        "snowflake_days": None if last_dt is not None else _snowflake_days(user, as_of),
        "post_count": posts,
        "followers_count": metrics.get("followers_count"),
        "following_count": metrics.get("following_count"),
        "mutual": is_mutual_following(user),
        "verified": is_verified_account(user),
        "protected": audit.observed_bool(user.get("protected")),
    }


def classify_following(snapshot: Mapping, *, inactive_days: int = DEFAULT_INACTIVE_DAYS) -> list[dict]:
    """Classify every followed account in SNAPSHOT. Rows hold ids/handles: keep local and private."""
    norm = normalize_snapshot(snapshot)
    as_of = signals.as_of_time(norm["fetched_at"])
    post_times = {str(p["id"]): str(p["created_at"]) for p in norm.get("posts", ())}
    return [classify_account(u, post_times, as_of, inactive_days=inactive_days) for u in norm["users"]]


def is_protected_by(row: Mapping, guardrails: Guardrails) -> bool:
    """True when any active guardrail protects ROW (fails closed when the field is None)."""
    if guardrails.protect_mutuals and row.get("mutual") is not False:
        return True
    if guardrails.protect_verified and row.get("verified") is not False:
        return True
    if guardrails.protect_protected and row.get("protected") is not False:
        return True
    return False


def is_unfollow_eligible(row: Mapping, guardrails: Guardrails = Guardrails()) -> bool:
    """True when ROW is inactive under GUARDRAILS and not protected by any active guard."""
    inactive = row["confirmed_inactive"] or (guardrails.include_unresolved and row["status"] == "unresolved_post")
    return bool(inactive) and not is_protected_by(row, guardrails)


def unfollow_candidates(rows: Iterable[Mapping], guardrails: Guardrails = Guardrails()) -> list[dict]:
    """Eligible Following accounts ordered deterministically: longest-inactive first, then id."""
    eligible = [dict(r) for r in rows if is_unfollow_eligible(r, guardrails)]

    def sort_key(r: Mapping) -> tuple[int, float, str]:
        # zero_tweet first, then longest days_since_last_post descending, then id ascending
        if r["status"] == "zero_tweet":
            return (0, 0.0, str(r["id"]))
        days = r.get("days_since_last_post")
        if days is not None:
            return (1, -float(days), str(r["id"]))
        return (2, 0.0, str(r["id"]))

    return sorted(eligible, key=sort_key)


def summarize_following(
    rows: list[Mapping],
    snapshot_utc: str,
    owner_handle: str | None = None,
    *,
    inactive_days: int = DEFAULT_INACTIVE_DAYS,
) -> dict:
    """Aggregate-only Following inactivity summary (zero handles or account ids)."""
    counts = Counter(r["bucket"] for r in rows)
    # Drop threshold-specific buckets that do not apply, so the default summary is unchanged.
    buckets = {b: counts.get(b, 0) for b in INACTIVITY_BUCKETS
               if b not in ("lt30", "active", "inactive_le30") or counts.get(b, 0)}
    confirmed = [r for r in rows if r["confirmed_inactive"]]
    unresolved = [r for r in rows if r["status"] == "unresolved_post"]

    return {
        "owner_handle": owner_handle,
        "snapshot_utc": snapshot_utc,
        "inactive_days": inactive_days,
        "total_following": len(rows),
        "active": sum(r["status"] == "active" for r in rows),
        "confirmed_inactive": len(confirmed),
        "unresolved_post": len(unresolved),
        "buckets": buckets,
        "within_inactive": {
            "mutuals": sum(r["mutual"] is True for r in confirmed),
            "non_mutuals": sum(r["mutual"] is False for r in confirmed),
            "verified": sum(r["verified"] is True for r in confirmed),
            "protected": sum(r["protected"] is True for r in confirmed),
            "zero_tweet": sum(r["status"] == "zero_tweet" for r in confirmed),
        },
        "guardrail_scenarios": _guardrail_scenarios(rows),
    }


def guardrail_key(mutuals: bool, verified: bool, protected: bool) -> str:
    """Scenario key for one guardrail combination: 'none' or the enabled guards joined by '_'."""
    parts = [name for name, on in zip(("mutuals", "verified", "protected"), (mutuals, verified, protected)) if on]
    return "_".join(parts) or "none"


def _guardrail_scenarios(rows: list[Mapping]) -> dict:
    """Candidate counts for all 8 guardrail combinations, plus the Round 1 legacy aliases."""
    import itertools

    combos = {
        guardrail_key(m, v, p): len(unfollow_candidates(
            rows, Guardrails(protect_mutuals=m, protect_verified=v, protect_protected=p)))
        for m, v, p in itertools.product((False, True), repeat=3)
    }
    return {
        **combos,
        "protect_mutuals": combos["mutuals"],
        "unfollow_all": combos["none"],
        "protect_mutuals_and_verified": combos["mutuals_verified"],
        "protect_mutuals_verified_and_protected": combos["mutuals_verified_protected"],
    }
