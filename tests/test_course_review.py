"""Old questions in new course checks: which come back, and that they never touch the new section's result."""
import json

import pytest

from engine import Engine
from server import Worker


@pytest.fixture(scope="module")
def workers():
    pool = {"grade": Worker("grading"), "build": Worker("verification")}
    yield pool
    for worker in pool.values():
        worker.stop()


@pytest.fixture
def engine(tmp_path, workers):
    return Engine(tmp_path, lambda which, op, args, timeout: workers[which].call(op, args, timeout), lambda event: None)


@pytest.fixture
def course(engine):
    made = engine.courses.create({"goal": "Orbits"})["id"]
    engine.courses.save_research(made, "x", [])
    engine.courses.save_plan(made, {"mastery": {"threshold": 0.5}})
    sections = [{"id": f"s{n}", "title": f"Part {n}", "objectives": ["a", "b", "c"], "prereqs": [f"s{n - 1}"] if n > 1 else []}
                for n in range(1, 5)]
    engine.courses.save_syllabus(made, [{"id": "c1", "title": "All", "sections": sections}])
    return made


def check(engine, course, section, objectives="abc", **more):
    items = [{"kind": "multiple_choice", "prompt": f"{section} {o}{n}?", "objective": o, "options": ["yes", "no"], "correct": 0,
              "nudge": "n", "method_hint": "m", "own_words": True} for n, o in enumerate(objectives)]
    made = engine.create_set({"title": f"Check {section}", "textbook": {}, "course": course, "section": section, "course_role": "check",
                              "problems": [{"statement": "\\text{C}", "method": "course_items", "section": section, "topic": section, "items": items}], **more})
    assert made["created"], made
    return made


def answer(engine, set_id, problem="p1", wrong=()):
    for step in engine.load_set(set_id)["problems"][int(problem[1:]) - 1]["plan"]["steps"]:
        if step["label"] in wrong:
            engine.submit(set_id, problem, step["id"], "choices:1")
        engine.submit(set_id, problem, step["id"], "choices:0")


def old(engine, set_id):
    problem = engine.load_set(set_id)["problems"][-1]
    return [s["label"] for s in problem["plan"]["steps"]] if problem.get("review") else []


def section(engine, course, name):
    return engine.courses.section(engine.courses.get(course), name)


def test_the_first_check_has_none_and_the_next_brings_back_a_missed_one(engine, course):
    first = check(engine, course, "s1")
    assert "review_items" not in first and old(engine, first["set"]) == []
    answer(engine, first["set"], wrong=["s1 c2?"])
    second = check(engine, course, "s2")
    assert second["review_items"] == 1 and old(engine, second["set"]) == ["s1 c2?"]
    shown = engine.view(second["set"], "p2")["problem"]
    assert shown["review"] is True and not shown.get("unverified") and shown["steps"][0]["options"] == ["yes", "no"]


def test_old_questions_never_count_for_or_hold_up_the_new_section(engine, course):
    answer(engine, check(engine, course, "s1")["set"])
    made = check(engine, course, "s2")["set"]
    answer(engine, made)
    result = section(engine, course, "s2")["mastery"]
    assert result["passed"] and result["total"] == 3, "counted before the old question was touched"
    asked = old(engine, made)[0]
    answer(engine, made, "p2", wrong=[asked])
    assert section(engine, course, "s2")["mastery"]["total"] == 3 and len(section(engine, course, "s2")["attempts"]) == 1
    before = section(engine, course, "s1")
    assert before["status"] == "mastered" and [(r["correct"], r["total"]) for r in before["reviews"]] == [(0, 1)]
    missed = before["reviews"][0]["missed_objectives"]
    assert f"s1: {missed[0]}" in engine.course_overview(course)["overview"], "a weak spot now"
    assert engine.course_section(course, "s2")["prereq_performance"][0]["missed_in_last_review"] == missed
    view = {s["id"]: s for s in engine.course_view(course)["course"]["chapters"][0]["sections"]}
    assert len(view["s1"]["reviews"]) == 1


def test_a_miss_in_review_comes_back_and_one_just_seen_waits(engine, course):
    answer(engine, check(engine, course, "s1")["set"])
    second = check(engine, course, "s2")["set"]
    answer(engine, second)
    asked = old(engine, second)
    answer(engine, second, "p2")
    third = check(engine, course, "s3", "abcabc")["set"]
    chosen = old(engine, third)
    assert len(chosen) == 2 and asked[0] not in chosen and {c[:2] for c in chosen} == {"s1", "s2"}, "spread over sections"
    answer(engine, third)
    answer(engine, third, "p2", wrong=[chosen[0]])
    fourth = old(engine, check(engine, course, "s4", "abcabcabc")["set"])
    assert len(fourth) == 3 and fourth[0] == chosen[0], "what was forgotten is asked again first"
    assert len(set(fourth)) == 3


def test_a_retry_and_a_deleted_check_bring_back_nothing(engine, course):
    first = check(engine, course, "s1")["set"]
    answer(engine, first)
    second = check(engine, course, "s2")["set"]
    answer(engine, second, wrong=["s2 a0?", "s2 b1?", "s2 c2?"])
    assert old(engine, check(engine, course, "s2")["set"]) == []
    engine.courses.link(course, "s2", "check", second)
    engine._set_path(first).unlink()
    section_two = engine.courses.get(course)
    engine.courses.section(section_two, "s2")["attempts"] = []
    engine.courses._save(section_two)
    assert old(engine, check(engine, course, "s2")["set"]) == [], "a deleted check has nothing to give"


def test_a_hand_edited_old_check_is_not_copied(engine, course):
    first = check(engine, course, "s1")["set"]
    answer(engine, first)
    path = engine._set_path(first)
    saved = json.loads(path.read_text())
    saved["problems"][0]["plan"]["steps"][0]["answer"] = "changed"
    path.write_text(json.dumps(saved))
    assert old(engine, check(engine, course, "s2")["set"]) == []


def test_trouble_with_old_questions_never_stops_a_check(engine, course, monkeypatch):
    answer(engine, check(engine, course, "s1")["set"])
    monkeypatch.setattr(engine, "_results", lambda *args: 1 / 0)
    assert "review_items" not in check(engine, course, "s2")


def test_in_exam_mode_both_parts_count_where_they_belong(engine, course):
    answer(engine, check(engine, course, "s1")["set"])
    made = check(engine, course, "s2")["set"]
    engine.exam_start(made, None)
    for step in ("q1", "q2", "q3"):
        engine.draft(made, "p1", step, "choices:0")
    engine.draft(made, "p2", "q1", "choices:1")
    engine.exam_submit(made)
    assert section(engine, course, "s2")["mastery"]["score"] == 1.0
    assert section(engine, course, "s1")["reviews"][0]["correct"] == 0


def test_statistics_file_an_old_question_under_its_own_section(engine, course):
    import stats
    answer(engine, check(engine, course, "s1")["set"])
    made = check(engine, course, "s2")["set"]
    answer(engine, made, "p2")
    worksheet = engine.load_set(made)
    problem = worksheet["problems"][-1]
    assert stats._place(worksheet, problem, problem["plan"]["steps"][0])["topic"] == "s1"


def test_a_syllabus_edit_keeps_reviews(engine, course):
    answer(engine, check(engine, course, "s1")["set"])
    made = check(engine, course, "s2")["set"]
    answer(engine, made, "p2")
    engine.courses.save_syllabus(course, [{"id": "c1", "title": "All", "sections": [{"id": "s1", "title": "New", "objectives": ["a"]}]}])
    assert len(section(engine, course, "s1")["reviews"]) == 1
