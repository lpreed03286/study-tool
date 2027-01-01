"""The source map: for each course section, the pages that teach it and what each one is good for.

Without it, Claude searches the whole library again for every lesson, check and retry. Entries come
from two places: Claude maps a chapter with course_save_sources, and whatever a lesson cites is
added when the lesson is saved. Every quote has been checked by sources.py before it gets here.
"""
from __future__ import annotations

USES = ("definition", "explanation", "method", "equation", "example", "figure", "table", "problem")
# What a lesson's block says about the page it cites.
BLOCK_USES = {"definition": "definition", "nomenclature": "definition", "equation": "equation", "example": "example",
              "table": "table", "plot": "figure", "diagram": "figure"}
MAX_SOURCES = 20  # Claude reads the whole list for each lesson and check, so it stays short.
MAX_SPAN = 30
MAX_GOOD_FOR = 200


class MapError(Exception):
    """Why an entry can't be used, for Claude to fix."""


def _place(source: dict) -> str:
    return str(source.get("file_id") or source.get("url") or "")


def _last(source: dict) -> int:
    return source.get("last_page") or source.get("page") or 0


def entry(raw: dict, checked: dict, objectives: list[str], pages: int | None = None) -> dict:
    """One mapped source. checked is what sources.py made of it, and pages is how long the file is, if known."""
    uses = list(dict.fromkeys(raw.get("uses") or []))
    unknown = [use for use in uses if use not in USES]
    if not uses or unknown:
        raise MapError(f"uses takes one or more of: {', '.join(USES)}")
    good_for = str(raw.get("good_for") or "").strip()
    if not good_for or len(good_for) > MAX_GOOD_FOR:
        raise MapError(f"good_for says what the page is useful for, in at most {MAX_GOOD_FOR} characters")
    covers = list(dict.fromkeys(str(o).strip() for o in raw.get("objectives") or []))
    if not covers and len(objectives) == 1:
        covers = list(objectives)
    strange = [o for o in covers if o not in objectives]
    if not covers or strange:
        raise MapError("objectives has to name the section's objectives this page helps with, copied exactly"
                       + (f". Not one of them: {strange[0][:80]}" if strange else ""))
    last = raw.get("last_page")
    if last is not None:
        first = checked.get("page")
        if not first:
            raise MapError("last_page only goes with a page")
        if not isinstance(last, int) or not first <= last < first + MAX_SPAN:
            raise MapError(f"last_page has to be a whole number from {first} to {first + MAX_SPAN - 1}")
        if pages and last > pages:
            raise MapError(f"that file has only {pages} pages, not {last}")
    return {**checked, "last_page": last if last != checked.get("page") else None, "uses": uses,
            "good_for": good_for, "objectives": covers, "from": "map"}


def merge(old: list[dict], new: list[dict]) -> list[dict]:
    """New entries join the list. One for the same place replaces what was there, so a correction
    doesn't leave the mistake beside it."""
    def key(source):
        # One web page can hold several useful passages, so there the quote tells them apart.
        return _place(source), source.get("page") or source.get("quote")

    found = {key(source): source for source in old}
    found.update({key(source): source for source in new})
    if len(found) > MAX_SOURCES:
        # What Claude chose on purpose outranks what a lesson happened to cite.
        spare = [k for k, source in found.items() if source["from"] == "lesson"]
        for k in spare[:len(found) - MAX_SOURCES]:
            del found[k]
    if len(found) > MAX_SOURCES:
        raise MapError(f"a section keeps at most {MAX_SOURCES} sources, so save only the most useful")
    return list(found.values())


def add_cited(old: list[dict], blocks: list[dict]) -> list[dict]:
    """What a lesson cited. A page that's already on the list only gains a use."""
    found = [{**source, "uses": list(source["uses"])} for source in old]
    for block in blocks:
        use = BLOCK_USES.get(block.get("type"), "explanation")
        for source in block.get("sources") or []:
            page = source.get("page") or 0
            known = next((s for s in found if _place(s) == _place(source) and (s.get("page") or 0) <= page <= _last(s)), None)
            if known is None:
                if len(found) < MAX_SOURCES:
                    found.append({**source, "last_page": None, "uses": [use], "good_for": "", "objectives": [], "from": "lesson"})
            elif use not in known["uses"]:
                known["uses"].append(use)
    return found


def gaps(section: dict) -> list[str]:
    """The objectives no mapped source covers."""
    covered = {o for source in section.get("sources") or [] for o in source["objectives"] if not source.get("gone")}
    return [o for o in section["objectives"] if o not in covered]


def to_cite(source: dict, kept: str) -> dict:
    """An entry as Claude would cite it, so it can go straight into a lesson's or an item's sources.
    kept is the folder where sources.py keeps its copies of files outside the library."""
    if source["kind"] == "web":
        where = {"url": source["url"]}
    elif source["kind"] == "library":
        where = {"library": source["file_id"], "name": source["name"], "page": source["page"]}
    else:
        where = {"file": f"{kept}/{source['file_id']}", "name": source["name"], "page": source["page"]}
    extra = {k: source[k] for k in ("last_page", "good_for", "objectives", "gone") if source.get(k)}
    return {"title": source["title"], **where, "quote": source["quote"], "uses": source["uses"], **extra}
