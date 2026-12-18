import json
from pathlib import Path

import pytest

from realcount import export, signals

ROOT = Path(__file__).resolve().parents[1]


def test_mask_handle():
    assert export.mask_handle("@river123") == "@r\u2022\u2022\u2022\u2022\u20223"
    assert export.mask_handle("") == "@\u2022\u2022\u2022\u2022\u2022"


@pytest.mark.parametrize("payload", [{"x": "@someone"}, ["1234567890123"], {"p": "/home/me/file"},
                                     {"@leak": 1}])
def test_assert_public_refuses_leaks(payload):
    with pytest.raises(export.LeakError):
        export.assert_public(payload, "owner")


def test_assert_public_allows_the_owner_and_counts():
    export.assert_public({"owner": "@owner", "n": 5235, "t": "2026-12-17T14:12:14.908Z"}, "owner")


def test_audit_snapshot_keeps_aggregates_and_derives_kept():
    summary = {k: 0 for k in export.AUDIT_FIELDS}
    summary.update(flagged=3019, recency={}, flag_counts={}, shortlist_ids=["123456789012"])
    snap = export.audit_snapshot(summary, "@owner", approved=2565)
    assert snap["flagged_kept"] == 454 and snap["owner_handle"] == "owner"
    assert "shortlist_ids" not in snap


def journal_pair(seq, block_at, unblock_at, ok=True):
    return [{"seq": seq, "action": "block", "status": "OK", "at": block_at, "id": "111111111", "username": "secret"},
            {"seq": seq, "action": "unblock", "status": "OK" if ok else "FAIL", "at": unblock_at}]


def test_run_snapshot_masks_and_drops_ids():
    targets = [{"seq": "1", "id": "111111111", "username": "secretname"},
               {"seq": "2", "id": "222222222", "username": "another"}]
    journal = journal_pair("1", "2026-12-17T15:00:00+00:00", "2026-12-17T15:00:12+00:00")
    snap = export.run_snapshot(targets, journal, stop_reason=None, updated_at="2026-12-17T15:01:00+00:00")
    text = json.dumps(snap)
    assert "secretname" not in text and "111111111" not in text
    assert snap["state"] == "running" and snap["done"] == 1
    assert snap["recent"][0] == {"seq": 1, "handle_masked": "@s\u2022\u2022\u2022\u2022\u2022e", "wait_s": 12,
                                 "done_at_brt": "12:00", "result": "removed"}


def test_run_snapshot_states():
    targets = [{"seq": "1", "id": "1", "username": "ab"}]
    assert export.run_snapshot(targets, [], stop_reason=None, updated_at="x")["state"] == "idle"
    done = journal_pair("1", "2026-12-17T15:00:00+00:00", "2026-12-17T15:00:10+00:00")
    assert export.run_snapshot(targets, done, stop_reason=None, updated_at="x")["state"] == "done"
    failed = journal_pair("1", "2026-12-17T15:00:00+00:00", "2026-12-17T15:00:10+00:00", ok=False)
    snap = export.run_snapshot(targets, failed, stop_reason="kill switch", updated_at="x")
    assert snap["state"] == "stopped" and snap["recent"][0]["result"] == "check_needed"


def test_run_snapshot_counts_accounts_still_blocked():
    targets = [{"seq": "1", "id": "1", "username": "ab"}, {"seq": "2", "id": "2", "username": "cd"}]
    finished = journal_pair("1", "2026-12-17T15:00:00+00:00", "2026-12-17T15:00:10+00:00")
    assert export.run_snapshot(targets, finished, stop_reason="kill switch", updated_at="x")["blocked_not_unblocked"] == 0
    in_flight = finished + [{"seq": "2", "action": "block", "status": "OK", "at": "2026-12-17T15:00:40+00:00"}]
    assert export.run_snapshot(targets, in_flight, stop_reason="kill switch", updated_at="x")["blocked_not_unblocked"] == 1
    failed = journal_pair("1", "2026-12-17T15:00:00+00:00", "2026-12-17T15:00:10+00:00", ok=False)
    assert export.run_snapshot(targets, failed, stop_reason="429", updated_at="x")["blocked_not_unblocked"] == 1


def test_rules_mirror_signals():
    rules = export.scoring_rules()
    assert rules["version"] == signals.SCORING_VERSION and rules["lexicon"] == list(signals.LEXICON)


def test_committed_web_data_is_current_and_public():
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_web_demo", ROOT / "scripts" / "make_web_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for path, text in module.outputs().items():
        assert path.read_text() == text, f"{path.name} is stale: run python scripts/make_web_demo.py"
    data = ROOT / "web" / "demo" / "realcount" / "data"
    snapshot = json.loads((data / "snapshot.json").read_text())
    export.assert_public(snapshot, snapshot["owner_handle"])
    export.assert_public(json.loads((data / "run.json").read_text()))
    fsnap = json.loads((data / "following-snapshot.json").read_text())
    export.assert_public(fsnap, fsnap["owner_handle"])
    export.assert_public(json.loads((data / "following-run.json").read_text()))
