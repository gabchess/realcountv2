import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "web" / "demo" / "realcount" / "data"


def load_script():
    spec = importlib.util.spec_from_file_location("make_web_demo", ROOT / "scripts" / "make_web_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_check(script: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True)


def test_committed_demo_data_passes_the_leak_check():
    assert load_script().check_public(DATA) == []
    result = run_check(ROOT / "scripts" / "make_web_demo.py")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("leak", [{"handle_masked": "@riverstone"}, {"id": "1234567890123"},
                                  {"note": "/Users/someone/runs/r1"}])
def test_check_fails_when_run_json_was_edited_by_hand(tmp_path, leak):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "make_web_demo.py", repo / "scripts" / "make_web_demo.py")
    shutil.copytree(ROOT / "realcount", repo / "realcount", ignore=shutil.ignore_patterns("__pycache__"))
    data = repo / "web" / "demo" / "realcount" / "data"
    shutil.copytree(DATA, data)
    (repo / "tests" / "fixtures").mkdir(parents=True)
    shutil.copy(ROOT / "tests" / "fixtures" / "scoring-parity.json", repo / "tests" / "fixtures")

    assert run_check(repo / "scripts" / "make_web_demo.py").returncode == 0
    run = json.loads((data / "run.json").read_text())
    run["recent"][0].update(leak)
    (data / "run.json").write_text(json.dumps(run))

    result = run_check(repo / "scripts" / "make_web_demo.py")
    assert result.returncode == 1
    assert "run.json" in result.stderr
