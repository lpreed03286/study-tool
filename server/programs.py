"""Finding the helper programs the library uses, wherever this computer keeps them.

A Claude session started from a Mac app, an IDE or a desktop launcher may not have the
usual folders on its PATH, and each system installs these programs somewhere different:
Homebrew and app bundles on a Mac, Program Files and Scoop or Chocolatey on Windows,
Snap, Flatpak and Nix profiles on Linux. Those places are looked in too.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

HOME = Path.home()
EXTRA_FOLDERS = (
    "/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",  # Homebrew on both kinds of Mac, and MacPorts
    "/snap/bin", "/var/lib/flatpak/exports/bin", str(HOME / ".local/share/flatpak/exports/bin"),
    str(HOME / ".nix-profile/bin"), "/run/current-system/sw/bin", f"/etc/profiles/per-user/{os.environ.get('USER', '')}/bin",
    str(HOME / ".local/bin"),
    str(HOME / "scoop/shims"), r"C:\ProgramData\chocolatey\bin",
    str(Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData/Local") / "Microsoft/WinGet/Links"),
)
PROGRAM_FILES = [os.environ.get(name) for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")]
APP_BUNDLES = {
    "soffice": ("/Applications/LibreOffice.app/Contents/MacOS/soffice",
                str(HOME / "Applications/LibreOffice.app/Contents/MacOS/soffice"),
                *(str(Path(folder) / "LibreOffice/program/soffice.exe") for folder in PROGRAM_FILES if folder)),
}
# Scoop keeps Poppler in a versioned folder with no shim for every program.
POPPLER_FOLDERS = ("scoop/apps/poppler/current/Library/bin", "scoop/apps/poppler/current/bin")
# Other names the same program goes by: a distribution's package, or Flatpak's export.
ALIASES = {"soffice": ("libreoffice", "org.libreoffice.LibreOffice")}


def find(name: str) -> str | None:
    """The program's full path, or None when it isn't anywhere this looks."""
    # Beside Python first: the Nix runtime brings its own Poppler.
    beside = str(Path(sys.executable).parent)
    folders = [f for f in (beside, *EXTRA_FOLDERS, *(str(HOME / p) for p in POPPLER_FOLDERS)) if f and Path(f).is_dir()]
    for candidate in (name, *ALIASES.get(name, ())):
        found = shutil.which(candidate)
        if found:
            return found
        for folder in folders:
            found = shutil.which(candidate, path=folder)
            if found:
                return found
    for path in APP_BUNDLES.get(name, ()):
        if Path(path).is_file():
            return path
    return None


def program(name: str) -> str:
    """The program's full path, or its bare name so running it reports it missing."""
    return find(name) or name
