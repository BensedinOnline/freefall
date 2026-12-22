"""Updates from the git checkout: counts, fast-forward only, local work kept."""

import subprocess
import sys
from pathlib import Path

import pytest

from freefall import git_update as update

pytestmark = pytest.mark.skipif(subprocess.run(["git", "--version"], capture_output=True).returncode != 0,
                                reason="needs git")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repos(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], capture_output=True, check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", str(origin), str(work)], capture_output=True, check=True)
    for repo in (work,):
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "t")
    (work / "a.txt").write_text("1")
    git(work, "add", "."); git(work, "commit", "-m", "one"); git(work, "push", "-u", "origin", "main")
    other = tmp_path / "other"
    subprocess.run(["git", "clone", str(origin), str(other)], capture_output=True, check=True)
    git(other, "config", "user.email", "t@example.com"); git(other, "config", "user.name", "t")
    return work, other


def push_change(other: Path, path: str, text: str):
    p = other / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    git(other, "add", "."); git(other, "commit", "-m", f"change {path}"); git(other, "push")


def test_up_to_date(repos):
    work, _ = repos
    s = update.check(work)
    assert s.error == "" and s.behind == 0 and not s.available
    assert update.apply(work) == "Already up to date."


def test_new_changes_are_counted_and_pulled(repos):
    work, other = repos
    push_change(other, "b.txt", "2")
    push_change(other, "clients/x.rs", "fn main() {}")
    s = update.check(work)
    assert s.behind == 2 and s.clients_changed and s.available
    assert update.apply(work, rebuild=False) == "Updated: 2 new changes."
    assert (work / "b.txt").read_text() == "2" and update.check(work).behind == 0


def test_local_edits_are_never_overwritten(repos):
    work, other = repos
    push_change(other, "a.txt", "remote")
    (work / "a.txt").write_text("my edit")
    with pytest.raises(RuntimeError, match="uncommitted"):
        update.apply(work, rebuild=False)
    assert (work / "a.txt").read_text() == "my edit"


def test_no_upstream_is_an_error_not_a_crash(tmp_path):
    subprocess.run(["git", "init", str(tmp_path / "solo")], capture_output=True, check=True)
    s = update.check(tmp_path / "solo")
    assert s.error and not s.available
