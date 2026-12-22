"""Instant repeats: replay a task's steps without asking a model.

While an agent works through the MCP tools, each act is recorded with element
names in place of the `#N` numbers (which change from screen to screen):
`press #16` becomes `press @button "One"`. A replay attaches to the same app,
looks at the screen, finds each element by role and name again and sends the
same batches. Every line still goes through Freefall's safety gate and its
confirmations, exactly as when the agent sent it.

A task is not recorded for replay when a line uses a screen position (the
layout may differ next time), an element without a name, or text that looks
like a secret. When a step's element cannot be found, the replay stops and
says so (the tray then hands the task to the agent).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from .tray.overlay import element_table

_REF = re.compile(r"^(press|type|focus)\s+#(\d+)(.*)$")
_STABLE = re.compile(r'^(press|type|focus)\s+@(\S+)\s+"((?:[^"\\]|\\.)*)"(.*)$')
_COORD = re.compile(r"^\s*(click|double|scroll|drag|move|hold|release)\b")
MAX_BATCHES = 40
AGAIN = {"again", "do that again", "do it again", "repeat", "repeat that", "same again", "one more time",
         "ponovi", "še enkrat", "se enkrat", "opet"}


def _quote(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _looks_secret(line: str) -> bool:
    try:
        from .redact import redact

        return redact(line) != line
    except Exception:
        return False


def stable_lines(lines: list[str], elements: list[str]) -> list[str] | None:
    """The batch with element names in place of `#N`, or None when it cannot
    be replayed safely (see the module doc)."""
    table = element_table(elements)
    out = []
    for raw in lines:
        line = raw.strip()
        if _COORD.match(line) or _looks_secret(line):
            return None
        m = _REF.match(line)
        if m:
            el = table.get(int(m.group(2)))
            if not el or not el[1].strip():
                return None
            role, name = el[0], el[1]
            out.append(f'{m.group(1)} @{role} "{_quote(name)}"{m.group(3)}')
        else:
            out.append(line)  # press enter, type "text", wait 300
    return out


def resolve(line: str, elements: list[str]) -> str | None:
    """A stable line back to `#N` on the screen as it is now; None when its
    element is not there (or is there more than once)."""
    m = _STABLE.match(line)
    if not m:
        return line
    verb, role, name, rest = m.group(1), m.group(2), m.group(3).replace('\\"', '"').replace("\\\\", "\\"), m.group(4)
    hits = [n for n, (r, nm, _, _) in element_table(elements).items() if r == role and nm == name]
    if len(hits) != 1:
        return None
    return f"{verb} #{hits[0]}{rest}"


# ------------------------------------------------------------------ recording
def recording_path(data_dir: str | os.PathLike | None = None) -> Path:
    if os.getenv("FREEFALL_RECORDING"):  # tests: never the real data folder
        return Path(os.environ["FREEFALL_RECORDING"])
    base = Path(data_dir) if data_dir else Path.home() / ".freefall"
    return base / "last-recording.json"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Recorder:
    """The MCP server's record of the current attachment's acts."""

    def __init__(self, path: Path | None = None):
        if path is None:
            try:
                from .config import load_config

                path = recording_path(load_config().data_dir)
            except Exception:
                path = recording_path()
        self.path = path
        self.data: dict | None = None

    def attached(self, app: str, mode: str) -> None:
        if self.data and self.data.get("app") == app and self.data.get("mode") == mode:
            return  # the same attachment kept (a follow-up task): keep recording
        self.data = {"app": app, "mode": mode, "started": time.time(), "batches": [], "replayable": True}
        self._save()

    def acted(self, lines: list[str], elements: list[str], results: list[str] | None = None) -> None:
        """Record the lines of a batch that ran ("… (ok)" in `results`): a
        refused or skipped line is not part of how the task was done."""
        if self.data is None:
            return
        if results is not None:
            ran = [str(r) for r in results]
            lines = [x for x in lines if any(r.startswith(x.strip()) and r.endswith(("(ok)", "(ok, simulated)"))
                                             for r in ran)]
            if not lines:
                return
        stable = stable_lines(lines, elements)
        if stable is None or len(self.data["batches"]) >= MAX_BATCHES:
            self.data["replayable"] = False
        else:
            self.data["batches"].append(stable)
        self.data["updated"] = time.time()
        self._save()

    def _save(self) -> None:
        try:
            _write_json(self.path, self.data)
        except OSError:
            pass


def last_recording(data_dir: str | None = None, since: float = 0.0) -> dict | None:
    """The newest recording, when it changed after `since` and can be replayed."""
    try:
        data = json.loads(recording_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("replayable") or not data.get("batches"):
        return None
    if float(data.get("updated") or 0) < since:
        return None
    return data


# ------------------------------------------------------------------ routines
def _key(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def routines_path(data_dir: str) -> Path:
    return Path(data_dir) / "replays.json"


def load_routines(data_dir: str) -> dict[str, dict]:
    try:
        data = json.loads(routines_path(data_dir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_routine(data_dir: str, name: str, recording: dict) -> None:
    routines = load_routines(data_dir)
    routines[_key(name)] = {"name": name.strip(), **{k: recording[k] for k in ("app", "mode", "batches")}}
    _write_json(routines_path(data_dir), routines)


def find_routine(data_dir: str, text: str) -> dict | None:
    return load_routines(data_dir).get(_key(text))


def is_again(text: str) -> bool:
    return _key(text) in AGAIN


# ------------------------------------------------------------------ replaying
async def replay(routine: dict, bridge, say: Callable[[str], None]) -> bool:
    """Run a recording or routine through `bridge` (freefall.mcp.Bridge).
    True when every batch ran; False when an element was missing (said)."""
    status = await bridge.attach(routine["app"], routine["mode"])
    say(f"  > freefall_attach {json.dumps({'app': status.get('app') or routine['app']})}")
    try:
        for batch in routine["batches"]:
            data = await bridge.call("observe")
            elements = data.get("elements") or []
            lines = []
            for line in batch:
                found = resolve(line, elements)
                if found is None:
                    say(f"  ! the replay could not find {line.split(' ', 1)[1]} on the screen")
                    return False
                lines.append(found)
            say(f"  > freefall_act {json.dumps({'lines': batch}, ensure_ascii=False)}")
            await bridge.call("act", lines=lines)
            await asyncio.sleep(0.15)  # let the app draw the change before the next look
        return True
    finally:
        await bridge.detach()
