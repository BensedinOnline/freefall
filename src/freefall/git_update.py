"""Updates for the enhanced build, which runs from a git checkout: fetch the
branch it follows, tell how many changes are new, and apply them with a
fast-forward pull. The Windows client is rebuilt only when its code changed
(scripts\\install-enhanced.ps1). Nothing is applied without the user's click.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


@dataclass
class Status:
    branch: str
    behind: int  # new changes on the remote branch
    ahead: int  # local changes not on it
    clients_changed: bool = False  # the new changes touch the Windows client
    error: str = ""

    @property
    def available(self) -> bool:
        return self.behind > 0 and not self.error


def _git(*args: str, repo: Path = REPO, timeout: float = 60) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout,
                         creationflags=NO_WINDOW)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout).strip().splitlines()[-1] if (out.stderr or out.stdout) else
                           f"git {args[0]} failed")
    return out.stdout.strip()


def check(repo: Path = REPO) -> Status:
    """Fetch the followed branch and compare. Never changes the working tree."""
    try:
        branch = _git("rev-parse", "--abbrev-ref", "HEAD", repo=repo)
        upstream = _git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", repo=repo)
        remote, _, remote_branch = upstream.partition("/")
        _git("fetch", "--quiet", remote, remote_branch, repo=repo, timeout=120)
        behind, ahead = (int(x) for x in _git("rev-list", "--left-right", "--count", f"{upstream}...HEAD",
                                               repo=repo).split())
        changed = _git("diff", "--name-only", f"HEAD...{upstream}", "--", "clients", repo=repo) if behind else ""
        return Status(branch, behind, ahead, bool(changed))
    except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return Status("", 0, 0, error=str(exc) or type(exc).__name__)


def apply(repo: Path = REPO, rebuild: bool | None = None) -> str:
    """Pull the new changes (fast-forward only: local work is never merged or
    overwritten) and rebuild the Windows client when it changed. Returns a
    short report; raises RuntimeError when it could not update."""
    status = check(repo)
    if status.error:
        raise RuntimeError(status.error)
    if not status.behind:
        return "Already up to date."
    if _git("status", "--porcelain", "--untracked-files=no", repo=repo):
        raise RuntimeError("there are uncommitted changes in the Freefall folder: commit or stash them first")
    _git("pull", "--ff-only", "--quiet", repo=repo, timeout=180)
    report = f"Updated: {status.behind} new change{'s' if status.behind != 1 else ''}."
    if status.clients_changed if rebuild is None else rebuild:
        script = repo / "scripts" / "install-enhanced.ps1"
        out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                             capture_output=True, text=True, timeout=1800, creationflags=NO_WINDOW)
        if out.returncode != 0:
            raise RuntimeError("the Windows client did not build: " + (out.stderr or out.stdout).strip()[-300:])
        report += " The Windows client was rebuilt."
    return report
