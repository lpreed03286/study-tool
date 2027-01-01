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
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from storage import read_json, write_json
from topics import topic_key

KINDS = {"worksheet": "Worksheets", "quiz": "Quizzes", "course": "Courses", "exam": "Exams"}
ENOUGH = 5  # Fewer answers than this say too little to call something strong or weak.
STRONG, WEAK = 0.75, 0.6
WEEKS_SHOWN = 12
RECENT_DAYS = 7
MISSES_SHOWN = 8
PRACTICE_MISSES = 6  # Wrong answers told to Claude, enough to see a pattern without a long message.
PRACTICE_KNOWN = 40
PRACTICE_KINDS = 6
ANSWER_CHARS = 300
REVIEW_DAYS = (3, 7, 16, 35, 90)  # Wait this long after each review that goes well.
LATEST = 20  # An exam asks how a topic goes now, so older answers than these stop counting toward it.
SOON_DAYS = 14
EXAM_STATES = ("weak", "untried", "few", "steady", "refresh", "ready")  # What to work on first.
REVIEW_ENOUGH = 3  # Fewer answers in a day than this is a glance, not a review.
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
        # An old question brought back in a later check still belongs to the section it came from.
        topic = step.get("section") or problem.get("section") or problem.get("topic") or worksheet["title"]
        sort, section = step.get("objective_text") or problem.get("topic") or topic, ""
    else:
        topic, section = _words(problem["method"]), problem.get("section", "")
        sort = problem.get("topic") or topic
    name = worksheet.get("topic") or (worksheet.get("textbook") or {}).get("name") or "No topic"
    return {"class": name, "topic": topic, "sort": sort, "section": section, "step": _words(step["type"]),
            "method": problem["method"], "book": worksheet.get("textbook") or {}, "sources": step.get("sources") or [],
            "item": {"course_find_mistake": "find_mistake", "course_calculation": "calculation"}.get(step["type"], step["check"]["kind"]), "options": step.get("options") or []}


def _their_answer(step: dict, record: dict) -> dict:
    """The last wrong answer, as math or as words, whichever it was."""
    wrong, own = record.get("last_wrong") or "", record.get("own") or {}
    options = step.get("options") or []
    kind = step["check"]["kind"]
    if wrong and kind == "control_frame":
        return {"text": f"[fcf: {wrong}]"}
    if wrong and options:
        picked = [int(n) for n in re.findall(r"\d+", wrong) if int(n) < len(options)]
        names = step["left"] if kind == "match" else []
        if kind == "match" and len(picked) == len(names):
            return {"text": "; ".join(f"{name} \u2192 {options[n]}" for name, n in zip(names, picked))}
        return {"text": "; ".join(options[n] for n in picked)}
    if wrong:
        return {"text": wrong} if kind == "numeric" else {"math": wrong}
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


def _next_review(found: list[dict]) -> tuple[date, int] | None:
    """When a topic should come back, and which wait it's on. None if no answer has a date.
    Only a day at or after the due date can lengthen the wait, so cramming doesn't skip ahead."""
    days: dict[date, list[bool]] = {}
    for answer in found:
        if answer["at"]:
            days.setdefault(datetime.fromtimestamp(answer["at"]).date(), []).append(answer["right"])
    if not days:
        return None
    due, wait = None, 0
    for day in sorted(days):
        if len(days[day]) < REVIEW_ENOUGH and due:
            continue
        rate = sum(days[day]) / len(days[day])
        if due and rate < WEAK:
            wait = 0
        elif due and rate >= STRONG and day >= due:
            wait = min(wait + 1, len(REVIEW_DAYS) - 1)
        due = day + timedelta(days=REVIEW_DAYS[wait])
    return due, wait


def _off_path(data: Path) -> Path:
    return Path(data) / "reviews.json"


def _place_key(class_key: str, topic: str = "") -> str:
    return f"{class_key}/{topic}" if topic else class_key


def set_reviews(data: Path, class_key: str, topic: str, on: bool) -> None:
    """Turns reviews off or back on for a class, or one topic in it."""
    off = set(read_json(_off_path(data), {"off": []})["off"]) - {_place_key(class_key, topic)}
    write_json(_off_path(data), {"off": sorted(off if on else off | {_place_key(class_key, topic)})})


def reviews(data: Path, now: float, found: list[dict] | None = None) -> list[dict]:
    """Every topic with its next review, the ones due first and the weakest of those on top."""
    today = datetime.fromtimestamp(now).date()
    off = set(read_json(_off_path(data), {"off": []})["off"])
    held: dict[tuple, list[dict]] = {}
    for answer in answers(data) if found is None else found:
        held.setdefault((topic_key(answer["class"]), topic_key(answer["topic"])), []).append(answer)
    rows = []
    for (class_key, topic), group in held.items():
        planned = _next_review(group)
        stopped = "class" if class_key in off else "topic" if _place_key(class_key, topic) in off else ""
        rows.append({"class_key": class_key, "class_name": group[-1]["class"], "key": topic, "name": group[-1]["topic"], **_score(group),
                     "due": not stopped and (planned is None or planned[0] <= today), "off": stopped,
                     "on": planned[0].isoformat() if planned else "", "wait": REVIEW_DAYS[planned[1]] if planned else 0})
    due = _weakest_first([r for r in rows if r["due"]])
    return due + sorted((r for r in rows if not r["due"]), key=lambda r: (bool(r["off"]), r["on"], r["name"]))


def view(data: Path, class_key: str = "", topic: str = "", kind: str = "", now: float | None = None) -> dict:
    """One page's worth: everything, one class, or one topic inside a class."""
    now = now or time.time()
    found = everything = answers(data)
    if class_key:
        found = [a for a in found if topic_key(a["class"]) == class_key]
        if topic:
            found = [a for a in found if topic_key(a["topic"]) == topic]
    place = found or everything
    # A review is for the topic, so the filter below doesn't change what's due.
    planned = [r for r in reviews(data, now, everything) if not class_key or (r["class_key"] == class_key and (not topic or r["key"] == topic))]
    kinds = [{"id": k, "name": name} for k, name in KINDS.items() if any(a["kind"] == k for a in found)]
    named = {"class_name": place[0]["class"] if class_key and found else "", "topic_name": found[-1]["topic"] if topic and found else ""}
    if kind:
        found = [a for a in found if a["kind"] == kind]
    recent = [a for a in found if a["at"] and a["at"] > now - RECENT_DAYS * DAY]
    page = {"level": "topic" if topic else "class" if class_key else "all", **named, "kinds": kinds, "kind": kind,
            "reviews": planned, "enough": ENOUGH, "summary": _score(found), "recent": _score(recent),
            "undated": sum(not a["at"] for a in found), "weeks": _weeks(found, datetime.fromtimestamp(now).date())}
    page["exams"] = readiness(data, now, everything, class_key) if not topic else []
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
    page["exam_topics"] = [] if topic else sorted(({"key": key, "name": t["name"]} for key, t in class_topics(data, class_key).items()), key=lambda t: t["name"].lower())
    return {**page, "groups": rows, **_spotlight(rows), "steps": _groups(found, "step"),
            "missed": missed[:MISSES_SHOWN] if topic else [], "missed_total": len(missed)}


ITEM_KINDS = {"match": "match", "order": "order", "control_frame": "control_frame",
              "find_mistake": "find_mistake", "calculation": "calculation", "multiple_choice": "multiple_choice", "numeric": "numeric", "discussion": "short_answer"}


# --- Exams the student is getting ready for ---


def _exams_path(data: Path) -> Path:
    return Path(data) / "exams.json"


def exams(data: Path) -> list[dict]:
    return read_json(_exams_path(data), {"exams": []})["exams"]


def class_topics(data: Path, class_key: str) -> dict[str, dict]:
    """Every topic the student's sets have for a class, tried or not, with a stand-in answer for each
    step. The stand-ins say what the topic holds, for when there's no real answer to go by."""
    found: dict[str, dict] = {}
    for path in sorted((Path(data) / "sets").glob("*.json")):
        worksheet = read_json(path, None)
        if topic_key(worksheet.get("topic") or (worksheet.get("textbook") or {}).get("name") or "No topic") != class_key:
            continue
        for problem in worksheet["problems"]:
            for step in problem["plan"]["steps"]:
                place = _place(worksheet, problem, step)
                entry = found.setdefault(topic_key(place["topic"]), {"name": place["topic"], "class": place["class"], "stand_ins": []})
                entry["stand_ins"].append({**place, "set": worksheet["id"], "problem": problem["id"], "label": step["label"], "statement": problem["statement"],
                                           "kind": "", "right": False, "tried": False, "at": None, "theirs": {}})
    return found


def save_exam(data: Path, class_key: str, name: str, day: str, topics: list[str], exam_id: str = "") -> dict:
    """Adds an exam, or changes the one with this id. Raises ValueError with what to fix."""
    name, known = " ".join(str(name).split())[:80], class_topics(data, class_key)
    if not name:
        raise ValueError("Give the exam a name.")
    if day:
        try:
            day = date.fromisoformat(day).isoformat()
        except ValueError:
            raise ValueError("That date isn't one I can read.")
    chosen = [key for key in known if key in topics]
    if not chosen:
        raise ValueError("Choose at least one topic.")
    held = exams(data)
    old = next((e for e in held if e["id"] == exam_id and e["class"] == class_key), None)
    if exam_id and not old:
        raise ValueError("That exam is gone. Add it again.")
    exam = {"id": exam_id or uuid.uuid4().hex[:8], "class": class_key, "name": name, "date": day, "topics": chosen}
    write_json(_exams_path(data), {"exams": [exam if e is old else e for e in held] if old else [*held, exam]})
    return exam


def delete_exam(data: Path, exam_id: str) -> None:
    write_json(_exams_path(data), {"exams": [e for e in exams(data) if e["id"] != exam_id]})


def _state(group: list[dict], today: date) -> dict:
    """How a topic stands for an exam, from its latest answers. Ready means strong and not due for review."""
    if not group:
        return {**_score([]), "state": "untried"}
    score, planned = _score(group[-LATEST:]), _next_review(group)
    stale = planned is None or planned[0] <= today
    return {**score, "state": ("refresh" if stale else "ready") if score["level"] == "strong" else score["level"]}


def readiness(data: Path, now: float, found: list[dict] | None = None, class_key: str = "") -> list[dict]:
    """Each exam with its topics, the ones to work on first on top, soonest exam first and past ones last."""
    today = datetime.fromtimestamp(now).date()
    found = answers(data) if found is None else found
    names = {key: class_topics(data, key) for key in {e["class"] for e in exams(data)} if not class_key or key == class_key}
    out = []
    for exam in exams(data):
        if exam["class"] not in names:
            continue
        rows = []
        for key in exam["topics"]:
            group = [a for a in found if topic_key(a["class"]) == exam["class"] and topic_key(a["topic"]) == key]
            known = names[exam["class"]].get(key)
            if known:  # A topic whose sets were all deleted has nothing left to show or practice.
                rows.append({"key": key, "name": known["name"], **_state(group, today)})
        rows.sort(key=lambda r: (EXAM_STATES.index(r["state"]), r["percent"], r["name"].lower()))
        days = (date.fromisoformat(exam["date"]) - today).days if exam["date"] else None
        class_name = next((t["class"] for t in names[exam["class"]].values()), exam["class"])
        out.append({**exam, "class_name": class_name, "days": days, "rows": rows, "ready": sum(r["state"] == "ready" for r in rows)})
    return sorted(out, key=lambda e: (e["days"] is not None and e["days"] < 0, e["days"] is None, abs(e["days"] or 0), e["name"]))


def coming_up(data: Path) -> dict:
    """The dashboard's one-line reminder: how many topics are due, and the next exam if it's soon."""
    found, now = answers(data), time.time()
    soon = next((e for e in readiness(data, now, found) if e["days"] is not None and 0 <= e["days"] <= SOON_DAYS and e["rows"]), None)
    return {"due": sum(row["due"] for row in reviews(data, now, found)),
            "exam": soon and {"name": soon["name"], "days": soon["days"], "ready": soon["ready"], "topics": len(soon["rows"]), "class": soon["class"]}}


def _missed_kinds(rows: list[dict]) -> list[dict]:
    """What was missed, weakest first, without what's already strong unless nothing else is left."""
    rows = [r for r in rows if r["right"] < r["total"]]
    return [r for r in rows if r["level"] != "strong"] or rows


def _each_topic_first(found: list[dict], topics: list[str]) -> list[dict]:
    """The weakest kind from every topic, then the second weakest from each, so a review misses none of them."""
    held = [_groups([a for a in found if topic_key(a["topic"]) == key], "sort") for key in topics]
    turns = [rows[n] for n in range(max(map(len, held), default=0)) for rows in held if n < len(rows)]
    return list({row["key"]: row for row in turns}.values())[:max(PRACTICE_KINDS, len(topics))]


def _already_made(data: Path, class_key: str, methods: set[str], topics: set[str]) -> list[str]:
    """Questions in the student's sets on the same thing, answered or not, so practice doesn't repeat one."""
    found = {}
    for path in sorted((Path(data) / "sets").glob("*.json"), key=lambda p: -p.stat().st_mtime):
        worksheet = read_json(path, None)
        for problem in worksheet["problems"]:
            for step in problem["plan"]["steps"] if problem["method"] in methods else []:
                place = _place(worksheet, problem, step)
                if topic_key(place["class"]) == class_key and topic_key(place["topic"]) in topics:
                    found[step["label"] if problem["method"] == "course_items" else problem["statement"]] = True
    return list(found)[:PRACTICE_KNOWN]


def _worksheet_types(methods: set[str]) -> list[str]:
    """Concept questions are asked and judged differently from a problem worked in steps."""
    return (["steps"] if methods - {"concept_questions"} else []) + (["concept"] if "concept_questions" in methods else [])


def _item_types(used: list[dict]) -> list[str]:
    return sorted({"true_false" if a["options"] == ["True", "False"] else ITEM_KINDS.get(a["item"], "short_answer")
                   for a in used if a["method"] == "course_items"})


def practice(data: Path, class_key: str, topic: str = "", sort: str = "", step: str = "", kind: str = "",
             review: bool = False, now: float | None = None, exam: str = "", mock: bool = False) -> dict | None:
    """What a Practice button asks for: the weak spots inside whatever it sits on, as the New form's
    fields plus what Claude should know about the misses. None when nothing was missed there.
    A review goes over the topics that are due instead, or the one it's given, missed or not.
    For an exam it's the exam's topics that aren't ready, or with mock, every topic on it."""
    now = now or time.time()
    found = [a for a in answers(data) if topic_key(a["class"]) == class_key and (not kind or a["kind"] == kind)]
    for by, wanted in (("topic", topic), ("sort", sort), ("step", step)):
        if wanted:
            found = [a for a in found if topic_key(a[by]) == wanted]
    if review and not topic:
        due = [r["key"] for r in reviews(data, now) if r["due"] and r["class_key"] == class_key]
        found = [a for a in found if topic_key(a["topic"]) in due]
    wanted: list[str] = []
    if exam:
        ahead = next((e for e in readiness(data, now, class_key=class_key) if e["id"] == exam), None)
        rows = [r["key"] for r in (ahead["rows"] if ahead else []) if mock or topic or r["state"] != "ready"]
        wanted = [key for key in rows if not topic or key == topic][:None if mock else SPOTLIGHT]
        tried = {topic_key(a["topic"]) for a in found}
        known = class_topics(data, class_key) if wanted else {}
        found = [a for a in found if topic_key(a["topic"]) in wanted] + [a for key in wanted if key not in tried for a in known[key]["stand_ins"]]
    whole = review or bool(exam)
    used = found if whole else [a for a in found if not a["right"]]
    if not used:
        return None
    # A class can hold worksheets and quizzes, which are made differently. The side with more misses wins.
    items = [a["method"] == "course_items" for a in used]
    quiz = all(items) if exam else sum(items) * 2 > len(items)
    if not exam:  # An exam can't leave a topic out, so its worksheet holds both.
        found = [a for a in found if (a["method"] == "course_items") == quiz]
    # A class is practiced by its weak topics, and anything smaller by its weak kinds of problem.
    by = "sort" if (topic or sort) and not whole else "topic"
    pick = (lambda rows: rows) if whole else _missed_kinds
    targets = pick(_groups(found, by))[:len(wanted) or SPOTLIGHT]
    if exam:
        targets.sort(key=lambda r: wanted.index(r["key"]))
    keys = [r["key"] for r in targets]
    found = [a for a in found if topic_key(a[by]) in keys]
    kinds = _each_topic_first(found, keys) if whole else pick(_groups(found, "sort"))[:PRACTICE_KINDS]
    keys = [r["key"] for r in kinds]
    used = [a for a in reversed(found) if (whole or not a["right"]) and topic_key(a["sort"]) in keys]
    missed = [a for a in used if not a["right"] and a.get("tried", True)]
    newest, shown = used[0], []
    for answer in missed:  # Two from one problem at most, so one bad day doesn't fill the list.
        if len(shown) < PRACTICE_MISSES and sum((a["set"], a["problem"]) == (answer["set"], answer["problem"]) for a in shown) < (PRACTICE_MISSES if quiz else 2):
            shown.append(answer)
    if exam and mock:
        missed = shown = []  # A real exam doesn't lean toward what this student gets wrong.
    slips = [] if exam and mock else [r["name"] for r in _groups([a for a in found if a.get("tried", True)], "step") if r["right"] < r["total"]]
    # A name one step or kind was picked by says more than the topics it happens to be in.
    title = next((a[k] for k, on in (("step", step), ("sort", sort), ("topic", topic)) if on for a in found), ", ".join(r["name"] for r in targets))
    form = {"kind": "quiz" if quiz else "worksheet", "subject": newest["class"], "difficulty": "textbook",
            "count": (4 * len(targets) if quiz else max(2, len(targets)) if used[0]["method"] != "concept_questions" else 4) if review else 10 if quiz else 4}
    if exam:
        # Concept questions come as one extra problem, so they aren't counted in a worksheet's number.
        worked = sum(any(a["method"] != "concept_questions" for a in used if topic_key(a["topic"]) == r["key"]) for r in targets)
        form["count"] = max(10, 2 * len(targets)) if quiz else max(1 if mock else 4, worked)
        title = ahead["name"] if not topic else f"{targets[0]['name']}, for {ahead['name']}"
    if quiz:
        form.update(topics=", ".join(dict.fromkeys(a["topic"] for a in used)),
                    types=_item_types(used))
    else:
        book = next((a["book"] for a in used if a["book"].get("name")), {})
        form.update(book=book.get("name", ""), edition=str(book.get("edition") or ""), types=_worksheet_types({a["method"] for a in used} - {"course_items"}) + _item_types(used),
                    topics=", ".join(dict.fromkeys(a["section"] or a["topic"] for a in used)))
    return {"title": title, "form": form, "targets": [
                {**{k: r[k] for k in ("name", "right", "total", "percent", "level")}, "tried": any(a.get("tried", True) for a in found if topic_key(a[by]) == r["key"])}
                for r in targets],
            "sources": list({(s.get("file_id") or s.get("url")): s for a in used for s in a["sources"] if s.get("file_id") or s.get("url")}.values()),
            "about": {"title": title, "review": review, "exam": ahead["name"] if exam else "", "mock": bool(exam) and mock,
                      "item_topics": list(dict.fromkeys(a["topic"] for a in used if a["method"] == "course_items")), "topics": list(dict.fromkeys(a["topic"] for a in used)), "kinds": [r["name"] for r in kinds], "steps": slips[:SPOTLIGHT * 2],
                      "only_step": next((a["step"] for a in used), "") if step else "",
                      "methods": [] if quiz else list(dict.fromkeys(a["method"] for a in used)),
                      "missed": [{"question": a["label"] if quiz else a["statement"], "step": "" if quiz else a["label"],
                                  "answer": " ".join((a["theirs"].get("math") or a["theirs"].get("text") or "").split())[:ANSWER_CHARS]} for a in shown],
                      "known": _already_made(data, class_key, {a["method"] for a in used}, {topic_key(a["topic"]) for a in used})}}
