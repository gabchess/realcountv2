"""Commands for the real-data pipeline: audit a snapshot, run an approved list, export for the web."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Annotated

import typer

from . import audit as audit_mod
from . import export
from .runner import STOP, RunError, Runner

audit_app = typer.Typer(no_args_is_help=True, help="Score a follower snapshot with realcount.signals.")
run_app = typer.Typer(no_args_is_help=True, help="Approval-gated, journaled soft-block runner.")
export_app = typer.Typer(no_args_is_help=True, help="Write masked, id-free JSON for the web demo.")
RunDir = Annotated[Path, typer.Argument(help="Run folder holding targets.csv and journal.jsonl.")]


def _emit(payload: object) -> None:
    typer.echo(json.dumps(payload, indent=2, ensure_ascii=True))


def _private_json(path: Path, payload: object) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(payload, handle, indent=1)
    os.chmod(path, 0o600)


@audit_app.command("score")
def audit_score(snapshot: Path, out_dir: Annotated[Path, typer.Option("--out-dir")]) -> None:
    """Score SNAPSHOT (X API v2 user rows). Writes scored.json, candidates.csv and summary.json (0600)."""
    data = json.loads(snapshot.read_text())
    rows = audit_mod.score_rows(data)
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    summary = audit_mod.summarize(rows, data["fetched_at"])
    _private_json(out_dir / "scored.json", rows)
    _private_json(out_dir / "summary.json", summary)
    fd = os.open(out_dir / "candidates.csv", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "username", "score", "bot_class", "recency", "mutual", "verified", "protected"],
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(audit_mod.removal_candidates(rows))
    _emit(summary)


@run_app.command("freeze")
def run_freeze(run_dir: RunDir, approved_list: Path,
               approve: Annotated[int, typer.Option("--approve", help="Type the number of accounts you approve.")]) -> None:
    """Freeze APPROVED_LIST (csv with id, username, mutual, verified, protected) as this run's only targets.

    Every guard column must be present and false on every row."""
    with open(approved_list, newline="") as handle:
        rows = list(csv.DictReader(handle))
    try:
        _emit({"frozen": len(rows), "sha256": Runner(run_dir).freeze(rows, approve)})
    except RunError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


def _step_exit(step) -> None:
    _emit(step.as_dict())
    code = {"STOP": 3, "DONE": 4, "DAILY_CAP": 5, "SKIPPED_IN_CELL": 8}.get(step.action)
    if code:
        raise typer.Exit(code)


def _runner_call(fn):
    from .run_store import JournalError
    from .x_api import LiveError

    try:
        return fn()
    except (RunError, JournalError, LiveError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


@run_app.command("next")
def run_next(run_dir: RunDir) -> None:
    """Print the next write to make. Exit 3 when stopped, 4 when done, 5 at the 24h daily cap."""
    _step_exit(_runner_call(lambda: Runner(run_dir).next()))


@run_app.command("record")
def run_record(run_dir: RunDir, seq: str, action: str, status: str, response: str,
               wait: Annotated[bool, typer.Option(help="Sleep the paced wait before printing.")] = False) -> None:
    """Journal one block or unblock response (status OK or FAIL) and print the next step."""
    if status not in ("OK", "FAIL") or action not in ("block", "unblock"):
        typer.echo("Use block|unblock and OK|FAIL.", err=True)
        raise typer.Exit(2)
    step = _runner_call(lambda: Runner(run_dir).record(seq, action, status == "OK", response))
    if wait and step.wait_s:
        time.sleep(step.wait_s)
    _step_exit(step)


@run_app.command("stats")
def run_stats(run_dir: RunDir) -> None:
    _emit(_runner_call(lambda: Runner(run_dir).stats()))


@run_app.command("stop")
def run_stop(run_dir: RunDir, reason: str) -> None:
    """Pull the kill switch."""
    _emit(Runner(run_dir).stop(reason).as_dict())


@run_app.command("purge")
def run_purge(run_dir: RunDir, days: int = 30) -> None:
    """Delete run artifacts older than DAYS."""
    try:
        _emit({"removed": Runner(run_dir).purge(days)})
    except RunError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


@run_app.command("import-journal")
def run_import_journal(
    run_dir: RunDir,
    dest: Annotated[Path, typer.Option("--dest", help="Fresh run folder to create.")],
    mode: Annotated[str, typer.Option("--mode", help="block_only, soft_block or unfollow.")] = "block_only",
) -> None:
    """Copy a legacy run folder into DEST (read-only on RUN_DIR) and build its SQLite state."""
    from .import_run import import_journal
    from .run_policy import Mode

    try:
        chosen = Mode(mode)
    except ValueError:
        typer.echo("Use --mode block_only, soft_block or unfollow.", err=True)
        raise typer.Exit(2) from None
    _emit(_runner_call(lambda: import_journal(run_dir, dest, chosen)))


@export_app.command("web")
def export_web(out_dir: Path, owner_handle: Annotated[str, typer.Option("--owner")],
               summary: Annotated[Path | None, typer.Option(help="summary.json from audit score.")] = None,
               run_dir: Annotated[Path | None, typer.Option(help="Run folder to export, masked.")] = None,
               approved: Annotated[int | None, typer.Option(help="Size of the frozen approved list.")] = None) -> None:
    """Write snapshot.json, run.json and rules.json. Refuses any unmasked handle, id or local path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = ["rules.json"]
    export.write_json(out_dir / "rules.json", export.scoring_rules())
    if summary is not None:
        export.write_json(out_dir / "snapshot.json",
                          export.audit_snapshot(json.loads(summary.read_text()), owner_handle, approved))
        written.append("snapshot.json")
    if run_dir is not None:
        runner = Runner(run_dir)
        stop = run_dir / STOP
        snap = export.run_snapshot(runner.targets(), runner.journal(),
                                   stop_reason="kill switch" if stop.exists() else None,
                                   updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        export.write_json(out_dir / "run.json", snap)
        written.append("run.json")
    _emit({"written": written})

following_app = typer.Typer(
    no_args_is_help=True,
    help="Following (>30d inactive) audit, approval-gated unfollow runner, and masked web export.",
)


@following_app.command("audit")
def following_audit(
    snapshot: Path,
    out_dir: Annotated[Path, typer.Option("--out-dir")],
    inactive_days: Annotated[int, typer.Option("--inactive-days", min=1)] = 30,
    protect_mutuals: Annotated[bool, typer.Option("--protect-mutuals/--no-protect-mutuals")] = True,
    protect_verified: Annotated[bool, typer.Option("--protect-verified/--no-protect-verified")] = False,
    protect_protected: Annotated[bool, typer.Option("--protect-protected/--no-protect-protected")] = False,
    include_unresolved: Annotated[bool, typer.Option("--include-unresolved")] = False,
) -> None:
    """Classify a Following snapshot by >N days inactivity. Writes classified.json, candidates.csv, summary.json (0600)."""
    from . import following as following_mod

    data = json.loads(snapshot.read_text(encoding="utf-8"))
    rows = following_mod.classify_following(data, inactive_days=inactive_days)
    guardrails = following_mod.Guardrails(
        protect_mutuals=protect_mutuals,
        protect_verified=protect_verified,
        protect_protected=protect_protected,
        include_unresolved=include_unresolved,
    )
    candidates = following_mod.unfollow_candidates(rows, guardrails)
    summary = following_mod.summarize_following(rows, data["fetched_at"], inactive_days=inactive_days)
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private_json(out_dir / "classified.json", rows)
    _private_json(out_dir / "summary.json", summary)
    fd = os.open(out_dir / "candidates.csv", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "id", "username", "status", "bucket", "last_post_at", "days_since_last_post",
                "post_count", "mutual", "verified", "protected",
            ],
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(candidates)
    os.chmod(out_dir / "candidates.csv", 0o600)
    _emit({"summary": summary, "selected_candidates": len(candidates)})


@following_app.command("freeze")
def following_freeze(
    run_dir: RunDir,
    approved_list: Path,
    approve: Annotated[int, typer.Option("--approve", help="Type the number of accounts you approve.")],
) -> None:
    """Freeze APPROVED_LIST (csv with id, username) as this unfollow run's only targets.

    Guardrails are applied at audit time (pipeline following audit writes candidates.csv),
    not here. Review the approved list before freezing it."""
    from .unfollow_runner import UnfollowRunner

    with open(approved_list, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    try:
        _emit({"frozen": len(rows), "sha256": UnfollowRunner(run_dir).freeze(rows, approve)})
    except RunError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


@following_app.command("next")
def following_next(run_dir: RunDir) -> None:
    """Print the next unfollow step. Exit 3 when stopped, 4 when done."""
    from .unfollow_runner import UnfollowRunner

    _step_exit(UnfollowRunner(run_dir).next())


@following_app.command("record")
def following_record(
    run_dir: RunDir,
    seq: str,
    status: str,
    response: str,
    wait: Annotated[bool, typer.Option(help="Sleep the paced wait before printing.")] = False,
) -> None:
    """Journal one unfollow result (status OK or FAIL) and print the next step."""
    from .unfollow_runner import UnfollowRunner

    if status not in ("OK", "FAIL"):
        typer.echo("Use OK or FAIL.", err=True)
        raise typer.Exit(2)
    try:
        step = UnfollowRunner(run_dir).record(seq, status == "OK", response)
    except RunError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    if wait and step.wait_s:
        time.sleep(step.wait_s)
    _step_exit(step)


@following_app.command("run")
def following_run(
    run_dir: RunDir,
    owner_id: Annotated[str, typer.Option("--owner-id", help="Authenticated X numeric user ID.")],
    live: Annotated[bool, typer.Option("--live", help="Execute live DELETE /2/users/:id/following/:target calls.")] = False,
    daily_cap: Annotated[int, typer.Option("--daily-cap", min=1)] = 500,
    token_env: Annotated[str, typer.Option("--token-env", help="Env var holding OAuth 2.0 user token (follows.write).")] = "X_USER_ACCESS_TOKEN",
) -> None:
    """Dry-run (default) or execute frozen unfollows with 429 backoff, daily cap, and 401/403 hard-stop."""
    from .unfollow_runner import UnfollowRunner, execute_unfollows
    from .x_api import LiveError, XClient

    runner = UnfollowRunner(run_dir)
    client = None
    if live:
        token = os.environ.get(token_env, "")
        try:
            client = XClient(token)
        except LiveError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from None
    try:
        result = execute_unfollows(runner, client, owner_id, live=live, daily_cap=daily_cap)
    except (RunError, LiveError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    _emit(result)


@following_app.command("stats")
def following_stats(run_dir: RunDir) -> None:
    from .unfollow_runner import UnfollowRunner

    _emit(UnfollowRunner(run_dir).stats())


@following_app.command("stop")
def following_stop(run_dir: RunDir, reason: str) -> None:
    """Pull the kill switch on an unfollow run."""
    from .unfollow_runner import UnfollowRunner

    _emit(UnfollowRunner(run_dir).stop(reason).as_dict())


@following_app.command("purge")
def following_purge(run_dir: RunDir, days: int = 30) -> None:
    """Delete unfollow run artifacts older than DAYS."""
    from .unfollow_runner import UnfollowRunner

    try:
        _emit({"removed": UnfollowRunner(run_dir).purge(days)})
    except RunError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


@following_app.command("export")
def following_export(
    out_dir: Path,
    owner_handle: Annotated[str, typer.Option("--owner")],
    summary: Annotated[Path | None, typer.Option(help="summary.json from following audit.")] = None,
    run_dir: Annotated[Path | None, typer.Option(help="Unfollow run folder to export, masked.")] = None,
    approved: Annotated[int | None, typer.Option(help="Size of the frozen approved unfollow list.")] = None,
) -> None:
    """Write following-snapshot.json and following-run.json, masked and id-free."""
    from .unfollow_runner import UnfollowRunner

    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    if summary is not None:
        export.write_json(
            out_dir / "following-snapshot.json",
            export.following_snapshot(json.loads(summary.read_text(encoding="utf-8")), owner_handle, approved),
        )
        written.append("following-snapshot.json")
    if run_dir is not None:
        runner = UnfollowRunner(run_dir)
        stop = run_dir / STOP
        snap = export.unfollow_run_snapshot(
            runner.targets(),
            runner.journal(),
            stop_reason="kill switch" if stop.exists() else None,
            updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        export.write_json(out_dir / "following-run.json", snap)
        written.append("following-run.json")
    _emit({"written": written})
