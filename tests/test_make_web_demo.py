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


@pytest.fixture
def demo_repo(tmp_path):
    """A copy of the script, the package and the committed demo data, so tests can edit the data."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "make_web_demo.py", repo / "scripts" / "make_web_demo.py")
    shutil.copytree(ROOT / "realcount", repo / "realcount", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(DATA, repo / "web" / "demo" / "realcount" / "data")
    (repo / "tests" / "fixtures").mkdir(parents=True)
    shutil.copy(ROOT / "tests" / "fixtures" / "scoring-parity.json", repo / "tests" / "fixtures")
    assert run_check(repo / "scripts" / "make_web_demo.py").returncode == 0
    return repo


def check(repo: Path) -> subprocess.CompletedProcess:
    return run_check(repo / "scripts" / "make_web_demo.py")


def data_dir(repo: Path) -> Path:
    return repo / "web" / "demo" / "realcount" / "data"


def test_committed_demo_data_passes_the_leak_check():
    assert load_script().check_public(DATA) == ([], [])
    result = run_check(ROOT / "scripts" / "make_web_demo.py")
    assert result.returncode == 0, result.stderr


LEAKS = [{"handle_masked": "@riverstone"}, {"id": "1234567890123"}, {"note": "/Users/someone/runs/r1"}]


@pytest.mark.parametrize("name", ["run.json", "following-run.json"])
@pytest.mark.parametrize("leak", LEAKS)
def test_check_fails_when_a_run_file_was_edited_by_hand(demo_repo, name, leak):
    path = data_dir(demo_repo) / name
    run = json.loads(path.read_text())
    run["recent"][0].update(leak)
    path.write_text(json.dumps(run))

    result = check(demo_repo)
    assert result.returncode == 1
    assert "leak check failed: " + name in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("name", ["snapshot.json", "run.json", "following-run.json", "graph.json"])
def test_check_names_a_missing_file(demo_repo, name):
    (data_dir(demo_repo) / name).unlink()

    result = check(demo_repo)
    assert result.returncode == 1
    assert "cannot check: " + name in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("name", ["run.json", "following-run.json", "graph.json"])
def test_check_names_a_malformed_file(demo_repo, name):
    (data_dir(demo_repo) / name).write_text("{not json")

    result = check(demo_repo)
    assert result.returncode == 1
    assert "cannot check: " + name in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("payload", ["[]", '{"followers": 1}'])
def test_check_names_a_snapshot_without_an_owner_handle(demo_repo, payload):
    (data_dir(demo_repo) / "snapshot.json").write_text(payload)

    result = check(demo_repo)
    assert result.returncode == 1
    assert "cannot check: snapshot.json" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("leak", LEAKS)
def test_check_fails_when_graph_json_was_edited_by_hand(demo_repo, leak):
    path = data_dir(demo_repo) / "graph.json"
    graph = json.loads(path.read_text())
    graph["nodes"][0].update(leak)
    path.write_text(json.dumps(graph))

    result = check(demo_repo)
    assert result.returncode == 1
    assert "leak check failed: graph.json" in result.stderr
    assert "Traceback" not in result.stderr
