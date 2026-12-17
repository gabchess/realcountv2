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
    if step.action == "STOP":
        raise typer.Exit(3)
    if step.action == "DONE":
        raise typer.Exit(4)


@run_app.command("next")
def run_next(run_dir: RunDir) -> None:
    """Print the next write to make. Exit 3 when stopped, 4 when done."""
    _step_exit(Runner(run_dir).next())


@run_app.command("record")
def run_record(run_dir: RunDir, seq: str, action: str, status: str, response: str,
               wait: Annotated[bool, typer.Option(help="Sleep the paced wait before printing.")] = False) -> None:
    """Journal one block or unblock response (status OK or FAIL) and print the next step."""
    if status not in ("OK", "FAIL") or action not in ("block", "unblock"):
        typer.echo("Use block|unblock and OK|FAIL.", err=True)
        raise typer.Exit(2)
    try:
        step = Runner(run_dir).record(seq, action, status == "OK", response)
    except RunError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    if wait and step.wait_s:
        time.sleep(step.wait_s)
    _step_exit(step)


@run_app.command("stats")
def run_stats(run_dir: RunDir) -> None:
    _emit(Runner(run_dir).stats())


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
