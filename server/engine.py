"""The worksheet's rules and everything saved on disk. No HTTP here, and no SymPy:
all math goes through `call_worker`, so the same rules can be tested directly.

Answer keys stay in this process. A view sends a key to the page only once a
step is pre-filled, a level-3 hint was asked for, or the problem is finished,
so nothing can be read ahead from the browser.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Callable

import prompts
import source_map
import versions
import sources
import stats
import written
from courses import DONE, INTENTIONS, CourseError, Courses, counts
from library import Library, LibraryError, class_label
from stats import History
from storage import read_json, write_json
from topics import Topics, topic_key

HINT_NAMES = {1: "Nudge", 2: "Method", 3: "Answer"}
EXAMPLES_KEPT = 5
NEUTRAL_RATE_ATTEMPTS = 3  # how many tries' worth of doubt a step type starts with
DIFFICULTIES = ("textbook", "easier", "harder", "challenge")
MAX_REQUESTED_PROBLEMS = 30
DOC_KINDS = {"study_guide", "equation_sheet"}
STEP_ONE = re.compile(r"\s*step\s*1\b", re.I)  # a list of a method's steps starts like this
FORM_KINDS = {"worksheet", "quiz", *DOC_KINDS, "course"}
QUIZ_STYLES = ("mixed", "multiple_choice", "short_answer")
# The kinds of questions the New form offers. A worksheet adds its step-by-step problems and concept questions.
ITEM_TYPES = ("multiple_choice", "true_false", "short_answer", "numeric", "match", "order", "find_mistake", "calculation", "control_frame")
WORKSHEET_TYPES = ("steps", "concept", *ITEM_TYPES)
# What a final answer is made of: the solution, plus a system's classification.
ANSWER_TYPES = {"general_solution", "system_general_solution", "apply_initial_condition",
                "series_solution", "series_second_solution", "critical_point_type", "stability"}
# What a quiz asked for by style, from before there were types to choose.
STYLE_TYPES = {"mixed": ["multiple_choice", "short_answer"], "multiple_choice": ["multiple_choice"], "short_answer": ["short_answer"]}
COURSE_ASK_KINDS = {"next_section", "retry_check", "edit_syllabus", "change_plan"}
EXAMPLE_SECONDS = 240
DOC_BASE_SECONDS = 60
CONCEPT_METHOD = "concept_questions"  # Teaches no section's technique, so it needs no repertoire check.
COURSE_METHOD = "course_items"  # Course check items aren't a textbook technique either.
REVIEW_ITEMS = 3  # The most old questions a new course check brings back.
COURSE_LOG_PREFIX = "course:"  # Course misses are kept apart, so they can't shift ODE study plans.


class UserError(Exception):
    """Something to show on the page, not a bug."""


def seal(problem: dict) -> str:
    """A fingerprint of the verified content; a hand-edited key won't match."""
    body = {k: problem[k] for k in ("statement", "method", "plan")}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def split_sections(text) -> list[str]:
    """"2.5, 2.10 and 4.3" is three sections. A range like 5.1-5.3 stays one."""
    parts = re.split(r"\s*(?:[,;&]|\band\b)\s*", str(text or ""))
    return [part.strip().lstrip("§").strip() for part in parts if part.strip().lstrip("§").strip()]


# Files uploaded before Claude has chosen their topic wait here, and Claude moves them.
UNSORTED_TOPIC = "Unsorted"


def book_key(name: str, edition: str, section: str) -> str:
    plain = re.sub(r"[^a-z0-9]+", " ", f"{name} {edition}".lower()).strip()
    return f"{plain} | {str(section).strip().lstrip('§').strip()}"


class Engine:
    def __init__(self, data: Path, call_worker: Callable[[str, str, dict, float], dict],
                 emit: Callable[[dict], None] = lambda event: None, allow_local_sources: bool = False):
        self.data = Path(data)
        self.allow_local_sources = allow_local_sources
        self.call_worker = call_worker
        self.emit = emit
        self.library = Library(self.data)
        self.courses = Courses(self.data)
        self.topics = Topics(self.data)
        self.history = History(self.data)
        self.lock = threading.RLock()
        self.asks: dict[str, dict] = {}
        for folder in ("sets", "progress", "repertoire", "docs"):
            (self.data / folder).mkdir(parents=True, exist_ok=True)

    # --- Paths ---------------------------------------------------------------

    def _set_path(self, set_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9-]+", set_id):
            raise UserError("That isn't a set name.")
        return self.data / "sets" / f"{set_id}.json"

    def _doc_path(self, doc_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9-]+", doc_id):
            raise UserError("That isn't a document name.")
        return self.data / "docs" / f"{doc_id}.json"

    def _progress_path(self, set_id: str) -> Path:
        return self.data / "progress" / f"{set_id}.json"

    @property
    def _log_path(self) -> Path:
        return self.data / "error_log.json"

    @property
    def _coverage_path(self) -> Path:
        return self.data / "coverage.json"

    @property
    def _requests_path(self) -> Path:
        return self.data / "requests.json"

    @property
    def repertoire(self) -> str:
        return str(self.data / "repertoire")

    # --- Sets ----------------------------------------------------------------

    def load_set(self, set_id: str) -> dict:
        path = self._set_path(set_id)
        if not path.exists():
            raise UserError(f"There's no set called {set_id}.")
        worksheet = read_json(path, None)
        for problem in worksheet["problems"]:
            problem["sealed"] = problem.get("seal") == seal(problem) and bool(problem["plan"].get("verified"))
        return worksheet

    def list_sets(self) -> list[dict]:
        found = []
        for path in sorted((self.data / "sets").glob("*.json"), key=lambda p: -p.stat().st_mtime):
            worksheet = read_json(path, None)
            found.append({"id": worksheet["id"], "title": worksheet["title"],
                          "problems": len(worksheet["problems"])})
        return found

    def load_progress(self, set_id: str) -> dict:
        return read_json(self._progress_path(set_id), {"active": None, "fade": 0, "problems": {}, "exam": None})

    def save_progress(self, set_id: str, progress: dict) -> None:
        write_json(self._progress_path(set_id), progress)

    def build_problem(self, spec: dict, problem_id: str, notation: dict, origin: str) -> dict:
        reply = self.call_worker("build", "build", {
            "method": spec["method"], "spec": spec, "notation": notation, "repertoire": self.repertoire,
        }, 240)
        if not reply.get("ok"):
            raise UserError(reply.get("error", "verification failed"))
        problem = {
            "id": problem_id, "statement": spec["statement"], "ic": spec.get("ic") or [],
            "method": spec["method"], "topic": spec.get("topic", ""), "section": spec.get("section", ""),
            "context": spec.get("context", ""), "origin": origin, "plan": reply["plan"],
        }
        if spec.get("approach"):
            problem["approach"] = True
        problem["seal"] = seal(problem)
        return problem

    def create_set(self, request: dict) -> dict:
        """Refuses anything uncovered or unverified. What is refused is reported, not hidden."""
        book = request.get("textbook") or {}
        problems = request.get("problems") or []
        if not problems:
            raise UserError("A set needs at least one problem.")
        link = self._course_link(request, "set")
        uncovered = self.uncovered(book, problems)
        if uncovered:
            raise UserError(
                "These haven't had the repertoire check yet, so no set can be made from them: "
                + "; ".join(uncovered)
                + ". Call check_coverage, add any missing method with add_method, then record_coverage.")
        difficulty = request.get("difficulty") or "textbook"
        if difficulty not in DIFFICULTIES:
            raise UserError(f"Difficulty must be one of: {', '.join(DIFFICULTIES)}.")
        form = next((r["form"] for r in self._load_requests() if r["id"] == request.get("request_id")), {})
        try:
            grading = written.check_level(request.get("grading") or form.get("grading"))
        except ValueError as problem:
            raise UserError(str(problem))
        references = self._references(request)
        book_methods, problems, refused = self._cite_set(request.get("book_methods") or {}, problems, references)
        problems, lost = self._with_pictures(problems)
        refused += lost
        if refused:
            return {"ok": False, "created": False, "failed": refused}
        built, failed = [], []
        for index, spec in enumerate(problems):
            notation = (book_methods.get(spec.get("method")) or {}).get("notation") or {}
            try:
                built.append(self.build_problem(spec, f"p{len(built) + 1}", notation, request.get("origin", "generated")))
            except UserError as refusal:
                failed.append({"index": index, "statement": spec.get("statement"), "reason": str(refusal)})
        if failed:
            # All or nothing, so the student never sees a partial set by accident.
            return {"ok": False, "created": False, "failed": failed, "verified_ok": len(built)}
        review = self._review_problem(link, built) if link and link["role"] == "check" else None
        if review:
            built.append(review)
        set_id = self._new_id(request.get("title") or "worksheet", self._set_path)
        worksheet = {
            "id": set_id, "title": request.get("title") or "Worksheet", "created_at": time.time(),
            "textbook": book, "book_methods": book_methods, "problems": built,
            "weak_spots_used": request.get("weak_spots_used") or [], "difficulty": difficulty,
        }
        if grading:
            worksheet["grading"] = grading
        if references:
            worksheet["references"] = references
        worksheet["topic"], worksheet["area"] = self._topic(request, link, book.get("name", ""))
        if link:
            worksheet["course"] = link
        write_json(self._set_path(set_id), worksheet)
        if link:
            self.courses.link(link["id"], link["section"], link["role"], set_id)
        if request.get("request_id"):
            self.dismiss_request(request["request_id"])
        created = {"ok": True, "created": True, "set": set_id,
                   "problems": [{"id": p["id"], "statement": p["statement"], "method": p["method"],
                                 "section": p["section"], "topic": p["topic"],
                                 "verified": p["plan"]["verified"]} for p in built]}
        if review:
            created["review_items"] = len(review["plan"]["steps"])
        if references:
            created["grounding"] = self._grounding(problems)
        return created

    def _topic(self, request: dict, link: dict | None, fallback: str) -> tuple[str, str]:
        """What it's filed under on the home page: the course's title for a course's part, what
        Claude passed, what the form asked for, or the textbook or subject as a last resort."""
        form = next((r["form"] for r in self._load_requests() if r["id"] == request.get("request_id")), {})
        if link:
            course = self.courses.get(link["id"])
            topic, area = course["title"], course["intake"].get("area", "")
        else:
            topic = str(request.get("topic") or form.get("subject") or fallback or "").strip()
            area = str(request.get("area") or form.get("area") or "").strip()
        self.topics.note(topic, area)
        return topic, area or self.topics.area(topic, self.library_view()["files"])

    def _references(self, request: dict) -> list[dict]:
        """The student's reference files. When there are any, every written question has to quote
        one of them, so a quiz can't drift into what Claude remembers. A quiz asked for with the
        form brings its files along, so leaving `references` out can't skip this."""
        wanted = list(request.get("references") or [])
        form = next((r["form"] for r in self._load_requests() if r["id"] == request.get("request_id")), {})
        if form.get("kind") in ("quiz", "worksheet"):
            wanted += [{"file": page} for page in form.get("pages") or []]
            wanted += [{"library": file["id"]} for file in form.get("files") or []]
            if form.get("library_class"):
                wanted.append({"library_class": form["library_class"]})
        found, seen = [], set()
        for entry in wanted:
            if not isinstance(entry, dict):
                raise UserError('Each reference is {"library": "file id"}, {"library_class": "class"} or {"file": "/path"}.')
            if entry.get("library_class"):
                files = self.library.in_class(str(entry["library_class"]))
                if not files:
                    raise UserError(f"The library has no files for {entry['library_class']}.")
                pairs = [("library", f["id"], f["name"]) for f in files]
            elif entry.get("library"):
                try:
                    file = self.library.get(str(entry["library"]))
                except LibraryError as reason:
                    raise UserError(str(reason))
                pairs = [("library", file["id"], file["name"])]
            elif entry.get("file"):
                path = Path(str(entry["file"])).expanduser().resolve()
                if not path.is_file():
                    raise UserError(f"There's no reference file at {path}.")
                pairs = [("file", str(path), path.name)]
            else:
                raise UserError('Each reference is {"library": "file id"}, {"library_class": "class"} or {"file": "/path"}.')
            for kind, key, name in pairs:
                if (kind, key) not in seen:
                    seen.add((kind, key))
                    found.append({"kind": kind, "id": key, "name": name})
        return found

    @staticmethod
    def _from_references(source: dict, references: list[dict]) -> bool:
        if source.get("library"):
            return any(r["kind"] == "library" and r["id"] == str(source["library"]) for r in references)
        if source.get("file"):
            path = str(Path(str(source["file"])).expanduser().resolve())
            return any(r["kind"] == "file" and r["id"] == path for r in references)
        return False

    def _grounded(self, item: dict, checker: sources.Checker, what: str, references: list[dict]) -> dict:
        """With references, a question stands on a quote from them, not on own_words or the web."""
        if references:
            raw = [s for s in item.get("sources") or [] if isinstance(s, dict)]
            if not any(self._from_references(s, references) for s in raw):
                names = ", ".join(r["name"] for r in references[:6]) + (", ..." if len(references) > 6 else "")
                raise sources.Refused(f"{what} doesn't cite the student's references ({names}). Quote the passage in "
                                      "them that makes the answer right, or leave the question out")
        return sources.cited(item, checker, what)

    @staticmethod
    def _grounding(problems: list[dict]) -> dict:
        written = [q for p in problems for q in [*(p.get("questions") or []), *(p.get("items") or [])]]
        statuses = [next((s["status"] for s in q["sources"] if s["status"] == sources.CONFIRMED), sources.UNCHECKED)
                    for q in written]
        return {"questions": len(written), "quote_found": statuses.count(sources.CONFIRMED),
                "not_checkable": statuses.count(sources.UNCHECKED)}

    def _cite_set(self, book_methods: dict, problems: list[dict],
                  references: list[dict] | None = None) -> tuple[dict, list[dict], list[dict]]:
        """Checks the worksheet's written claims: its method notes, concept questions and check items."""
        references = references or []
        checker = sources.Checker(self.data, self.allow_local_sources)
        written = [*book_methods.values(),
                   *(q for p in problems for q in [*(p.get("questions") or []), *(p.get("items") or [])])]
        checker.prefetch([s for item in written for s in item.get("sources") or [] if isinstance(s, dict)])
        refused = []
        notes = {}
        for method, note in book_methods.items():
            try:
                notes[method] = sources.cited(note, checker, f"the notes on {method}")
            except sources.Refused as reason:
                refused.append({"index": method, "statement": "book_methods", "reason": str(reason)})
        cited_problems = []
        for index, problem in enumerate(problems):
            changed = {}
            for field, label in (("questions", "question"), ("items", "item")):
                if not problem.get(field):
                    continue
                changed[field] = []
                for number, question in enumerate(problem[field], 1):
                    try:
                        changed[field].append(self._grounded(question, checker, f"{label} {number}", references))
                    except sources.Refused as reason:
                        refused.append({"index": index, "statement": problem.get("statement"), "reason": str(reason)})
            cited_problems.append({**problem, **changed})
        return notes, cited_problems, refused

    def _picture(self, wanted) -> dict:
        """A library document's own picture, such as a standard's figure. It's copied, so it stays if the file goes."""
        if not isinstance(wanted, dict):
            raise UserError('a picture is {"library": "file id", "figure": "0012.png"}')
        try:
            entry = self.library.get(str(wanted.get("library") or ""))
        except LibraryError as reason:
            raise UserError(str(reason))
        name = Path(str(wanted.get("figure") or "")).name
        figure = next((f for f in self.library.figures(entry["id"]) if f["file"] == name), None)
        if figure is None:
            raise UserError(f"{entry['name']} has no picture {name or '(none named)'}. library_read lists a page's figures, and the name is the end of path_for_read_tool")
        kept = sources.Checker(self.data)._keep(Path(figure["path"]), Path(name).suffix)
        caption = str(wanted["caption"]).strip() if wanted.get("caption") is not None else figure["caption"]
        return {"kind": "picture", "file": kept, "name": entry["name"], "page": figure["page"], "caption": caption[:300],
                "alt": str(wanted.get("alt") or caption or "A picture from your library")[:300]}

    def _with_pictures(self, problems: list[dict]) -> tuple[list[dict], list[dict]]:
        """Swaps each item's picture for the copy the page shows. What can't be found is refused, like a bad quote."""
        done, refused = [], []
        for index, problem in enumerate(problems):
            items = []
            for number, item in enumerate(problem.get("items") or [], 1):
                try:
                    items.append({**item, "picture": self._picture(item["picture"])} if isinstance(item, dict) and item.get("picture") else item)
                except UserError as reason:
                    refused.append({"index": index, "statement": problem.get("statement"), "reason": f"item {number}: {reason}"})
            done.append({**problem, "items": items} if problem.get("items") else problem)
        return done, refused

    def holds(self, item_id: str) -> bool:
        """Whether this is the id of something here: a worksheet, document, course, library file or open request."""
        if not re.fullmatch(r"[a-z0-9-]+", item_id):
            return False
        return (any((self.data / folder / f"{item_id}.json").is_file() for folder in ("sets", "docs", "courses"))
                or (self.data / "library" / "files" / item_id).is_dir() or any(r["id"] == item_id for r in self._load_requests()))

    def _new_id(self, title: str, path_for: Callable[[str], Path]) -> str:
        stem = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "worksheet"
        candidate, count = stem, 1
        while path_for(candidate).exists():
            count += 1
            candidate = f"{stem}-{count}"
        return candidate

    def add_problem(self, set_id: str, spec: dict) -> dict:
        worksheet = self.load_set(set_id)
        notation = ((worksheet.get("book_methods") or {}).get(spec.get("method")) or {}).get("notation") or {}
        problem = self.build_problem(spec, f"p{len(worksheet['problems']) + 1}", notation, "typed")
        worksheet["problems"].append(problem)
        for item in worksheet["problems"]:
            item.pop("sealed", None)
        write_json(self._set_path(set_id), worksheet)
        return problem

    # --- The class library -----------------------------------------------------

    def library_view(self) -> dict:
        requests = [r for r in self._load_requests() if r["form"].get("kind") == "index"]
        indexing = {file for r in requests if r["state"] == "waiting" for file in r["form"]["files"]}
        stopped = {file: r for r in requests if r["state"] == "failed" for file in r["form"]["files"]}
        files, originals = [], set(self.library.originals())
        for entry in self.library.all():
            unread = len(self.library._unread(entry))
            files.append({**{k: entry[k] for k in ("id", "name", "ext", "size", "added_at", "class_name", "class_number", "subject",
                                                   "doc_type", "unit", "pages", "topics")},
                          "class": class_label(entry), "indexed": bool(entry["indexed_at"]), "pictures_unread": unread,
                          "indexing": entry["id"] in indexing, "original": entry["id"] in originals,
                          "index_stopped": stopped[entry["id"]]["reason"] if entry["id"] in stopped else "",
                          "replaced": self.library.can_undo(entry)})
        return {"files": files}

    def library_added(self, added: dict) -> dict:
        """After files arrive. Any that were replaced are gone, so nobody should be asked to index them."""
        here = {entry["id"] for entry in self.library.all()}
        waiting = {f for r in self._load_requests() if r["form"].get("kind") == "index" for f in r["form"]["files"]}
        for file_id in waiting - here:
            self._finish_index(file_id)
        self.library.purge({old for _, saved in self._saved_work() for old in versions.cites(saved)})
        return added

    # --- Work that cites a replaced file ---------------------------------------

    def _saved_work(self):
        """Everything that can cite the library."""
        for folder in ("docs", "sets", "courses"):
            for path in (self.data / folder).glob("*.json"):
                yield path, read_json(path, {})

    def outdated(self, saved: dict, replaced: dict | None = None) -> list[dict]:
        """The replaced files this cites, and what took their place."""
        replaced = self.library.replaced() if replaced is None else replaced
        if not replaced:
            return []
        names = {old["id"]: old["name"] for entry in replaced.values() for old in entry["replaces"]}
        return [{"old": old, "old_name": names[old], "new": replaced[old]["id"], "new_name": replaced[old]["name"]}
                for old in sorted(versions.cites(saved) & set(replaced))]

    def _updating(self, set_id: str) -> dict | None:
        return next((r for r in self._load_requests() if r["form"].get("kind") == "update_set" and r["form"]["set"] == set_id), None)

    def update_sources(self, kind: str, item_id: str) -> dict:
        """The Update button. A quote that's still in the new version moves there by itself, which costs
        nothing. Only what reads differently now goes to Claude."""
        with self.lock:
            busy = None
            if kind == "doc":
                path, busy = self._doc_path(item_id), self._revision_request(item_id)
            elif kind == "set":
                path, busy = self._set_path(item_id), self._updating(item_id)
            elif kind == "course":
                path = self.courses._path(item_id)
            else:
                raise UserError("Only documents, worksheets and courses can be updated.")
            if not path.exists():
                raise UserError("That isn't here anymore.")
            if busy and busy["state"] == "waiting":
                raise UserError("Claude is already changing this. Wait for it to finish, or dismiss that request on the dashboard.")
            saved = self.load_set(item_id) if kind == "set" else read_json(path, {})
            sealed = [p["id"] for p in saved["problems"] if p.pop("sealed")] if kind == "set" else []
            pairs, moved, left = self.outdated(saved), 0, []
            for pair in pairs:
                new = self.library.get(pair["new"])
                pages = [self.library.stored_text(new["id"], page) for page in range(1, new["pages"] + 1)]
                done, stuck = versions.move(saved, {"id": pair["old"], "name": pair["old_name"]}, new, pages, sources.plain_words)
                moved += done
                left += [(source, pair) for source in stuck]
                for reference in saved.get("references") or []:
                    if reference.get("id") == pair["old"]:
                        reference.update(id=new["id"], name=new["name"])
            for problem in saved["problems"] if kind == "set" else []:
                if problem["id"] in sealed:
                    problem["seal"] = seal(problem)
            if kind == "course":
                # The pages to teach from are found again when the next lesson is made.
                gone = {pair["old"] for pair in pairs}
                for section in self.courses.sections(saved):
                    section["sources"] = [s for s in section.get("sources") or [] if s.get("file_id") not in gone]
            write_json(path, saved)
        # A document holds each citation twice, as written and as checked.
        passages = {(source["quote"], pair["old"]): pair for source, pair in left}
        if passages and kind == "doc":
            self._ask_to_revise(item_id, passages)
        elif passages and kind == "set":
            self._ask_to_replace(item_id, saved, passages)
        return {"moved": moved, "changed": len(passages), "asked": bool(passages) and kind != "course"}

    def _ask_to_revise(self, doc_id: str, passages: dict) -> None:
        pairs = list({pair["old"]: pair for pair in passages.values()}.values())
        listed = "\n".join(f"- \"{quote}\"" for quote, _ in passages)
        text = ("A reference this cites has a new version: "
                + "; ".join(f"{p['old_name']} is now {p['new_name']} (file id {p['new']})" for p in pairs)
                + ". These quotes aren't in the new version word for word. For each one, find what the new version says now, correct the part "
                "that cites it if the meaning changed, and cite the new version. If the new version dropped it, take it out or say so. "
                f"Tell me what changed in meaning.\n{listed}")
        # Past the limit, the rest still shows as citing the old file, so the button stays for another round.
        self.revise_doc_request({"doc": doc_id, "library_files": [pair["new"] for pair in pairs], "changes": text[:4000]})

    def _ask_to_replace(self, set_id: str, worksheet: dict, passages: dict) -> None:
        def stuck(cited: dict) -> list[str]:
            return [quote for quote, old in passages
                    if any(s["quote"] == quote and s.get("file_id") == old for s in cited.get("sources") or [])]

        changed = [{"problem": problem["id"], "step": step["id"], "kind": step["type"], "question": step["label"], "answer": step["answer"],
                    "objective": step.get("objective_text", ""), "old_quotes": stuck(step)}
                   for problem in worksheet["problems"] for step in problem["plan"]["steps"] if stuck(step)]
        notes = {method: stuck(note) for method, note in (worksheet.get("book_methods") or {}).items() if stuck(note)}
        stopped = self._updating(set_id)
        if stopped:
            self.dismiss_request(stopped["id"])
        pairs = {pair["old"]: pair for pair in passages.values()}.values()
        self._add_request({"kind": "update_set", "set": set_id, "title": worksheet["title"], "questions": changed, "notes": notes,
                           "versions": [{k: p[k] for k in ("old_name", "new_name", "new")} for p in pairs]})

    def replace_questions(self, args: dict) -> dict:
        """New questions for the ones whose source changed. Each keeps its place, and its old answer is cleared."""
        set_id = str(args.get("set") or "")
        worksheet = self.load_set(set_id)
        exam = self.load_progress(set_id).get("exam")
        if exam and not exam.get("submitted_at"):
            raise UserError("The student is taking this as an exam right now, so wait until it's submitted.")
        by_id, built, failed = {p["id"]: p for p in worksheet["problems"]}, [], []
        for index, wanted in enumerate(args.get("questions") or []):
            problem, question = by_id.get(wanted.get("problem")), wanted.get("question")
            old = next((s for s in problem["plan"]["steps"] if s["id"] == wanted.get("step")), None) if problem else None
            try:
                if old is None or not isinstance(question, dict) or problem["method"] not in (CONCEPT_METHOD, COURSE_METHOD) or not problem["sealed"]:
                    raise UserError("give the problem and step ids from the request, and the whole new question")
                field = "items" if problem["method"] == COURSE_METHOD else "questions"
                if field == "items":
                    question = {**question, "objective": old.get("objective_text") or question.get("objective")}
                spec = {"statement": problem["statement"], "method": problem["method"], field: [question]}
                if question.get("kind") == "calculation" and len(question.get("parts") or []) != 1:
                    raise UserError("only one part changed, so give it as a numeric question with a formula")
                _, specs, refused = self._cite_set({}, [spec], worksheet.get("references"))
                specs, lost = self._with_pictures(specs)
                refused += lost
                if refused:
                    raise UserError(refused[0]["reason"])
                step = self.build_problem(specs[0], "p1", {}, problem["origin"])["plan"]["steps"][0]
                built.append((problem, old, {**step, "id": old["id"], **{k: old[k] for k in ("section", "review_of") if k in old}}))
            except UserError as reason:
                failed.append({"index": index, "reason": str(reason)})
        notes, _, refused = self._cite_set(args.get("notes") or {}, [])
        failed += [*refused, *({"index": method, "reason": "this worksheet has no notes on that method"}
                               for method in notes if method not in (worksheet.get("book_methods") or {}))]
        if failed:
            return {"ok": False, "replaced": 0, "failed": failed}
        with self.lock:
            progress = self.load_progress(set_id)
            for problem, old, step in built:
                steps = problem["plan"]["steps"]
                steps[steps.index(old)] = step
                state = progress["problems"].get(problem["id"])
                if state:
                    state["steps"].pop(old["id"], None)
                problem["seal"] = seal(problem)
            for method, note in notes.items():
                worksheet["book_methods"][method] = {**worksheet["book_methods"][method], **note}
            for problem in worksheet["problems"]:
                problem.pop("sealed", None)
            write_json(self._set_path(set_id), worksheet)
            self.save_progress(set_id, progress)
        still = self.outdated(worksheet)
        if args.get("request_id") and not still:
            self.dismiss_request(args["request_id"])
        return {"ok": True, "replaced": len(built) + len(notes), "still_cites_the_old_version": [pair["old_name"] for pair in still]}

    # --- Indexing ------------------------------------------------------------

    def request_index(self, file_ids: list[str], sort: bool = False, everything: bool = False) -> dict:
        """Asks Claude to index these once, and with sort to file each one under a topic, area
        and type it chooses. Retrying replaces any stopped request for them."""
        entries = [self.library.get(file_id) for file_id in file_ids]
        ids = [entry["id"] for entry in entries]
        if not ids:
            return self.library_view()
        # A new version goes where its old one was, so it may be filed already.
        sort = (sort or everything) and any(class_label(entry) == UNSORTED_TOPIC for entry in entries)
        with self.lock:
            kept = []
            for request in self._load_requests():
                if request["form"].get("kind") == "index":
                    request["form"]["files"] = [f for f in request["form"]["files"] if f not in ids]
                    if not request["form"]["files"]:
                        continue
                kept.append(request)
            request = {"id": uuid.uuid4().hex[:12], "created_at": time.time(), "state": "waiting",
                       "form": {"kind": "index", "files": ids, **({"sort": True} if sort else {}), **({"everything": True} if everything else {})}}
            write_json(self._requests_path, [*kept, request])
        self._send_request(request)
        return self.library_view()

    def save_library_index(self, args: dict) -> dict:
        saved = self.library.save_index(args.get("file", ""), args.get("summary", ""), args.get("topics") or [], args.get("descriptions") or [],
                                         args.get("name") or "")
        if not saved["pictures_not_read_yet"]:
            self._finish_index(saved["file"])
        # A file still waiting under Unsorted joins when it's filed, so filing it finds it.
        joined = None if class_label(self.library.get(saved["file"])) == UNSORTED_TOPIC else self._join_original(saved["file"])
        return {**saved, **({"kept_as_original_pdf_of": joined} if joined else {})}

    def _join_original(self, file_id: str) -> str:
        """The name of the text copy a PDF now sits beside, if it has one."""
        copy = self.library.join(file_id)
        if copy:
            self.library_added({})
        return copy["name"] if copy else ""

    def join_originals(self) -> None:
        """For PDFs that arrived before this could tell. A problem with one must not stop the program."""
        try:
            if self.library.join_all():
                self.library_added({})
        except (LibraryError, OSError) as problem:
            print(f"worksheet: original PDFs weren't joined: {problem}", file=sys.stderr)

    def _finish_index(self, file_id: str) -> None:
        with self.lock:
            kept = []
            for request in self._load_requests():
                if request["form"].get("kind") == "index":
                    request["form"]["files"] = [f for f in request["form"]["files"] if f != file_id]
                    if not request["form"]["files"]:
                        continue
                kept.append(request)
            write_json(self._requests_path, kept)

    def delete_library_file(self, file_id: str) -> dict:
        self.library.delete(file_id)
        self._finish_index(file_id)
        return self.library_view()

    # --- Study guides and equation sheets -------------------------------------

    def create_doc(self, request: dict) -> dict:
        """Like create_set: all or nothing, and what's refused is reported, not hidden."""
        kind = request.get("kind")
        if kind not in DOC_KINDS:
            raise UserError(f"kind has to be one of: {', '.join(sorted(DOC_KINDS))}.")
        blocks = request.get("blocks") or []
        if not blocks:
            raise UserError("A document needs at least one block.")
        link = self._course_link(request, "doc")
        if kind == "study_guide":
            self._require_reference(blocks)
        book = request.get("textbook") or {}
        examples = [b for b in blocks if b.get("type") == "example" and b.get("method")]
        uncovered = self.uncovered(book, examples)
        if uncovered:
            raise UserError(
                "These haven't had the repertoire check yet, so their examples can't be verified: "
                + "; ".join(uncovered)
                + ". Call check_coverage, add any missing method with add_method, then record_coverage.")
        checked, refused = sources.check_blocks(blocks, sources.Checker(self.data, self.allow_local_sources))
        shown = []
        for index, block in enumerate(blocks):
            try:
                shown.append({**block, "picture": self._picture(block.get("picture"))} if block.get("type") == "picture" else block)
            except UserError as reason:
                refused.append({"index": index, "type": "picture", "reason": str(reason)})
        if refused:
            return {"ok": False, "created": False, "failed": refused}
        reply = self.call_worker("build", "doc_build", {
            "blocks": shown, "book_methods": request.get("book_methods") or {}, "repertoire": self.repertoire,
        }, DOC_BASE_SECONDS + EXAMPLE_SECONDS * len(examples))
        if reply["failed"]:
            return {"ok": False, "created": False, "failed": reply["failed"]}
        old = self._revision_target(request)
        doc_id = old["id"] if old else self._new_id(request.get("title") or kind, self._doc_path)
        built = [{**block, **checked[index]} for index, block in enumerate(reply["blocks"])]
        doc = {
            "id": doc_id, "kind": kind, "title": request.get("title") or "Untitled",
            "created_at": old["created_at"] if old else time.time(),
            "subject": str(request.get("subject") or ""), "textbook": book,
            "source": request.get("source") or "memory", "blocks": built,
            # The blocks as written, so read_doc can hand them back for a revision.
            "spec": {"blocks": blocks, "book_methods": request.get("book_methods") or {}},
        }
        if old:
            # A revision keeps its place: same id, course link and topic unless the new version names one.
            link = old.get("course")
            doc["revised_at"] = time.time()
            if not request.get("topic"):
                request = {**request, "topic": old.get("topic", ""), "area": request.get("area") or old.get("area", "")}
        topic_link = link if link and (not old or self.courses.exists(link["id"])) else None
        doc["topic"], doc["area"] = self._topic(request, topic_link, doc["subject"] or book.get("name", ""))
        if link:
            doc["course"] = link
        if old:
            self._keep_version(old)
        write_json(self._doc_path(doc_id), doc)
        if old:
            self._questions_to_whole_guide(doc_id)
        elif link:
            self.courses.link(link["id"], link["section"], link["role"], doc_id)
        if link and link.get("section") and self.courses.exists(link["id"]):
            self.courses.add_cited(link["id"], link["section"], built)
        if request.get("request_id"):
            self.dismiss_request(request["request_id"])
        made = [b for b in built if b["type"] == "example"]
        cited_list = [s for b in built for s in b["sources"]]
        return {"ok": True, "created": True, "doc": doc_id,
                "sources_confirmed": sum(s["status"] == sources.CONFIRMED for s in cited_list),
                "sources_not_auto_checked": [{"title": s["title"], "why": s["note"]} for s in cited_list if s["status"] != sources.CONFIRMED],
                "blocks_in_own_words": sum(b["own_words"] for b in built),
                "examples_verified": sum(bool(b["verified"]) for b in made),
                "examples_not_checked": sum(not b["verified"] for b in made),
                "plots": sum(b["type"] == "plot" for b in built), "diagrams": sum(b["type"] == "diagram" for b in built)}

    @staticmethod
    def _require_reference(blocks: list[dict]) -> None:
        """The quick reference panel is built from these, so a guide can't go without them."""
        kinds = {block.get("type") for block in blocks}
        if "definition" not in kinds:
            raise UserError("A study guide needs a definition block for each key concept, for its quick reference panel.")
        if "equation" in kinds and "nomenclature" not in kinds:
            raise UserError("A study guide with equations needs a nomenclature block listing their symbols, for its quick reference panel.")
        Engine._require_walkthroughs(blocks)

    @staticmethod
    def _require_walkthroughs(blocks: list[dict]) -> None:
        """A method's steps are shown applied, one at a time, to a problem in the same section."""
        sections: list[tuple[str, list[dict]]] = [("the start", [])]
        for block in blocks:
            if block.get("type") == "heading":
                sections.append((str(block.get("text") or "a heading"), []))
            else:
                sections[-1][1].append(block)
        for title, section in sections:
            has_steps = any(block.get("type") == "list" and any(STEP_ONE.match(str(item)) for item in block.get("items") or [])
                            for block in section)
            worked = any(block.get("type") == "example" and block.get("walkthrough") for block in section)
            if has_steps and not worked:
                raise UserError(f"The steps under \"{title}\" need a worked example that applies each of them in turn: "
                                "add an example with walkthrough: true to that section. See the make-doc skill.")

    def source_file(self, name: str) -> Path | None:
        """A saved source file by its hash name, which can't reach anything else."""
        if not re.fullmatch(r"[0-9a-f]{64}\.(pdf|png|jpg|jpeg)", name):
            return None
        path = self.data / "sources" / name
        return path if path.is_file() else None

    def load_doc(self, doc_id: str) -> dict:
        path = self._doc_path(doc_id)
        if not path.exists():
            raise UserError(f"There's no document called {doc_id}.")
        doc = read_json(path, None)
        doc.pop("spec", None)  # only read_doc needs it, and the page shouldn't download it
        revising = self._revision_request(doc_id)
        return {**doc, "outdated": self.outdated(doc), "revising": {"state": revising["state"], "reason": revising.get("reason", ""), "id": revising["id"]}
                if revising else None}

    # --- Revising a document ----------------------------------------------------

    def _revision_request(self, doc_id: str) -> dict | None:
        return next((r for r in self._load_requests() if r["form"].get("kind") == "revise_doc" and r["form"].get("doc") == doc_id), None)

    def _revision_target(self, request: dict) -> dict | None:
        """The document a create_doc replaces: the one its revise_doc request names."""
        form = next((r["form"] for r in self._load_requests() if r["id"] == request.get("request_id")), {})
        if form.get("kind") != "revise_doc":
            return None
        path = self._doc_path(form["doc"])
        if not path.exists():
            raise UserError("The document being revised was deleted, so there's nothing to replace. Dismiss the request.")
        return read_json(path, None)

    def _keep_version(self, doc: dict) -> None:
        """The version a revision replaces, in case the new one is worse."""
        folder = self.data / "doc_versions" / doc["id"]
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / f"{int(time.time() * 1000)}.json", doc)

    def _questions_to_whole_guide(self, doc_id: str) -> None:
        """Questions point at parts by position, which a revision moves, so they're kept on the whole guide."""
        path = self._questions_path(doc_id)
        if not path.exists():
            return
        questions = read_json(path, [])
        for entry in questions:
            entry["block"] = None
        write_json(path, questions)

    def revise_doc_request(self, body: dict) -> dict:
        """The Request changes button: what to change, and any references to use, go to Claude."""
        doc = self.load_doc(str(body.get("doc") or ""))
        changes = str(body.get("changes") or "").strip()
        if not changes:
            raise UserError("Say what you'd like changed.")
        if len(changes) > 4000:
            raise UserError("Keep the description under 4,000 characters.")
        if doc["revising"] and doc["revising"]["state"] == "waiting":
            raise UserError("Claude is already revising this. Wait for it to finish, or dismiss that request on the dashboard.")
        files = self._uploaded([*(body.get("files") or []), *(body.get("library_files") or [])])
        form = {"kind": "revise_doc", "doc": doc["id"], "doc_kind": doc["kind"], "title": doc["title"],
                "changes": changes, "files": files, "uploaded": [str(i) for i in body.get("files") or []]}
        request = {"id": uuid.uuid4().hex[:12], "created_at": time.time(), "form": form, "state": "waiting"}
        with self.lock:
            requests = [r for r in self._load_requests() if r["id"] != (doc["revising"] or {}).get("id")]
            write_json(self._requests_path, [*requests, request])
        self._send_request(request)
        return self.load_doc(doc["id"])

    def read_doc(self, doc_id: str) -> dict:
        """A document's blocks as create_doc takes them, for a revision. One saved before blocks were
        kept as written is rebuilt from what was saved, and each part that can't be says so."""
        doc = read_json(self._doc_path(doc_id), None) if self._doc_path(doc_id).exists() else None
        if doc is None:
            raise UserError(f"There's no document called {doc_id}.")
        spec = doc.get("spec")
        blocks = spec["blocks"] if spec else [self._block_as_written(block) for block in doc["blocks"]]
        return {"id": doc["id"], "kind": doc["kind"], "title": doc["title"], "subject": doc.get("subject", ""),
                "topic": doc.get("topic", ""), "area": doc.get("area", ""), "textbook": doc.get("textbook") or {},
                "source": doc.get("source", "memory"), "book_methods": (spec or {}).get("book_methods") or {},
                "blocks_as_written": bool(spec), "blocks": blocks}

    def _block_as_written(self, block: dict) -> dict:
        def source(saved: dict) -> dict:
            base = {"title": saved["title"], "quote": saved["quote"]}
            if saved.get("kind") == "web":
                return {**base, "url": saved["url"]}
            if saved.get("kind") == "library":
                return {**base, "library": saved["file_id"], "page": saved.get("page")}
            return {**base, "file": str(self.data / "sources" / saved["file_id"]), "page": saved.get("page")}

        kept = {k: v for k, v in block.items() if k not in ("sources", "own_words", "figure", "verified", "steps")}
        if block.get("sources"):
            kept["sources"] = [source(s) for s in block["sources"]]
        if block.get("own_words"):
            kept["own_words"] = True
        if block["type"] == "plot":
            figure = block.get("figure") or {}
            kept.update({k: figure[k] for k in ("title", "alt", "caption") if figure.get(k)})
            kept["missing"] = "Saved before plot formulas were kept: write its formula, range or matrix again from the title and caption, or leave it out."
        if block["type"] == "example":
            if block.get("verified"):
                kept["missing"] = "Saved before the method was kept: choose its method (and section and topic) again so it can be verified."
            else:
                kept["steps"] = [{"label": s.get("label", ""), "text": s.get("text", "")} for s in block.get("steps") or []]
        return kept

    # --- Questions on a study guide ------------------------------------------

    def _questions_path(self, doc_id: str) -> Path:
        self._doc_path(doc_id)
        return self.data / "doc_questions" / f"{doc_id}.json"

    def doc_questions(self, doc_id: str) -> dict:
        with self.lock:
            questions = read_json(self._questions_path(doc_id), [])
            for entry in questions:
                # The server restarted while Claude was answering, so no answer will come.
                if entry["state"] == "pending" and entry.get("ask") not in self.asks:
                    entry.update(state="failed", error="Claude didn't answer before the program restarted. Ask again.")
            return {"questions": questions}

    def ask_doc(self, doc_id: str, block, question: str) -> dict:
        question = question.strip()
        if not question:
            raise UserError("Type your question first.")
        if len(question) > 4000:
            raise UserError("That question is too long. Keep it under 4,000 characters.")
        with self.lock:
            doc = self.load_doc(doc_id)
            if doc["kind"] != "study_guide":
                raise UserError("Questions work on study guides.")
            if block is not None and (isinstance(block, bool) or not isinstance(block, int) or not 0 <= block < len(doc["blocks"])):
                raise UserError("That part of the guide isn't there anymore. Reload the page.")
            questions = self.doc_questions(doc_id)["questions"]
            earlier = [entry for entry in questions if entry["block"] == block and entry["state"] == "done"][-3:]
            entry = {"id": uuid.uuid4().hex, "block": block, "question": question, "state": "pending",
                     "answer": "", "error": "", "asked_at": time.time()}
            entry["ask"] = self._start_ask(prompts.doc_question(doc, block, question, earlier),
                                           {"kind": "doc_question", "doc": doc_id, "question": entry["id"]})
            questions.append(entry)
            self._questions_path(doc_id).parent.mkdir(exist_ok=True)
            write_json(self._questions_path(doc_id), questions)
            return {"ask": entry["ask"], "questions": questions}

    def delete_doc_question(self, doc_id: str, question_id: str) -> dict:
        with self.lock:
            questions = [entry for entry in self.doc_questions(doc_id)["questions"] if entry["id"] != question_id]
            if self._questions_path(doc_id).exists():
                write_json(self._questions_path(doc_id), questions)
            return {"questions": questions}

    def _finish_doc_question(self, meta: dict, text: str | None, error: str) -> None:
        questions = read_json(self._questions_path(meta["doc"]), [])
        for entry in questions:
            if entry["id"] == meta["question"]:
                if text:
                    entry.update(state="done", answer=text)
                else:
                    entry.update(state="failed", error=f"Claude couldn't be reached ({error}). Ask again.")
        write_json(self._questions_path(meta["doc"]), questions)

    # --- The home page and requests for new sets -----------------------------

    def home_view(self) -> dict:
        sets = []
        for path in (self.data / "sets").glob("*.json"):
            worksheet = self.load_set(path.stem)
            progress = self.load_progress(path.stem)
            problems = worksheet["problems"]
            tabs = [self._tab_view(number, problem, progress) for number, problem in enumerate(problems, 1)]
            skipped = sum(bool(tab.get("skipped")) for tab in tabs)
            saved = self._progress_path(path.stem)
            sets.append({
                "id": worksheet["id"], "title": worksheet["title"], "textbook": worksheet.get("textbook") or {},
                "topic": worksheet.get("topic") or (worksheet.get("textbook") or {}).get("name", ""),
                "area": worksheet.get("area", ""), "course": (worksheet.get("course") or {}).get("id", ""),
                "quiz": all(p["method"] == "course_items" for p in problems) and not worksheet.get("course"),
                "difficulty": worksheet.get("difficulty") or "textbook",
                "sections": list(dict.fromkeys(s for p in problems for s in split_sections(p.get("section")))),
                "problems": len(problems) - skipped, "skipped": skipped, "done": sum(tab["complete"] for tab in tabs),
                "created_at": worksheet.get("created_at") or path.stat().st_mtime,
                "last_opened": saved.stat().st_mtime if saved.exists() else None,
            })
        docs, replaced = [], self.library.replaced()
        for item in sets if replaced else []:
            item["outdated"] = bool(self.outdated(read_json(self._set_path(item["id"]), {}), replaced))
        for path in (self.data / "docs").glob("*.json"):
            doc = read_json(path, None)
            book = doc.get("textbook") or {}
            docs.append({"id": doc["id"], "outdated": bool(self.outdated(doc, replaced)), "kind": doc["kind"], "title": doc["title"], "subject": doc.get("subject", ""),
                         "topic": doc.get("topic") or doc.get("subject") or book.get("name", ""),
                         "area": doc.get("area", ""), "course": (doc.get("course") or {}).get("id", ""),
                         "sections": list(dict.fromkeys(s for entry in book.get("sections") or []
                                                        for s in split_sections(entry.get("section")))),
                         "textbook": book, "created_at": doc["created_at"]})
        courses = [{**self.courses.summary(c), "topic": c["title"], "area": c["intake"].get("area", "")} for c in self.courses.all()]
        files = self.library_view()["files"]
        for item in [*sets, *docs, *courses]:
            item["area"] = item["area"] or self.topics.area(item["topic"], files)
        shelves: dict[str, dict] = {}
        for file in files:
            shelf = shelves.setdefault(topic_key(file["class"]), {"topic": file["class"], "area": "", "files": 0})
            shelf["files"] += 1
        for shelf in shelves.values():
            shelf["area"] = self.topics.area(shelf["topic"], files)
        named = {key: {"topic": t["name"], "area": t["area"]} for key, t in self.topics.all().items()}
        return {"sets": sets, "docs": docs, "courses": courses, "requests": self._load_requests(),
                "topics": sorted(({**named.get(k, {}), **v} for k, v in shelves.items()), key=lambda t: t["topic"].lower()),
                "known_topics": sorted([*{t["topic"] for t in [*named.values(), *shelves.values()]}], key=str.lower),
                "areas": sorted({a for a in [*(t["area"] for t in named.values()), *(f["subject"] for f in files)] if a}, key=str.lower)}

    def delete_items(self, items: list[dict]) -> dict:
        """Sets and documents chosen on the dashboard. A course's own items go with the course,
        from its page, since its sections link to them; once the course is deleted they can go here."""
        with self.lock:
            found = []
            for item in items:
                kind, item_id = item.get("kind"), str(item.get("id") or "")
                if kind not in ("set", "doc"):
                    raise UserError("Only worksheets, quizzes and documents can be deleted here.")
                path = self._set_path(item_id) if kind == "set" else self._doc_path(item_id)
                if not path.exists():
                    continue
                saved = read_json(path, {})
                if self.courses.exists((saved.get("course") or {}).get("id", "")):
                    raise UserError(f"{saved.get('title') or item_id} belongs to a course. Delete it with the course, from the course's page.")
                found.append((kind, item_id, path))
            for kind, item_id, path in found:
                path.unlink()
                if kind == "set":
                    self._progress_path(item_id).unlink(missing_ok=True)
                else:
                    self._questions_path(item_id).unlink(missing_ok=True)
        return self.home_view()

    def _load_requests(self) -> list[dict]:
        return read_json(self._requests_path, [])

    @staticmethod
    def _clean_course_form(form: dict) -> dict:
        clean = {key: str(form.get(key) or "").strip()
                 for key in ("goal", "intention", "intention_details", "end_goal", "background", "time_per_week",
                             "materials", "library_class", "area")}
        if not clean["goal"]:
            raise UserError("Say what you want to learn. One sentence is enough.")
        if clean["intention"] and clean["intention"] not in INTENTIONS:
            raise UserError("Choose what you're learning it for from the list.")
        return {**clean, "kind": "course"}

    def library_set_topic(self, file_ids: list[str], topic: str, area: str = "", doc_type: str = "") -> dict:
        """Files the student uploaded with "let Claude decide" go under the topic Claude chose."""
        topic, area = str(topic or "").strip(), str(area or "").strip()
        if not topic or topic_key(topic) == topic_key(UNSORTED_TOPIC):
            raise UserError("Give the topic to file them under.")
        moved = []
        for file_id in file_ids or []:
            try:
                entry = self.library.get(str(file_id))
            except LibraryError as reason:
                raise UserError(str(reason))
            self.library.update(entry["id"], {"class_name": topic, "class_number": "", "subject": area or entry["subject"],
                                              "doc_type": str(doc_type or "").strip() or entry["doc_type"]})
            moved.append(entry["id"])
        self.topics.note(topic, area)
        replaced = [name for file_id in moved for name in self.library.settle(file_id)]
        joined = [name for name in map(self._join_original, moved) if name]
        if replaced:
            self.library_added({})
        return {"ok": True, "topic": topic, "files": moved, **({"replaced_older_versions": replaced} if replaced else {}),
                **({"kept_as_original_pdf_of": joined, "note": "Those PDFs sit beside their text copies now and need no index."} if joined else {})}

    def _uploaded(self, file_ids) -> list[dict]:
        """Files the student uploaded with the form. They're in the library already."""
        if not isinstance(file_ids, list):
            return []
        found = []
        for file_id in file_ids:
            try:
                entry = self.library.get(str(file_id))
            except LibraryError as reason:
                raise UserError(str(reason))
            if entry["id"] not in (f["id"] for f in found):
                found.append({"id": entry["id"], "name": entry["name"]})
        return found

    def _practice(self, body: dict) -> dict:
        place = {key: str(body.get(key) or "") for key in ("topic", "sort", "step", "kind")}
        review, mock = body.get("review") in (True, "1"), body.get("mock") in (True, "1")
        exam = str(body.get("exam") or "")
        found = stats.practice(self.data, str(body.get("class") or ""), **place, review=review, exam=exam, mock=mock)
        if not found and exam:
            raise UserError("Everything on this exam is ready, so there's nothing to catch up on.")
        if not found:
            raise UserError("Nothing here is due for review." if review else "There's nothing missed here to practice.")
        cited = found.pop("sources")
        owned = {s["file_id"] for s in cited if s.get("kind") == "library"}
        entry = next((e for e in self.library.all() if e["id"] in owned), None)
        if entry and found["form"]["kind"] == "quiz":
            # The first quiz kept to the student's own files, so this one does too.
            found["form"]["library_class"] = class_label(entry)
        found["about"]["pages"] = [] if entry else [s["url"] for s in cited if s.get("url")][:stats.PRACTICE_MISSES]
        return found

    def practice_view(self, body: dict) -> dict:
        """What the button would ask for, shown before it's sent."""
        found = self._practice(body)
        return {"title": found["title"], "targets": found["targets"], "steps": found["about"]["steps"],
                "review": found["about"]["review"], "exam": found["about"]["exam"], "mock": found["about"]["mock"], "kind": found["form"]["kind"], "count": found["form"]["count"], "most": MAX_REQUESTED_PROBLEMS}

    def save_exam(self, body: dict) -> dict:
        topics = body.get("topics")
        with self.lock:
            try:
                return stats.save_exam(self.data, str(body.get("class") or ""), body.get("name") or "", str(body.get("date") or ""),
                                       [str(t) for t in topics] if isinstance(topics, list) else [], str(body.get("id") or ""))
            except ValueError as problem:
                raise UserError(str(problem))

    def delete_exam(self, body: dict) -> dict:
        with self.lock:
            stats.delete_exam(self.data, str(body.get("id") or ""))
        return {"ok": True}

    def set_reviews(self, body: dict) -> dict:
        class_key, topic = str(body.get("class") or ""), str(body.get("topic") or "")
        if not class_key:
            raise UserError("Say which class.")
        with self.lock:
            stats.set_reviews(self.data, class_key, topic, bool(body.get("on")))
        return {"ok": True}

    def request_practice(self, body: dict) -> dict:
        """The Statistics page's Practice buttons. It becomes a request to Claude like the New form's."""
        found = self._practice(body)
        form = self._clean_form({**found["form"], "count": body.get("count") or found["form"]["count"]}, practice=True)
        return self._add_request({**form, "practice": found["about"]})

    def _clean_form(self, form: dict, practice: bool = False) -> dict:
        if form.get("kind") == "course":
            return Engine._clean_course_form(form)
        clean = {key: str(form.get(key) or "").strip()
                 for key in ("subject", "area", "book", "edition", "topics", "focus", "typed", "pages", "library_class")}
        kind = form.get("kind") or "worksheet"
        if kind not in FORM_KINDS:
            raise UserError("Choose a worksheet, a quiz, a study guide or an equation sheet.")
        files = self._uploaded(form.get("files"))
        types = self._types(kind, form)
        decide = bool(form.get("topic_decide"))
        if decide:
            clean["subject"] = ""
        # Claude picks the sections from the material, so a section counts as given.
        sections_decided = bool(form.get("topics_decide"))
        if sections_decided:
            if not (files or clean["library_class"] or clean["pages"] or clean["book"]):
                raise UserError("To let Claude choose the sections, upload files, choose library files or name a textbook.")
            clean["topics"] = ""
        covered = bool(clean["topics"]) or sections_decided
        if kind == "quiz" and not (covered or clean["pages"] or clean["library_class"] or files):
            raise UserError("Give the topics, upload your reference files or choose a library class for the quiz.")
        if kind not in ("worksheet", "quiz") and not (covered or files):
            raise UserError("Give the sections or topics it should cover, or upload the files it's from.")
        # Practice builds on problems the student already has, which may have come without a textbook.
        if kind == "worksheet" and "steps" in types and not practice and not clean["typed"] and not ((clean["book"] or files or clean["library_class"]) and covered):
            raise UserError("Give the textbook and the sections or topics, or type your own problems.")
        if kind == "worksheet" and "steps" not in types and not (covered or clean["library_class"] or files):
            raise UserError("Give the sections or topics, upload your reference files or choose library files.")
        difficulty = form.get("difficulty") or "textbook"
        if difficulty not in DIFFICULTIES:
            raise UserError(f"Difficulty must be one of: {', '.join(DIFFICULTIES)}.")
        try:
            count = 8 if form.get("count") in (None, "") else int(form["count"])
        except (TypeError, ValueError):
            raise UserError("The number of problems has to be a whole number.")
        if not 1 <= count <= MAX_REQUESTED_PROBLEMS:
            raise UserError(f"The number of problems has to be from 1 to {MAX_REQUESTED_PROBLEMS}.")
        try:
            grading = written.check_level(form.get("grading"))
        except ValueError as problem:
            raise UserError(str(problem))
        pages = [str(Path(line.strip()).expanduser()) for line in clean["pages"].splitlines() if line.strip()]
        for page in pages:
            if not Path(page).is_file():
                raise UserError(f"There's no file at {page}.")
            if kind == "quiz" and Path(page).suffix.lower() not in sources.FILE_TYPES:
                raise UserError(f"{Path(page).name} can't be quoted from here. Use a PDF or photo, or add it to your library first.")
        return {**clean, "kind": kind, "difficulty": difficulty, "count": count, "pages": pages, "files": files,
                "examples": bool(form.get("examples")), "figures": bool(form.get("figures")),
                **({"grading": grading} if grading else {}),
                **({"types": types} if types else {}), **({"topic_decide": True} if decide else {}),
                **({"topics_decide": True} if sections_decided else {})}

    @staticmethod
    def _types(kind: str, form: dict) -> list[str]:
        """Which kinds of questions to make. At least one, from what that kind of set can hold."""
        if kind not in ("worksheet", "quiz"):
            return []
        allowed = WORKSHEET_TYPES if kind == "worksheet" else ITEM_TYPES
        raw = form.get("types")
        if raw is None:
            style = form.get("style") or "mixed"
            if kind == "quiz" and style not in QUIZ_STYLES:
                raise UserError(f"Question style must be one of: {', '.join(QUIZ_STYLES)}.")
            raw = STYLE_TYPES[style] if kind == "quiz" else ["steps", "concept"]
        if not isinstance(raw, list) or any(t not in allowed for t in raw):
            raise UserError(f"Each kind of question has to be one of: {', '.join(allowed)}.")
        if not raw:
            raise UserError("Choose at least one kind of question.")
        return [t for t in allowed if t in raw]

    def _send_request(self, request: dict) -> None:
        self.emit({"event": "prompt", "id": request["id"], "text": prompts.new_set(request["form"], request["id"])})

    def request_set(self, form: dict) -> dict:
        return self._add_request(self._clean_form(form))

    def _add_request(self, form: dict) -> dict:
        request = {"id": uuid.uuid4().hex[:12], "created_at": time.time(), "form": form, "state": "waiting"}
        with self.lock:
            write_json(self._requests_path, [*self._load_requests(), request])
        self._send_request(request)
        return self.home_view()

    def _update_request(self, request_id: str, **changes) -> dict | None:
        with self.lock:
            requests = self._load_requests()
            found = next((r for r in requests if r["id"] == request_id), None)
            if found:
                found.update(changes)
                write_json(self._requests_path, requests)
            return found

    def retry_request(self, request_id: str) -> dict:
        request = self._update_request(request_id, state="waiting", reason="")
        if not request:
            raise UserError("That request is gone. Press New to make it again.")
        if request["form"].get("kind") == "next_section":
            self.courses.set_generating(request["form"]["course"], request["form"]["section"], request_id)
        self._send_request(request)
        return self.home_view()

    def request_failed(self, request_id: str, reason: str) -> None:
        self._update_request(request_id, state="failed", reason=reason)
        self._clear_course_request(request_id)

    def dismiss_request(self, request_id: str) -> dict:
        with self.lock:
            write_json(self._requests_path, [r for r in self._load_requests() if r["id"] != request_id])
        self._clear_course_request(request_id)
        return self.home_view()

    def _clear_course_request(self, request_id: str) -> None:
        # Course trouble must never stop the rest of the app.
        try:
            self.courses.clear_request(request_id)
        except Exception:
            pass

    def interrupt_requests(self) -> None:
        """A new server means the session that was working on these has ended."""
        with self.lock:
            requests = self._load_requests()
            for request in requests:
                if request["state"] == "waiting":
                    request.update(state="failed", reason="The Claude session closed before this finished.")
            if requests:
                write_json(self._requests_path, requests)

    # --- Courses (experimental) ----------------------------------------------

    def _course_link(self, request: dict, made: str) -> dict | None:
        """Checked before anything is built, so a refused link builds nothing."""
        course_id = request.get("course")
        if not course_id:
            return None
        role = request.get("course_role") or ("lesson" if made == "doc" else "check")
        if made == "doc" and (role != "lesson" or request.get("kind") != "study_guide"):
            raise UserError("A course document can only be a section's lesson, made as a study guide with course_role \"lesson\".")
        if made == "set" and role == "lesson":
            raise UserError("A lesson is a study guide, so make it with create_doc.")
        section = request.get("section") or None
        self.courses.check_link(course_id, section, role, bool(request.get("regenerate")))
        if made == "set":
            self._check_course_sections(course_id, section, role, request.get("problems") or [])
        return {"id": course_id, "section": section if role != "placement" else None, "role": role}

    def _check_course_sections(self, course_id: str, section: str | None, role: str, problems: list[dict]) -> None:
        if role == "placement":
            wanted = self.courses.get(course_id)["placement"]["sections"]
            stray = sorted({str(p.get("section")) for p in problems} - set(wanted))
            if stray:
                raise UserError(f"Each placement item's section has to be one the placement covers ({', '.join(wanted)}), "
                                f"not {', '.join(stray)}.")
            empty = [s for s in wanted if not any(p.get("section") == s for p in problems)]
            if empty:
                raise UserError(f"The placement check has nothing for {', '.join(empty)}.")
            return
        stray = sorted({str(p.get("section")) for p in problems if p.get("section") != section})
        if stray:
            raise UserError(f"Every problem in this set is for section {section}, so set each problem's section to "
                            f"{section}, not {', '.join(stray)}.")

    def _prompt_set(self, worksheet: dict) -> dict:
        """Adds what a tutor needs to know about the course, for a set that belongs to one."""
        link = worksheet.get("course")
        if not link:
            return worksheet
        try:
            course = self.courses.get(link["id"])
        except CourseError:
            return worksheet
        plan = course.get("plan") or {}
        presentation = plan.get("presentation") or {}
        return {**worksheet, "course_context": {
            "title": course["title"], "goal": course["intake"]["goal"], "background": course["intake"]["background"],
            "intention": INTENTIONS.get(course["intake"].get("intention"), ""),
            "intention_details": course["intake"].get("intention_details", ""), "end_goal": course["intake"].get("end_goal", ""),
            "style": presentation.get("style", ""), "notes": presentation.get("notes", "")}}

    def _course_label(self, link: dict) -> dict:
        """What a course set's page shows about the course, or just the ids if it's gone."""
        label = {"id": link["id"], "role": link["role"], "section": link.get("section"), "title": "", "section_title": ""}
        try:
            course = self.courses.get(link["id"])
            label["title"] = course["title"]
            if link.get("section"):
                label["section_title"] = self.courses.section(course, link["section"])["title"]
        except CourseError:
            pass
        return label

    def _course_progress(self, set_id: str) -> None:
        """Records a finished course check. Never lets a course problem break the worksheet."""
        try:
            worksheet = self.load_set(set_id)
            if not worksheet.get("course"):
                return
            owner = self.courses.owner_of_set(set_id)
            if owner is None or owner[2] == "practice":
                return
            course, section, role = owner
            progress = self.load_progress(set_id)
            exam = progress.get("exam")
            if role == "placement" and not exam:
                return  # Placement counts only as one exam, with no hints.
            when = (exam or {}).get("submitted_at") or 0.0
            # Old questions never hold up or change the result of the section the check is for.
            items = self._results(worksheet, progress, [p for p in worksheet["problems"] if not p.get("review")])
            old = [p for p in worksheet["problems"] if p.get("review")]
            reviewed = self._results(worksheet, progress, old) if old else None
            if reviewed:
                self.courses.record_review(course["id"], set_id, reviewed, time.time())
            if items is None:
                return
            if role == "placement":
                by_section: dict[str, list[dict]] = {}
                for item in items:
                    by_section.setdefault(item["section"], []).append(item)
                self.courses.record_placement(course["id"], by_section, when)
            else:
                self.courses.record_check(course["id"], section["id"], set_id, items, when)
        except Exception:
            traceback.print_exc(file=sys.stderr)

    def _results(self, worksheet: dict, progress: dict, problems: list[dict]) -> list[dict] | None:
        """How each question of these problems went, or None while any of them is still open."""
        part, exam = {**worksheet, "problems": problems}, progress.get("exam")
        if not exam:
            return self._practice_items(part, progress)
        if not exam.get("submitted_at") or exam["results"]["score"]["pending"]:
            return None
        return self._exam_items(part, progress, exam)

    def _review_problem(self, link: dict, built: list[dict]) -> dict | None:
        """A few questions from sections already done, added to a new section's check, since recalling
        something later is what makes it last. They're copies of questions from finished checks, so
        their keys are already verified. Missed ones come first, then those not seen for longest."""
        try:
            course = self.courses.get(link["id"])
            if self.courses.section(course, link["section"])["attempts"]:
                return None  # A retry is for what was missed, so it stays short.
            done = {s["id"] for s in self.courses.sections(course) if s["status"] in DONE} - {link["section"]}
            latest: dict[tuple, dict] = {}
            for section in self.courses.sections(course):
                for set_id in dict.fromkeys([*(a["set"] for a in section["attempts"]), section.get("check_set")]):
                    if not set_id or not self._set_path(set_id).exists():
                        continue
                    worksheet, progress = self.load_set(set_id), self.load_progress(set_id)
                    for problem in worksheet["problems"]:
                        if problem["method"] != COURSE_METHOD or not problem["sealed"]:
                            continue
                        for step, item in zip(problem["plan"]["steps"], self._results(worksheet, progress, [problem]) or []):
                            # A question asked again keeps its first identity, so it isn't taken for a new one.
                            origin = step.get("review_of") or [set_id, problem["id"], step["id"]]
                            found = {"step": step, "origin": origin, "section": item["section"], "right": counts(item),
                                     "at": worksheet["created_at"]}
                            if item["section"] in done and found["at"] >= latest.get(tuple(origin), found)["at"]:
                                latest[tuple(origin)] = found
            waiting, chosen = list(latest.values()), []
            wanted = min(REVIEW_ITEMS, max(1, round(sum(len(p["plan"]["steps"]) for p in built) / 3)))
            while waiting and len(chosen) < wanted:
                used = [c["section"] for c in chosen]
                best = min(waiting, key=lambda f: (f["right"], used.count(f["section"]), f["at"]))
                chosen.append(best)
                # One question for each objective, so the few there are cover more.
                waiting = [f for f in waiting if (f["section"], f["step"]["objective"]) != (best["section"], best["step"]["objective"])]
            if not chosen:
                return None
            steps = [{**f["step"], "id": f"q{n}", "section": f["section"], "review_of": f["origin"]} for n, f in enumerate(chosen, 1)]
            problem = {"id": f"p{len(built) + 1}", "statement": "\\text{Review: from earlier sections}", "ic": [], "method": COURSE_METHOD,
                       "topic": "Review", "section": link["section"], "context": "", "origin": "review", "review": True,
                       "plan": {"kind": "course", "method": COURSE_METHOD, "steps": steps,
                                "verified": {"concept": "These questions and their answers come from checks you finished earlier"}}}
            problem["seal"] = seal(problem)
            return problem
        except Exception:
            # The new check matters more than its extra questions.
            traceback.print_exc(file=sys.stderr)
            return None

    @staticmethod
    def _item(problem: dict, step: dict, **result) -> dict:
        return {"section": step.get("section") or problem.get("section", ""), "objective": step.get("objective") or step["type"],
                "judged_by_claude": bool(step["check"].get("concept")), **result}

    def _practice_items(self, worksheet: dict, progress: dict) -> list[dict] | None:
        """None until every step is resolved. A pre-filled step showed its answer, so it doesn't count."""
        items = []
        for problem in worksheet["problems"]:
            if self._is_skipped(progress, problem):
                items += [self._item(problem, step, correct=False, skipped=True) for step in problem["plan"]["steps"]]
                continue
            state = self._problem_state(progress, problem)
            statuses = self._status_list(problem, state, self._resolve_fade(progress, state))
            if "unresolved" in statuses:
                return None
            for step, status in zip(problem["plan"]["steps"], statuses):
                record = self._step_state(state, step)
                items.append(self._item(problem, step, correct=status == "correct", skipped=status in ("skipped", "not_needed"),
                                        hinted=1 <= record["hint_level"] <= 2,
                                        answer_shown=record["hint_level"] >= 3 or status == "prefilled",
                                        retried=record["attempts"] > 1,
                                        judged_by_claude=bool(step["check"].get("concept") or (record["own"] or {}).get("state") == "valid")))
        return items

    def _exam_items(self, worksheet: dict, progress: dict, exam: dict) -> list[dict]:
        results = exam["results"]["problems"]
        items = []
        for problem in worksheet["problems"]:
            rows = results.get(problem["id"])
            practiced = self._problem_state(progress, problem)
            for step in problem["plan"]["steps"]:
                row = (rows or {}).get(step["id"])
                # A question worked on before exam mode was turned on isn't a first try anymore.
                before = self._step_state(practiced, step)
                # A problem skipped before the exam still counts against the check.
                items.append(self._item(problem, step, correct=bool(row) and row["status"] == "correct", skipped=row is None,
                                        retried=before["attempts"] > (1 if before["correct"] else 0),
                                        hinted=1 <= before["hint_level"] <= 2, answer_shown=before["hint_level"] >= 3))
        return items

    def course_request(self, body: dict) -> dict:
        """A button on the course page. It becomes a request to Claude like the New form's."""
        kind = body.get("kind")
        if kind not in COURSE_ASK_KINDS:
            raise UserError("That isn't something the course page can ask for.")
        course = self.courses.get(body.get("course", ""))
        section_id = str(body.get("section") or "")
        if kind in ("next_section", "retry_check"):
            section = self.courses.section(course, section_id)
            if kind == "next_section" and section["status"] != "available":
                raise UserError("Only an available section with nothing made yet can be generated.")
            if kind == "retry_check" and not (section["check_set"] and section["status"] == "in_progress"):
                raise UserError("A retry check is for a section whose check you've taken but not passed yet.")
        form = {"kind": kind, "course": course["id"], "section": section_id, "note": str(body.get("note") or "").strip()[:500],
                "title": course["title"]}
        request = {"id": uuid.uuid4().hex[:12], "created_at": time.time(), "form": form, "state": "waiting"}
        if kind == "next_section":
            self.courses.set_generating(course["id"], section_id, request["id"])
        with self.lock:
            write_json(self._requests_path, [*self._load_requests(), request])
        self._send_request(request)
        return self.course_view(course["id"])

    def course_delete(self, course_id: str, remove_items: bool) -> dict:
        """Its documents and sets stay as ordinary items unless the student chose otherwise."""
        items = self.courses.delete(course_id)
        if remove_items:
            for item in items:
                if item["kind"] == "doc":
                    self._doc_path(item["id"]).unlink(missing_ok=True)
                else:
                    self._set_path(item["id"]).unlink(missing_ok=True)
                    self._progress_path(item["id"]).unlink(missing_ok=True)
        return self.courses_view()

    def _course_requests(self, course_id: str | None = None) -> list[dict]:
        kinds = COURSE_ASK_KINDS | {"course"}
        return [r for r in self._load_requests() if r["form"].get("kind") in kinds
                and (course_id is None or r["form"].get("course") == course_id)]

    def courses_view(self) -> dict:
        return {"courses": [self.courses.summary(c) for c in self.courses.all()], "requests": self._course_requests()}

    def course_view(self, course_id: str) -> dict:
        """The course with the titles and progress of what's linked, so the page needs one call."""
        course = self.courses.get(course_id)
        linked: dict[str, dict] = {}
        for section in self.courses.sections(course):
            self._mark_gone(section)
            # Only a section Claude has mapped has gaps to show: a lesson's own sources don't name objectives.
            section["gaps"] = source_map.gaps(section) if any(s["from"] == "map" for s in section.get("sources") or []) else []
            if section.get("lesson_doc") and self._doc_path(section["lesson_doc"]).exists():
                linked[section["lesson_doc"]] = {"title": read_json(self._doc_path(section["lesson_doc"]), {}).get("title", "")}
            for set_id in [section.get("check_set"), *section.get("practice_sets", [])]:
                if set_id and self._set_path(set_id).exists():
                    linked[set_id] = self._set_summary(set_id)
        placement = (course.get("placement") or {}).get("set")
        if placement and self._set_path(placement).exists():
            linked[placement] = self._set_summary(placement)
        return {"course": course, "outdated": self.outdated(course), "linked": linked, "requests": self._course_requests(course_id)}

    def _set_summary(self, set_id: str) -> dict:
        worksheet = self.load_set(set_id)
        progress = self.load_progress(set_id)
        tabs = [self._tab_view(n, p, progress) for n, p in enumerate(worksheet["problems"], 1)]
        return {"title": worksheet["title"], "done": sum(t["done"] for t in tabs), "total": sum(t["total"] for t in tabs)}

    def course_create(self, args: dict) -> dict:
        form = next((r["form"] for r in self._load_requests() if r["id"] == args.get("request_id")), {})
        course = self.courses.create({**args, "area": args.get("area") or form.get("area") or ""})
        self.topics.note(course["title"], course["intake"].get("area", ""))
        if args.get("request_id"):
            self.dismiss_request(args["request_id"])
        return {"ok": True, "course": course["id"], "title": course["title"], "phase": course["phase"],
                "next": "Research the topic, then save it with course_save_research. See the make-course skill."}

    def course_save_research(self, args: dict) -> dict:
        """Research is the course's footing, so every source must check out and there must be at least one."""
        raw = args.get("sources") or []
        if not isinstance(raw, list) or not raw:
            raise UserError("Research needs at least one source you opened in this session.")
        checker = sources.Checker(self.data, self.allow_local_sources)
        checker.prefetch([s for s in raw if isinstance(s, dict)])
        checked, failed = [], []
        for index, source in enumerate(raw):
            try:
                checked.append(checker.check(source))
            except sources.Refused as reason:
                failed.append({"index": index, "title": (source or {}).get("title", ""), "reason": str(reason)})
        if failed:
            return {"ok": False, "saved": False, "failed": failed}
        course = self.courses.save_research(args.get("course", ""), args.get("summary", ""), checked)
        return {"ok": True, "saved": True, "course": course["id"], "phase": course["phase"],
                "sources_confirmed": sum(s["status"] == sources.CONFIRMED for s in checked),
                "sources_not_auto_checked": [{"title": s["title"], "why": s["note"]} for s in checked
                                             if s["status"] != sources.CONFIRMED]}

    def course_save_plan(self, args: dict) -> dict:
        course = self.courses.save_plan(args.get("course", ""), args.get("plan") or {}, args.get("change", ""))
        if args.get("request_id"):
            self.dismiss_request(args["request_id"])
        return {"ok": True, "course": course["id"], "phase": course["phase"], "plan": course["plan"]}

    def course_save_syllabus(self, args: dict) -> dict:
        course = self.courses.save_syllabus(args.get("course", ""), args.get("chapters") or [],
                                            bool(args.get("partial")), args.get("change", ""))
        if args.get("request_id"):
            self.dismiss_request(args["request_id"])
        return {"ok": True, "course": course["id"], "phase": course["phase"],
                "sections": [{"id": s["id"], "status": s["status"]} for s in self.courses.sections(course)]}

    def course_overview(self, course_id: str) -> dict:
        if not course_id:
            return {"courses": [self.courses.summary(c) for c in self.courses.all()]}
        return self.courses.overview(course_id)

    def course_save_sources(self, args: dict) -> dict:
        """The good entries are kept even if others fail, since a chapter's map is long and a fixed
        one just joins the rest."""
        course = self.courses.get(args.get("course", ""))
        raw = [{**s, "section": str(s.get("section") or "")} for s in args.get("sections") or [] if isinstance(s, dict)]
        if not raw:
            raise UserError("Give the sections to save sources for.")
        objectives = {s["section"]: self.courses.section(course, s["section"])["objectives"] for s in raw}
        checker = sources.Checker(self.data, self.allow_local_sources)
        checker.prefetch([s for part in raw for s in part.get("sources") or [] if isinstance(s, dict)])
        found: dict[str, list[dict]] = {}
        failed = []
        for part in raw:
            for index, source in enumerate(part.get("sources") or []):
                try:
                    if not isinstance(source, dict):
                        raise sources.Refused("it has to be a source with a title and a quote")
                    checked = checker.check(source)
                    pages = self.library.get(checked["file_id"])["pages"] if checked["kind"] == "library" else None
                    mapped = source_map.entry(source, checked, objectives[part["section"]], pages)
                    found.setdefault(part["section"], []).append(mapped)
                except (sources.Refused, source_map.MapError) as reason:
                    title = str(source.get("title") or "") if isinstance(source, dict) else ""
                    failed.append({"section": part["section"], "index": index, "title": title, "reason": str(reason)})
        if found:
            # A section is only started over once something good can take the old list's place.
            course = self.courses.save_sources(course["id"], found, {s["section"] for s in raw if s.get("replace")})
        mapped = {s["id"]: s for s in self.courses.sections(course)}
        kept = [s for entries in found.values() for s in entries]
        return {"ok": not failed, "saved": len(kept), "failed": failed,
                "objectives_without_a_source": {i: left for i in objectives if (left := source_map.gaps(self._mark_gone(mapped[i])))},
                "sources_not_auto_checked": [{"title": s["title"], "why": s["note"]} for s in kept
                                             if s["status"] != sources.CONFIRMED]}

    def _mark_gone(self, section: dict) -> dict:
        """A library file can be deleted after it was mapped, and then it can't be read or cited."""
        here: dict[str, bool] = {}
        for source in section.get("sources") or []:
            if source["kind"] == "library":
                file_id = source["file_id"]
                if file_id not in here:
                    try:
                        here[file_id] = bool(self.library.get(file_id))
                    except LibraryError:
                        here[file_id] = False
                source["gone"] = not here[file_id]
        return section

    def course_section(self, course_id: str, section_id: str) -> dict:
        view = self.courses.section_view(course_id, section_id)
        section = self._mark_gone(self.courses.section(self.courses.get(course_id), section_id))
        kept = str(self.data / "sources")
        return {**view, "sources": [source_map.to_cite(s, kept) for s in section.get("sources") or []],
                "objectives_without_a_source": source_map.gaps(section)}

    def course_placement(self, course_id: str, section_ids: list[str]) -> dict:
        course = self.courses.choose_placement(course_id, section_ids)
        return {"ok": True, "course": course["id"], "sections": course["placement"]["sections"],
                "next": "Build the placement check with create_set, passing course and course_role \"placement\", "
                        "with each item tagged with its section. See the make-course skill."}

    # --- Repertoire coverage -------------------------------------------------

    def list_methods(self) -> dict:
        return self.call_worker("build", "list_methods", {"repertoire": self.repertoire}, 60)

    def add_method(self, file_name: str) -> dict:
        return self.call_worker("build", "add_method", {"file": file_name, "repertoire": self.repertoire}, 500)

    def check_coverage(self, book: dict, sections: list[dict]) -> dict:
        coverage = read_json(self._coverage_path, {})
        report = []
        for item in sections:
            entry = coverage.get(book_key(book.get("name", ""), book.get("edition", ""), item["section"]))
            report.append({"section": item["section"], "topic": item.get("topic"), "recorded": entry})
        return {"sections": report, **self.list_methods(), "repertoire_folder": self.repertoire,
                "method_examples": str(Path(__file__).with_name("methods.py"))}

    def record_coverage(self, book: dict, entries: list[dict]) -> dict:
        known = {m["id"] for m in self.list_methods()["methods"]}
        unknown = sorted({m for e in entries for m in e.get("methods", [])} - known)
        if unknown:
            raise UserError(f"Not in the repertoire yet: {', '.join(unknown)}. Add them with add_method first.")
        for entry in entries:
            if not entry.get("methods"):
                raise UserError(f"Section {entry.get('section')} has no methods. Add what it needs first.")
            if not entry.get("rationale"):
                raise UserError(f"Section {entry.get('section')} needs a rationale saying why these methods fit it.")
        coverage = read_json(self._coverage_path, {})
        for entry in entries:
            coverage[book_key(book.get("name", ""), book.get("edition", ""), entry["section"])] = {
                "book": book.get("name"), "edition": book.get("edition"), "section": entry["section"],
                "topic": entry.get("topic"), "methods": entry["methods"], "rationale": entry["rationale"],
                "recorded_at": time.time(),
            }
        write_json(self._coverage_path, coverage)
        return {"ok": True, "recorded": [e["section"] for e in entries]}

    def uncovered(self, book: dict, problems: list[dict]) -> list[str]:
        coverage = read_json(self._coverage_path, {})
        missing = []
        for problem in problems:
            if problem.get("method") in (CONCEPT_METHOD, COURSE_METHOD):
                continue
            section = problem.get("section")
            if not section:
                missing.append(f"{problem.get('statement')} has no section")
                continue
            entry = coverage.get(book_key(book.get("name", ""), book.get("edition", ""), section))
            if entry is None:
                missing.append(f"section {section}")
            elif problem.get("method") not in entry["methods"]:
                missing.append(f"method {problem.get('method')} for section {section}")
        return sorted(set(missing))

    # --- Error log -----------------------------------------------------------

    def _log_event(self, step_type: str, kind: str, context: dict | None = None) -> None:
        with self.lock:
            log = read_json(self._log_path, {"step_types": {}})
            entry = log["step_types"].setdefault(step_type, {
                "attempts": 0, "first_try_misses": 0, "wrong_submissions": 0,
                "hints_used": {"1": 0, "2": 0, "3": 0}, "last_missed": None, "examples": [],
            })
            if kind == "first_attempt":
                entry["attempts"] += 1
            elif kind == "first_miss":
                entry["attempts"] += 1
                entry["first_try_misses"] += 1
                entry["wrong_submissions"] += 1
                entry["last_missed"] = time.time()
                entry["examples"] = (entry["examples"] + [context])[-EXAMPLES_KEPT:]
            elif kind == "wrong":
                entry["wrong_submissions"] += 1
                entry["last_missed"] = time.time()
            elif kind.startswith("hint"):
                entry["hints_used"][kind[-1]] += 1
            write_json(self._log_path, log)

    @staticmethod
    def _log_type(worksheet: dict, step: dict) -> str:
        link = worksheet.get("course")
        if not link:
            return step["type"]
        return f"{COURSE_LOG_PREFIX}{link['id']}:{step.get('objective') or step['type']}"

    def _miss_rate(self, entry: dict | None) -> float:
        """Smoothed so a single miss doesn't dominate and an unseen type stays neutral."""
        if not entry:
            return 1 / NEUTRAL_RATE_ATTEMPTS
        return (entry["first_try_misses"] + 1) / (entry["attempts"] + NEUTRAL_RATE_ATTEMPTS)

    def study_plan(self, methods: list[str], count: int) -> dict:
        log = read_json(self._log_path, {"step_types": {}})
        catalogue = {m["id"]: m for m in self.list_methods()["methods"]}
        unknown = [m for m in methods if m not in catalogue]
        if unknown:
            raise UserError(f"Not in the repertoire yet: {', '.join(unknown)}.")
        rates = {step_type: self._miss_rate(entry) for step_type, entry in log["step_types"].items()}
        weights = {}
        for method in methods:
            types = catalogue[method]["step_types"]
            weights[method] = max(rates.get(t, 1 / NEUTRAL_RATE_ATTEMPTS) for t in types)
        total = sum(weights.values()) or 1
        ideal = {m: count * w / total for m, w in weights.items()}
        allocation = {m: math.floor(v) for m, v in ideal.items()}
        leftovers = sorted(methods, key=lambda m: ideal[m] - allocation[m], reverse=True)
        for method in leftovers[: count - sum(allocation.values())]:
            allocation[method] += 1
        # Every topic in the set stays represented when there is room for it.
        if count >= len(methods):
            for method in methods:
                if allocation[method] == 0:
                    donor = max(allocation, key=allocation.get)
                    allocation[donor] -= 1
                    allocation[method] = 1
        weak = sorted(
            ({"step_type": t, "miss_rate": round(rates[t], 3),
              "attempts": e["attempts"], "first_try_misses": e["first_try_misses"]}
             for t, e in log["step_types"].items() if e["first_try_misses"] and not t.startswith(COURSE_LOG_PREFIX)),
            key=lambda row: -row["miss_rate"])
        return {"allocation": allocation, "weak_spots": weak[:8]}

    def error_log(self) -> dict:
        """The worksheet error log. Course misses live in their course's results instead."""
        log = read_json(self._log_path, {"step_types": {}})
        return {**log, "step_types": {t: e for t, e in log["step_types"].items() if not t.startswith(COURSE_LOG_PREFIX)}}

    # --- Practice ------------------------------------------------------------

    @staticmethod
    def _problem_state(progress: dict, problem: dict) -> dict:
        state = progress["problems"].setdefault(problem["id"], {"fade": None, "rename": {}, "steps": {}})
        return state

    @staticmethod
    def _step_state(state: dict, step: dict) -> dict:
        return state["steps"].setdefault(step["id"], {
            "correct": False, "attempts": 0, "wrong": 0, "draft": "", "message": "", "status": "",
            "confidence": "", "readback": "", "diagnosis": "", "hint_level": 0, "explanations": [],
            "own": None, "last_wrong": "", "skipped": False,
        })

    @staticmethod
    def _prefill_count(steps: list[dict], fade: float) -> int:
        return math.floor(len(steps) * max(0, min(100, fade)) / 100)

    def _resolve_fade(self, progress: dict, state: dict) -> float:
        return state["fade"] if state["fade"] is not None else progress.get("fade", 0)

    @staticmethod
    def _answer_step_ids(problem: dict) -> set[str]:
        """The steps that make up the final answer, or none if the problem has no separate answer."""
        steps = problem["plan"]["steps"]
        ids = {s["id"] for s in steps if s["type"] in ANSWER_TYPES}
        if any(s["type"] == "apply_initial_condition" for s in steps):
            # With initial conditions, the general solution is only a step on the way.
            ids -= {s["id"] for s in steps if s["type"] in ("general_solution", "system_general_solution")}
        return ids if len(ids) < len(steps) else set()

    def _status_list(self, problem: dict, state: dict, fade: float) -> list[str]:
        """correct, skipped, not_needed, prefilled, or unresolved for each step, in order.
        In final-answer mode, a step that isn't part of the answer is not_needed."""
        steps = problem["plan"]["steps"]
        prefilled = self._prefill_count(steps, fade)
        answers = self._answer_step_ids(problem) if state.get("final_only") else set()
        out = []
        for index, step in enumerate(steps):
            record = self._step_state(state, step)
            if record["correct"]:
                out.append("correct")
            elif record.get("skipped"):
                out.append("skipped")
            elif answers and step["id"] not in answers:
                out.append("not_needed")
            elif index < prefilled:
                out.append("prefilled")
            else:
                out.append("unresolved")
        return out

    def _find(self, worksheet: dict, problem_id: str, step_id: str | None = None):
        problem = next((p for p in worksheet["problems"] if p["id"] == problem_id), None)
        if problem is None:
            raise UserError("That problem isn't in this set.")
        if not problem["sealed"]:
            raise UserError("This problem's verified answer key has been changed on disk, so it won't be graded.")
        if step_id is None:
            return problem, None
        step = next((s for s in problem["plan"]["steps"] if s["id"] == step_id), None)
        if step is None:
            raise UserError("That step isn't in this problem.")
        return problem, step

    def _open_step(self, problem: dict, state: dict, fade: float) -> dict | None:
        statuses = self._status_list(problem, state, fade)
        for step, status in zip(problem["plan"]["steps"], statuses):
            if status == "unresolved":
                return step
        return None

    def submit(self, set_id: str, problem_id: str, step_id: str, latex: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, step = self._find(worksheet, problem_id, step_id)
            state = self._problem_state(progress, problem)
            fade = self._resolve_fade(progress, state)
            current = self._open_step(problem, state, fade)
            if current is None or current["id"] != step_id:
                raise UserError("That step isn't the one open right now.")
            record = self._step_state(state, step)
            rename = dict(state.get("rename") or {})
        graded = self.call_worker("grade", "grade", {
            "check": step["check"], "latex": latex, "rename": rename, "answer": step["answer"],
        }, 30)
        with self.lock:
            progress = self.load_progress(set_id)
            state = self._problem_state(progress, problem)
            record = self._step_state(state, step)
            record["draft"] = latex
            record["status"] = graded["status"]
            record["message"] = graded["message"]
            record["readback"] = graded.get("readback", "")
            if graded["status"] == "correct":
                if record["attempts"] == 0:
                    self._log_event(self._log_type(worksheet, step), "first_attempt")
                record["correct"] = True
                record["confidence"] = graded.get("confidence", "")
                record["attempts"] += 1
                self.history.add(set_id, problem_id, step_id, True, record["attempts"])
                state.setdefault("rename", {}).update(graded.get("rename") or {})
            elif graded["status"] == "incorrect":
                if record["attempts"] == 0:
                    self._log_event(self._log_type(worksheet, step), "first_miss", {
                        "set": set_id, "problem": problem_id, "step": step_id,
                        "answer": latex, "at": time.time(),
                    })
                else:
                    self._log_event(self._log_type(worksheet, step), "wrong")
                record["attempts"] += 1
                self.history.add(set_id, problem_id, step_id, False, record["attempts"])
                record["wrong"] += 1
                record["last_wrong"] = latex
                record["diagnosis"] = graded.get("diagnosis", "")
            self.save_progress(set_id, progress)
        self._course_progress(set_id)
        return self.view(set_id, problem_id)

    def draft(self, set_id: str, problem_id: str, step_id: str, latex: str) -> None:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            problem, step = self._find(worksheet, problem_id, step_id)
            exam = progress.get("exam")
            if exam and not exam.get("submitted_at"):
                exam["answers"].setdefault(problem_id, {}).setdefault(step_id, {})["latex"] = latex
            else:
                state = self._problem_state(progress, problem)
                record = self._step_state(state, step)
                if not record["correct"]:
                    record["draft"] = latex
            self.save_progress(set_id, progress)

    def hint(self, set_id: str, problem_id: str, step_id: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, step = self._find(worksheet, problem_id, step_id)
            state = self._problem_state(progress, problem)
            record = self._step_state(state, step)
            if record["hint_level"] < 3:
                record["hint_level"] += 1
                self._log_event(self._log_type(worksheet, step), f"hint{record['hint_level']}")
            self.save_progress(set_id, progress)
        return self.view(set_id, problem_id)

    def set_fade(self, set_id: str, problem_id: str, fade: float) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, _ = self._find(worksheet, problem_id)
            state = self._problem_state(progress, problem)
            state["fade"] = max(0, min(100, float(fade)))
            progress["fade"] = state["fade"]
            self.save_progress(set_id, progress)
        return self.view(set_id, problem_id)

    # --- Skipping. Nothing here touches the error log, since a skip isn't a miss. ---

    def skip_step(self, set_id: str, problem_id: str, step_id: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, step = self._find(worksheet, problem_id, step_id)
            state = self._problem_state(progress, problem)
            current = self._open_step(problem, state, self._resolve_fade(progress, state))
            if current is None or current["id"] != step_id:
                raise UserError("That step isn't the one open right now.")
            self._step_state(state, step)["skipped"] = True
            self.save_progress(set_id, progress)
        self._course_progress(set_id)
        return self.view(set_id, problem_id)

    def set_final_only(self, set_id: str, problem_id: str, on: bool) -> dict:
        """Answer only the final answer, or go step by step. Work already done is kept either way."""
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, _ = self._find(worksheet, problem_id)
            if on and not self._answer_step_ids(problem):
                raise UserError("This problem has no separate final answer, so it's answered step by step.")
            self._problem_state(progress, problem)["final_only"] = bool(on)
            self.save_progress(set_id, progress)
        self._course_progress(set_id)
        return self.view(set_id, problem_id)

    def unskip_step(self, set_id: str, problem_id: str, step_id: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, step = self._find(worksheet, problem_id, step_id)
            self._step_state(self._problem_state(progress, problem), step)["skipped"] = False
            self.save_progress(set_id, progress)
        return self.view(set_id, problem_id)

    def _is_skipped(self, progress: dict, problem: dict) -> bool:
        return bool(progress["problems"].get(problem["id"], {}).get("skipped"))

    def skip_problem(self, set_id: str, problem_id: str) -> dict:
        """Moves on to the next problem still in play, since that's what a skip is for."""
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, _ = self._find(worksheet, problem_id)
            self._problem_state(progress, problem)["skipped"] = True
            problems = worksheet["problems"]
            after = problems[problems.index(problem) + 1:] + problems
            following = next((p for p in after if not self._is_skipped(progress, p)), problem)
            progress["active"] = following["id"]
            self.save_progress(set_id, progress)
        self._course_progress(set_id)
        return self.view(set_id, following["id"])

    def unskip_problem(self, set_id: str, problem_id: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, _ = self._find(worksheet, problem_id)
            self._problem_state(progress, problem)["skipped"] = False
            self.save_progress(set_id, progress)
        return self.view(set_id, problem_id)

    def set_active(self, set_id: str, problem_id: str) -> dict:
        with self.lock:
            progress = self.load_progress(set_id)
            progress["active"] = problem_id
            self.save_progress(set_id, progress)
        return self.view(set_id, problem_id)

    @staticmethod
    def _refuse_during_exam(progress: dict) -> None:
        exam = progress.get("exam")
        if exam and not exam.get("submitted_at"):
            raise UserError("That isn't available during an exam.")

    # --- Asking Claude -------------------------------------------------------

    def _start_ask(self, request: dict, meta: dict) -> str:
        ask_id = uuid.uuid4().hex
        self.asks[ask_id] = {"state": "pending", "meta": meta, "started": time.time()}
        self.emit({"event": "ask", "id": ask_id, **request})
        return ask_id

    def explain(self, set_id: str, problem_id: str, step_id: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, step = self._find(worksheet, problem_id, step_id)
            record = self._step_state(self._problem_state(progress, problem), step)
            answer = record["last_wrong"]
            if not answer:
                raise UserError("Explain why works after a wrong answer.")
            for earlier in record["explanations"]:
                if earlier["answer"] == answer:
                    return {"ask": None, "view": self.view(set_id, problem_id)}
            pending = self._explaining(set_id, problem_id, step_id, answer)
            if pending:
                return {"ask": pending, "view": self.view(set_id, problem_id)}
            request = prompts.explain(self._prompt_set(worksheet), problem, step, answer, record["readback"], record["diagnosis"])
            ask_id = self._start_ask(request, {
                "kind": "explain", "set": set_id, "problem": problem_id, "step": step_id, "answer": answer,
                "fallback": record["diagnosis"],
            })
        return {"ask": ask_id, "view": self.view(set_id, problem_id)}

    def _explaining(self, set_id: str, problem_id: str, step_id: str, answer: str) -> str | None:
        """The ask still working on this answer, so the page can show it and a second click can't repeat it."""
        for ask_id, ask in list(self.asks.items()):
            meta = ask["meta"]
            if (ask["state"] == "pending" and meta.get("kind") == "explain" and meta.get("set") == set_id
                    and meta.get("problem") == problem_id and meta.get("step") == step_id and meta.get("answer") == answer):
                return ask_id
        return None

    def walkthrough(self, set_id: str, problem_id: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, _ = self._find(worksheet, problem_id)
            state = self._problem_state(progress, problem)
            if state.get("walkthrough"):
                return {"ask": None, "view": self.view(set_id, problem_id)}
            request = prompts.walkthrough(self._prompt_set(worksheet), problem, problem["plan"]["steps"])
            ask_id = self._start_ask(request, {"kind": "walkthrough", "set": set_id, "problem": problem_id})
        return {"ask": ask_id, "view": self.view(set_id, problem_id)}

    def own_method(self, set_id: str, problem_id: str, step_id: str, work: str, result: str) -> dict:
        if not work.strip():
            raise UserError("Write out your method first.")
        cas = {"status": "", "message": ""}
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            problem, step = self._find(worksheet, problem_id, step_id)
            state = self._problem_state(progress, problem)
            rename = dict(state.get("rename") or {})
        if result.strip():
            cas = self.call_worker("grade", "grade", {
                "check": step["check"], "latex": result, "rename": rename, "answer": step["answer"],
            }, 30)
        with self.lock:
            progress = self.load_progress(set_id)
            state = self._problem_state(progress, problem)
            record = self._step_state(state, step)
            before = record["own"] or {}
            # One question is enough. The next answer gets a grade either way.
            asked = before.get("reason", "") if before.get("state") == "unclear" else ""
            level = self._strictness(worksheet, progress, step)
            record["own"] = {"work": work, "result": result, "state": "pending", "reason": "",
                             "cas": cas["status"]}
            self.save_progress(set_id, progress)
            request = prompts.judge(self._prompt_set(worksheet), problem, step, work, result, _cas_note(cas), level, bool(asked), asked)
            ask_id = self._start_ask(request, {
                "kind": "own_method", "set": set_id, "problem": problem_id, "step": step_id,
                "cas": cas["status"], "rename": cas.get("rename") or {},
                "confidence": _judged_by(step), "level": level, "final": bool(asked), "work": work,
            })
        return {"ask": ask_id, "view": self.view(set_id, problem_id)}

    def ask_status(self, ask_id: str) -> dict:
        with self.lock:  # ask_result changes asks under the same lock
            ask = self.asks.get(ask_id)
            if ask is None:
                return {"state": "gone"}
            if ask["state"] == "pending" and time.time() - ask["started"] > 150:
                self.ask_result(ask_id, None, "Claude didn't answer in time.")
            return {"state": ask["state"]}

    def ask_result(self, ask_id: str, text: str | None, error: str = "") -> None:
        with self.lock:
            ask = self.asks.get(ask_id)
            if ask is None or ask["state"] != "pending":
                return
            ask["state"] = "done"
            meta = ask["meta"]
            handler = {"explain": self._finish_explain, "walkthrough": self._finish_walkthrough,
                       "own_method": self._finish_own_method, "doc_question": self._finish_doc_question}[meta["kind"]]
            handler(meta, text, error)

    def _finish_explain(self, meta: dict, text: str | None, error: str) -> None:
        worksheet = self.load_set(meta["set"])
        progress = self.load_progress(meta["set"])
        problem, step = self._find(worksheet, meta["problem"], meta["step"])
        record = self._step_state(self._problem_state(progress, problem), step)
        body = text or (f"Claude couldn't be reached ({error}). What SymPy found: {meta['fallback']}"
                        if meta["fallback"] else f"Claude couldn't be reached ({error}).")
        record["explanations"].append({"answer": meta["answer"], "text": body, "from": "claude" if text else "sympy"})
        self.save_progress(meta["set"], progress)

    def _finish_walkthrough(self, meta: dict, text: str | None, error: str) -> None:
        worksheet = self.load_set(meta["set"])
        progress = self.load_progress(meta["set"])
        problem, _ = self._find(worksheet, meta["problem"])
        state = self._problem_state(progress, problem)
        if text:
            state["walkthrough"] = text
        else:
            state["walkthrough_error"] = f"Claude couldn't be reached ({error})."
        self.save_progress(meta["set"], progress)

    @staticmethod
    def _strictness(worksheet: dict, progress: dict, step: dict) -> str:
        """The student's choice on the page, then what the set was made with, then the question's own."""
        return written.level_for(step, progress["grading"] if "grading" in progress else worksheet.get("grading", ""))

    def set_grading(self, set_id: str, problem_id: str, level: str) -> dict:
        """How strictly written answers are graded from now on. What's graded already stays."""
        try:
            level = written.check_level(level)
        except ValueError as problem:
            raise UserError(str(problem))
        with self.lock:
            progress = self.load_progress(set_id)
            self._refuse_during_exam(progress)
            progress["grading"] = level
            self.save_progress(set_id, progress)
        return self.view(set_id, problem_id)

    def _finish_own_method(self, meta: dict, text: str | None, error: str) -> None:
        worksheet = self.load_set(meta["set"])
        progress = self.load_progress(meta["set"])
        exam_slot = meta.get("exam")
        problem, step = self._find(worksheet, meta["problem"], meta["step"])
        graded_by_points = step["check"]["kind"] == "discussion"
        if not text:
            verdict = {"valid": None, "reason": f"Claude couldn't be reached ({error})."}
        elif graded_by_points:
            verdict = written.read(text, step, meta["level"], meta["work"], meta["final"])
        else:
            verdict = parse_own_verdict(text)
        valid = verdict["valid"] is True and meta["cas"] != "incorrect"
        reason = verdict["reason"]
        if verdict["valid"] is True and meta["cas"] == "incorrect":
            reason = "Your reasoning read as valid, but SymPy shows your stated result isn't correct. " + reason
        if exam_slot:
            exam = progress["exam"]
            result = exam["results"]["problems"][meta["problem"]][meta["step"]]
            result.update({"status": "correct" if valid else "incorrect", "message": reason, "pending": False,
                           **({"credit": verdict["credit"], "points": verdict["points"]} if verdict.get("points") else {})})
            if not valid:
                self._log_event(self._log_type(worksheet, step), "first_miss", {"set": meta["set"], "problem": meta["problem"],
                                                             "step": meta["step"], "answer": "own method", "at": time.time()})
            if verdict["valid"] is not None:  # Claude being out of reach says nothing about the answer.
                self.history.add(meta["set"], meta["problem"], meta["step"], valid, 1, exam=True)
            self._tally_exam(worksheet, exam)
        else:
            state = self._problem_state(progress, problem)
            record = self._step_state(state, step)
            record["own"].update({"state": "unclear" if verdict.get("question") else "valid" if valid else "invalid", "reason": reason,
                                  **({"credit": verdict["credit"], "points": verdict["points"], "level": meta["level"]} if verdict.get("points") else {})})
            if valid:
                if record["attempts"] == 0:
                    self._log_event(self._log_type(worksheet, step), "first_attempt")
                record["correct"] = True
                record["confidence"] = meta.get("confidence") or ("own method: Claude's judgement" + (", result confirmed by SymPy" if meta["cas"] == "correct" else ""))
                record["message"] = "Accepted."
                record["status"] = "correct"
                record["attempts"] += 1
                self.history.add(meta["set"], meta["problem"], meta["step"], True, record["attempts"])
                record["draft"] = record["own"]["result"]
                state.setdefault("rename", {}).update(meta.get("rename") or {})
            elif verdict["valid"] is not None:
                if record["attempts"] == 0:
                    self._log_event(self._log_type(worksheet, step), "first_miss", {"set": meta["set"], "problem": meta["problem"],
                                                                 "step": meta["step"], "answer": "own method", "at": time.time()})
                else:
                    self._log_event(self._log_type(worksheet, step), "wrong")
                record["attempts"] += 1
                self.history.add(meta["set"], meta["problem"], meta["step"], False, record["attempts"])
        self.save_progress(meta["set"], progress)
        self._course_progress(meta["set"])

    # --- Exam ----------------------------------------------------------------

    def exam_start(self, set_id: str, minutes: float | None) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            if not all(p["sealed"] for p in worksheet["problems"]):
                raise UserError("A problem in this set failed its verification check.")
            progress = self.load_progress(set_id)
            remaining = [p for p in worksheet["problems"] if not self._is_skipped(progress, p)]
            if not remaining:
                raise UserError("Every problem in this set is skipped, so there's nothing to put in an exam.")
            progress["exam"] = {
                "started_at": time.time(), "limit_seconds": minutes * 60 if minutes else None,
                "answers": {}, "submitted_at": None, "results": None,
            }
            self.save_progress(set_id, progress)
        return self.view(set_id, remaining[0]["id"])

    def exam_own(self, set_id: str, problem_id: str, step_id: str, work: str, result: str) -> dict:
        with self.lock:
            progress = self.load_progress(set_id)
            exam = progress.get("exam")
            if not exam or exam.get("submitted_at"):
                raise UserError("There's no exam running.")
            exam["answers"].setdefault(problem_id, {}).setdefault(step_id, {})["own"] = {"work": work, "result": result}
            self.save_progress(set_id, progress)
        return self.view(set_id, problem_id)

    def exam_submit(self, set_id: str) -> dict:
        with self.lock:
            worksheet = self.load_set(set_id)
            progress = self.load_progress(set_id)
            exam = progress.get("exam")
            if not exam:
                raise UserError("There's no exam running.")
            if exam.get("submitted_at"):
                return self.view(set_id)
            answers = json.loads(json.dumps(exam["answers"]))
            remaining = [p for p in worksheet["problems"] if not self._is_skipped(progress, p)]
        results: dict = {}
        asks: list[tuple] = []
        for problem in remaining:
            rename: dict = {}
            results[problem["id"]] = {}
            for step in problem["plan"]["steps"]:
                entry = answers.get(problem["id"], {}).get(step["id"], {})
                own = entry.get("own")
                latex = (own or {}).get("result") or entry.get("latex") or ""
                if latex.strip():
                    graded = self.call_worker("grade", "grade", {
                        "check": step["check"], "latex": latex, "rename": rename, "answer": step["answer"],
                    }, 30)
                else:
                    graded = {"status": "blank", "message": "Left blank.", "rename": {}}
                rename.update(graded.get("rename") or {})
                # A choice is sent as option numbers, so show the options it means.
                shown = graded.get("readback") if step["check"]["kind"] in prompts.EXACT_KINDS else ""
                row = {"status": graded["status"], "message": graded["message"], "answer": shown or latex,
                       "key": step["answer"], "label": step["label"], "type": step["type"], "pending": False,
                       "key_format": step.get("answer_format", "math"), **_citation(step)}
                if own and own.get("work", "").strip():
                    row.update({"pending": True, "own": True, "work": own["work"]})
                    asks.append((problem, step, own, graded))
                elif graded["status"] == "correct":
                    self.history.add(set_id, problem["id"], step["id"], True, 1, exam=True)
                    self._log_event(self._log_type(worksheet, step), "first_attempt")
                elif graded["status"] in ("incorrect", "blank"):
                    self.history.add(set_id, problem["id"], step["id"], False, 1, exam=True)
                    self._log_event(self._log_type(worksheet, step), "first_miss", {
                        "set": set_id, "problem": problem["id"], "step": step["id"],
                        "answer": latex, "at": time.time(), "exam": True,
                    })
                results[problem["id"]][step["id"]] = row
        with self.lock:
            progress = self.load_progress(set_id)
            exam = progress["exam"]
            exam["submitted_at"] = time.time()
            exam["results"] = {"problems": results}
            self._tally_exam(worksheet, exam)
            self.save_progress(set_id, progress)
            for problem, step, own, graded in asks:
                level = self._strictness(worksheet, progress, step)
                request = prompts.judge(self._prompt_set(worksheet), problem, step, own["work"], own.get("result", ""), _cas_note(graded), level, True)
                self._start_ask(request, {"kind": "own_method", "exam": True, "set": set_id, "problem": problem["id"],
                                          "step": step["id"], "cas": graded["status"], "level": level, "final": True, "work": own["work"]})
        self._course_progress(set_id)
        return self.view(set_id)

    def _tally_exam(self, worksheet: dict, exam: dict) -> None:
        results = exam["results"]["problems"]
        rows = [row for problem in results.values() for row in problem.values()]
        by_problem = {}
        for problem in worksheet["problems"]:
            own = list(results.get(problem["id"], {}).values())
            by_problem[problem["id"]] = {"correct": round(sum(map(_credit, own)), 2), "total": len(own)}
        by_type: dict = {}
        for row in rows:
            slot = by_type.setdefault(row["type"], {"correct": 0, "total": 0})
            slot["total"] += 1
            slot["correct"] = round(slot["correct"] + _credit(row), 2)
        exam["results"]["score"] = {
            "correct": round(sum(map(_credit, rows)), 2), "total": len(rows),
            "pending": sum(bool(r["pending"]) for r in rows),
            "by_problem": by_problem, "by_type": by_type,
            "seconds": exam["submitted_at"] - exam["started_at"],
        }

    def exam_close(self, set_id: str) -> dict:
        with self.lock:
            progress = self.load_progress(set_id)
            progress["exam"] = None
            self.save_progress(set_id, progress)
        return self.view(set_id)

    # --- What the page sees --------------------------------------------------

    def view(self, set_id: str, problem_id: str | None = None) -> dict:
        worksheet = self.load_set(set_id)
        progress = self.load_progress(set_id)
        exam = progress.get("exam")
        if exam and not exam.get("submitted_at") and exam.get("limit_seconds"):
            if time.time() - exam["started_at"] >= exam["limit_seconds"]:
                self.exam_submit(set_id)
                progress = self.load_progress(set_id)
                exam = progress.get("exam")
        problems = worksheet["problems"]
        active_id = problem_id or progress.get("active") or (problems[0]["id"] if problems else None)
        if active_id not in {p["id"] for p in problems} and problems:
            active_id = problems[0]["id"]
        if problem_id and progress.get("active") != problem_id:
            with self.lock:
                fresh = self.load_progress(set_id)
                fresh["active"] = problem_id
                self.save_progress(set_id, fresh)
        in_exam = bool(exam and not exam.get("submitted_at"))
        tabs = []
        for number, problem in enumerate(problems, 1):
            if not (exam and self._is_skipped(progress, problem)):
                tabs.append(self._tab_view(number, problem, progress))
        if exam and tabs and active_id not in {tab["id"] for tab in tabs}:
            active_id = tabs[0]["id"]
        active = next((p for p in problems if p["id"] == active_id), None)
        book = worksheet.get("textbook") or {}
        result = {
            "set": {"id": worksheet["id"], "title": worksheet["title"], "textbook": book,
                    "difficulty": worksheet.get("difficulty") or "textbook",
                    "written": any(s["check"]["kind"] == "discussion" for p in problems for s in p["plan"]["steps"]),
                    "grading": progress["grading"] if "grading" in progress else worksheet.get("grading", ""),
                    "weak_spots_used": worksheet.get("weak_spots_used") or []},
            "sets": self.list_sets(),
            "tabs": tabs,
            "active": active_id,
            "exam": self._exam_view(worksheet, exam),
            "fade": progress.get("fade", 0),
        }
        if worksheet.get("course"):
            result["set"]["course"] = self._course_label(worksheet["course"])
        result["set"]["outdated"] = self.outdated(worksheet)
        updating = self._updating(set_id)
        if updating:
            result["set"]["updating"] = {"state": updating["state"], "reason": updating.get("reason", ""), "id": updating["id"]}
        if active is not None:
            result["problem"] = self._exam_problem_view(worksheet, active, exam, progress) if in_exam else \
                self._problem_view(worksheet, active, progress)
        return result

    def _tab_view(self, number: int, problem: dict, progress: dict) -> dict:
        tab = {"id": problem["id"], "number": number, "method": problem["method"], "review": bool(problem.get("review"))}
        if not problem["sealed"]:
            return {**tab, "done": 0, "total": 0, "complete": False, "unverified": True}
        if self._is_skipped(progress, problem):
            return {**tab, "done": 0, "total": 0, "complete": False, "skipped": True}
        steps = problem["plan"]["steps"]
        state = self._problem_state(progress, problem)
        statuses = self._status_list(problem, state, self._resolve_fade(progress, state))
        done = sum(s in ("correct", "prefilled") for s in statuses)
        return {**tab, "done": done, "total": len(steps) - statuses.count("skipped") - statuses.count("not_needed"),
                "complete": "unresolved" not in statuses}

    def _book_notes(self, worksheet: dict, problem: dict) -> dict:
        notes = (worksheet.get("book_methods") or {}).get(problem["method"]) or {}
        book = worksheet.get("textbook") or {}
        return {"summary": notes.get("summary", ""), "source": notes.get("source", "memory"),
                "sources": notes.get("sources") or [], "own_words": bool(notes.get("own_words")),
                "book": book.get("name", ""), "edition": book.get("edition", "")}

    def _problem_view(self, worksheet: dict, problem: dict, progress: dict) -> dict:
        base = {"id": problem["id"], "statement": problem["statement"], "ic": problem["ic"],
                "context": problem.get("context", ""), "topic": problem["topic"], "section": problem["section"], "method": problem["method"],
                "origin": problem["origin"], "approach": bool(problem.get("approach")), "review": bool(problem.get("review"))}
        if not problem["sealed"]:
            return {**base, "unverified": True, "steps": [], "total": 0}
        if self._is_skipped(progress, problem):
            return {**base, "skipped": True, "steps": [], "total": 0}
        state = self._problem_state(progress, problem)
        fade = self._resolve_fade(progress, state)
        steps = problem["plan"]["steps"]
        statuses = self._status_list(problem, state, fade)
        out = []
        shown_open = False
        for step, status in zip(steps, statuses):
            if status == "unresolved" and shown_open:
                break
            if status == "not_needed":
                continue
            out.append({**self._step_view(worksheet, problem, step, status, self._step_state(state, step)),
                        **self._graded_how(worksheet, progress, step)})
            if status == "unresolved":
                shown_open = True
        complete = all(s != "unresolved" for s in statuses)
        view = {**base, "steps": out, "total": len(steps) - statuses.count("not_needed"), "fade": fade,
                "final_only": bool(state.get("final_only")), "final_available": bool(self._answer_step_ids(problem)),
                "prefill_count": self._prefill_count(steps, fade), "complete": complete,
                "book": self._book_notes(worksheet, problem), "verified": problem["plan"]["verified"],
                "walkthrough": state.get("walkthrough", ""), "walkthrough_error": state.get("walkthrough_error", ""),
                "hints_used": {s["id"]: self._step_state(state, s)["hint_level"] for s in steps
                               if self._step_state(state, s)["hint_level"]}}
        if complete:
            view["solution"] = [{"label": s["label"], "answer": s["answer"], "note": s.get("note", ""),
                                 "answer_format": s.get("answer_format", "math"), "figures": s.get("figures", []),
                                 "kind": s["check"]["kind"], **_citation(s),
                                 "status": st, "hint_level": self._step_state(state, s)["hint_level"],
                                 "own": (self._step_state(state, s)["own"] or {}).get("work", "")
                                 if self._step_state(state, s)["correct"] else ""}
                                for s, st in zip(steps, statuses)]
        return view

    def _graded_how(self, worksheet: dict, progress: dict, step: dict) -> dict:
        """Said before they answer, since how much detail to write depends on it."""
        if step["check"]["kind"] != "discussion":
            return {}
        return {"grading": self._strictness(worksheet, progress, step), "point_count": len(step.get("points") or [])}

    def _step_view(self, worksheet: dict, problem: dict, step: dict, status: str, record: dict) -> dict:
        view = {"id": step["id"], "label": step["label"], "prompt": step["prompt"], "type": step["type"],
                "status": status, **_step_shape(step)}
        if status in ("prefilled", "skipped"):
            # A skipped step shows its answer, because the steps after it build on it.
            return {**view, "answer": step["answer"], "answer_format": step.get("answer_format", "math"), **_citation(step)}
        view.update({"draft": record["draft"], "feedback": record["status"], "message": record["message"],
                     "readback": record["readback"], "attempts": record["attempts"],
                     "confidence": record["confidence"], "hint_level": record["hint_level"]})
        if record["hint_level"]:
            view["hints"] = self._hints(worksheet, problem, step, record["hint_level"])
        if status == "correct":
            view["own"] = record["own"]
            return {**view, **_citation(step)}
        view["explanations"] = [e for e in record["explanations"] if e["answer"] == record["last_wrong"]]
        view["can_explain"] = record["status"] == "incorrect" and bool(record["last_wrong"])
        view["explaining"] = self._explaining(worksheet["id"], problem["id"], step["id"], record["last_wrong"])
        view["own"] = written.for_page(record["own"], solved=False)
        return view

    def _hints(self, worksheet: dict, problem: dict, step: dict, level: int) -> list[dict]:
        notes = (worksheet.get("book_methods") or {}).get(problem["method"]) or {}
        book_note = (notes.get("step_notes") or {}).get(step["type"])
        out = []
        for current in range(1, level + 1):
            if current == 3:
                field = "text" if step.get("answer_format") == "text" else "math"
                out.append({"level": 3, "name": HINT_NAMES[3], field: step["answer"]})
                continue
            text = step["hints"][current - 1]
            if current == 2 and book_note:
                text = f"{text} {book_note}"
            out.append({"level": current, "name": HINT_NAMES[current], "text": text})
        return out

    def _exam_problem_view(self, worksheet: dict, problem: dict, exam: dict, progress: dict) -> dict:
        answers = exam["answers"].get(problem["id"], {})
        steps = []
        for step in problem["plan"]["steps"]:
            entry = answers.get(step["id"], {})
            steps.append({"id": step["id"], "label": step["label"], "prompt": step["prompt"], "status": "exam",
                          "draft": entry.get("latex", ""), "own": entry.get("own"), **_step_shape(step),
                          **self._graded_how(worksheet, progress, step)})
        return {"id": problem["id"], "statement": problem["statement"], "ic": problem["ic"],
                "context": problem.get("context", ""),
                "topic": problem["topic"], "section": problem["section"], "method": problem["method"],
                "steps": steps, "total": len(steps), "exam": True}

    def _exam_view(self, worksheet: dict, exam: dict | None) -> dict | None:
        if not exam:
            return None
        view = {"submitted": bool(exam.get("submitted_at")), "started_at": exam["started_at"],
                "limit_seconds": exam["limit_seconds"], "now": time.time()}
        if view["submitted"]:
            problems = []
            for number, problem in enumerate(worksheet["problems"], 1):
                if problem["id"] not in exam["results"]["problems"]:
                    continue
                rows = exam["results"]["problems"].get(problem["id"], {})
                problems.append({"id": problem["id"], "number": number, "statement": problem["statement"],
                                 "rows": list(rows.values())})
            view["score"] = exam["results"]["score"]
            view["problems"] = problems
        return view


def _citation(step: dict) -> dict:
    """Sent only once a step is resolved, since a source could give the answer away."""
    return {"sources": step.get("sources") or [], "own_words": bool(step.get("own_words"))}


def _credit(row: dict) -> float:
    """An exam answer's share of its point. Only written answers can earn part of one."""
    return row["credit"] if "credit" in row else int(row["status"] == "correct")


def _judged_by(step: dict) -> str:
    if step["check"].get("concept"):
        return "judged by Claude; SymPy can't check a written answer"
    return "judged by Claude against SymPy's facts" if step["check"]["kind"] == "discussion" else ""


def _step_shape(step: dict) -> dict:
    """What the page needs to draw a step's input. Figures are hidden until the step opens."""
    kind = step["check"]["kind"]
    shape = {"input": {"choice": "choice", "discussion": "discussion", "multiple_choice": "multiple_choice",
                       "numeric": "numeric", "match": "match", "order": "order", "control_frame": "control_frame"}.get(kind, "math"),
             "figures": step.get("figures", [])}
    if kind in ("choice", "multiple_choice", "match", "order"):
        shape["options"] = step["options"]
    if kind == "match":
        shape["left"] = step["left"]
    if kind == "multiple_choice":
        shape["multi"] = bool(step.get("multi"))
    if kind == "numeric":
        shape["unit"] = step.get("unit", "")
    if step["check"].get("concept"):
        shape["placeholder"] = "Write your answer. Use $...$ for math."
    return shape


def _cas_note(cas: dict) -> str:
    status = cas.get("status")
    if not status:
        return "the student gave no separate result for it to check"
    if status == "correct":
        return "their result is correct for this step"
    if status == "blank":
        return "the student gave no separate result for it to check"
    return f"{status}: {cas.get('message', '')}"


def parse_own_verdict(text: str) -> dict:
    """Claude's reply should be JSON. Anything else is treated as no verdict."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            reply = json.loads(match.group())
            if isinstance(reply.get("valid"), bool):
                return {"valid": reply["valid"], "reason": str(reply.get("reason", ""))}
        except json.JSONDecodeError:
            pass
    return {"valid": None, "reason": "Claude's reply couldn't be read as a verdict. Try again."}
