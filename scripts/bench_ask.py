"""Measure `freefall ask` on fixed everyday tasks: wall time, model turns, tool calls.

    .venv\\Scripts\\python.exe scripts\\bench_ask.py [--runs N] [--engine claude|chatgpt] [TASK_NAME ...]

Each task names an app that must be open first. Results append to
~/.freefall/bench-ask.jsonl, so a change can be compared with the run before.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

TASKS = {
    "calc": ("CalculatorApp", "In Calculator, compute 1234 times 5678 and tell me the result. Leave Calculator open."),
}


def run(task: str, engine: str, model: str = "") -> dict:
    t = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", "-m", "freefall.cli", "ask", "--engine", engine,
         *(["--model", model] if model else []), "--", task],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    wall = time.monotonic() - t
    out = proc.stdout
    turns = re.search(r"\((\d+) turns, (\d+) s\)", out)
    tools = re.findall(r"^  > (\S+)", out, re.M)
    return {
        "exit": proc.returncode,
        "wall_s": round(wall, 1),
        "turns": int(turns.group(1)) if turns else None,
        "tool_calls": len(tools),
        "tools": tools,
        "last": out.strip().splitlines()[-2:] if out.strip() else [],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", default=list(TASKS))
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--engine", default="claude")
    ap.add_argument("--label", default="")
    ap.add_argument("--model", default="")
    args = ap.parse_args()
    log = Path.home() / ".freefall" / "bench-ask.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    for name in args.names:
        app, task = TASKS[name]
        for i in range(args.runs):
            r = run(task, args.engine, args.model)
            r.update(name=name, app=app, engine=args.engine, label=args.label, model=args.model, at=time.strftime("%Y-%m-%d %H:%M:%S"))
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(r) + "\n")
            print(f"{name} #{i + 1}: exit {r['exit']}, {r['wall_s']} s, {r['turns']} turns, "
                  f"{r['tool_calls']} tool calls: {' '.join(t.removeprefix('freefall_') for t in r['tools'])}")
            for line in r["last"]:
                print("   ", line[:200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
