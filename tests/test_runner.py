import json
import os
import random
import stat

import pytest

from realcount.runner import Runner, RunError


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


def make(tmp_path, n=3):
    clock = Clock()
    runner = Runner(tmp_path / "run", clock=clock, rng=random.Random(1))
    runner.freeze([{"id": str(100 + i), "username": f"acct{i}", "mutual": "false", "verified": "false", "protected": "false"} for i in range(n)], n)
    return runner, clock


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def test_freeze_requires_the_typed_count_and_refuses_kept_accounts(tmp_path):
    runner = Runner(tmp_path / "a")
    with pytest.raises(RunError):
        runner.freeze([{"id": "1", "username": "a"}], 2)
    with pytest.raises(RunError):
        runner.freeze([{"id": "1", "username": "a", "mutual": "true"}], 1)
    with pytest.raises(RunError):
        runner.freeze([{"id": "1"}, {"id": "1"}], 2)


def test_freeze_once_with_private_files(tmp_path):
    runner, _ = make(tmp_path)
    assert mode(runner.dir / "targets.csv") == 0o600 and mode(runner.dir / "journal.jsonl") == 0o600
    with pytest.raises(RunError):
        runner.freeze([{"id": "9", "username": "z"}], 1)


def test_block_then_unblock_with_paced_waits(tmp_path):
    runner, _ = make(tmp_path)
    step = runner.next()
    assert (step.action, step.seq) == ("block", "1")
    after_block = runner.record("1", "block", True, '{"data":{"blocking":true}}')
    assert after_block.action == "unblock" and 5 <= after_block.wait_s <= 20
    after_unblock = runner.record("1", "unblock", True, '{"data":{"blocking":false}}')
    assert (after_unblock.action, after_unblock.seq) == ("block", "2") and 30 <= after_unblock.wait_s <= 40


def test_out_of_order_records_are_refused(tmp_path):
    runner, _ = make(tmp_path)
    with pytest.raises(RunError):
        runner.record("2", "block", True, "ok")
    with pytest.raises(RunError):
        runner.record("1", "unblock", True, "ok")


@pytest.mark.parametrize("response", ["403 Forbidden", "401", "account locked", "complete the challenge"])
def test_hard_stop_on_refusals(tmp_path, response):
    runner, _ = make(tmp_path)
    step = runner.record("1", "block", False, response)
    assert step.action == "STOP"
    assert runner.next().action == "STOP"
    assert (runner.dir / "STOP").exists() and mode(runner.dir / "STOP") == 0o600


def test_unblock_is_never_skipped_and_retries_three_times(tmp_path):
    runner, _ = make(tmp_path)
    runner.record("1", "block", True, "ok")
    first = runner.record("1", "unblock", False, "timeout")
    assert (first.action, first.seq, first.wait_s) == ("unblock", "1", 10.0)
    assert runner.record("1", "unblock", False, "timeout").action == "unblock"
    third = runner.record("1", "unblock", False, "timeout")
    assert third.action == "unblock" and third.seq == "1"  # cleanup stays available while stopped
    assert (runner.dir / "STOP").exists() and "still blocked" in (runner.dir / "STOP").read_text()
    assert runner.stats()["blocked_not_unblocked"] == 1


def test_a_failed_block_moves_on(tmp_path):
    runner, _ = make(tmp_path)
    step = runner.record("1", "block", False, "not found")
    assert (step.action, step.seq) == ("block", "2")
    assert runner.stats()["block_failed"] == 1


def test_kill_switch_file(tmp_path):
    runner, _ = make(tmp_path)
    (runner.dir / "STOP").write_text("by hand")
    assert runner.next().action == "STOP"


def test_tampered_list_stops_the_run(tmp_path):
    runner, _ = make(tmp_path)
    with open(runner.dir / "targets.csv", "a") as handle:
        handle.write("4,999,extra\n")
    assert runner.next().action == "STOP"


def test_done_and_stats(tmp_path):
    runner, _ = make(tmp_path, n=2)
    for seq in ("1", "2"):
        runner.record(seq, "block", True, "ok")
        runner.record(seq, "unblock", True, "ok")
    assert runner.next().action == "DONE"
    assert runner.stats() == {"targets": 2, "done": 2, "block_failed": 0, "blocked_not_unblocked": 0,
                              "remaining": 0, "stopped": False}
    lines = [json.loads(x) for x in (runner.dir / "journal.jsonl").read_text().splitlines()]
    assert [x["action"] for x in lines if x["action"] != "dispatch"] == ["freeze", "block", "unblock", "block", "unblock"]


def test_purge_after_thirty_days_only(tmp_path):
    runner, clock = make(tmp_path, n=1)
    runner.record("1", "block", True, "ok")
    clock.now += 40 * 86400
    with pytest.raises(RunError):
        runner.purge()  # still blocked
    runner.record("1", "unblock", True, "ok")
    clock.now += 29 * 86400
    assert runner.purge() == []
    clock.now += 2 * 86400
    assert runner.purge() == ["targets.csv", "journal.jsonl"]


CLEAR = {"mutual": "false", "verified": "false", "protected": "false"}


@pytest.mark.parametrize("row", [
    {"id": "1", "username": "a"},
    {"id": "1", "username": "a", "mutual": "false", "verified": "false"},
    {"id": "1", "username": "a", **CLEAR, "protected": ""},
    {"id": "1", "username": "a", **CLEAR, "verified": "unknown"},
])
def test_freeze_fails_closed_on_missing_or_unclear_guard_fields(tmp_path, row):
    with pytest.raises(RunError):
        Runner(tmp_path / "g").freeze([row], 1)
    assert not (tmp_path / "g" / "targets.csv").exists()


def test_stop_during_an_in_flight_block_still_journals_its_outcome(tmp_path):
    runner, clock = make(tmp_path, n=2)
    assert runner.next().action == "block"
    runner.stop("by hand")
    stopped = runner.next()
    assert stopped.action == "STOP" and "in flight" in stopped.reason
    step = runner.record("1", "block", True, '{"data":{"blocking":true}}')
    assert (step.action, step.seq) == ("unblock", "1")
    assert runner.stats()["blocked_not_unblocked"] == 1
    clock.now += 31 * 86400
    with pytest.raises(RunError):
        runner.purge()
    assert (runner.dir / "journal.jsonl").exists()
    done = runner.record("1", "unblock", True, '{"data":{"blocking":false}}')
    assert done.action == "STOP"
    assert runner.stats()["blocked_not_unblocked"] == 0
    clock.now += 31 * 86400
    assert runner.purge() == ["targets.csv", "journal.jsonl", "STOP"]


def test_an_unrecorded_in_flight_block_blocks_purge(tmp_path):
    runner, clock = make(tmp_path, n=2)
    runner.next()
    runner.stop("by hand")
    clock.now += 31 * 86400
    with pytest.raises(RunError):
        runner.purge()


def test_a_429_backs_off_and_retries_the_same_step(tmp_path):
    runner, _ = make(tmp_path, n=2)
    step = runner.record("1", "block", False, "HTTP 429 Too Many Requests")
    assert (step.action, step.seq) == ("block", "1") and step.wait_s > 0
    assert not (runner.dir / "STOP").exists()
    assert runner.record("1", "block", True, "ok").action == "unblock"


def test_cleanup_unblock_after_a_403_stop(tmp_path):
    runner, _ = make(tmp_path, n=2)
    runner.record("1", "block", True, "ok")
    step = runner.record("1", "unblock", False, "403 Forbidden")
    assert step.action == "unblock" and step.seq == "1" and "cleanup" in step.reason
    again = runner.record("1", "unblock", False, "timeout")
    assert (again.action, again.seq) == ("unblock", "1")
    final = runner.record("1", "unblock", True, '{"data":{"blocking":false}}')
    assert final.action == "STOP"
    assert runner.stats()["blocked_not_unblocked"] == 0
    with pytest.raises(RunError):
        runner.record("2", "block", True, "ok")  # no new block while stopped


def test_a_new_block_is_not_recorded_after_stop_unless_dispatched(tmp_path):
    runner, _ = make(tmp_path, n=2)
    runner.stop("by hand")
    with pytest.raises(RunError):
        runner.record("1", "block", True, "ok")
