#!/usr/bin/env python3
"""Backward-compatible entry: opens the Rust GUI (TUI removed). """
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def gui_bin() -> Path | None:
    env = os.environ.get("TODO_GUI_BIN", "").strip()
    candidates = [
        Path(env) if env else None,
        ROOT / "native" / "bin" / "todo-gui",
        ROOT / "native" / "todo-gui" / "target" / "release" / "todo-gui",
        Path(shutil.which("todo-gui") or ""),
    ]
    for c in candidates:
        if c and c.is_file() and os.access(c, os.X_OK):
            return c
    return None


def main() -> int:
    binary = gui_bin()
    if binary is None:
        print(
            "todo-gui not found. Build it:\n"
            "  cd native/todo-gui && cargo build --release\n"
            "  install -m 755 target/release/todo-gui ../bin/todo-gui\n"
            "or: bash install_cli.sh",
            file=sys.stderr,
        )
        return 1
    env = os.environ.copy()
    env.setdefault("TODO_ROOT", str(ROOT))
    os.chdir(ROOT)
    os.execve(str(binary), [str(binary), *sys.argv[1:]], env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
