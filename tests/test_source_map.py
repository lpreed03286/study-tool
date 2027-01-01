"""Course source maps: which pages teach each section, and what stays true when files or the syllabus change."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import source_map
from courses import CourseError
from engine import Engine
from server import Worker

BOOK = ["Kepler found that every planet moves on an ellipse with the Sun at one focus.",
        "The semi-major axis is half of the longest width of the ellipse.",
        "Worked example: a planet at four astronomical units takes eight years to go around."]
WEB = "<html><body><p>A satellite close to Earth goes around it in about ninety minutes.</p></body></html>"
SHAPES, PARTS = "Name the shape of an orbit", "Name the parts of an ellipse"
SYLLABUS = [{"id": "c1", "title": "Kepler", "sections": [
    {"id": "c1-s1", "title": "Shapes", "objectives": [SHAPES, PARTS], "prereqs": []},
    {"id": "c1-s2", "title": "Periods", "objectives": ["Use the third law"], "prereqs": ["c1-s1"]}]}]


@pytest.fixture(scope="module")
def site():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(WEB)))
            self.end_headers()
            self.wfile.write(WEB.encode())

    running = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{running.server_port}/orbits"
    running.shutdown()


@pytest.fixture(scope="module")
def builder():
    worker = Worker("verification")
    yield worker
    worker.stop()


@pytest.fixture
def engine(tmp_path, builder):
    return Engine(tmp_path, lambda which, op, args, timeout: builder.call(op, args, timeout), lambda event: None,
                  allow_local_sources=True)


@pytest.fixture
def book(engine, tmp_path):
    """A three-page library file, saved the way the library saves one."""
    path = tmp_path / "orbits.md"
    path.write_text("x")
    entry = engine.library.add(path, "orbits.md", {"class_name": "Orbits"})
    for number, text in enumerate(BOOK, 1):
        engine.library._page_path(entry["id"], number).write_text(text)
    engine.library._save({**engine.library.get(entry["id"]), "pages": 3, "unit": "page"})
    return entry["id"]


@pytest.fixture
def course(engine):
    made = engine.courses.create({"goal": "Orbits"})["id"]
    engine.courses.save_research(made, "Kepler first.", [])
    engine.courses.save_plan(made, {})
    engine.courses.save_syllabus(made, SYLLABUS)
    return made


def page(book, number=1, **more):
    return {"title": "Orbits", "library": book, "page": number, "quote": " ".join(BOOK[(number - 1) % 3].split()[:8]),
            "uses": ["definition"], "good_for": "Says it plainly", "objectives": [SHAPES], **more}


def save(engine, course, *found, section="c1-s1", **more):
    return engine.course_save_sources({"course": course, "sections": [{"section": section, "sources": list(found), **more}]})


def kept(engine, course, section="c1-s1"):
    return engine.course_section(course, section)["sources"]


def test_a_section_remembers_its_pages_and_says_what_has_no_source(engine, course, book, site):
    done = save(engine, course, page(book, last_page=2, uses=["definition", "figure"]))
    assert done["ok"] and done["saved"] == 1 and done["objectives_without_a_source"] == {"c1-s1": [PARTS]}
    only = kept(engine, course)[0]
    assert (only["library"], only["page"], only["last_page"], only["uses"]) == (book, 1, 2, ["definition", "figure"])
    assert only["good_for"] == "Says it plainly" and only["objectives"] == [SHAPES]
    done = save(engine, course, {"title": "Satellites", "url": site, "quote": "A satellite close to Earth goes around it",
                                 "uses": ["example"], "good_for": "A real orbit", "objectives": [PARTS]})
    assert done["objectives_without_a_source"] == {}
    assert len(kept(engine, course)) == 2, "new ones join the list"
    assert "(2 sources)" in engine.course_overview(course)["overview"]


def test_a_saved_source_can_be_cited_as_it_is(engine, course, book, site):
    import sources
    save(engine, course, page(book), {"title": "Satellites", "url": site, "quote": "A satellite close to Earth goes around it",
                                      "uses": ["example"], "good_for": "A real orbit", "objectives": [PARTS]})
    checker = sources.Checker(engine.data, allow_local=True)
    assert [checker.check(s)["status"] for s in kept(engine, course)] == ["confirmed", "confirmed"]


def test_the_good_ones_are_kept_and_the_rest_say_what_to_fix(engine, course, book):
    done = save(engine, course, page(book), page(book, 2, quote="words that are not on this page"), page(book, 9),
                page(book, 2, uses=["vibes"]), page(book, 2, good_for=""), page(book, 2, objectives=["Something else"]),
                page(book, 2, objectives=[]), page(book, 2, last_page=9), page(book, 2, last_page=1), "not a source")
    assert done["ok"] is False and done["saved"] == 1 and [f["index"] for f in done["failed"]] == list(range(1, 10))
    for failed, words in zip(done["failed"], ("quote isn't on", "1 to 3", "uses takes", "good_for", "Something else",
                                              "copied exactly", "only 3 pages", "from 2 to", "title and a quote")):
        assert words in failed["reason"], failed
    assert len(kept(engine, course)) == 1


def test_an_only_objective_needs_no_naming_and_a_locked_section_can_be_mapped(engine, course, book):
    assert save(engine, course, page(book, 3, objectives=None), section="c1-s2")["ok"]
    view = engine.course_section(course, "c1-s2")
    assert view["section"]["status"] == "locked" and view["sources"][0]["objectives"] == ["Use the third law"]
    assert view["objectives_without_a_source"] == []


def test_the_same_page_again_is_a_correction_and_replace_starts_over(engine, course, book):
    save(engine, course, page(book), page(book, 2))
    save(engine, course, page(book, good_for="Better words"))
    assert [(s["page"], s["good_for"]) for s in kept(engine, course)] == [(1, "Better words"), (2, "Says it plainly")]
    refused = save(engine, course, page(book, 3, uses=[]), replace=True)
    assert refused["saved"] == 0 and len(kept(engine, course)) == 2, "a failed replacement loses nothing"
    save(engine, course, page(book, 3), replace=True)
    assert [s["page"] for s in kept(engine, course)] == [3]


def test_an_unknown_section_saves_nothing(engine, course, book):
    with pytest.raises(CourseError, match="no section c9"):
        engine.course_save_sources({"course": course, "sections": [{"section": "c1-s1", "sources": [page(book)]},
                                                                   {"section": "c9", "sources": [page(book)]}]})
    with pytest.raises(Exception, match="sections to save"):
        engine.course_save_sources({"course": course, "sections": []})
    assert kept(engine, course) == []


def test_a_lesson_adds_what_it_cites(engine, course, book):
    save(engine, course, page(book, last_page=2))
    cite = {"title": "Orbits", "library": book}
    made = engine.create_doc({"kind": "study_guide", "title": "Shapes", "course": course, "section": "c1-s1", "course_role": "lesson",
                              "blocks": [
        {"type": "heading", "text": "Shapes"},
        {"type": "definition", "term": "Semi-major axis", "meaning": "Half the longest width.",
         "sources": [{**cite, "page": 2, "quote": "The semi-major axis is half of the longest"}]},
        {"type": "text", "text": "Orbits are ellipses.", "sources": [{**cite, "page": 1, "quote": "every planet moves on an ellipse"}]},
        {"type": "text", "text": "Farther planets take longer.", "sources": [{**cite, "page": 3, "quote": "a planet at four astronomical units takes"}]}]})
    assert made["created"], made
    first, added = kept(engine, course)
    assert first["page"] == 1 and first["uses"] == ["definition", "explanation"] and first["good_for"] == "Says it plainly"
    assert added["page"] == 3 and added["uses"] == ["explanation"] and "objectives" not in added
    assert engine.course_section(course, "c1-s1")["objectives_without_a_source"] == [PARTS], "citing a page doesn't say what it covers"


def test_a_deleted_file_is_marked_and_no_longer_covers_anything(engine, course, book):
    save(engine, course, page(book, objectives=[SHAPES, PARTS]))
    engine.library.delete(book)
    view = engine.course_section(course, "c1-s1")
    assert view["sources"][0]["gone"] is True and view["objectives_without_a_source"] == [SHAPES, PARTS]
    shown = engine.course_view(course)["course"]["chapters"][0]["sections"]
    assert shown[0]["gaps"] == [SHAPES, PARTS] and shown[1]["gaps"] == []


def test_a_syllabus_edit_keeps_the_sources_and_shows_a_new_objective_as_a_gap(engine, course, book):
    save(engine, course, page(book, objectives=[SHAPES, PARTS]))
    edited = [{**SYLLABUS[0], "sections": [{**SYLLABUS[0]["sections"][0], "objectives": [SHAPES, "Draw one"], "sources": []},
                                           SYLLABUS[0]["sections"][1]]}]
    engine.courses.save_syllabus(course, edited)
    view = engine.course_section(course, "c1-s1")
    assert len(view["sources"]) == 1 and view["objectives_without_a_source"] == ["Draw one"]


def test_a_course_from_before_source_maps_still_opens(engine, course, book):
    from storage import read_json, write_json
    path = engine.courses._path(course)
    old = read_json(path, None)
    for section in old["chapters"][0]["sections"]:
        del section["sources"]
    write_json(path, old)
    assert kept(engine, course) == [] and engine.course_view(course)["course"]["chapters"][0]["sections"][0]["gaps"] == []
    assert save(engine, course, page(book))["ok"]


def test_a_full_list_drops_what_a_lesson_cited_before_what_was_chosen():
    def made(number, origin):
        return {"kind": "library", "file_id": "f", "page": number, "uses": ["example"], "objectives": [], "from": origin}
    old = [made(1, "lesson"), *[made(n, "map") for n in range(2, source_map.MAX_SOURCES + 1)]]
    assert [s["page"] for s in source_map.merge(old, [made(99, "map")])] == [*range(2, source_map.MAX_SOURCES + 1), 99]
    with pytest.raises(source_map.MapError, match="at most"):
        source_map.merge(old, [made(98, "map"), made(99, "map")])
