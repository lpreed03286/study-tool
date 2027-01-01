"""The test space: a second, separate data folder for trying things out.

It sits beside the real folder, never inside it, so emptying it can't reach real work and a synced
real folder doesn't carry test material along. The page reaches it with a token of its own, and since
every link and request on the page carries the token, nothing can land in the wrong one.
"""
from __future__ import annotations

import shutil
from pathlib import Path

MARKER = ".test-space"
ID_FIELDS = ("request_id", "set", "doc", "course", "file", "files")
NOTE = ('\n\nThis request is from my test space, which is separate from my real library, worksheets and statistics. Pass space: "test" '
        "to every math-worksheet tool you call for it, including searches, and don't use or change anything in my real one.")


class SpaceError(Exception):
    """Why the test space can't be used, in words for the student or for Claude."""


def folder_for(data: Path) -> Path:
    return data.parent / f"{data.name}-test"


def usable(folder: Path) -> bool:
    """A folder that's already there without the mark is someone else's."""
    return not folder.is_symlink() and (not folder.exists() or (folder / MARKER).is_file() or not any(folder.iterdir()))


def prepare(folder: Path) -> Path:
    """Makes the folder and marks it as ours."""
    if not usable(folder):
        raise SpaceError(f"{folder} already exists and isn't a test space, so it was left alone. Rename it to use the test space.")
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    (folder / MARKER).write_text("The math-worksheet test space. Everything in this folder can be deleted.\n")
    return folder


def empty(folder: Path) -> None:
    """Deletes everything in the test space, and only ever in a folder this program marked."""
    if folder.is_symlink() or not (folder / MARKER).is_file():
        raise SpaceError(f"{folder} isn't a test space, so nothing was deleted.")
    for path in folder.iterdir():
        if path.name == MARKER:
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def ids_in(args: dict) -> list[str]:
    """What a tool call names, so a call that forgot to say which space still goes to the right one."""
    found = []
    for field in ID_FIELDS:
        value = args.get(field)
        found += [entry for entry in (value if isinstance(value, list) else [value]) if isinstance(entry, str) and entry]
    return found
