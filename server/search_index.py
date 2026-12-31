"""Ranked search over the library's saved pages, with SQLite's full-text search (FTS5).

A page is found by any of the words, in any of their forms ("shocks" finds "shock"). Pages with
more of the words, and with rarer ones, come first, so a question works as well as keywords do.

The index is built in memory from the saved pages, which takes well under a second for thousands
of them. Nothing is written to the data folder, so there is no second copy to go stale or to
clash when that folder is synced between computers. A file is read again only when it changed.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata
from pathlib import Path

# Too common to say anything about a page. A search made only of these still uses them.
COMMON = frozenset("""a about an and any are as at be been but by can could did do does for from get had has have how i if in
into is it its may me might more my no not of on or our should so some than that the their them then there these they this
those to up use used uses using was we were what when where which while who why will with would you your""".split())
# Symbols a tokenizer would drop, as the words someone would type. Mostly drawing symbols (ASME Y14.5).
SYMBOLS = {
    "⌀": "diameter", "∅": "diameter", "±": "plus minus tolerance", "⏤": "straightness", "⏥": "flatness", "○": "circularity roundness",
    "⌭": "cylindricity", "⌒": "profile of a line", "⌓": "profile of a surface", "∠": "angularity angle", "⟂": "perpendicularity",
    "⊥": "perpendicularity perpendicular", "∥": "parallelism parallel", "⌖": "position true position", "◎": "concentricity",
    "⌯": "symmetry", "↗": "circular runout", "⌰": "total runout", "Ⓜ": "maximum material condition mmc",
    "Ⓛ": "least material condition lmc", "Ⓢ": "regardless of feature size rfs", "Ⓟ": "projected tolerance zone", "↧": "depth",
    "⌴": "counterbore", "⌵": "countersink", "°": "degrees", "∇": "gradient del", "∞": "infinity", "∫": "integral", "∂": "partial",
}
GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta", "η": "eta", "θ": "theta", "κ": "kappa",
         "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma", "τ": "tau", "φ": "phi", "ϕ": "phi",
         "χ": "chi", "ψ": "psi", "ω": "omega"}
NAMED = {**SYMBOLS, **{form: word for letter, word in GREEK.items() for form in (letter, letter.upper())}}
NAMES = {ord(symbol): f" {word} " for symbol, word in NAMED.items()}
WEIGHTS = "3.0, 3.0, 1.0, 1.0"  # The file's name, the page's topics, the names of its symbols, and its text.
SNIPPET_WORDS = 34


def plain(text: str) -> str:
    """The same words however a PDF stored them: ligatures, math letters, and words split across lines."""
    return re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", unicodedata.normalize("NFKC", text))


def symbol_names(text: str) -> str:
    """Kept beside the text, not in it, so what a search shows still reads like the page."""
    # Both forms: NFKC turns a circled M into a plain one, and a slanted math alpha into a plain alpha.
    return " ".join(dict.fromkeys(NAMED[letter] for letter in text + unicodedata.normalize("NFKC", text) if letter in NAMED))


def words(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"[^\W_]+", plain(plain(text.translate(NAMES)).translate(NAMES)).lower())))


def topic_pages(spec: str) -> set[int]:
    """The pages a topic names, as in "3-5, 9"."""
    found: set[int] = set()
    for first, last in re.findall(r"(\d+)(?:\s*[-\u2013]\s*(\d+))?", spec):
        low, high = int(first), int(last or first)
        found.update(range(low, min(high, low + 2000) + 1))
    return found


class SearchIndex:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)  # The library's lock guards it.
        self.db.execute("CREATE VIRTUAL TABLE pages USING fts5(name, topics, symbols, text, file UNINDEXED, page UNINDEXED, "
                        "tokenize = 'porter unicode61 remove_diacritics 2')")
        self.seen: dict[str, tuple] = {}

    @staticmethod
    def _state(folder: Path) -> tuple:
        """Changes when a page, a description or the topics do."""
        try:
            meta, pages = (folder / "meta.json").stat(), (folder / "pages").stat()
        except OSError:
            return ()
        return meta.st_mtime_ns, meta.st_size, pages.st_mtime_ns

    def refresh(self, entries: list[dict], folder_of, page_text) -> None:
        """Every file in the library, so what was deleted leaves the index too."""
        current = {entry["id"]: entry for entry in entries}
        for file_id in [*self.seen]:
            if file_id not in current:
                self.db.execute("DELETE FROM pages WHERE file = ?", (file_id,))
                del self.seen[file_id]
        for file_id, entry in current.items():
            state = self._state(folder_of(file_id))
            if self.seen.get(file_id) == state:
                continue
            self.db.execute("DELETE FROM pages WHERE file = ?", (file_id,))
            topics = [(plain(topic["topic"]), topic_pages(topic.get("pages", ""))) for topic in entry["topics"]]
            name = plain(re.sub(r"[_\-.]+", " ", entry["name"]))
            self.db.executemany("INSERT INTO pages VALUES (?, ?, ?, ?, ?, ?)", (
                (name, " . ".join(topic for topic, on in topics if page in on), symbol_names(text), plain(text), file_id, page)
                for page, text in ((page, page_text(file_id, page)) for page in range(1, entry["pages"] + 1))))
            self.seen[file_id] = state

    def find(self, query: str, file_ids: set[str]) -> list[dict]:
        """Every page with any of the words, best first."""
        terms = words(query)
        terms = [term for term in terms if term not in COMMON] or terms
        if not terms:
            return []
        quoted = [f'"{term}"' for term in terms]
        # One phrase per pair of neighbors: "boundary layer" together says more than the two words apart.
        pairs = [f'"{a} {b}"' for a, b in zip(terms, terms[1:])]
        every = {row[0] for row in self.db.execute("SELECT rowid FROM pages WHERE pages MATCH ?", (" AND ".join(quoted),))}
        rows = self.db.execute(
            f"SELECT rowid, file, page, snippet(pages, 3, '', '', ' ... ', {SNIPPET_WORDS}) FROM pages WHERE pages MATCH ? "
            f"ORDER BY bm25(pages, {WEIGHTS})", (" OR ".join([*quoted, *pairs]),))
        return [{"file": file, "page": page, "snippet": " ".join(snippet.split()), "all_words": rowid in every}
                for rowid, file, page, snippet in rows if file in file_ids]
