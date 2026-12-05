"""Finding the helper programs the library uses, wherever this computer keeps them.

A Claude session started from a Mac app or an IDE may not have Homebrew's folders on
its PATH, and LibreOffice on a Mac lives inside its app bundle, so those places are
looked in too.
"""
from __future__ import annotations

import shutil
from pathlib import Path

EXTRA_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")
APP_BUNDLES = {
    "soffice": ("/Applications/LibreOffice.app/Contents/MacOS/soffice",
                str(Path.home() / "Applications/LibreOffice.app/Contents/MacOS/soffice")),
}


def program(name: str) -> str:
    """The program's full path, or its bare name so running it reports it missing."""
    found = shutil.which(name)
    if found:
        return found
    for folder in EXTRA_FOLDERS:
        found = shutil.which(name, path=folder)
        if found:
            return found
    for path in APP_BUNDLES.get(name, ()):
        if Path(path).is_file():
            return path
    return name
