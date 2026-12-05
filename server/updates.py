"""The page's Update button: is this the newest version of the plugin, and if not, install it.

Claude Code installs each version of a plugin in its own folder,
~/.claude/plugins/cache/<marketplace>/<plugin>/<version>, which says which marketplace to ask.
Claude Code's own `claude plugin` commands do the checking and installing, so this works the same
whether the marketplace is on GitHub or in a folder. The running server keeps the old version
until Claude Code restarts, so the page says to restart.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from programs import program

MARKETPLACE_SECONDS = 120
UPDATE_SECONDS = 300
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def identity(root: Path) -> tuple[str, str, str]:
    """(marketplace, plugin, version). The marketplace is "" when this copy isn't an installed one."""
    manifest = json.loads((root / ".claude-plugin" / "plugin.json").read_text())
    parts = root.resolve().parts
    marketplace = parts[-3] if len(parts) >= 4 and parts[-4] == "cache" else ""
    return marketplace, manifest["name"], manifest["version"]


def _commands(marketplace: str, name: str) -> list[str]:
    where = marketplace or "<marketplace>"
    return [f"claude plugin marketplace update {where}", f"claude plugin update {name}@{where}"]


def _plain(text: str) -> str:
    return ANSI.sub("", text or "").replace("✔", "").replace("✖", "").strip()


def update(root: Path, run=subprocess.run) -> dict:
    marketplace, name, current = identity(root)
    manual = {"status": "manual", "current": current, "commands": _commands(marketplace, name)}
    if not marketplace:
        return {**manual, "message": "This copy wasn't installed through a marketplace, so it can't update itself."}
    claude = program("claude")
    try:
        run([claude, "plugin", "marketplace", "update", marketplace], capture_output=True, text=True,
            timeout=MARKETPLACE_SECONDS, stdin=subprocess.DEVNULL)
        done = run([claude, "plugin", "update", f"{name}@{marketplace}"], capture_output=True, text=True,
                   timeout=UPDATE_SECONDS, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return {**manual, "message": "Claude Code's claude command isn't on this computer's PATH, so update from a terminal."}
    except subprocess.TimeoutExpired:
        return {**manual, "message": "The update check took too long. Try again, or update from a terminal."}
    said = _plain(f"{done.stdout}\n{done.stderr}")
    moved = re.search(r"from\s+v?([\w.\-]+)\s+to\s+v?([\w.\-]+)", said)
    if done.returncode == 0 and moved:
        return {"status": "updated", "current": moved.group(1), "latest": moved.group(2)}
    if done.returncode == 0 and re.search(r"latest version|up to date", said, re.I):
        return {"status": "latest", "current": current}
    last = next((line for line in reversed(said.splitlines()) if line.strip()), "no output")
    return {**manual, "status": "failed", "message": f"The update didn't finish: {last}"}
