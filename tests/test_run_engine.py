"""Unified run state engine: policy parity with the live run script, locks, rebuild and O(1) steps.

Synthetic data only, in pytest temp folders. Nothing here calls X.
"""
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing
import os
import random
import shutil
import sqlite3
import stat

import pytest
from typer.testing import CliRunner

from realcount.cli import app
from realcount.import_run import import_journal
from realcount.run_policy import Mode, Outcome, classify, retry_after_seconds
from realcount.run_store import JournalError, RunStore
from realcount.runner import RunError, Runner
from realcount.unfollow_runner import UnfollowRunner
from realcount.x_api import LiveError

GUARDS = {"mutual": "false", "verified": "false", "protected": "false"}
NOW = 1_800_000_000.0

R429_15M = 'ConnectorError: {"detail":"Rate limit exceeded: the per-user limit of 50 requests per 15 minutes"}'
R429_24H = 'ConnectorError: {"detail":"Rate limit exceeded: the per-user limit of 500 requests per 24 hours"}'
SKIP = ('ConnectorError: Skipped "users_id_block" on "x". This connector already returned a rate-limit error '
        'earlier in this cell')
GONE = ('{"detail":"One or more parameters to your request was invalid.","errors":[{"message":'
        '"You cannot block an account that is not active"}]}')


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def rows(n):
    return [{"id": str(900000 + i), "username": f"acct{i}", **GUARDS} for i in range(n)]


def frozen(tmp_path, n=3, mode=None, name="run"):
    runner = Runner(tmp_path / name, clock=Clock(), rng=random.Random(1), mode=mode)
    runner.freeze(rows(n), n)
    return runner


def lines(run_dir):
    return [json.loads(x) for x in (run_dir / "journal.jsonl").read_text().splitlines() if x.strip()]


def mode_of(path):
    return stat.S_IMODE(os.stat(path).st_mode)


# --- policy -----------------------------------------------------------------

@pytest.mark.parametrize("response,status,expected", [
    ("", 200, Outcome.OK),
    ("403 Forbidden", None, Outcome.HARD_STOP),
    ("", 401, Outcome.HARD_STOP),
    ("complete the challenge", None, Outcome.HARD_STOP),
    (SKIP, None, Outcome.SKIPPED_IN_CELL),
    (R429_15M, None, Outcome.RATE_LIMIT_15M),
    ("", 429, Outcome.RATE_LIMIT_15M),
    (R429_24H, None, Outcome.DAILY_CAP),
    ('429 {"limit_window":"24h"}', None, Outcome.DAILY_CAP),
    ("rate limit, per 24h", None, Outcome.DAILY_CAP),
    ("429: try again in 7200 seconds", None, Outcome.DAILY_CAP),
    (GONE, None, Outcome.TARGET_GONE),
    ("timeout", None, Outcome.TRANSIENT),
])
def test_classify(response, status, expected):
    ok = True if status == 200 else None
    assert classify(response, status, ok=ok) is expected


def test_hard_stop_wins_over_rate_limit_words():
    assert classify("429 then 403 forbidden") is Outcome.HARD_STOP


def test_unfollow_classification_keeps_revoked_as_hard_stop_and_5xx_transient():
    assert classify("token revoked", 400, mode=Mode.UNFOLLOW) is Outcome.HARD_STOP
    assert classify("bad gateway", 502, mode=Mode.UNFOLLOW) is Outcome.TRANSIENT
    assert classify("transport", None, mode=Mode.UNFOLLOW) is Outcome.TRANSIENT
    assert classify("not found", 404, mode=Mode.UNFOLLOW) is Outcome.TARGET_GONE


@pytest.mark.parametrize("response,low,high", [
    ("429 retry in 120 seconds", 124, 130),
    ("429 resets at 2027-01-15T08:05:00Z", 5, 1800),
    ('429 "retry_after": 30', 40, 40),
    ("429 x-rate-limit-reset: 1800000300", 310, 310),
    ("429 slow down", 910, 930),
])
def test_retry_after_parses_all_four_formats(response, low, high):
    if "resets at" in response:
        now = datetime(2027, 1, 15, 8, 0, 0, tzinfo=timezone.utc).timestamp()
        low, high = 304, 310
    elif "reset:" in response:
        now = 1_800_000_000 - 0
        # reset 1800000300 is 300 s after 1800000000
    else:
        now = NOW
    wait = retry_after_seconds(response, now=now, rng=random.Random(3))
    assert low <= wait <= high


def test_reset_formats_in_the_past_fall_back_to_the_default():
    wait = retry_after_seconds("429 resets at 2020-01-01T00:00:00Z", now=NOW, rng=random.Random(3))
    assert 910 <= wait <= 930


# --- block_only parity ------------------------------------------------------

def test_block_only_blocks_and_moves_on_with_short_pace(tmp_path):
    r = frozen(tmp_path, 3, "block_only")
    assert (r.next().action, r.next().seq) == ("block", "1")
    step = r.record("1", "block", True, "ok")
    assert (step.action, step.seq) == ("block", "2") and 11 <= step.wait_s <= 13
    r.record("2", "block", True, "ok")
    done = r.record("3", "block", True, "ok")
    assert done.action == "DONE" and done.exit_code == 4
    assert r.stats() == {"mode": "block_only", "targets": 3, "done": 3, "soft_blocked": 0, "left_blocked": 3,
                         "block_failed": 0, "blocked_not_unblocked": 0, "remaining": 0, "stopped": False}
    assert r.mode is Mode.BLOCK_ONLY


def test_target_gone_is_failed_and_the_run_advances(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    step = r.record("1", "block", False, GONE)
    assert (step.action, step.seq) == ("block", "2")
    assert r.stats()["block_failed"] == 1 and not (r.dir / "STOP").exists()


def test_15m_429_backs_off_and_retries_same_target(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    step = r.record("1", "block", False, R429_15M + ", retry in 60 seconds")
    assert (step.action, step.seq) == ("block", "1") and 64 <= step.wait_s <= 70
    notes = [e for e in lines(r.dir) if e["action"] == "note"]
    assert notes and notes[-1]["message"].startswith("429 backoff ")
    assert (r.record("1", "block", True, "ok").seq) == "2"


def test_daily_cap_exits_5_without_stop(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    step = r.record("1", "block", False, R429_24H + " resets at 2027-01-16T00:00:00Z")
    assert step.action == "DAILY_CAP" and step.exit_code == 5 and step.step == "block"
    assert step.reset == "2027-01-16T00:00:00Z"
    assert not (r.dir / "STOP").exists()
    assert (r.next().action, r.next().seq) == ("block", "1")  # retryable after the reset


def test_same_cell_skip_exits_8_and_does_not_count_toward_429_stop(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    for _ in range(2):
        assert r.record("1", "block", False, R429_15M).action == "block"
    skip = r.record("1", "block", False, SKIP)
    assert skip.action == "SKIPPED_IN_CELL" and skip.exit_code == 8 and skip.seq == "1"
    third = r.record("1", "block", False, R429_15M)
    assert third.action == "STOP" and "3 consecutive 429" in third.reason
    assert (r.dir / "STOP").exists()


def test_three_consecutive_429s_stop_but_a_success_resets_the_count(tmp_path):
    r = frozen(tmp_path, 3, "block_only")
    r.record("1", "block", False, R429_15M)
    r.record("1", "block", False, R429_15M)
    r.record("1", "block", True, "ok")
    r.record("2", "block", False, R429_15M)
    assert r.record("2", "block", False, R429_15M).action == "block"
    assert r.record("2", "block", False, R429_15M).action == "STOP"


@pytest.mark.parametrize("response", ["401 Unauthorized", "403 Forbidden", "account suspended", "captcha required"])
def test_refusals_stop_with_exit_3(tmp_path, response):
    r = frozen(tmp_path, 2, "block_only")
    step = r.record("1", "block", False, response)
    assert step.action == "STOP" and step.exit_code == 3
    assert r.next().exit_code == 3


def test_block_only_refuses_unblock_records(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    r.record("1", "block", True, "ok")
    with pytest.raises(RunError):
        r.record("1", "unblock", True, "ok")


def test_block_only_purge_treats_left_blocked_as_done(tmp_path):
    clock = Clock()
    r = Runner(tmp_path / "run", clock=clock, mode="block_only")
    r.freeze(rows(1), 1)
    r.record("1", "block", True, "ok")
    clock.now += 31 * 86400
    assert r.purge() == ["targets.csv", "journal.jsonl"]
    assert not (r.dir / "state.sqlite").exists()


# --- soft_block -------------------------------------------------------------

def test_soft_block_429_on_unblock_retries_the_unblock(tmp_path):
    r = frozen(tmp_path, 2)
    r.record("1", "block", True, "ok")
    step = r.record("1", "unblock", False, R429_15M)
    assert (step.action, step.seq) == ("unblock", "1")
    assert r.record("1", "unblock", True, "ok").seq == "2"


def test_stop_still_hands_out_cleanup_unblock_in_soft_block(tmp_path):
    r = frozen(tmp_path, 2)
    r.record("1", "block", True, "ok")
    r.stop("by hand")
    step = r.next()
    assert (step.action, step.seq) == ("unblock", "1") and "cleanup" in step.reason
    assert r.record("1", "unblock", True, "ok").action == "STOP"


def test_soft_block_default_mode_and_stats_shape_unchanged(tmp_path):
    r = frozen(tmp_path, 2)
    assert r.mode is Mode.SOFT_BLOCK
    assert set(r.stats()) == {"targets", "done", "block_failed", "blocked_not_unblocked", "remaining", "stopped"}


def test_journal_lines_keep_the_existing_format(tmp_path):
    r = frozen(tmp_path, 1)
    r.next()
    r.record("1", "block", True, "ok")
    raw = (r.dir / "journal.jsonl").read_text().splitlines()
    for line in raw:
        assert line == json.dumps(json.loads(line), sort_keys=True)
    assert mode_of(r.dir / "journal.jsonl") == 0o600
    assert [json.loads(x)["action"] for x in raw] == ["freeze", "dispatch", "block", "dispatch"]


# --- unfollow ---------------------------------------------------------------

def test_unfollow_runner_uses_the_store_and_keeps_its_journal_format(tmp_path):
    u = UnfollowRunner(tmp_path / "u", pace_s=0.0)
    u.freeze([{"id": "100001", "username": "a"}, {"id": "100002", "username": "b"}], 2)
    assert u.next().seq == "1"
    u.record("1", False, "not found", status_code=404)
    assert u.next().seq == "2"
    u.record("2", True, "unfollowed", status_code=200)
    assert u.next().action == "DONE"
    assert u.stats() == {"targets": 2, "done": 1, "failed": 1, "remaining": 0, "stopped": False}
    raw = (tmp_path / "u" / "journal.jsonl").read_text().splitlines()
    assert raw[0] == json.dumps(json.loads(raw[0]), ensure_ascii=True)
    assert (tmp_path / "u" / "state.sqlite").exists()


# --- locking ----------------------------------------------------------------

def _hold(run_dir, ready, release):
    store = RunStore(run_dir)
    with store.locked():
        ready.set()
        release.wait(20)


def _try_next(run_dir, out):
    try:
        Runner(run_dir).next()
        out.put("ok")
    except LiveError as exc:
        out.put(str(exc))


def test_second_process_gets_lock_held(tmp_path):
    r = frozen(tmp_path, 2)
    ctx = multiprocessing.get_context("spawn")
    ready, release, out = ctx.Event(), ctx.Event(), ctx.Queue()
    holder = ctx.Process(target=_hold, args=(str(r.dir), ready, release))
    holder.start()
    assert ready.wait(20)
    other = ctx.Process(target=_try_next, args=(str(r.dir), out))
    other.start()
    other.join(20)
    release.set()
    holder.join(20)
    assert "lock held" in out.get(timeout=5)
    assert r.next().action == "block"


# --- rebuild, torn lines, crashes ------------------------------------------

def dump(run_dir):
    db = sqlite3.connect(run_dir / "state.sqlite")
    try:
        return {t: sorted(db.execute(f"SELECT * FROM {t}").fetchall(), key=repr)
                for t in ("targets", "target_state", "meta")}
    finally:
        db.close()


def busy(tmp_path):
    r = frozen(tmp_path, 4, "block_only")
    r.next()
    r.record("1", "block", True, "ok")
    r.record("2", "block", False, R429_15M)
    r.record("2", "block", False, SKIP)
    r.record("2", "block", False, GONE)
    r.next()
    return r


def test_rebuild_matches_live_state(tmp_path):
    r = busy(tmp_path)
    before = dump(r.dir)
    (r.dir / "state.sqlite").unlink()
    for suffix in ("-wal", "-shm"):
        p = r.dir / ("state.sqlite" + suffix)
        if p.exists():
            p.unlink()
    again = Runner(r.dir, mode="block_only")
    again.stats()
    assert dump(r.dir) == before
    assert again.next().seq == "3"
    again.store.rebuild()
    assert dump(r.dir) == before


def test_state_lost_sync_marker_triggers_rebuild(tmp_path):
    r = busy(tmp_path)
    before = dump(r.dir)
    # Simulate a journal that grew outside the store (for example an older tool appending a line).
    with open(r.dir / "journal.jsonl", "a") as handle:
        handle.write(json.dumps({"at": "2027-01-15T00:00:00+00:00", "seq": "3", "id": "900002",
                                 "username": "acct2", "action": "block", "status": "OK", "response": "ok"}) + "\n")
    assert Runner(r.dir).next().seq == "4"
    assert dump(r.dir) != before


def test_torn_last_line_is_refused(tmp_path):
    r = busy(tmp_path)
    with open(r.dir / "journal.jsonl", "a") as handle:
        handle.write('{"at": "2027-01-15T00:00:00+00:00", "action": "blo')
    with pytest.raises(JournalError, match="torn"):
        Runner(r.dir).next()


def test_corrupt_line_is_refused(tmp_path):
    r = busy(tmp_path)
    with open(r.dir / "journal.jsonl", "a") as handle:
        handle.write("not json\n")
    with pytest.raises(JournalError, match="not valid JSON"):
        Runner(r.dir).stats()


def crash_at(point):
    def hook(name):
        if name == point:
            raise KeyboardInterrupt(point)
    return hook


def _die_at(run_dir, point):
    runner = Runner(run_dir, mode="block_only")
    runner.store.fault = lambda name: os._exit(9) if name == point else None
    runner.record("1", "block", True, "ok")


@pytest.mark.parametrize("point", ["after_append", "before_commit"])
def test_crash_between_append_and_commit_is_repaired_by_replay(tmp_path, point):
    r = frozen(tmp_path, 3, "block_only")
    r.next()
    proc = multiprocessing.get_context("spawn").Process(target=_die_at, args=(str(r.dir), point))
    proc.start()
    proc.join(30)
    assert proc.exitcode == 9
    # The journal line landed, SQLite never committed it: the next open replays the journal.
    assert any(e["action"] == "block" and e["seq"] == "1" for e in lines(r.dir))
    fresh = Runner(r.dir)
    assert fresh.next().seq == "2"
    assert fresh.stats()["done"] == 1
    fresh.store.rebuild()
    assert Runner(r.dir).stats()["done"] == 1


def test_failed_journal_append_rolls_back_sqlite(tmp_path):
    r = frozen(tmp_path, 3, "block_only")
    r.next()
    before = dump(r.dir)
    journal = r.dir / "journal.jsonl"
    saved = journal.read_bytes()
    journal.chmod(0o400)  # appending now fails
    with pytest.raises(OSError):
        r.record("1", "block", True, "ok")
    journal.chmod(0o600)
    assert journal.read_bytes() == saved
    os.chmod(journal, 0o600)
    assert dump(r.dir) == before
    assert r.next().seq == "1"


def test_sqlite_uses_wal(tmp_path):
    r = frozen(tmp_path, 1)
    db = sqlite3.connect(r.dir / "state.sqlite")
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    db.close()


# --- O(1) steps -------------------------------------------------------------

def rows_read(run_dir, call):
    r = Runner(run_dir)
    counts = []
    original = RunStore._open

    def traced(self):
        original(self)
        self.db.set_trace_callback(lambda sql: counts.append(sql) if sql.lstrip().upper().startswith("SELECT") else None)

    RunStore._open = traced
    try:
        call(r)
    finally:
        RunStore._open = original
    return len(counts)


def big_journal(tmp_path, n, name):
    d = tmp_path / name
    d.mkdir()
    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["seq", "id", "username"])
    for i in range(1, n + 3):
        w.writerow([i, str(700000 + i), f"acct{i}"])
    (d / "targets.csv").write_text(buf.getvalue())
    digest = __import__("hashlib").sha256(buf.getvalue().encode()).hexdigest()
    with open(d / "journal.jsonl", "w") as handle:
        handle.write(json.dumps({"at": "2027-01-01T00:00:00+00:00", "action": "freeze", "count": n + 2,
                                 "sha256": digest, "mode": "block_only"}, sort_keys=True) + "\n")
        for i in range(1, n + 1):
            handle.write(json.dumps({"at": "2027-01-01T00:00:00+00:00", "seq": str(i), "id": str(700000 + i),
                                     "username": f"acct{i}", "action": "block", "status": "OK",
                                     "response": "ok"}, sort_keys=True) + "\n")
    return d


def test_steps_read_a_constant_number_of_rows_on_a_5000_line_journal(tmp_path):
    small = big_journal(tmp_path, 50, "small")
    large = big_journal(tmp_path, 5000, "large")
    for d in (small, large):
        Runner(d).stats()  # build state
        Runner(d).next()   # warm the cursor once
    for call in (lambda r: r.next(), lambda r: r.stats(), lambda r: r.record(r.next().seq, "block", True, "ok")):
        assert rows_read(small, call) == rows_read(large, call)
        assert rows_read(large, call) < 60


# --- import-journal ---------------------------------------------------------

def legacy(tmp_path):
    src = tmp_path / "legacy"
    src.mkdir()
    (src / "targets.csv").write_text("seq,id,username,reason\n1,800001,a,x\n2,800002,b,x\n3,800003,c,x\n")
    entries = [
        {"at": "2026-12-18T10:00:00-03:00", "seq": "1", "id": "800001", "username": "a", "action": "block",
         "status": "OK", "response": "ok"},
        {"at": "2026-12-18T10:00:20-03:00", "seq": "2", "id": "800002", "username": "b", "action": "block",
         "status": "FAIL", "response": R429_15M},
        {"at": "2026-12-18T10:00:21-03:00", "action": "note", "message": "429 backoff 900s on seq 2 block"},
    ]
    (src / "journal.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    return src


def snapshot(folder):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()}


def test_import_journal_reads_source_only_and_builds_state(tmp_path):
    src = legacy(tmp_path)
    before = snapshot(src)
    dest = tmp_path / "copy"
    result = import_journal(src, dest, "block_only")
    assert snapshot(src) == before
    assert result["targets"] == 3 and result["mode"] == "block_only"
    assert (dest / "journal.jsonl").read_bytes().startswith((src / "journal.jsonl").read_bytes())
    r = Runner(dest)
    assert r.mode is Mode.BLOCK_ONLY
    assert (r.next().action, r.next().seq) == ("block", "2")
    assert r.stats()["done"] == 1
    copy = tmp_path / "rebuilt"
    shutil.copytree(dest, copy)
    (copy / "state.sqlite").unlink()
    assert Runner(copy).next().seq == "2"


def test_import_journal_cli(tmp_path):
    src = legacy(tmp_path)
    dest = tmp_path / "copy"
    cli = CliRunner()
    res = cli.invoke(app, ["pipeline", "run", "import-journal", str(src), "--dest", str(dest), "--mode", "block_only"])
    assert res.exit_code == 0, res.output
    again = cli.invoke(app, ["pipeline", "run", "import-journal", str(src), "--dest", str(dest)])
    assert again.exit_code == 1


def test_cli_exit_codes_for_daily_cap_and_skip(tmp_path):
    r = frozen(tmp_path, 3, "block_only")
    cli = CliRunner()
    res = cli.invoke(app, ["pipeline", "run", "record", str(r.dir), "1", "block", "FAIL", R429_24H])
    assert res.exit_code == 5, res.output
    res = cli.invoke(app, ["pipeline", "run", "record", str(r.dir), "1", "block", "FAIL", SKIP])
    assert res.exit_code == 8, res.output
    res = cli.invoke(app, ["pipeline", "run", "record", str(r.dir), "1", "block", "FAIL", "403 Forbidden"])
    assert res.exit_code == 3
    assert cli.invoke(app, ["pipeline", "run", "next", str(r.dir)]).exit_code == 3

# --- review round: multiple pending unblocks, purge, imported unfollow runs ---

def legacy_soft(tmp_path, entries, n=3):
    src = tmp_path / "legacy-soft"
    src.mkdir()
    (src / "targets.csv").write_text("seq,id,username\n" + "".join(f"{i},80000{i},a{i}\n" for i in range(1, n + 1)))
    (src / "journal.jsonl").write_text("".join(json.dumps(
        {"at": "2026-12-18T10:00:00-03:00", "seq": str(seq), "id": f"80000{seq}", "username": f"a{seq}",
         "action": action, "status": status, "response": "ok"}) + "\n" for seq, action, status in entries))
    return src


def test_imported_soft_block_unblocks_every_blocked_account_before_done(tmp_path):
    src = legacy_soft(tmp_path, [(1, "block", "OK"), (2, "block", "OK"), (3, "block", "OK"), (2, "unblock", "OK")])
    dest = tmp_path / "copy"
    import_journal(src, dest, "soft_block")
    r = Runner(dest)
    seen = []
    for _ in range(3):
        step = r.next()
        seen.append((step.action, step.seq))
        if step.action != "unblock":
            break
        r.record(step.seq, "unblock", True, "ok")
    assert seen == [("unblock", "1"), ("unblock", "3"), ("DONE", None)]
    assert r.stats()["blocked_not_unblocked"] == 0
    r.store.rebuild()
    assert r.next().action == "DONE"


def test_pending_unblocks_go_in_seq_order_after_cleanup(tmp_path):
    src = legacy_soft(tmp_path, [(2, "block", "OK"), (1, "block", "OK")])
    dest = tmp_path / "copy"
    import_journal(src, dest, "soft_block")
    r = Runner(dest)
    assert (r.next().action, r.next().seq) == ("unblock", "1")


def leftovers(run_dir):
    names = {"state.sqlite", "state.sqlite-wal", "state.sqlite-shm", ".run-sync", ".run.lock",
             "targets.csv", "journal.jsonl"}
    return sorted(p.name for p in run_dir.iterdir() if p.name in names)


def test_runner_purge_removes_derived_state_and_lock(tmp_path):
    clock = Clock()
    r = Runner(tmp_path / "run", clock=clock, mode="block_only")
    r.freeze(rows(1), 1)
    r.record("1", "block", True, "ok")
    clock.now += 31 * 86400
    assert r.purge() == ["targets.csv", "journal.jsonl"]
    assert leftovers(r.dir) == [".run.lock"]


def test_unfollow_purge_removes_derived_state_and_lock(tmp_path):
    u = UnfollowRunner(tmp_path / "u", pace_s=0.0, clock=lambda: "2026-01-01T00:00:00+00:00")
    u.freeze([{"id": "100001", "username": "a"}], 1)
    u.record("1", True, "unfollowed", status_code=200)
    u.stats()
    assert u.purge() == ["targets.csv", "journal.jsonl"]
    assert leftovers(u.dir) == [".run.lock"]


def legacy_unfollow(tmp_path):
    src = tmp_path / "legacy-unfollow"
    src.mkdir()
    (src / "targets.csv").write_text("seq,id,username\n1,100001,a\n2,100002,b\n3,100003,c\n")
    (src / "journal.jsonl").write_text(json.dumps(
        {"at": "2026-12-18T10:00:00+00:00", "action": "unfollow", "seq": "1", "id": "100001",
         "username": "a", "status": "OK", "response": "unfollowed"}) + "\n")
    return src


def test_imported_unfollow_run_resumes(tmp_path):
    src = legacy_unfollow(tmp_path)
    dest = tmp_path / "copy"
    import_journal(src, dest, "unfollow")
    u = UnfollowRunner(dest, pace_s=0.0)
    assert (u.next().action, u.next().seq) == ("unfollow", "2")
    assert u.stats() == {"targets": 3, "done": 1, "failed": 0, "remaining": 2, "stopped": False}
    u.record("2", True, "unfollowed", status_code=200)
    assert u.next().seq == "3"


def test_imported_unfollow_run_rejects_a_changed_list(tmp_path):
    src = legacy_unfollow(tmp_path)
    dest = tmp_path / "copy"
    import_journal(src, dest, "unfollow")
    with open(dest / "targets.csv", "a") as handle:
        handle.write("4,100004,d\n")
    with pytest.raises(RunError, match="digest"):
        UnfollowRunner(dest).next()


def test_unfollow_run_without_freeze_or_import_is_still_refused(tmp_path):
    src = legacy_unfollow(tmp_path)
    with pytest.raises(RunError, match="freeze record"):
        UnfollowRunner(src).next()

# --- review round 2: Bugbot and Codex findings on the first commit ---

def test_soft_block_run_keeps_its_mode_when_reopened_with_block_only(tmp_path):
    r = frozen(tmp_path, 2)
    r.record("1", "block", True, "ok")
    again = Runner(r.dir, mode="block_only")
    assert again.mode is Mode.SOFT_BLOCK
    assert (again.next().action, again.next().seq) == ("unblock", "1")


def test_rate_limited_unblock_failures_do_not_use_the_retry_budget(tmp_path):
    r = frozen(tmp_path, 2)
    r.record("1", "block", True, "ok")
    r.record("1", "unblock", False, R429_15M)
    r.record("1", "unblock", False, SKIP)
    r.record("1", "unblock", False, R429_24H)
    assert r.record("1", "unblock", False, "timeout").action == "unblock"
    assert r.record("1", "unblock", False, "timeout").action == "unblock"
    assert not (r.dir / "STOP").exists()
    third = r.record("1", "unblock", False, "timeout")
    assert (r.dir / "STOP").exists() and third.action == "unblock"


def test_retry_classification_survives_response_truncation(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    long_429 = "x" * 2001 + " 429 rate limit"
    step = r.record("1", "block", False, long_429)
    assert (step.action, step.seq) == ("block", "1")
    r.store.rebuild()
    assert Runner(r.dir).next().seq == "1"
    with Runner(r.dir).store.locked() as _:
        pass
    st = Runner(r.dir)
    with st.store.locked():
        assert st.store.meta_int("consecutive_429") == 1


def test_runner_refuses_an_unfollow_run(tmp_path):
    u = UnfollowRunner(tmp_path / "u", pace_s=0.0)
    u.freeze([{"id": "100001", "username": "a"}, {"id": "100002", "username": "b"}], 2)
    u.record("1", True, "unfollowed", status_code=200)
    with pytest.raises(RunError, match="unfollow"):
        Runner(tmp_path / "u").next()
    res = CliRunner().invoke(app, ["pipeline", "run", "next", str(tmp_path / "u")])
    assert res.exit_code == 1 and "unfollow" in res.output


def test_failed_import_leaves_no_destination(tmp_path, monkeypatch):
    src = legacy(tmp_path)
    dest = tmp_path / "copy"
    import realcount.import_run as mod
    real = mod._fill

    def source_changes_during_copy(*args):
        result = real(*args)
        return result

    def fill_then_change(source, dest_, mode, before, written):
        result = real(source, dest_, mode, before, written)
        return result

    original_commit = RunStore.commit

    def commit_then_touch_source(self, entries, **kw):
        original_commit(self, entries, **kw)
        with open(src / "journal.jsonl", "a") as handle:
            handle.write(json.dumps({"at": "2026-12-18T11:00:00-03:00", "action": "note", "message": "x"}) + "\n")

    monkeypatch.setattr(RunStore, "commit", commit_then_touch_source)
    with pytest.raises(RunError, match="changed"):
        import_journal(src, dest, "block_only")
    assert not dest.exists()


# --- review round 4 ---

def stored_last_fail(run_dir):
    return [e for e in lines(run_dir) if e.get("status") == "FAIL"][-1]["response"]


def test_truncated_same_cell_skip_is_not_counted_as_a_429(tmp_path):
    from realcount.run_policy import is_same_cell_skip
    r = frozen(tmp_path, 2, "block_only")
    step = r.record("1", "block", False, "429 rate limit " + "x" * 2000 + " " + SKIP)
    assert step.action == "SKIPPED_IN_CELL"
    assert is_same_cell_skip(stored_last_fail(r.dir))
    r.store.rebuild()
    with r.store.locked():
        assert r.store.meta_int("consecutive_429") == 0


def test_truncated_rate_marker_does_not_reopen_a_refused_block(tmp_path):
    from realcount.run_policy import is_rate_limited
    r = frozen(tmp_path, 2, "block_only")
    step = r.record("1", "block", False, "403 forbidden " + "x" * 2000 + " 429")
    assert step.action == "STOP"
    assert not is_rate_limited(stored_last_fail(r.dir))
    r.store.rebuild()
    with r.store.locked():
        assert not r.store.state(1)["block_retry"]


def frozen_source(tmp_path, tamper):
    r = frozen(tmp_path, 2, "block_only", name="src-frozen")
    r.record("1", "block", True, "ok")
    if tamper:
        with open(r.dir / "targets.csv", "a") as handle:
            handle.write("3,900099,extra\n")
    return r.dir


def test_import_refuses_a_source_whose_frozen_list_changed(tmp_path):
    src = frozen_source(tmp_path, tamper=True)
    dest = tmp_path / "copy"
    with pytest.raises(RunError, match="digest"):
        import_journal(src, dest, "block_only")
    assert not dest.exists()


def test_import_accepts_a_source_whose_freeze_digest_matches(tmp_path):
    src = frozen_source(tmp_path, tamper=False)
    dest = tmp_path / "copy"
    import_journal(src, dest, "block_only")
    assert Runner(dest).next().seq == "2"


def test_failed_import_does_not_delete_another_imports_files(tmp_path, monkeypatch):
    src = legacy(tmp_path)
    dest = tmp_path / "copy"
    dest.mkdir()
    import realcount.import_run as mod

    def collide(*args):
        (dest / "targets.csv").write_text("other import")
        raise RunError("lock held")

    monkeypatch.setattr(mod, "_fill", collide)
    with pytest.raises(RunError):
        import_journal(src, dest, "block_only")
    assert (dest / "targets.csv").read_text() == "other import"


# --- review round 5 ---

def test_reimport_refuses_an_imported_run_whose_list_changed(tmp_path):
    src = legacy(tmp_path)
    first = tmp_path / "copy1"
    import_journal(src, first, "block_only")
    with open(first / "targets.csv", "a") as handle:
        handle.write("4,800004,d\n")
    second = tmp_path / "copy2"
    with pytest.raises(RunError, match="digest"):
        import_journal(first, second, "block_only")
    assert not second.exists()


def test_import_leaves_no_staging_folder_behind(tmp_path):
    src = legacy(tmp_path)
    dest = tmp_path / "copy"
    import_journal(src, dest, "block_only")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["copy", "legacy"]


def test_cached_targets_follow_the_validated_csv_after_a_temporary_change(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    csv_path = r.dir / "targets.csv"
    approved = csv_path.read_bytes()
    csv_path.write_bytes(approved.replace(b"900000", b"999999"))
    r.stats()  # rebuilds state from the changed list
    csv_path.write_bytes(approved)
    step = Runner(r.dir).next()
    assert (step.action, step.id) == ("block", "900000")


def test_unreadable_changed_list_still_stops_and_can_be_stopped(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    (r.dir / "targets.csv").write_bytes(b"seq,id,username\n\xff\xfe\n")
    assert Runner(r.dir).next().action == "STOP"


def test_changed_unloadable_list_does_not_block_the_kill_switch(tmp_path):
    r = frozen(tmp_path, 2, "block_only")
    (r.dir / "targets.csv").write_bytes(b"\xff\xfe\x00")
    Runner(r.dir).stop("by hand")
    assert (r.dir / "STOP").exists()


def test_import_detects_a_stop_file_created_during_the_copy(tmp_path, monkeypatch):
    src = legacy(tmp_path)
    dest = tmp_path / "copy"
    import realcount.import_run as mod
    real = mod._fill

    def fill_then_stop(source, staging, mode):
        result = real(source, staging, mode)
        (src / "STOP").write_text("operator stop\n")
        return result

    monkeypatch.setattr(mod, "_fill", fill_then_stop)
    with pytest.raises(RunError, match="changed"):
        import_journal(src, dest, "block_only")
    assert not dest.exists()


def test_import_refuses_an_unreadable_target_list(tmp_path):
    src = legacy(tmp_path)
    (src / "targets.csv").write_bytes(b"seq,id,username\n1,800001,\xff\n")
    dest = tmp_path / "copy"
    with pytest.raises(RunError, match="readable"):
        import_journal(src, dest, "block_only")
    assert not dest.exists()


def test_kill_switch_is_written_even_when_the_journal_is_torn(tmp_path):
    r = frozen(tmp_path, 2)
    with open(r.dir / "journal.jsonl", "a") as handle:
        handle.write('{"torn')
    with pytest.raises(JournalError):
        r.stop("operator")
    assert (r.dir / "STOP").exists()
    u = UnfollowRunner(tmp_path / "u", pace_s=0.0)
    u.freeze([{"id": "100001", "username": "a"}], 1)
    with open(tmp_path / "u" / "journal.jsonl", "a") as handle:
        handle.write('{"torn')
    with pytest.raises(JournalError):
        u.stop("operator")
    assert (tmp_path / "u" / "STOP").exists()


def _next_while_holding(run_dir, ready, release, out):
    store = RunStore(run_dir)
    with store.locked():
        ready.set()
        release.wait(20)
    out.put(Runner(run_dir).next().action)


def test_stop_waits_for_the_run_lock_before_writing_stop(tmp_path):
    r = frozen(tmp_path, 2)
    ctx = multiprocessing.get_context("spawn")
    ready, release, out = ctx.Event(), ctx.Event(), ctx.Queue()
    holder = ctx.Process(target=_hold, args=(str(r.dir), ready, release))
    holder.start()
    assert ready.wait(20)
    stopper = ctx.Process(target=_stop_proc, args=(str(r.dir),))
    stopper.start()
    stopper.join(2)
    assert stopper.is_alive() and not (r.dir / "STOP").exists()  # waits for the lock holder
    release.set()
    holder.join(20)
    stopper.join(20)
    assert (r.dir / "STOP").exists()


def _stop_proc(run_dir):
    Runner(run_dir).stop("operator")


def test_import_accepts_gaps_in_canonical_sequence_numbers(tmp_path):
    src = legacy(tmp_path)
    (src / "targets.csv").write_text("seq,id,username,reason\n2,800002,b,x\n5,800005,c,x\n")
    dest = tmp_path / "copy"
    import_journal(src, dest, "block_only")
    r = Runner(dest)
    assert (r.next().action, r.next().seq) == ("block", "2")
    step = r.record("2", "block", True, "ok")
    assert (step.action, step.seq) == ("block", "5")
    assert r.record("5", "block", True, "ok").action == "DONE"


@pytest.mark.parametrize("rows", ["03,800003,c,x\n1,800001,a,x\n", "1,800001,a,x\n 2,800002,b,x\n",
                                 "1,800001,a,x\n1,800002,b,x\n", "0,800001,a,x\n"])
def test_import_refuses_noncanonical_or_duplicate_sequence_numbers(tmp_path, rows):
    src = legacy(tmp_path)
    (src / "targets.csv").write_text("seq,id,username,reason\n" + rows)
    dest = tmp_path / "copy"
    with pytest.raises(RunError, match="sequence"):
        import_journal(src, dest, "block_only")
    assert not dest.exists()


def test_windows_blocking_lock_uses_byte_zero(tmp_path, monkeypatch):
    import sys
    from pathlib import Path
    from realcount.run_store import RunLock
    seen, handles = [], []

    class FakeMsvcrt:
        LK_NBLCK, LK_UNLCK = 2, 0

        def locking(self, fd, mode, nbytes):
            seen.append((mode, handles[-1].tell()))

    real_open = Path.open

    def tracking_open(self, *args, **kwargs):
        handle = real_open(self, *args, **kwargs)
        if self.name == ".run.lock":
            handles.append(handle)
        return handle

    monkeypatch.setattr(Path, "open", tracking_open)
    monkeypatch.setitem(sys.modules, "msvcrt", FakeMsvcrt())
    lock = RunLock(tmp_path)
    lock.lock.touch()  # a lock file left by an earlier operation: opened in append mode at its end
    import realcount.run_store as store_mod

    class NtOs:  # only run_store sees Windows; pathlib keeps working on this system
        name = "nt"

        def __getattr__(self, item):
            return getattr(os, item)

    monkeypatch.setattr(store_mod, "os", NtOs())
    with lock.locked(blocking=True):
        pass
    assert seen == [(FakeMsvcrt.LK_NBLCK, 0), (FakeMsvcrt.LK_UNLCK, 0)]


# --- Reviewer round 1 ---

def test_imported_crlf_unfollow_list_keeps_its_digest(tmp_path):
    src = legacy_unfollow(tmp_path)
    (src / "targets.csv").write_bytes(b"seq,id,username\r\n1,100001,a\r\n2,100002,b\r\n3,100003,c\r\n")
    dest = tmp_path / "copy"
    import_journal(src, dest, "unfollow")
    u = UnfollowRunner(dest, pace_s=0.0)
    assert (u.next().action, u.next().seq) == ("unfollow", "2")


def sparse(tmp_path, mode):
    src = tmp_path / "legacy-sparse"
    src.mkdir()
    (src / "targets.csv").write_text("seq,id,username\n5000,800001,a\n")
    action = "unfollow" if mode == "unfollow" else "block"
    (src / "journal.jsonl").write_text("")
    dest = tmp_path / "copy-sparse"
    import_journal(src, dest, mode)
    return dest


def count_commits(run_dir, call):
    commits = []
    original = RunStore._open

    def traced(self):
        original(self)
        self.db.set_trace_callback(lambda sql: commits.append(sql) if sql.strip().upper() == "COMMIT" else None)

    RunStore._open = traced
    try:
        result = call()
    finally:
        RunStore._open = original
    return result, len(commits)


def test_sparse_block_seq_plans_without_per_gap_commits(tmp_path):
    dest = sparse(tmp_path, "block_only")
    step, commits = count_commits(dest, lambda: Runner(dest).next())
    assert (step.action, step.seq) == ("block", "5000")
    assert commits <= 2


def test_sparse_unfollow_seq_plans_without_per_gap_commits(tmp_path):
    dest = sparse(tmp_path, "unfollow")
    step, commits = count_commits(dest, lambda: UnfollowRunner(dest).next())
    assert (step.action, step.seq) == ("unfollow", "5000")
    assert commits <= 2


@pytest.mark.parametrize("name", ["journal.jsonl", "STOP", ".run-sync"])
def test_run_lock_refuses_symlinked_run_files(tmp_path, name):
    r = frozen(tmp_path, 2)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep\n")
    target = r.dir / name
    if target.exists():
        target.unlink()
    target.symlink_to(outside)
    with pytest.raises(LiveError):
        Runner(r.dir).stats()
    assert outside.read_text() == "keep\n"


def test_run_lock_refuses_hard_linked_journal(tmp_path):
    r = frozen(tmp_path, 2)
    os.link(r.dir / "journal.jsonl", tmp_path / "alias.jsonl")
    with pytest.raises(LiveError):
        Runner(r.dir).next()


def torn(run_dir):
    with open(run_dir / "journal.jsonl", "a") as handle:
        handle.write('{"torn')


@pytest.mark.parametrize("argv", [
    ["pipeline", "run", "freeze"],
    ["pipeline", "run", "stop"],
    ["pipeline", "run", "purge"],
    ["pipeline", "following", "next"],
    ["pipeline", "following", "record"],
    ["pipeline", "following", "stats"],
    ["pipeline", "following", "stop"],
    ["pipeline", "following", "purge"],
])
def test_cli_reports_a_torn_journal_cleanly(tmp_path, argv):
    if argv[1] == "following":
        u = UnfollowRunner(tmp_path / "u", pace_s=0.0)
        u.freeze([{"id": "100001", "username": "a"}], 1)
        run = tmp_path / "u"
    else:
        run = frozen(tmp_path, 2).dir
    torn(run)
    extra = {"freeze": [str(tmp_path / "none.csv"), "--approve", "1"], "stop": ["reason"],
             "record": ["1", "OK", "unfollowed"]}.get(argv[-1], [])
    if argv[-1] == "freeze":
        (tmp_path / "none.csv").write_text("id,username,mutual,verified,protected\n1,a,false,false,false\n")
    res = CliRunner().invoke(app, [*argv, str(run), *extra])
    assert res.exit_code == 1, res.output
    assert "Traceback" not in res.output and res.output.strip()
    if argv[-1] != "freeze":  # freeze refuses the existing run before it reads the journal
        assert "torn" in res.output


# --- Reviewer round 2 ---

def frozen_unfollow(tmp_path):
    u = UnfollowRunner(tmp_path / "u", pace_s=0.0)
    u.freeze([{"id": "100001", "username": "a"}, {"id": "100002", "username": "b"}], 2)
    return u


def test_unfollow_freeze_writes_the_exact_bytes_it_hashed(tmp_path):
    u = frozen_unfollow(tmp_path)
    raw = (u.dir / "targets.csv").read_bytes()
    assert b"\r" not in raw
    recorded = [e["sha256"] for e in u.journal() if e.get("action") == "freeze"]
    assert recorded == [hashlib.sha256(raw).hexdigest()]


def test_legacy_windows_crlf_unfollow_freeze_still_validates(tmp_path):
    u = frozen_unfollow(tmp_path)
    path = u.dir / "targets.csv"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))  # text-mode write on Windows
    assert len(UnfollowRunner(u.dir, pace_s=0.0).targets()) == 2


def test_legacy_windows_crlf_unfollow_freeze_rejects_a_content_change(tmp_path):
    u = frozen_unfollow(tmp_path)
    path = u.dir / "targets.csv"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n").replace(b",a\r\n", b",zz\r\n"))
    with pytest.raises(RunError, match="digest"):
        UnfollowRunner(u.dir, pace_s=0.0).targets()
