"""The Statistics page: how each topic is going, and the dated history of answers behind it.

An answer counts as right when it was right on the first try without the answer being shown, the
same rule a course check uses. A nudge or method hint is fine. Skipped and pre-filled steps don't
count at all.

What was answered comes from each set's saved progress, so work done before the history existed
counts too, without a date. The history adds when each answer was given, and keeps exam answers,
which a set drops when the exam is closed.
"""
from __future__ import annotations

import json
import platform
import re
import threading
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from storage import read_json
from topics import topic_key

KINDS = {"worksheet": "Worksheets", "quiz": "Quizzes", "course": "Courses", "exam": "Exams"}
ENOUGH = 5  # Fewer answers than this say too little to call something strong or weak.
STRONG, WEAK = 0.75, 0.6
WEEKS_SHOWN = 12
RECENT_DAYS = 7
MISSES_SHOWN = 8
SPOTLIGHT = 3
DAY = 86400


class History:
    """One line per answer. Each computer adds to its own file, so a folder that's synced between
    two of them never has both changing the same one."""

    def __init__(self, data: Path):
        self.folder = Path(data) / "history"
        self.lock = threading.Lock()
        self.path = self.folder / f"{re.sub(r'[^a-z0-9]+', '-', platform.node().lower()).strip('-') or 'computer'}.jsonl"

    def add(self, set_id: str, problem_id: str, step_id: str, right: bool, tries: int, exam: bool = False) -> None:
        row = {"at": time.time(), "set": set_id, "problem": problem_id, "step": step_id,
               "right": right, "try": tries, "exam": exam}
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a+b") as out:
                # A line cut short by a crash mustn't swallow the next one.
                size = out.seek(0, 2)
                out.seek(max(0, size - 1))
                cut = size and out.read(1) != b"\n"
                out.write((b"\n" if cut else b"") + json.dumps(row).encode() + b"\n")

    def rows(self) -> list[dict]:
        # A sync's conflict copy repeats lines, so each is kept once.
        lines = dict.fromkeys(line for path in sorted(self.folder.glob("*.jsonl")) for line in path.read_text().splitlines())
        found = []
        for line in lines:
            try:
                row = json.loads(line)
                found.append({**row, "key": (row["set"], row["problem"], row["step"]), "at": float(row["at"])})
            except (ValueError, KeyError, TypeError):
                continue
        return sorted(found, key=lambda row: row["at"])


def _words(name: str) -> str:
    text = str(name).removeprefix("course_").replace("_", " ").strip()
    return re.sub(r"\bode\b", "ODE", text[:1].upper() + text[1:], flags=re.I)


def _place(worksheet: dict, problem: dict, step: dict) -> dict:
    """Where an answer belongs: its class, the topic inside it, and the kind of problem inside that."""
    if problem["method"] == "course_items":
        topic = problem.get("section") or problem.get("topic") or worksheet["title"]
        sort, section = step.get("objective_text") or problem.get("topic") or topic, ""
    else:
        topic, section = _words(problem["method"]), problem.get("section", "")
        sort = problem.get("topic") or topic
    name = worksheet.get("topic") or (worksheet.get("textbook") or {}).get("name") or "No topic"
    return {"class": name, "topic": topic, "sort": sort, "section": section, "step": _words(step["type"])}


def _their_answer(step: dict, record: dict) -> dict:
    """The last wrong answer, as math or as words, whichever it was."""
    wrong, own = record.get("last_wrong") or "", record.get("own") or {}
    options = step.get("options") or []
    if wrong and options:
        picked = [int(n) for n in re.findall(r"\d+", wrong) if int(n) < len(options)]
        return {"text": "; ".join(options[n] for n in picked)}
    if wrong:
        return {"text": wrong} if step["check"]["kind"] == "numeric" else {"math": wrong}
    return {"text": own["work"].strip()} if own.get("work") else {}


def answers(data: Path) -> list[dict]:
    """Every answer that still has its set, oldest first, with the undated ones before the rest."""
    first, exams = {}, {}
    for row in History(data).rows():
        if row.get("exam"):
            exams.setdefault(row["set"], []).append(row)
        else:
            first.setdefault(row["key"], []).append(row)
    found = []
    for path in (Path(data) / "sets").glob("*.json"):
        worksheet = read_json(path, None)
        progress = read_json(Path(data) / "progress" / path.name, {"problems": {}})
        kind = "course" if worksheet.get("course") else (
            "quiz" if all(p["method"] == "course_items" for p in worksheet["problems"]) else "worksheet")
        made = worksheet.get("created_at") or 0  # A deleted set's name can be used again.
        steps = {}
        for problem in worksheet["problems"]:
            for step in problem["plan"]["steps"]:
                steps[(problem["id"], step["id"])] = place = {
                    **_place(worksheet, problem, step), "set": worksheet["id"], "set_title": worksheet["title"],
                    "problem": problem["id"], "label": step["label"], "statement": problem["statement"]}
                record = (progress["problems"].get(problem["id"]) or {}).get("steps", {}).get(step["id"])
                if not record or not record["attempts"]:
                    continue
                at = next((r["at"] for r in first.get((worksheet["id"], problem["id"], step["id"]), []) if r["at"] >= made), None)
                right = record["correct"] and record["attempts"] == 1 and record["hint_level"] < 3
                found.append({**place, "kind": kind, "right": right, "at": at, "fixed": record["correct"],
                              "theirs": {} if right else _their_answer(step, record)})
        for row in exams.get(worksheet["id"], []):
            place = steps.get((row["problem"], row["step"]))
            if place and row["at"] >= made:
                found.append({**place, "kind": "exam", "right": bool(row["right"]), "at": row["at"], "fixed": False, "theirs": {}})
    return sorted(found, key=lambda a: a["at"] or 0)


def _score(found: list[dict]) -> dict:
    right, total = sum(a["right"] for a in found), len(found)
    rate = right / total if total else 0
    level = "few" if total < ENOUGH else "strong" if rate >= STRONG else "weak" if rate < WEAK else "steady"
    return {"right": right, "total": total, "percent": int(100 * rate + 0.5), "level": level,
            "last": max((a["at"] for a in found if a["at"]), default=None)}


def _weakest_first(rows: list[dict]) -> list[dict]:
    """Anything with too few answers to judge goes last."""
    return sorted(rows, key=lambda r: (r["level"] == "few", r["right"] / r["total"], -r["total"], r["name"].lower()))


def _groups(found: list[dict], by: str) -> list[dict]:
    held: dict[str, list[dict]] = {}
    for answer in found:
        held.setdefault(topic_key(answer[by]) or answer[by], []).append(answer)
    # The most used spelling names the group.
    return _weakest_first([{"key": key, "name": Counter(a[by] for a in rows).most_common(1)[0][0], **_score(rows),
                            "sections": sorted({a["section"] for a in rows if a["section"] and by == "topic"})}
                           for key, rows in held.items()])


def _spotlight(rows: list[dict]) -> dict:
    return {"next": [r for r in rows if r["level"] == "weak"][:SPOTLIGHT],
            "strengths": [r for r in reversed(rows) if r["level"] == "strong"][:SPOTLIGHT]}


def _weeks(found: list[dict], today: date) -> list[dict]:
    """Dated answers by week, from the first one shown to this week, with the empty weeks kept."""
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(weeks=n) for n in range(WEEKS_SHOWN)][::-1]
    count = {start: [0, 0] for start in starts}
    for answer in found:
        if answer["at"]:
            day = datetime.fromtimestamp(answer["at"]).date()
            week = count.get(day - timedelta(days=day.weekday()))
            if week:
                week[0] += answer["right"]
                week[1] += 1
    used = [start for start in starts if count[start][1]]
    return [{"start": start.isoformat(), "right": count[start][0], "total": count[start][1]}
            for start in starts if used and start >= used[0]]


def view(data: Path, class_key: str = "", topic: str = "", kind: str = "", now: float | None = None) -> dict:
    """One page's worth: everything, one class, or one topic inside a class."""
    now = now or time.time()
    found = everything = answers(data)
    if class_key:
        found = [a for a in found if topic_key(a["class"]) == class_key]
        if topic:
            found = [a for a in found if topic_key(a["topic"]) == topic]
    place = found or everything
    kinds = [{"id": k, "name": name} for k, name in KINDS.items() if any(a["kind"] == k for a in found)]
    named = {"class_name": place[0]["class"] if class_key and found else "", "topic_name": found[-1]["topic"] if topic and found else ""}
    if kind:
        found = [a for a in found if a["kind"] == kind]
    recent = [a for a in found if a["at"] and a["at"] > now - RECENT_DAYS * DAY]
    page = {"level": "topic" if topic else "class" if class_key else "all", **named, "kinds": kinds, "kind": kind,
            "enough": ENOUGH, "summary": _score(found), "recent": _score(recent),
            "undated": sum(not a["at"] for a in found), "weeks": _weeks(found, datetime.fromtimestamp(now).date())}
    if not class_key:
        rows = _groups(found, "class")
        for row in rows:
            inside = _groups([a for a in found if topic_key(a["class"]) == row["key"]], "topic")
            row.update(_spotlight(inside), topics=len(inside))
        # The one studied last is the one most likely wanted.
        return {**page, "groups": sorted(rows, key=lambda r: (-(r["last"] or 0), -r["total"]))}
    rows = _groups(found, "sort" if topic else "topic")
    missed = [{key: a[key] for key in ("set", "set_title", "problem", "label", "statement", "sort", "step", "theirs", "fixed", "at", "kind")}
              for a in reversed(found) if not a["right"]]
    return {**page, "groups": rows, **_spotlight(rows), "steps": _groups(found, "step"),
            "missed": missed[:MISSES_SHOWN] if topic else [], "missed_total": len(missed)}
