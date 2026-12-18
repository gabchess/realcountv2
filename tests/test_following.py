import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from realcount import export, following
from realcount.x_api import HTTPS, Response, XClient, XError


def _user(uid, username, *, post_id=None, post_count=10, mutual=False, verified=False,
          verified_type="none", protected=False, omit_connection=False):
    row = {
        "id": str(uid),
        "username": username,
        "verified": verified,
        "verified_type": verified_type,
        "protected": protected,
        "public_metrics": {"followers_count": 50, "following_count": 20, "post_count": post_count},
    }
    if post_id is not None:
        row["most_recent_post_id"] = str(post_id)
    if not omit_connection:
        row["connection_status"] = ["following", "followed_by"] if mutual else ["following"]
    return row


def _sample_snapshot():
    return {
        "fetched_at": "2026-12-18T12:00:00Z",
        "users": [
            _user("1001", "active_u", post_id="10", mutual=True),
            _user("1002", "d45_nonmut", post_id="20", mutual=False),
            _user("1003", "d120_mut", post_id="30", mutual=True),
            _user("1004", "d250_ver", post_id="40", mutual=False, verified=False, verified_type="blue"),
            _user("1005", "d400_prot", post_id="50", mutual=False, protected=True),
            _user("1006", "zero_u", post_id=None, post_count=0, mutual=False),
            _user("1007", "unresolved_u", post_id="1800000000000000000", post_count=42, mutual=False),
        ],
        "posts": [
            {"id": "10", "created_at": "2026-12-10T12:00:00Z"},  # 8d -> active
            {"id": "20", "created_at": "2026-11-03T12:00:00Z"},  # 45d -> 31_90
            {"id": "30", "created_at": "2026-08-20T12:00:00Z"},  # 120d -> 91_180
            {"id": "40", "created_at": "2026-04-12T12:00:00Z"},  # 250d -> 181_365
            {"id": "50", "created_at": "2025-11-10T12:00:00Z"},  # 403d -> 365plus
        ],
    }


def test_classify_following_buckets_and_statuses():
    rows = following.classify_following(_sample_snapshot(), inactive_days=30)
    by_id = {r["id"]: r for r in rows}
    assert by_id["1001"]["status"] == "active" and by_id["1001"]["bucket"] == "lt30"
    assert by_id["1002"]["status"] == "inactive_post" and by_id["1002"]["bucket"] == "31_90"
    assert by_id["1003"]["bucket"] == "91_180" and by_id["1003"]["mutual"] is True
    assert by_id["1004"]["bucket"] == "181_365" and by_id["1004"]["verified"] is True
    assert by_id["1005"]["bucket"] == "365plus" and by_id["1005"]["protected"] is True
    assert by_id["1006"]["status"] == "zero_tweet" and by_id["1006"]["confirmed_inactive"] is True
    assert by_id["1007"]["status"] == "unresolved_post" and by_id["1007"]["confirmed_inactive"] is False
    assert by_id["1007"]["snowflake_days"] is not None


def test_guardrails_and_fail_closed():
    rows = following.classify_following(_sample_snapshot())
    # Default: protect_mutuals=True -> excludes 1003 (mutual) and 1007 (unresolved)
    c1 = following.unfollow_candidates(rows, following.Guardrails(protect_mutuals=True))
    assert {r["id"] for r in c1} == {"1002", "1004", "1005", "1006"}
    # Zero-tweet sorts first, then longest inactive descending
    assert c1[0]["id"] == "1006"
    assert c1[1]["id"] == "1005"

    # Unfollow all confirmed inactive >30d (including mutuals)
    c2 = following.unfollow_candidates(rows, following.Guardrails(protect_mutuals=False))
    assert {r["id"] for r in c2} == {"1002", "1003", "1004", "1005", "1006"}

    # Protect mutuals + verified + protected
    c3 = following.unfollow_candidates(
        rows,
        following.Guardrails(protect_mutuals=True, protect_verified=True, protect_protected=True),
    )
    assert {r["id"] for r in c3} == {"1002", "1006"}

    # Fail closed when connection_status is missing (mutual=None)
    missing_conn = {
        "fetched_at": "2026-12-18T12:00:00Z",
        "users": [_user("2001", "unknown_mut", post_id=None, post_count=0, omit_connection=True)],
        "posts": [],
    }
    r_missing = following.classify_following(missing_conn)
    assert r_missing[0]["mutual"] is None
    assert following.unfollow_candidates(r_missing, following.Guardrails(protect_mutuals=True)) == []
    assert len(following.unfollow_candidates(r_missing, following.Guardrails(protect_mutuals=False))) == 1


def test_normalize_multipage_envelope_and_dedupe():
    raw = {
        "fetched_at": "2026-12-18T12:00:00Z",
        "pages": [
            {
                "data": [_user("1001", "a", post_id="10")],
                "includes": {"tweets": [{"id": "10", "created_at": "2026-10-01T00:00:00Z"}]},
            },
            {
                "data": [_user("1001", "a", post_id="10"), _user("1002", "b", post_id=None, post_count=0)],
                "includes": {"tweets": []},
            },
        ],
    }
    rows = following.classify_following(raw)
    assert len(rows) == 2
    assert {r["status"] for r in rows} == {"inactive_post", "zero_tweet"}


def test_summarize_and_public_export_have_no_leaks():
    rows = following.classify_following(_sample_snapshot())
    summary = following.summarize_following(rows, "2026-12-18T12:00:00Z", owner_handle="owner")
    assert summary["total_following"] == 7
    assert summary["active"] == 1
    assert summary["confirmed_inactive"] == 5
    assert summary["unresolved_post"] == 1
    scenarios = summary["guardrail_scenarios"]
    for key, value in {"protect_mutuals": 4, "unfollow_all": 5, "protect_mutuals_and_verified": 3,
                       "protect_mutuals_verified_and_protected": 2}.items():
        assert scenarios[key] == value
    # S4: all 8 guardrail combinations are exported and agree with Guardrails.
    import itertools
    for m, v, p in itertools.product((False, True), repeat=3):
        expected = len(following.unfollow_candidates(
            rows, following.Guardrails(protect_mutuals=m, protect_verified=v, protect_protected=p)))
        assert scenarios[following.guardrail_key(m, v, p)] == expected
    assert scenarios["verified"] == 4 and scenarios["protected"] == 4
    snap = export.following_snapshot(summary, "@owner", approved=4)
    assert snap["owner_handle"] == "owner"
    assert snap["approved_for_unfollow"] == 4
    export.assert_public(snap, "owner")


def test_xclient_following_page_and_unfollow():
    calls = []

    def send(method, path, headers, body):
        calls.append((method, path))
        if method == "GET":
            payload = {
                "data": [{
                    "id": "555",
                    "username": "someone",
                    "verified": False,
                    "verified_type": "blue",
                    "protected": False,
                    "most_recent_post_id": "99",
                    "connection_status": ["following", "followed_by"],
                    "public_metrics": {"followers_count": 10, "following_count": 5, "post_count": 2},
                }],
                "includes": {"tweets": [{"id": "99", "created_at": "2026-10-01T00:00:00Z"}]},
                "meta": {"result_count": 1},
            }
            return Response(200, {}, json.dumps(payload).encode())
        return Response(200, {}, b'{"data":{"following":false}}')

    client = XClient("fixture", send)
    users, nxt = client.following_page("101", 100)
    assert nxt is None and len(users) == 1
    assert users[0]["verified_type"] == "blue"
    assert users[0]["last_post_at"] == "2026-10-01T00:00:00Z"
    assert "verified_type" in calls[0][1]

    client.unfollow("101", "555")
    assert calls[1] == ("DELETE", "/2/users/101/following/555")

    bad_client = XClient("fixture", lambda *a: Response(200, {}, b'{"data":{"following":true}}'))
    with pytest.raises(XError, match="ambiguous"):
        bad_client.unfollow("101", "555")

def _dated_snapshot(days_by_id):
    users, posts = [], []
    for i, days in days_by_id.items():
        pid = str(9000 + i)
        users.append(_user(str(3000 + i), f"u{i}", post_id=pid))
        stamp = datetime(2026, 12, 18, 12, tzinfo=timezone.utc) - timedelta(days=days)
        posts.append({"id": pid, "created_at": stamp.strftime("%Y-%m-%dT%H:%M:%SZ")})
    return {"fetched_at": "2026-12-18T12:00:00Z", "users": users, "posts": posts}


def test_o1_default_threshold_keeps_lt30_bucket():
    rows = following.classify_following(_dated_snapshot({1: 5, 2: 45}))
    assert [r["bucket"] for r in rows] == ["lt30", "31_90"]
    assert "active" not in following.summarize_following(rows, "2026-12-18T12:00:00Z")["buckets"]


def test_o1_custom_threshold_labels_buckets_correctly():
    snap = _dated_snapshot({1: 45, 2: 25, 3: 10})
    rows = following.classify_following(snap, inactive_days=60)
    assert [(r["status"], r["bucket"]) for r in rows] == [
        ("active", "active"), ("active", "active"), ("active", "active")]
    summary = following.summarize_following(rows, snap["fetched_at"], inactive_days=60)
    assert summary["buckets"]["active"] == 3 and "lt30" not in summary["buckets"]

    rows = following.classify_following(snap, inactive_days=20)
    assert [(r["status"], r["bucket"]) for r in rows] == [
        ("inactive_post", "31_90"), ("inactive_post", "inactive_le30"), ("active", "active")]
    summary = following.summarize_following(rows, snap["fetched_at"], inactive_days=20)
    assert summary["buckets"]["inactive_le30"] == 1 and summary["active"] == 1
