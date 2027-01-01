"""New versions of library files: what counts as one, what happens to the old one, and updating what cites it."""
import json
import time
import zipfile

import pytest

import versions
from bundle import ZipBundle
from engine import Engine, UserError
from library import Library, LibraryError
from server import Worker

OLD = "Form tolerances control the shape of a feature.\n\nThe default angle between features is ninety degrees exactly.\n"
NEW = "A foreword that moves everything along.\n\nForm tolerances control the shape of a feature.\n\nAngles shown at right angles are taken as basic.\n"
SHAPE = "tolerances control the shape of a feature"
ANGLE = "default angle between features is ninety degrees"


@pytest.fixture(scope="module")
def workers():
    pool = {"grade": Worker("grading"), "build": Worker("verification")}
    yield pool
    for worker in pool.values():
        worker.stop()


@pytest.fixture
def engine(tmp_path, workers):
    sent = []
    made = Engine(tmp_path / "data", lambda which, op, args, timeout: workers[which].call(op, args, timeout), sent.append)
    made.sent = sent
    return made


def add(library, tmp_path, name, text, topic="Drafting", **more):
    source = tmp_path / "upload.tmp"
    source.write_bytes(text if isinstance(text, bytes) else text.encode())
    return library.add(source, name, {"class_name": topic, **more})


@pytest.mark.parametrize("new, old, how", [
    ("ASME Y14.5-2018.pdf", "ASME Y14.5-2009 - Dimensioning and Tolerancing (full text).md", "newer"),
    ("ASME_Y14.5-2009.pdf", "ASME Y14.5-2018.pdf", "older"),
    ("ASME Y14.5.1-2019.pdf", "ASME Y14.5-2018.pdf", ""),
    ("ASME Y14.5-2018 Fig 6-1 - a picture.md", "ASME Y14.5-2009 - Dimensioning and Tolerancing.md", ""),
    ("ASME Y14.5-2025 what changed overview.pdf", "ASME Y14.5-2018 - Dimensioning and Tolerancing.pdf", ""),
    ("ASME Y14.5-2018.pdf", "ASME Y14.5-2018 - Dimensioning and Tolerancing.pdf", ""),
    ("MIL-STD-130N Change 1 - Identification Marking.md", "MIL-STD-130N - Identification Marking.md", "newer"),
    ("MIL-STD-130N.pdf", "MIL-STD-130M.pdf", "newer"),
    ("MIL-STD-31000C.pdf", "MIL-STD-130N.pdf", ""),
    ("ISO 2768-1-1989.pdf", "ISO 2768-2-1989.pdf", ""),
    ("Report v10.docx", "report v9.docx", "newer"),
    ("Bracket rev B.pdf", "Bracket rev C.pdf", "older"),
    ("Lecture 20260225.pdf", "Lecture 20260218.pdf", ""),
    ("Chapter 2.2.pdf", "Chapter 2.1.pdf", ""),
    ("Homework_7.docx", "homework_7.docx", "same"),
    ("notes.md", "Notes.md", ""),
    ("scan 3.pdf", "scan 3.pdf", ""),
])
def test_which_names_are_versions_of_each_other(new, old, how):
    assert versions.compare(new, old) == how


def test_a_newer_edition_takes_the_old_ones_place_and_can_be_undone(tmp_path):
    library = Library(tmp_path / "data")
    old = add(library, tmp_path, "ASME Y14.5-2009.md", OLD, subject="Engineering")
    library.save_index(old["id"], "Old.", [], [], "ASME Y14.5-2009 - Dimensioning and Tolerancing")
    other = add(library, tmp_path, "ASME Y14.5-2009.md", OLD + "x", topic="Shop copies")
    unsure = add(library, tmp_path, "ASME_Y14.5-2018.md", NEW, topic="Unsorted")
    assert "replaced" not in unsure and unsure["class_name"] == "Unsorted", "it could go with either topic"
    library.delete(unsure["id"])
    new = add(library, tmp_path, "ASME_Y14.5-2018.md", NEW)
    assert new["replaced"] == ["ASME Y14.5-2009 - Dimensioning and Tolerancing.md"]
    assert {e["id"] for e in library.all()} == {new["id"], other["id"]}, "another topic's copy stays"
    assert library.search("ninety degrees", "Drafting")["total"] == 0
    with pytest.raises(LibraryError, match=f"replaced by ASME_Y14.5-2018.md .file id {new['id']}"):
        library.get(old["id"])
    assert library.view_path(old["id"]).read_text() == OLD, "links to it still open"
    with pytest.raises(LibraryError, match="already have a newer version"):
        add(library, tmp_path, "ASME Y14.5-1994.md", "Older still. " + OLD)
    library.undo_replace(new["id"])
    assert library.get(old["id"])["summary"] == "Old." and library.can_undo(library.get(new["id"])) == []
    with pytest.raises(LibraryError, match="can't be brought back"):
        library.undo_replace(new["id"])


def test_an_unsorted_edition_goes_where_the_old_one_was_filed(tmp_path):
    library = Library(tmp_path / "data")
    add(library, tmp_path, "ASME Y14.5-2009.md", OLD, subject="Engineering")
    new = add(library, tmp_path, "ASME_Y14.5-2018.md", NEW, topic="Unsorted")
    assert (new["class_name"], new["subject"], len(new["replaced"])) == ("Drafting", "Engineering", 1)


def test_replacing_twice_still_leads_to_the_newest(tmp_path):
    library = Library(tmp_path / "data")
    first = add(library, tmp_path, "Plan v1.txt", "one plan")
    second = add(library, tmp_path, "Plan v2.txt", "two plan")
    third = add(library, tmp_path, "Plan v3.txt", "three plan")
    assert {old: new["id"] for old, new in library.replaced().items()} == {first["id"]: third["id"], second["id"]: third["id"]}


def test_same_names_only_replace_within_a_topic_and_never_pictures_or_unsorted(tmp_path):
    library = Library(tmp_path / "data")
    add(library, tmp_path, "Homework 1.txt", "waves", topic="Physics")
    for topic in ("Chemistry", "Unsorted", "Unsorted"):
        assert "replaced" not in add(library, tmp_path, "Homework 1.txt", f"{topic} {len(library.all())}", topic=topic)
    add(library, tmp_path, "IMG_1.png", b"one", topic="Physics")
    assert "replaced" not in add(library, tmp_path, "IMG_1.png", b"two", topic="Physics")
    assert add(library, tmp_path, "homework 1.txt", "waves, corrected", topic="Physics")["replaced"] == ["Homework 1.txt"]


def zipped(tmp_path, files, name="pack.zip"):
    with zipfile.ZipFile(tmp_path / name, "w") as archive:
        for path, data in files.items():
            archive.writestr(path, data)
    return ZipBundle(tmp_path / name)


def test_the_same_text_with_its_pictures_replaces_the_bare_copy_and_the_loose_pictures(tmp_path):
    library = Library(tmp_path / "data")
    text = "<!-- PDF page 1 -->\nShape.\n![Flatness](pictures/a.png)\n<!-- PDF page 2 -->\nMore words here.\n"
    plain = add(library, tmp_path, "Std.md", "x")
    library.delete(plain["id"])
    bare = add(library, tmp_path, "My own name for it.md", text)
    add(library, tmp_path, "Fig 1.png", b"flat")
    add(library, tmp_path, "Holiday.png", b"beach")
    pack = zipped(tmp_path, {"S/Std.md": text, "S/pictures/a.png": b"flat", "S/pictures/b.png": b"unused"})
    done = library.add_bundle(pack, {"class_name": "Unsorted"})
    assert [f["name"] for f in done["added"]] == ["Std.md"] and done["duplicates"] == []
    assert {r["name"] for r in done["replaced"]} == {"My own name for it.md", "Fig 1.png"} and done["pictures_not_used"] == 1
    assert sorted(e["name"] for e in library.all()) == ["Holiday.png", "Std.md"]
    entry = next(e for e in library.all() if e["name"] == "Std.md")
    assert entry["class_name"] == "Drafting" and entry["figures"] == 1 and library.replaced()[bare["id"]]["id"] == entry["id"]
    again = library.add_bundle(pack, {"class_name": "Unsorted"})
    assert again["added"] == [] and again["duplicates"] == ["Std.md"] and again["replaced"] == []


def test_files_that_came_together_never_replace_each_other(tmp_path):
    library = Library(tmp_path / "data")
    pack = zipped(tmp_path, {"a/Setup.md": "one", "b/Setup.md": "two", "ASME Y14.5-2009.md": "nine", "ASME Y14.5-2018.md": "eighteen"})
    done = library.add_bundle(pack, {"class_name": "Drafting"})
    assert len(done["added"]) == 4 and done["replaced"] == [] and done["skipped"] == []
    later = library.add_bundle(zipped(tmp_path, {"b/Setup.md": "two, fixed"}, "later.zip"), {"class_name": "Drafting"})
    assert len(later["replaced"]) == 1 and {e["folder"] for e in library.all() if e["name"] == "Setup.md"} == {"a", "b"}


def test_an_unsorted_file_replaces_its_old_version_once_claude_files_it(engine, tmp_path):
    old = add(engine.library, tmp_path, "Lab guide.txt", "old lab", topic="Physics")
    new = add(engine.library, tmp_path, "Lab guide.txt", "new lab", topic="Unsorted")
    engine.request_index([old["id"], new["id"]], sort=True)
    done = engine.library_set_topic([new["id"]], "Physics")
    assert done["replaced_older_versions"] == ["Lab guide.txt"] and [e["id"] for e in engine.library.all()] == [new["id"]]
    assert engine._load_requests()[0]["form"]["files"] == [new["id"]], "nobody is asked to index the one that's gone"


def test_old_copies_go_after_a_while_unless_something_cites_them(engine, tmp_path):
    library = engine.library
    first, second = (add(library, tmp_path, f"{name} v1.txt", f"{name} one") for name in ("Plan", "Map"))
    for name in ("Plan", "Map"):
        entry = add(library, tmp_path, f"{name} v2.txt", f"{name} two")
        entry = library.get(entry["id"])
        entry["replaces"][0]["at"] = time.time() - 40 * 86400
        library._save(entry)
    (engine.data / "docs" / "d.json").write_text(json.dumps(
        {"id": "d", "blocks": [{"sources": [{"kind": "library", "file_id": first["id"], "quote": "Plan one", "title": "t"}]}]}))
    engine.library_added({})
    assert library.view_path(first["id"]) and library.view_path(second["id"]) is None


def source(entry, quote, page=1):
    return {"library": entry["id"], "page": page, "title": "ASME Y14.5-2009, section 1", "quote": quote}


def item(objective, entry, quote, **more):
    return {"kind": "multiple_choice", "prompt": f"About {objective}?", "objective": objective, "options": ["yes", "no"], "correct": 0,
            "nudge": "n", "method_hint": "m", "sources": [source(entry, quote)], **more}


@pytest.fixture
def cited(engine, tmp_path):
    """A guide and a quiz on the 2009 edition, and then the 2018 edition arrives."""
    old = add(engine.library, tmp_path, "ASME Y14.5-2009.md", OLD)
    doc = engine.create_doc({"kind": "equation_sheet", "title": "Sheet", "blocks": [
        {"type": "text", "text": "Form is shape.", "sources": [source(old, SHAPE)]},
        {"type": "text", "text": "Angles.", "sources": [source(old, ANGLE)]}]})
    assert doc["created"], doc
    quiz = engine.create_set({"title": "Quiz", "textbook": {}, "references": [{"library": old["id"]}], "problems": [
        {"statement": "\\text{Q}", "method": "course_items", "section": "1", "topic": "Form",
         "items": [item("shape", old, SHAPE), item("angle", old, ANGLE)]}]})
    assert quiz["created"], quiz
    for step in ("q1", "q2"):
        engine.submit(quiz["set"], "p1", step, "choices:0")
    assert engine.load_doc(doc["doc"])["outdated"] == [] and engine.home_view()["sets"][0].get("outdated") is None
    new = add(engine.library, tmp_path, "ASME Y14.5-2018.md", NEW + "\n" + "Filler words. " * 300 + "\n\n" + "The last part.")
    return doc["doc"], quiz["set"], old, new


def test_work_that_cites_the_old_file_says_so(engine, cited):
    doc, quiz, old, new = cited
    told = [{"old": old["id"], "old_name": "ASME Y14.5-2009.md", "new": new["id"], "new_name": "ASME Y14.5-2018.md"}]
    assert engine.load_doc(doc)["outdated"] == told and engine.view(quiz)["set"]["outdated"] == told
    home = engine.home_view()
    assert home["docs"][0]["outdated"] is True and home["sets"][0]["outdated"] is True


def test_updating_a_document_moves_what_it_can_and_asks_about_the_rest(engine, cited):
    doc, _, old, new = cited
    assert engine.update_sources("doc", doc) == {"moved": 2, "changed": 1, "asked": True}, "each is kept twice"
    saved = json.loads(engine._doc_path(doc).read_text())
    moved = saved["blocks"][0]["sources"][0]
    assert (moved["file_id"], moved["name"], moved["status"]) == (new["id"], new["name"], "confirmed")
    assert moved["title"] == "ASME Y14.5-2018, section 1" and saved["spec"]["blocks"][0]["sources"][0]["library"] == new["id"]
    assert saved["blocks"][1]["sources"][0]["file_id"] == old["id"], "what reads differently is left for Claude"
    asked = engine.sent[-1]["text"]
    assert ANGLE in asked and SHAPE not in asked and new["id"] in asked and "revise" in asked.lower()
    with pytest.raises(UserError, match="already changing this"):
        engine.update_sources("doc", doc)


def test_updating_a_quiz_keeps_its_answers_and_replaces_only_what_changed(engine, cited):
    _, quiz, old, new = cited
    assert engine.update_sources("set", quiz) == {"moved": 1, "changed": 1, "asked": True}
    request = engine._load_requests()[-1]
    asked = engine.sent[-1]["text"]
    assert "problem p1, step q2" in asked and "step q1" not in asked and "replace_questions" in asked
    assert engine.view(quiz)["set"]["updating"]["state"] == "waiting"
    assert engine.view(quiz)["problem"]["steps"][0]["status"] == "correct", "still sealed and still answered"

    wanted = {"set": quiz, "request_id": request["id"]}
    stale = engine.replace_questions({**wanted, "questions": [{"problem": "p1", "step": "q2", "question": item("angle", new, ANGLE)}]})
    assert not stale["ok"] and "quote isn't on" in stale["failed"][0]["reason"]
    lost = engine.replace_questions({**wanted, "questions": [{"problem": "p1", "step": "q9", "question": {}}]})
    assert not lost["ok"] and engine._load_requests()
    good = item("angle", new, "Angles shown at right angles are taken as basic", prompt="What are they now?", correct=1)
    assert engine.replace_questions({**wanted, "questions": [{"problem": "p1", "step": "q2", "question": good}]}) == \
        {"ok": True, "replaced": 1, "still_cites_the_old_version": []}
    view = engine.view(quiz)
    first, second = view["problem"]["steps"]
    assert first["status"] == "correct" and second["status"] == "unresolved" and second["label"] == "What are they now?"
    assert view["set"]["outdated"] == [] and "updating" not in view["set"] and engine._load_requests() == []
    assert engine.submit(quiz, "p1", "q2", "choices:1")["problem"]["steps"][1]["status"] == "correct"
    assert engine.load_set(quiz)["references"] == [{"kind": "library", "id": new["id"], "name": new["name"]}]


def test_questions_arent_swapped_during_an_exam(engine, cited):
    _, quiz, _, new = cited
    engine.exam_start(quiz, None)
    with pytest.raises(UserError, match="as an exam right now"):
        engine.replace_questions({"set": quiz, "questions": []})


def test_an_identical_text_updates_with_no_claude_at_all(engine, tmp_path):
    old = add(engine.library, tmp_path, "Std v1.txt", OLD)
    doc = engine.create_doc({"kind": "equation_sheet", "title": "Sheet", "blocks": [
        {"type": "text", "text": "Form is shape.", "sources": [source(old, SHAPE)]}]})["doc"]
    add(engine.library, tmp_path, "Std v2.txt", OLD + "\nOne more line.")
    engine.sent.clear()
    assert engine.update_sources("doc", doc) == {"moved": 2, "changed": 0, "asked": False}
    assert engine.sent == [] and engine.load_doc(doc)["outdated"] == [] and engine.load_doc(doc)["revising"] is None


def test_a_course_drops_pages_that_changed_so_the_next_lesson_finds_them_again(engine, tmp_path):
    old = add(engine.library, tmp_path, "ASME Y14.5-2009.md", OLD)
    course = engine.courses.create({"goal": "GD&T"})["id"]
    engine.courses.save_research(course, "x", [])
    engine.courses.save_plan(course, {})
    engine.courses.save_syllabus(course, [{"id": "c1", "title": "All", "sections": [{"id": "s1", "title": "Form", "objectives": ["shape", "angle"]}]}])
    mapped = [{**source(old, quote), "uses": ["definition"], "good_for": "it", "objectives": [objective]}
              for quote, objective in ((SHAPE, "shape"),)]
    assert engine.course_save_sources({"course": course, "sections": [{"section": "s1", "sources": mapped}]})["ok"]
    new = add(engine.library, tmp_path, "ASME Y14.5-2018.md", NEW)
    assert engine.course_view(course)["outdated"][0]["new"] == new["id"]
    assert engine.update_sources("course", course) == {"moved": 1, "changed": 0, "asked": False}
    kept = engine.course_view(course)
    assert kept["outdated"] == [] and kept["course"]["chapters"][0]["sections"][0]["sources"][0]["file_id"] == new["id"]
    add(engine.library, tmp_path, "ASME Y14.5-2025.md", "All of it was written again.")
    assert engine.update_sources("course", course) == {"moved": 0, "changed": 1, "asked": False}
    assert engine.course_view(course)["course"]["chapters"][0]["sections"][0]["gaps"] == [] or \
        engine.course_section(course, "s1")["objectives_without_a_source"] == ["shape", "angle"]


def test_index_all_covers_everything_and_sorts_only_what_is_unsorted(engine, tmp_path):
    a = add(engine.library, tmp_path, "A.txt", "alpha")
    engine.request_index([a["id"]], everything=True)
    assert "Index all" in engine.sent[-1]["text"] and "Unsorted" not in engine.sent[-1]["text"]
    b = add(engine.library, tmp_path, "B.txt", "beta", topic="Unsorted")
    engine.request_index([a["id"], b["id"]], everything=True)
    assert "library_set_topic" in engine.sent[-1]["text"] and len(engine._load_requests()) == 1
