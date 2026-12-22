"""Windows shortcuts for the tray: the Start menu entry and "Start with Windows".

Both start `pythonw -I -m freefall.cli tray` from this Freefall's Python, so no
console window opens.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

NAME = "Freefall.lnk"


def programs_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def startup_dir() -> Path:
    return programs_dir() / "Startup"


def pythonw() -> str:
    """pythonw.exe beside this Python (no console), else this Python."""
    w = Path(sys.executable).with_name("pythonw.exe")
    return str(w) if w.is_file() else sys.executable


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def create(folder: Path, icon: str | None = None) -> Path:
    """Write the tray shortcut into `folder`; returns its path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / NAME
    script = "; ".join(
        [
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(str(path)) + ")",
            "$s.TargetPath = " + _ps_quote(pythonw()),
            "$s.Arguments = '-I -m freefall.cli tray'",
            "$s.WorkingDirectory = " + _ps_quote(str(Path.home())),
            "$s.Description = 'Freefall: a hotkey to ask your PC to do something'",
            *(["$s.IconLocation = " + _ps_quote(icon)] if icon else []),
            "$s.Save()",
        ]
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return path


def starts_with_windows() -> bool:
    return (startup_dir() / NAME).is_file()


def set_start_with_windows(on: bool, icon: str | None = None) -> None:
    if on:
        create(startup_dir(), icon)
    else:
        (startup_dir() / NAME).unlink(missing_ok=True)
