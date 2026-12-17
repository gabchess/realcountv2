import pytest
from realcount import audit

AS_OF = "2026-12-17T00:00:00Z"


def user(uid, **extra):
    base = {"id": uid, "username": f"user{uid}", "created_at": "2020-01-01T00:00:00Z", "description": "hello",
            "public_metrics": {"followers_count": 100, "following_count": 100, "post_count": 50},
            "profile_image_url": "https://example.invalid/u.png", "connection_status": ["followed_by"],
            "verified": False, "protected": False}
    base.update(extra)
    return base


def snapshot(*users, posts=()):
    return {"fetched_at": AS_OF, "users": list(users), "posts": list(posts)}


def test_missing_description_is_not_an_empty_bio():
    row = audit.score_rows(snapshot({k: v for k, v in user("1").items() if k != "description"}))[0]
    assert "empty_bio" not in row["flags"]


def test_post_lookup_wins_over_snowflake_and_sets_recency():
    rows = audit.score_rows(snapshot(user("1", most_recent_post_id="77"),
                                     posts=[{"id": "77", "created_at": "2026-06-01T00:00:00Z"}]))
    assert rows[0]["recency"] == "180_364" and rows[0]["inactive_60"]
    assert "dormant_90d" in rows[0]["flags"]


def test_snowflake_time_is_used_without_a_lookup():
    post_id = str((int(1_700_000_000_000 - audit.SNOWFLAKE_EPOCH_MS) << 22) + 5)
    assert audit.snowflake_time(post_id).year == 2023
    assert audit.last_post({"most_recent_post_id": post_id}, {})[1] == "post_id_snowflake"


def test_tweet_count_is_accepted_for_post_count():
    u = user("1", public_metrics={"followers_count": 1, "following_count": 1, "tweet_count": 0})
    assert audit.score_rows(snapshot(u))[0]["recency"] == "never_posted"


def test_summary_counts_each_follower_once_and_guards_kept_accounts():
    bot = dict(description="", profile_image_url="https://x.invalid/default_profile_images/a.png",
               public_metrics={"followers_count": 1, "following_count": 1, "post_count": 0})
    rows = audit.score_rows(snapshot(
        user("1"),
        user("2", **bot),
        user("3", **bot, connection_status=["following"]),
        user("4", most_recent_post_id="9"),
    ))
    rows[3]["inactive_60"] = True  # force: inactive only
    s = audit.summarize(rows, AS_OF)
    assert s["likely_bot"] == 2 and s["likely_bot_and_inactive_60"] == 2
    assert s["flagged"] == s["inactive_60"] + s["likely_bot"] - s["likely_bot_and_inactive_60"] == 3
    assert s["not_flagged"] == 1
    assert s["flagged_guarded"] == 1 and s["removal_pool"] == 2
    assert [r["id"] for r in audit.removal_candidates(rows)] == ["2", "4"]
    assert "username" not in str(s) and "user1" not in str(s)


@pytest.mark.parametrize("drop", ["connection_status", "verified", "protected"])
def test_missing_guard_fields_keep_the_account_out_of_candidates(drop):
    bot = dict(description="", profile_image_url="https://x.invalid/default_profile_images/a.png",
               public_metrics={"followers_count": 1, "following_count": 1, "post_count": 0})
    row = {k: v for k, v in user("2", **bot).items() if k != drop}
    rows = audit.score_rows(snapshot(row, user("3", **bot)))
    assert rows[0]["bot_class"] == "likely_bot"
    assert [r["id"] for r in audit.removal_candidates(rows)] == ["3"]


@pytest.mark.parametrize("field", ["verified", "protected", "connection_status"])
def test_null_guard_fields_fail_closed(field):
    bot = dict(description="", public_metrics={"followers_count": 1, "following_count": 1, "post_count": 0})
    rows = audit.score_rows(snapshot(user("2", **bot, **{field: None})))
    assert audit.kept(rows[0]) and audit.removal_candidates(rows) == []
