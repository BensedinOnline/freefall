"""Turn a task's progress lines (`freefall ask` output) into short steps a
person reads at a glance: "Opening Calculator", "Typing "hello"", "Pressing
Enter". Pure functions, so the bar and the tests share them."""

from __future__ import annotations

import json
import re

_TOOL = re.compile(r"^\s*>\s*(?:freefall_)?(\w+)\s*(.*)$")
_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')

KEY_NAMES = {
    "return": "Enter", "enter": "Enter", "tab": "Tab", "escape": "Esc", "esc": "Esc", "space": "Space",
    "backspace": "Backspace", "delete": "Delete", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
}


def _args(rest: str) -> dict:
    """The tool input as printed (JSON, maybe cut with an ellipsis)."""
    rest = rest.strip()
    try:
        value = json.loads(rest)
        return value if isinstance(value, dict) else {}
    except ValueError:
        out: dict = {}
        for key in ("app", "name", "mode"):
            m = re.search(rf'"{key}"\s*:\s*"([^"]*)"', rest)
            if m:
                out[key] = m.group(1)
        lines = re.findall(r'"((?:press|type|click|double|scroll|drag|wait|focus)[^"\\]*(?:\\.[^"\\]*)*)"', rest)
        if lines:
            out["lines"] = [bytes(x, "utf-8").decode("unicode_escape", "replace") for x in lines]
        return out


def _key(combo: str) -> str:
    parts = [KEY_NAMES.get(p.lower(), p.upper() if len(p) == 1 else p.title()) for p in combo.split("+")]
    return "+".join(parts)


def describe_line(line: str) -> str:
    """One act line in words."""
    line = line.strip()
    verb, _, rest = line.partition(" ")
    rest = rest.strip()
    q = _QUOTED.search(rest)
    if verb == "type":
        text = q.group(1) if q else rest
        return f'Typing "{_cut(text, 40)}"'
    if verb == "press":
        if rest.startswith("#"):
            return "Pressing a button"
        return f"Pressing {_key(rest)}"
    if verb in ("click", "double"):
        return "Double-clicking" if verb == "double" else "Clicking"
    if verb == "scroll":
        return "Scrolling"
    if verb == "drag":
        return "Dragging"
    if verb == "focus":
        return "Moving to a field"
    if verb == "wait":
        return "Waiting"
    return _cut(line, 50)


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def summarize_act(lines: list[str]) -> str:
    """Several act lines as one step: 'Typing "hi", Pressing Enter', or
    'Pressing 11 buttons'."""
    words = [describe_line(x) for x in lines]
    if not words:
        return "Acting"
    buttons = sum(w == "Pressing a button" for w in words)
    others = [w for w in words if w != "Pressing a button"]
    parts = others[:2]
    if buttons:
        parts.append("Pressing a button" if buttons == 1 else f"Pressing {buttons} buttons")
    more = len(others) - 2
    text = ", ".join(parts)
    return text + (f" (+{more} more)" if more > 0 else "")


def describe(line: str) -> tuple[str, str] | None:
    """(kind, text) for a progress line, or None to leave it to the details:
    kind "step" (what Freefall does now), "say" (the agent talking: the last
    one is the answer), "error", or "info"."""
    line = line.rstrip()
    if not line.strip():
        return None
    m = _TOOL.match(line)
    if m:
        name, args = m.group(1), _args(m.group(2))
        app = args.get("app") or args.get("name") or ""
        if name == "attach":
            return "step", f"Connecting to {app}" if app else "Connecting to the app"
        if name == "open_app":
            return "step", f"Opening {app}" if app else "Opening the app"
        if name == "apps":
            return "step", "Looking at your open apps"
        if name == "observe":
            return "step", "Looking at the screen"
        if name == "act":
            return "step", summarize_act(args.get("lines") or [])
        if name == "detach":
            return "step", "Letting go of the app"
        if name == "point":
            return "step", "Pointing"
        if name == "decide":
            return "step", "Checking the screen"
        return "step", name.replace("_", " ").capitalize()
    stripped = line.strip()
    if stripped.startswith("! "):
        return "error", stripped[2:]
    if stripped.startswith("claude: "):
        return "say", stripped[len("claude: "):]
    if stripped.lower().startswith(("error", "could not", "stopping")):
        return "error", stripped
    if stripped.startswith("(") and "turns" in stripped:
        return "info", stripped.strip("()")
    if stripped.startswith(("Claude Code started", "warning:")):
        return "info", stripped
    return None
