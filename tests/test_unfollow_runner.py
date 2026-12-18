import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from realcount import export
from realcount.cli import app
from realcount.runner import RunError
from realcount.unfollow_runner import UnfollowRunner, execute_unfollows
from realcount.x_api import XError


def _rows(n=3):
    return [{"id": str(100000 + i), "username": f"user_{i}"} for i in range(1, n + 1)]


def test_freeze_validates_count_duplicates_and_digest(tmp_path):
    run_dir = tmp_path / "run"
    runner = UnfollowRunner(run_dir)
    with pytest.raises(RunError, match="does not match"):
        runner.freeze(_rows(2), 3)
    with pytest.raises(RunError, match="Duplicate"):
        runner.freeze([{"id": "101", "username": "a"}, {"id": "101", "username": "b"}], 2)

    digest = runner.freeze(_rows(2), 2)
    assert len(digest) == 64
    assert runner.stats() == {"targets": 2, "done": 0, "failed": 0, "remaining": 2, "stopped": False}

    # Tampering with targets.csv is detected
    (run_dir / "targets.csv").write_text("seq,id,username\n1,999,tampered\n", encoding="utf-8")
    with pytest.raises(RunError, match="digest"):
        runner.targets()


def test_execute_unfollows_dry_run_default_makes_no_calls(tmp_path):
    runner = UnfollowRunner(tmp_path / "run")
    runner.freeze(_rows(3), 3)

    class FailClient:
        def unfollow(self, owner, target):
            raise AssertionError("Dry run must never call X")

    res = execute_unfollows(runner, FailClient(), "999", daily_cap=2)
    assert res["mode"] == "dry_run"
    assert res["would_unfollow"] == 2
    assert res["done"] == 0 and res["remaining"] == 3


def test_execute_unfollows_daily_cap_clean_exit_and_resume(tmp_path):
    runner = UnfollowRunner(tmp_path / "run", pace_s=0.0)
    runner.freeze(_rows(3), 3)
    called = []

    class FakeClient:
        def unfollow(self, owner, target):
            called.append((owner, target))

    res1 = execute_unfollows(runner, FakeClient(), "999", live=True, daily_cap=2, sleep_fn=lambda _: None)
    assert res1["state"] == "cap_reached"
    assert res1["succeeded_this_run"] == 2
    assert res1["remaining"] == 1
    assert res1["stopped"] is False  # clean cap exit does NOT write STOP

    # Next day resumes and finishes cleanly
    res2 = execute_unfollows(runner, FakeClient(), "999", live=True, daily_cap=2, sleep_fn=lambda _: None)
    assert res2["state"] == "done"
    assert res2["succeeded_this_run"] == 1
    assert res2["done"] == 3 and res2["remaining"] == 0
    assert len(called) == 3


def test_execute_unfollows_429_backoff_then_succeed(tmp_path):
    runner = UnfollowRunner(tmp_path / "run", pace_s=0.0)
    runner.freeze(_rows(1), 1)
    sleeps = []
    attempts = {"n": 0}

    class FlakyClient:
        def unfollow(self, owner, target):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise XError("X returned HTTP 429.", status=429, retry_after=12)

    res = execute_unfollows(runner, FlakyClient(), "999", live=True, sleep_fn=sleeps.append)
    assert res["state"] == "done"
    assert res["rate_limit_waits"] == 1
    assert sleeps == [12.0]


@pytest.mark.parametrize("status,msg", [
    (401, "X returned HTTP 401."),
    (403, "X returned HTTP 403."),
    (400, "Account is locked pending challenge."),
])
def test_execute_unfollows_hard_stops_on_401_403_lock(tmp_path, status, msg):
    runner = UnfollowRunner(tmp_path / "run", pace_s=0.0)
    runner.freeze(_rows(2), 2)
    calls = []

    class RefusalClient:
        def unfollow(self, owner, target):
            calls.append(target)
            raise XError(msg, status=status)

    res = execute_unfollows(runner, RefusalClient(), "999", live=True, sleep_fn=lambda _: None)
    assert res["state"] == "stopped"
    assert res["stopped"] is True
    assert len(calls) == 1  # halted immediately on first refusal


def test_unfollow_run_snapshot_masks_handles_and_drops_ids(tmp_path):
    runner = UnfollowRunner(tmp_path / "run", pace_s=0.0)
    runner.freeze([{"id": "1234567890", "username": "secret_user"}], 1)
    runner.record("1", True, "unfollowed", status_code=200)
    snap = export.unfollow_run_snapshot(
        runner.targets(),
        runner.journal(),
        stop_reason=None,
        updated_at="2026-12-18T14:00:00+00:00",
    )
    text = json.dumps(snap)
    assert "secret_user" not in text and "1234567890" not in text
    assert snap["state"] == "done" and snap["done"] == 1
    assert snap["recent"][0]["handle_masked"] == "@s\u2022\u2022\u2022\u2022\u2022r"


def test_cli_pipeline_following_end_to_end(tmp_path):
    cli = CliRunner()
    snap_path = tmp_path / "following.json"
    snap_path.write_text(json.dumps({
        "fetched_at": "2026-12-18T12:00:00Z",
        "users": [
            {
                "id": "1001", "username": "dormant_a", "verified": False, "protected": False,
                "connection_status": ["following"], "most_recent_post_id": "10",
                "public_metrics": {"followers_count": 10, "following_count": 5, "post_count": 3},
            },
            {
                "id": "1002", "username": "active_b", "verified": False, "protected": False,
                "connection_status": ["following", "followed_by"], "most_recent_post_id": "20",
                "public_metrics": {"followers_count": 10, "following_count": 5, "post_count": 3},
            },
        ],
        "posts": [
            {"id": "10", "created_at": "2026-09-01T00:00:00Z"},
            {"id": "20", "created_at": "2026-12-15T00:00:00Z"},
        ],
    }), encoding="utf-8")

    audit_dir = tmp_path / "audit"
    r1 = cli.invoke(app, ["pipeline", "following", "audit", str(snap_path), "--out-dir", str(audit_dir)])
    assert r1.exit_code == 0, r1.output
    out1 = json.loads(r1.output)
    assert out1["selected_candidates"] == 1

    run_dir = tmp_path / "run"
    r2 = cli.invoke(app, ["pipeline", "following", "freeze", str(run_dir), str(audit_dir / "candidates.csv"), "--approve", "1"])
    assert r2.exit_code == 0, r2.output

    r3 = cli.invoke(app, ["pipeline", "following", "run", str(run_dir), "--owner-id", "999"])
    assert r3.exit_code == 0, r3.output
    assert json.loads(r3.output)["mode"] == "dry_run"

    web_dir = tmp_path / "web"
    r4 = cli.invoke(app, [
        "pipeline", "following", "export", str(web_dir), "--owner", "gabe_onchain",
        "--summary", str(audit_dir / "summary.json"), "--run-dir", str(run_dir), "--approved", "1",
    ])
    assert r4.exit_code == 0, r4.output
    assert (web_dir / "following-snapshot.json").exists()
    assert (web_dir / "following-run.json").exists()
