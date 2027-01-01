"""Tells when an added file is a new version of one already in the library, and moves citations to it.

A standard is known by its number, whatever else is in its name: ASME Y14.5-2018 follows ASME
Y14.5-2009, and MIL-STD-130N follows MIL-STD-130M. Anything else has to have the same name, or the
same name with a version such as v2 or rev B. When in doubt the answer is no, because the old file
leaves the library.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

ORGS = "ASME|ANSI|ISO|IEC|IEEE|ASTM|SAE|AWS|AIAA|NFPA|API|ASCE|AISC|NIST|DIN|BS EN|BS|EN|JIS"
BY_YEAR = re.compile(rf"(?:ANSI[ /_-]+)?\b({ORGS})[ _-]*((?:[A-Z]{{1,4}}[ _-]?)?\d+(?:\.\d+)*[A-Z]?(?:-\d{{1,2}})?)[ _:-]+((?:19|20)\d\d)(?!\d)", re.I)
BY_LETTER = re.compile(r"\b(MIL-(?:STD|DTL|PRF|HDBK|SPEC)|NASA-STD|DOD-STD)[ _-]*(\d+(?:[.-]\d+)*)([A-Z]{0,2})(?![A-Za-z0-9])"
                       r"(?:[ _,-]*(?:w[ /_-]*)?(?:change|chg|notice)[ _-]*(\d+))?", re.I)
TOKEN = re.compile(r"[ _-]+\(?(?:v|ver|version|rev|revision)[ ._-]*(\d+(?:\.\d+)*|[A-Z])\)?(?![A-Za-z0-9])", re.I)
# Names that say nothing about what a file is, so two of them aren't versions of each other.
VAGUE = {"", "scan", "scanned", "document", "doc", "untitled", "download", "notes", "readme", "index", "file", "page", "image", "new", "copy", "text", "output"}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", re.sub(r"\([^)]*\)", " ", text).lower()))


def designation(text: str) -> dict | None:
    """The standard a name starts with: which one it is, which edition, and the rest of the name."""
    for pattern, kind in ((BY_YEAR, "year"), (BY_LETTER, "letter")):
        found = pattern.match(text)
        if not found:
            continue
        key = re.sub(r"[ _-]+", "", f"{found[1]}:{found[2]}").lower()
        edition = (int(found[3]),) if kind == "year" else (len(found[3]), found[3].upper(), int(found[4] or 0))
        return {"key": key, "edition": edition, "label": found[0], "rest": text[found.end():]}
    return None


def same_document(pdf: str, text: str) -> bool:
    """Whether a PDF and a text file are the same document by name: one standard in one edition, or one file name."""
    pdf, text = Path(pdf).stem, Path(text).stem
    a, b = designation(pdf), designation(text)
    if a and b:
        mine, theirs = _words(a["rest"]), _words(b["rest"])
        return (a["key"], a["edition"]) == (b["key"], b["edition"]) and (not mine or not theirs or len(mine & theirs) * 2 >= len(mine | theirs))
    plain = [re.sub(r"[\W_]+", " ", name.lower()).strip() for name in (pdf, text)]
    return not a and not b and plain[0] == plain[1] and re.sub(r"[\W\d_]+", "", plain[0]) not in VAGUE


def mentions(pdf: str, text: str) -> bool:
    """A looser sign, for when the pages agree too: the PDF's name has the text's standard number, and no other year."""
    pdf, standard = Path(pdf).stem.lower(), designation(Path(text).stem)
    if not standard or designation(pdf):
        return False
    number, edition = standard["key"].split(":")[1], standard["edition"]
    if len(edition) == 1:
        if set(re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", pdf)) - {str(edition[0])}:
            return False
    else:
        number += edition[1].lower()
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(number)}(?![a-z0-9]|\.\d)", pdf))


def compare(new: str, old: str) -> str:
    """How the file named new relates to the one named old: newer, older, same, or "" for unrelated."""
    new, old = Path(new), Path(old)
    a, b = designation(new.stem), designation(old.stem)
    if a and b:
        mine, theirs = _words(a["rest"]), _words(b["rest"])
        # A summary or a picture of a standard isn't an edition of it, so what follows the number has to agree.
        alike = not mine or not theirs or len(mine & theirs) * 2 >= len(mine | theirs)
        if a["key"] != b["key"] or not alike:
            return ""
        if a["edition"] != b["edition"]:
            return "newer" if a["edition"] > b["edition"] else "older"
    elif a or b:
        return ""
    if new.name.lower() == old.name.lower():
        return "" if re.sub(r"[\W\d_]+", "", new.stem.lower()) in VAGUE else "same"
    mine, theirs = TOKEN.search(new.stem), TOKEN.search(old.stem)
    if not mine or not theirs or new.suffix.lower() != old.suffix.lower():
        return ""
    if TOKEN.sub("", new.stem).lower() != TOKEN.sub("", old.stem).lower():
        return ""
    rank = [m[1].upper() if m[1].isalpha() else tuple(map(int, m[1].split("."))) for m in (mine, theirs)]
    if type(rank[0]) is not type(rank[1]) or rank[0] == rank[1]:
        return ""
    return "newer" if rank[0] > rank[1] else "older"


def _is_citation(value: dict) -> str:
    """The library file a saved citation points at. A document keeps them in two forms."""
    if "quote" not in value:
        return ""
    return str((value.get("file_id") if value.get("kind") == "library" else value.get("library")) or "")


def citations(saved) -> list[dict]:
    """Every library citation anywhere in a saved document, worksheet or course."""
    if isinstance(saved, list):
        return [found for value in saved for found in citations(value)]
    if not isinstance(saved, dict):
        return []
    here = [saved] if _is_citation(saved) else []
    return here + [found for value in saved.values() for found in citations(value)]


def cites(saved) -> set[str]:
    return {_is_citation(source) for source in citations(saved)}


def _retitle(title: str, old: str, new: str) -> str:
    """A title that names the old edition shouldn't keep naming it."""
    a, b = designation(Path(old).stem), designation(Path(new).stem)
    return title.replace(a["label"], b["label"]) if a and b else title


def move(saved, old: dict, new: dict, pages: list[str], plain) -> tuple[int, list[dict]]:
    """Points every citation of the old file at the new one, wherever its quote is still there word
    for word. Returns how many moved, and the ones whose words changed, which are left alone."""
    texts = [plain(text) for text in pages]
    moved, left = 0, []
    for source in citations(saved):
        if _is_citation(source) != old["id"]:
            continue
        quote, before = plain(str(source["quote"])), source.get("page") or 1
        places = [number for number, text in enumerate(texts, 1) if quote and quote in text]
        if not places:
            left.append(source)
            continue
        page = min(places, key=lambda number: abs(number - before))
        if source.get("last_page"):
            source["last_page"] = min(len(pages), source["last_page"] + page - before)
        source.update(page=page, title=_retitle(str(source.get("title", "")), old["name"], new["name"]))
        if source.get("kind") == "library":
            source.update(file_id=new["id"], name=new["name"], unit=new["unit"], status="confirmed", note="", checked_at=time.time())
        else:
            source["library"] = new["id"]
            if "name" in source:
                source["name"] = new["name"]
        moved += 1
    return moved, left
