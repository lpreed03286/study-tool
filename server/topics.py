"""Topics and the areas they belong to, so everything on the home page groups the same way.

A topic is whatever the student is learning: a class like "MATH 201", or "Orbital mechanics"
or "Spanish". An area is a broader shelf for topics, like Science or Languages, and is optional.
Library files keep their topic as the class name and number, and their area as the subject,
so files saved before topics existed group with everything else.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

from storage import read_json, write_json


def topic_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()


class Topics:
    def __init__(self, data: Path):
        self.path = Path(data) / "topics.json"
        self.lock = threading.RLock()

    def all(self) -> dict[str, dict]:
        return read_json(self.path, {})

    def note(self, name: str, area: str = "") -> None:
        """Records a topic, and its area when one is given. An area given later replaces it."""
        name, area = str(name or "").strip(), str(area or "").strip()
        if not topic_key(name):
            return
        with self.lock:
            known = self.all()
            entry = known.setdefault(topic_key(name), {"name": name, "area": ""})
            if area:
                entry["area"] = area
            write_json(self.path, known)

    def area(self, name: str, library_files: list[dict] = ()) -> str:
        """The topic's area: the one recorded for it, or else its library files' subject."""
        key = topic_key(name)
        if not key:
            return ""
        recorded = self.all().get(key, {}).get("area")
        if recorded:
            return recorded
        return next((f["subject"] for f in library_files if f.get("subject") and topic_key(f["class"]) == key), "")
