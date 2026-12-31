"""The Statistics page's numbers: what counts as right, how answers group, and the dated history."""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import stats  # noqa: E402
from test_engine import FO, UC, make_set, workers, world  # noqa: E402, F401

NOW = datetime(2026, 3, 18, 12).timestamp()  # A Wednesday.


def step(step_id, kind="expr", **extra):
    return {"id": step_id, "type": extra.pop("type", "general_solution"), "label": step_id, "check": {"kind": kind}, **extra}


def save_set(data, set_id, problems, results, topic="MAE 692", **extra):
    """problems: {id: (method, variation, [steps])}. results: {(problem, step): record fields}."""
    for folder in ("sets", "progress"):
        (data / folder).mkdir(exist_ok=True)
    (data / "sets" / f"{set_id}.json").write_text(json.dumps({"id": set_id, "title": set_id, "topic": topic, **extra, "problems": [
        {"id": pid, "method": method, "topic": sort, "section": "2.7", "statement": "y", "plan": {"steps": steps}}
        for pid, (method, sort, steps) in problems.items()]}))
    saved = {}
    for (pid, sid), record in results.items():
        saved.setdefault(pid, {"steps": {}})["steps"][sid] = {"correct": True, "attempts": 1, "hint_level": 0, "last_wrong": "", "own": None, **record}
    (data / "progress" / f"{set_id}.json").write_text(json.dumps({"problems": saved}))


def past(data, monkeypatch, at, *args, **kwargs):
    monkeypatch.setattr(stats.time, "time", lambda: at)
    stats.History(data).add(*args, **kwargs)


def test_right_means_the_first_try_without_the_answer_shown(tmp_path):
    steps = [step(name) for name in "abcdef"]
    save_set(tmp_path, "one", {"p1": ("exact", "Exact", steps)}, {
        ("p1", "a"): {}, ("p1", "b"): {"hint_level": 2}, ("p1", "c"): {"hint_level": 3}, ("p1", "d"): {"attempts": 2, "last_wrong": "x"},
        ("p1", "e"): {"attempts": 1, "correct": False, "last_wrong": "x"}, ("p1", "f"): {"attempts": 0, "correct": False}})
    page = stats.view(tmp_path, now=NOW)
    assert (page["summary"]["right"], page["summary"]["total"]) == (2, 5), "a hint is fine; an unanswered step doesn't count"
    assert page["undated"] == 5 and page["weeks"] == [] and page["summary"]["last"] is None


def test_a_class_opens_on_its_topics_and_a_topic_on_its_kinds_of_problem(tmp_path):
    five = [step(f"s{n}", type="ode_step") for n in range(5)]
    miss = {"attempts": 2, "last_wrong": "y=2"}
    save_set(tmp_path, "one", {"p1": ("frobenius", "Case 1", five), "p2": ("frobenius", "Case 2", five), "p3": ("ode_to_system", "Convert", five[:1])},
             {**{("p1", f"s{n}"): {} for n in range(5)}, **{("p2", f"s{n}"): miss for n in range(5)}, ("p3", "s0"): miss})
    save_set(tmp_path, "two", {"p1": ("frobenius", "Case 1", five[:1])}, {("p1", "s0"): {}}, topic="mae-692")
    everything = stats.view(tmp_path, now=NOW)
    assert [(g["key"], g["name"], g["topics"], g["total"]) for g in everything["groups"]] == [("mae 692", "MAE 692", 2, 12)], "spelled two ways, one class"
    inside = stats.view(tmp_path, "mae 692", now=NOW)
    assert [(g["name"], g["right"], g["total"], g["level"]) for g in inside["groups"]] == [("Frobenius", 6, 11, "weak"), ("ODE to system", 0, 1, "few")]
    assert [g["name"] for g in inside["next"]] == ["Frobenius"] and inside["strengths"] == [] and inside["missed"] == []
    topic = stats.view(tmp_path, "mae 692", "frobenius", now=NOW)
    assert [g["name"] for g in topic["next"]] == ["Case 2"] and [g["name"] for g in topic["strengths"]] == ["Case 1"]
    assert topic["class_name"] == "MAE 692" and topic["topic_name"] == "Frobenius" and topic["steps"][0]["name"] == "ODE step"
    assert topic["missed_total"] == 5 and topic["missed"][0]["theirs"] == {"math": "y=2"} and topic["missed"][0]["fixed"]


def test_quizzes_group_by_section_and_objective_and_show_the_option_picked(tmp_path):
    choice = step("q1", "multiple_choice", type="course_choice", options=["A node", "An antinode"], objective_text="Nodes")
    words = step("q2", "discussion", type="course_short_answer", objective_text="Waves")
    save_set(tmp_path, "quiz", {"p1": ("course_items", "x", [choice, words])}, topic="Physics", results={
        ("p1", "q1"): {"attempts": 1, "correct": False, "last_wrong": "choices: 1"},
        ("p1", "q2"): {"attempts": 1, "correct": False, "own": {"work": "It moves"}}})
    save_set(tmp_path, "sheet", {"p1": ("exact", "Exact", [step("a")])}, {("p1", "a"): {}})
    save_set(tmp_path, "check", {"p1": ("course_items", "x", [choice])}, {("p1", "q1"): {}}, topic="Course", course={"id": "c"})
    page = stats.view(tmp_path, now=NOW)
    assert [k["id"] for k in page["kinds"]] == ["worksheet", "quiz", "course"]
    only = stats.view(tmp_path, kind="quiz", now=NOW)
    assert only["summary"]["total"] == 2 and len(only["kinds"]) == 3, "the other kinds can still be chosen"
    topic = stats.view(tmp_path, "physics", "2 7", "quiz", now=NOW)
    assert {g["name"] for g in topic["groups"]} == {"Nodes", "Waves"} and {g["name"] for g in topic["steps"]} == {"Choice", "Short answer"}
    assert sorted(m["theirs"]["text"] for m in topic["missed"]) == ["An antinode", "It moves"]


def test_the_history_dates_answers_by_week_and_keeps_exams(tmp_path, monkeypatch):
    steps = [step(name) for name in "abc"]
    save_set(tmp_path, "one", {"p1": ("exact", "Exact", steps)}, {("p1", "a"): {}, ("p1", "b"): {"attempts": 2, "last_wrong": "x"}, ("p1", "c"): {}}, created_at=NOW - 40 * 86400)
    past(tmp_path, monkeypatch, NOW - 50 * 86400, "one", "p1", "a", True, 1)  # an earlier set with the same name
    past(tmp_path, monkeypatch, NOW - 14 * 86400, "one", "p1", "a", True, 1)
    past(tmp_path, monkeypatch, NOW - 86400, "one", "p1", "b", False, 1)
    past(tmp_path, monkeypatch, NOW, "one", "p1", "b", True, 2)
    past(tmp_path, monkeypatch, NOW, "one", "p1", "c", False, 1, exam=True)
    past(tmp_path, monkeypatch, NOW, "gone", "p1", "c", False, 1, exam=True)
    page = stats.view(tmp_path, now=NOW)
    assert [(w["start"], w["right"], w["total"]) for w in page["weeks"]] == [("2026-03-02", 1, 1), ("2026-03-09", 0, 0), ("2026-03-16", 0, 2)]
    assert page["undated"] == 1 and page["summary"]["total"] == 4 and page["recent"]["total"] == 2
    assert stats.view(tmp_path, kind="exam", now=NOW)["summary"]["total"] == 1


def test_an_answer_given_the_moment_a_set_is_made_still_counts(tmp_path, monkeypatch):
    save_set(tmp_path, "one", {"p1": ("exact", "Exact", [step("a")])}, {}, created_at=NOW + 0.04)
    past(tmp_path, monkeypatch, NOW + 0.041, "one", "p1", "a", True, 1, exam=True)
    assert stats.view(tmp_path, now=NOW + 1)["summary"]["total"] == 1


def test_the_history_survives_a_cut_line_and_a_sync_copy(tmp_path):
    history = stats.History(tmp_path)
    history.add("one", "p1", "a", True, 1)
    whole = history.path.read_text()
    history.path.with_name("other.sync-conflict-1.jsonl").write_text(whole)
    with open(history.path, "a") as out:
        out.write('{"at": 12')
    history.add("one", "p1", "b", False, 1)
    assert [(r["step"], r["right"]) for r in history.rows()] == [("a", True), ("b", False)]


def test_nothing_answered_yet(tmp_path):
    page = stats.view(tmp_path)
    assert page["groups"] == [] and page["summary"]["total"] == 0 and page["kinds"] == []
    assert stats.view(tmp_path, "none", "none")["class_name"] == ""


def test_every_way_of_answering_is_written_down(world):  # noqa: F811
    engine, claude = world
    set_id = make_set(engine)
    engine.submit(set_id, "p1", "char_eq", "r^2+3r+7=0")
    engine.submit(set_id, "p1", "char_eq", "r^2+3r+2=0")
    engine.own_method(set_id, "p1", "roots", "I factored it.", "-1,-2")
    claude.answer('{"valid": true, "reason": "Yes."}')
    engine.own_method(set_id, "p2", "standard", "I guessed.", "")
    claude.answer('{"valid": false, "reason": "No."}')
    rows = [(r["problem"], r["step"], r["right"], r["try"], r["exam"]) for r in engine.history.rows()]
    assert rows == [("p1", "char_eq", False, 1, False), ("p1", "char_eq", True, 2, False), ("p1", "roots", True, 1, False), ("p2", "standard", False, 1, False)]

    exam_set = make_set(engine, [FO], title="Exam")
    engine.exam_start(exam_set, None)
    engine.draft(exam_set, "p1", "standard", "y'+2y=e^{x}")
    engine.exam_own(exam_set, "p1", "mu", "By inspection.", "e^{2x}")
    engine.exam_submit(exam_set)
    before = len(engine.history.rows())
    claude.answer('{"valid": true, "reason": "Yes."}')
    exam = {r["step"]: r["right"] for r in engine.history.rows() if r["exam"]}
    assert len(engine.history.rows()) == before + 1 and exam["standard"] and exam["mu"] and not exam["general"], "a blank is a miss"
    engine.exam_close(exam_set)
    page = stats.view(engine.data, kind="exam")
    assert page["summary"]["total"] == len(exam) and page["weeks"][-1]["total"] == len(exam), "closing the exam keeps its answers"
    engine.delete_items([{"kind": "set", "id": exam_set}])
    assert stats.view(engine.data, kind="exam")["summary"]["total"] == 0
