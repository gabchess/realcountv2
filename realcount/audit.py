"""Score a follower snapshot with realcount.signals and summarize it.

Input is the X API v2 user shape (the same rows the live reader and an X connector return):
{"fetched_at": ISO time, "users": [...], "posts": [{"id", "created_at"}], "errors": [...]}.
No network and no writes. The summary carries counts only, never handles or ids.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Iterable, Mapping

from . import signals

SNOWFLAKE_EPOCH_MS = 1288834974657
INACTIVE_DAYS = 60
INACTIVE_BUCKETS = frozenset({"60_179", "180_364", "365plus", "never_posted"})
RECENCY_BUCKETS = ("lt30", "30_59", "60_179", "180_364", "365plus", "never_posted", "unknown", "protected_unknown")


def snowflake_time(post_id: str) -> datetime:
    """Creation time encoded in an X post id (millisecond precision)."""
    return datetime.fromtimestamp(((int(post_id) >> 22) + SNOWFLAKE_EPOCH_MS) / 1000, tz=timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def last_post(user: Mapping, post_times: Mapping[str, str]) -> tuple[str | None, str]:
    """Last post time and where it came from: the post lookup, else the id's embedded time."""
    if isinstance(user.get("last_post_at"), str):
        return user["last_post_at"], "api_created_at"
    post_id = user.get("most_recent_post_id")
    if not isinstance(post_id, str) or not post_id.isdigit():
        return None, "none"
    if post_id in post_times:
        return post_times[post_id], "api_created_at"
    return _iso(snowflake_time(post_id)), "post_id_snowflake"


def is_mutual(user: Mapping) -> bool | None:
    """True or False when connection_status was observed, None when it is missing or malformed."""
    status = user.get("connection_status")
    if not isinstance(status, (list, tuple)) or not all(isinstance(v, str) for v in status):
        return None
    return "following" in status


def observed_bool(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def post_count(metrics: Mapping) -> object:
    return metrics.get("post_count", metrics.get("tweet_count"))


def observation(user: Mapping, last_post_at: str | None, *, guarded: bool) -> signals.Observation:
    metrics = user.get("public_metrics") or {}
    image = user.get("profile_image_url")
    return signals.Observation.from_properties(
        {
            "id": user["id"],
            "username": user.get("username"),
            # A missing description stays None so it is never scored as an empty bio.
            "bio": user.get("description"),
            "created_at": user.get("created_at"),
            "followers": metrics.get("followers_count"),
            "following": metrics.get("following_count"),
            "posts": post_count(metrics),
            "default_avatar": ("default_profile_images" in image) if isinstance(image, str) else None,
            "last_post_at": last_post_at,
        },
        protection=("mutual",) if guarded and is_mutual(user) else (),
    )


def recency_bucket(user: Mapping, last_post_at: str | None, as_of: datetime) -> str:
    if post_count(user.get("public_metrics") or {}) == 0:
        return "never_posted"
    last = signals.timestamp(last_post_at)
    if last is None:
        return "protected_unknown" if user.get("protected") else "unknown"
    days = (as_of - last).total_seconds() / 86400
    for limit, bucket in ((30, "lt30"), (60, "30_59"), (180, "60_179"), (365, "180_364")):
        if days < limit:
            return bucket
    return "365plus"


def bot_class(raw: signals.ScoredAccount) -> str:
    """likely_bot: low_signal tier. suspicious: any non-activity flag. Otherwise real_looking."""
    if raw.tier == "low_signal":
        return "likely_bot"
    if any(signals.BY_CODE[f.code].dimension != "activity" for f in raw.flags):
        return "suspicious"
    return "real_looking"


def score_rows(snapshot: Mapping) -> list[dict]:
    """One scored row per follower. Rows hold ids and handles: keep them local and private."""
    as_of = signals.as_of_time(snapshot["fetched_at"])
    post_times = {p["id"]: p["created_at"] for p in snapshot.get("posts", ())}
    rows = []
    for user in snapshot["users"]:
        last, source = last_post(user, post_times)
        raw = signals.score_account(observation(user, last, guarded=False), as_of)
        bucket = recency_bucket(user, last, as_of)
        rows.append({
            "id": user["id"], "username": user.get("username"),
            "verified": observed_bool(user.get("verified")), "protected": observed_bool(user.get("protected")),
            "mutual": is_mutual(user), "last_post_source": source, "recency": bucket,
            "inactive_60": bucket in INACTIVE_BUCKETS, "score": raw.score, "tier": raw.tier,
            "flags": [f.code for f in raw.flags], "bot_class": bot_class(raw),
        })
    return rows


def flagged(row: Mapping) -> bool:
    return row["bot_class"] == "likely_bot" or row["inactive_60"]


def kept(row: Mapping) -> bool:
    """Never removal candidates: mutuals, verified and protected accounts.

    Fails closed: a guard that was not observed (None) keeps the account."""
    return any(row[k] is not False for k in ("mutual", "verified", "protected"))


def removal_candidates(rows: Iterable[Mapping]) -> list[Mapping]:
    """Flagged and not kept, highest score first. The owner still approves the list."""
    pool = [r for r in rows if flagged(r) and not kept(r)]
    return sorted(pool, key=lambda r: (-r["score"], r["id"]))


def summarize(rows: list[Mapping], snapshot_utc: str, owner_handle: str | None = None) -> dict:
    """AuditSnapshot: aggregate counts only."""
    count = Counter
    likely_bot = sum(r["bot_class"] == "likely_bot" for r in rows)
    inactive = sum(r["inactive_60"] for r in rows)
    both = sum(r["inactive_60"] and r["bot_class"] == "likely_bot" for r in rows)
    recency = count(r["recency"] for r in rows)
    return {
        "owner_handle": owner_handle,
        "snapshot_utc": snapshot_utc,
        "scoring": {"module": signals.MANAGED_BY, "version": signals.SCORING_VERSION,
                    "threshold": signals.THRESHOLD, "min_dimensions": signals.MIN_DIMENSIONS},
        "total_audited": len(rows),
        "inactive_60": inactive,
        "likely_bot": likely_bot,
        "likely_bot_and_inactive_60": both,
        "flagged": inactive + likely_bot - both,
        "not_flagged": len(rows) - (inactive + likely_bot - both),
        "mutuals": sum(r["mutual"] is True for r in rows),
        "verified": sum(r["verified"] is True for r in rows),
        "protected": sum(r["protected"] is True for r in rows),
        "flagged_guarded": sum(flagged(r) and kept(r) for r in rows),
        "removal_pool": sum(flagged(r) and not kept(r) for r in rows),
        "recency": {b: recency.get(b, 0) for b in RECENCY_BUCKETS},
        "flag_counts": dict(count(f for r in rows for f in r["flags"]).most_common()),
    }
