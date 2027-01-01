"""Many files added at once: a zip, or a folder dropped on the Library page.

Documents converted to Markdown often come as one text file and a folder of its pictures. Adding
each picture as a file of its own would bury the library and make Claude read every one, so the
pictures a document shows are kept with that document. Nothing here is unpacked as a whole: each
file is copied out by itself, to a name the library chooses, so a zip can't write anywhere else.
"""
from __future__ import annotations

import json
import posixpath
import re
import shutil
import zipfile
from pathlib import Path
from urllib.parse import unquote

MAX_FILES = 20_000
MAX_MANIFEST_BYTES = 20_000_000
JUNK = {"__macosx", "thumbs.db", "desktop.ini"}

# ![caption](path "title"), where the path may hold one level of parentheses.
MARKDOWN = re.compile(r'!\[((?:[^\]\\\n]|\\.)*)\]\(\s*<?((?:[^()<>\n]|\([^()\n]*\))+?)>?(?:\s+"[^"\n]*")?\s*\)')
OBSIDIAN = re.compile(r"!\[\[([^\]|\n]+)(?:\|[^\]\n]*)?\]\]")
HTML = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"'\n]+)[\"'][^>]*>", re.I)
PAGE_MARK = re.compile(r"^[ \t]*<!--\s*(?:PDF\s+)?page\s+(\d+)\b[^\n]*?-->[ \t]*$", re.I | re.M)
COMMENT = re.compile(r"<!--.*?-->", re.S)
MAX_MARKED_PAGES = 20_000


class BundleError(Exception):
    """Something to show the student."""


def clean_path(name: str) -> str:
    """A path inside the bundle, or "" for one that points outside it or is only clutter."""
    parts = [part for part in str(name).replace("\\", "/").split("/") if part not in ("", ".")]
    if not parts or ".." in parts or any(part.startswith((".", "~$")) or part.lower() in JUNK for part in parts):
        return ""
    return "/".join(parts)


class ZipBundle:
    def __init__(self, path: Path):
        try:
            self.archive = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise BundleError("That zip can't be opened. It may be damaged, or not finished downloading.")
        self.inside = {clean: info for info in self.archive.infolist()
                       if not info.is_dir() and (clean := clean_path(info.filename))}
        self.sizes = {name: info.file_size for name, info in self.inside.items()}
        if any(info.flag_bits & 1 for info in self.inside.values()):
            raise BundleError("That zip has a password. Unzip it yourself and add the folder.")

    def copy(self, name: str, target: Path) -> None:
        try:
            with self.archive.open(self.inside[name]) as data, open(target, "wb") as out:
                shutil.copyfileobj(data, out, 1_048_576)
        except (zipfile.BadZipFile, NotImplementedError, EOFError, OSError) as problem:
            raise BundleError(f"it couldn't be unpacked ({problem})")

    def close(self) -> None:
        self.archive.close()


class FolderBundle:
    """A folder as the page sends it: a line of JSON listing [path, size], then every file's bytes in order."""

    def __init__(self, path: Path):
        self.data = open(path, "rb")
        try:
            listed = json.loads(self.data.readline(MAX_MANIFEST_BYTES))
            at, self.places, total = self.data.tell(), {}, path.stat().st_size
            for name, size in listed:
                if not isinstance(size, int) or size < 0 or at + size > total:
                    raise ValueError("sizes don't match")
                if clean := clean_path(name):
                    self.places[clean] = (at, size)
                at += size
        except (ValueError, TypeError):
            self.data.close()
            raise BundleError("That folder didn't arrive whole. Try again.")
        self.sizes = {name: size for name, (_, size) in self.places.items()}

    def copy(self, name: str, target: Path) -> None:
        at, left = self.places[name]
        self.data.seek(at)
        with open(target, "wb") as out:
            while left:
                chunk = self.data.read(min(1_048_576, left))
                if not chunk:
                    raise BundleError("it didn't arrive whole")
                out.write(chunk)
                left -= len(chunk)

    def close(self) -> None:
        self.data.close()


def marked_pages(text: str) -> list[str] | None:
    """A converted PDF's real pages, when the text marks where each one starts with a comment like
    <!-- PDF page 12 -->. Then a citation's page number is the one in the PDF."""
    marks = list(PAGE_MARK.finditer(text))
    numbers = [int(mark.group(1)) for mark in marks]
    if len(marks) < 2 or numbers[0] < 1 or numbers[-1] > MAX_MARKED_PAGES or any(a >= b for a, b in zip(numbers, numbers[1:])):
        return None
    pages = [""] * numbers[-1]
    ends = [mark.start() for mark in marks[1:]] + [len(text)]
    for number, mark, end in zip(numbers, marks, ends):
        pages[number - 1] = COMMENT.sub("", text[mark.end():end]).strip() + "\n"
    # Anything real before the first mark still belongs to the document.
    before = COMMENT.sub("", text[:marks[0].start()]).strip()
    if before:
        pages[numbers[0] - 1] = f"{before}\n\n{pages[numbers[0] - 1]}"
    return pages


class Figures:
    """Finds the pictures one document shows, and swaps each link for its caption."""

    def __init__(self, document: str, pictures: set[str]):
        self.folder, self.pictures = posixpath.dirname(document), pictures
        self.names: dict[str, str] = {}  # Path in the bundle, to the name it's kept under.
        self.shown: list[dict] = []

    def _find(self, link: str) -> str | None:
        bare = re.sub(r"[?#].*$", "", link)
        for path in dict.fromkeys(text.strip().replace("\\", "/") for text in (link, unquote(link), bare, unquote(bare))):
            here = posixpath.normpath(posixpath.join(self.folder, path))
            if here in self.pictures:
                return here
            # Note apps often link by name alone, wherever the picture is kept.
            same = [name for name in self.pictures if posixpath.basename(name) == path]
            if len(same) == 1:
                return same[0]
        return None

    def _keep(self, link: str, caption: str, page: int) -> str | None:
        found = self._find(link)
        if found is None:
            return None
        caption = " ".join(re.sub(r"\\(.)", r"\1", caption).split())[:300] or \
            posixpath.splitext(posixpath.basename(found))[0].replace("_", " ")
        name = self.names.setdefault(found, f"{len(self.names) + 1:04d}{posixpath.splitext(found)[1].lower()}")
        self.shown.append({"file": name, "page": page, "caption": caption})
        return f"[Figure: {caption}]"

    def page(self, text: str, page: int) -> str:
        text = MARKDOWN.sub(lambda m: self._keep(m[2], m[1], page) or m[0], text)
        text = OBSIDIAN.sub(lambda m: self._keep(m[1], "", page) or m[0], text)
        return HTML.sub(lambda m: self._keep(m[1], (re.search(r"\balt\s*=\s*[\"']([^\"'\n]*)", m[0]) or ["", ""])[1], page) or m[0], text)
