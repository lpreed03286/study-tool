"""The Statistics page's numbers: what counts as right, how answers group, and the dated history."""
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import stats  # noqa: E402
from engine import UserError  # noqa: E402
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


def practiced(engine, claude, **place):
    engine.request_practice(place)
    return claude.asks[-1]["text"]


def test_practice_asks_for_the_weak_kinds_by_name_and_never_a_problem_already_made(tmp_path):
    five = [step(f"s{n}", type="trial_form") for n in range(5)]
    miss = {"attempts": 2, "last_wrong": "y=2"}
    save_set(tmp_path, "one", {"p1": ("frobenius", "Case 1", five), "p2": ("frobenius", "Case 2", five), "p3": ("frobenius", "Case 3", five[:1])},
             {**{("p1", f"s{n}"): ({} if n else miss) for n in range(5)}, **{("p2", f"s{n}"): miss for n in range(5)}, ("p3", "s0"): miss},
             textbook={"name": "Kreyszig", "edition": 10})
    save_set(tmp_path, "unanswered", {"p1": ("frobenius", "Case 9", five[:1])}, {})
    path = tmp_path / "sets" / "unanswered.json"
    path.write_text(path.read_text().replace('"statement": "y"', '"statement": "never answered"'))
    plan = stats.practice(tmp_path, "mae 692", "frobenius")
    assert [t["name"] for t in plan["targets"]] == ["Case 2", "Case 3"], "Case 1 is strong already, and one miss still counts"
    assert plan["form"]["kind"] == "worksheet" and plan["form"]["book"] == "Kreyszig" and plan["form"]["edition"] == "10" and plan["form"]["topics"] == "2.7"
    assert set(plan["about"]["known"]) == {"y", "never answered"} and plan["about"]["methods"] == ["frobenius"]
    assert len(plan["about"]["missed"]) == 3, "at most two from one problem"
    assert [t["name"] for t in stats.practice(tmp_path, "mae 692", "frobenius", "case 1")["targets"]] == ["Case 1"], "asked for by name"
    assert stats.practice(tmp_path, "mae 692")["title"] == "Frobenius" and stats.practice(tmp_path, "mae 692", step="trial form")["about"]["only_step"] == "Trial form"
    assert stats.practice(tmp_path, "mae 692", "exact") is None and stats.practice(tmp_path, "mae 692", kind="quiz") is None


def test_a_practice_worksheet_reaches_claude_like_the_new_form_and_can_be_retried(world):  # noqa: F811
    engine, claude = world
    set_id = make_set(engine, topic="MATH 201")
    engine.submit(set_id, "p1", "char_eq", "r^2+3r+7=0")
    with pytest.raises(UserError, match="nothing missed"):
        engine.request_practice({"class": "math 201", "topic": "first order linear"})
    shown = engine.practice_view({"class": "math 201"})
    assert shown["kind"] == "worksheet" and shown["count"] == 4 and shown["targets"][0]["name"] == "Undetermined coefficients"
    text = practiced(engine, claude, **{"class": "math 201", "topic": "undetermined coefficients", "count": 3})
    for wanted in ("make-set skill", "Practice button", "Topic: MATH 201", "Kreyszig", "Nonhomogeneous linear ODEs", "Use these methods: undetermined_coefficients",
                   "replaces study_plan", "Characteristic equation", "I answered: r^2+3r+7=0", "don't reuse them", UC["statement"], "concept questions: 3", "request_id"):
        assert wanted in text, wanted
    request = engine.home_view()["requests"][-1]
    assert request["form"]["practice"]["title"] == "Undetermined coefficients" and request["state"] == "waiting"
    engine.request_failed(request["id"], "stopped")
    engine.retry_request(request["id"])
    assert claude.asks[-1]["text"] == text
    with pytest.raises(UserError, match="from 1 to"):
        engine.request_practice({"class": "math 201", "count": 500})


def test_a_practice_quiz_keeps_to_the_same_sources(world, monkeypatch, tmp_path):  # noqa: F811
    engine, claude = world
    web = step("q1", "discussion", type="course_short_answer", objective_text="The wind", sources=[{"kind": "web", "url": "https://example.org/fire"}])
    truth = step("q2", "multiple_choice", type="course_choice", options=["True", "False"], objective_text="The wind", sources=[{"kind": "library", "file_id": "abc"}])
    wrong = {"attempts": 1, "correct": False, "own": {"work": "Rain\nand luck"}}
    save_set(engine.data, "quiz", {"p1": ("course_items", "x", [web])}, {("p1", "q1"): wrong}, topic="Fires")
    text = practiced(engine, claude, **{"class": "fires"})
    for wanted in ("make-quiz skill", "The wind", "objective", "I answered: Rain and luck", "use web sources", "https://example.org/fire", "only these, spread across the quiz: written answers"):
        assert wanted in text, wanted
    assert "study_plan" not in text
    (tmp_path / "in.txt").write_text("The wind dropped and the fire stopped.")
    monkeypatch.setitem(truth["sources"][0], "file_id", engine.library.add(tmp_path / "in.txt", "Fire.txt", {"class_name": "Fires"})["id"])
    save_set(engine.data, "quiz", {"p1": ("course_items", "x", [truth])}, {("p1", "q2"): {**wrong, "own": None, "last_wrong": "choices: 1"}}, topic="Fires")
    text = practiced(engine, claude, **{"class": "fires"})
    assert "every file in my library for the topic Fires" in text and "web sources" not in text and "true or false" in text and "I answered: False" in text


def test_answering_the_practice_counts_toward_the_same_weak_spot_with_a_date(world):  # noqa: F811
    engine, _ = world
    first = make_set(engine, [UC], topic="MATH 201")
    engine.submit(first, "p1", "char_eq", "r^2+3r+7=0")
    about = stats.practice(engine.data, "math 201", "undetermined coefficients")["about"]
    # What Claude makes from the message: the method and names as given, and a new problem.
    again = make_set(engine, [{**UC, "statement": "y''+3y'+2y=6e^{x}", "topic": about["kinds"][0], "method": about["methods"][0]}], topic="math 201", title="Practice")
    engine.submit(again, "p1", "char_eq", "r^2+3r+2=0")
    page = stats.view(engine.data, "math 201", "undetermined coefficients")
    assert [(g["name"], g["right"], g["total"]) for g in page["groups"]] == [(UC["topic"], 1, 2)]
    assert page["undated"] == 0 and page["weeks"][-1]["total"] == 2 and page["recent"]["total"] == 2


def due_after(data, monkeypatch, days, right=5, total=5):
    """Answers on these days before NOW, then the topic's row."""
    steps, results = [], {}
    for day in days:
        for n in range(total):
            name = f"d{day}n{n}"
            steps.append(step(name))
            results[("p1", name)] = {} if n < right else {"attempts": 2, "last_wrong": "x"}
            past(data, monkeypatch, NOW - day * 86400, "one", "p1", name, n < right, 1)
    save_set(data, "one", {"p1": ("exact", "Exact", steps)}, results)
    return stats.reviews(data, NOW)[0]


@pytest.mark.parametrize("days, right, due, on, wait", [
    ([0], 5, False, "2026-03-21", 3), ([3], 5, True, "2026-03-18", 3), ([2], 0, False, "2026-03-19", 3),
    ([10, 7], 5, True, "2026-03-18", 7),       # a good review on time lengthens the wait
    ([10, 9, 8], 5, True, "2026-03-13", 3),    # three days running is cramming
    ([33, 30, 20, 0], 5, False, "2026-04-22", 35), ([33, 30, 20, 0], 3, False, "2026-03-21", 3), ([33, 30, 20, 0], 2, False, "2026-03-21", 3)])
def test_a_topic_comes_back_after_longer_waits_while_it_goes_well(tmp_path, monkeypatch, days, right, due, on, wait):
    row = due_after(tmp_path, monkeypatch, days, right)
    assert (row["due"], row["on"], row["wait"]) == (due, on, wait)


def test_a_glance_doesnt_count_as_a_review(tmp_path, monkeypatch):
    due_after(tmp_path, monkeypatch, [5])
    saved = json.loads((tmp_path / "sets" / "one.json").read_text())
    save_set(tmp_path, "two", {"p1": ("exact", "Exact", [step("a")])}, {("p1", "a"): {}})
    past(tmp_path, monkeypatch, NOW, "two", "p1", "a", True, 1)
    assert saved and stats.reviews(tmp_path, NOW)[0]["due"], "one answer today, so it's still due"


def test_undated_topics_are_due_weakest_first_and_reviews_can_be_stopped(tmp_path):
    five = [step(f"s{n}") for n in range(5)]
    miss = {"attempts": 2, "last_wrong": "x"}
    save_set(tmp_path, "one", {"p1": ("exact", "Exact", five), "p2": ("frobenius", "Case 1", five)},
             {**{("p1", f"s{n}"): {} for n in range(5)}, **{("p2", f"s{n}"): miss for n in range(5)}})
    save_set(tmp_path, "two", {"p1": ("exact", "Exact", five)}, {("p1", "s0"): {}}, topic="Other")
    due = lambda: [(r["class_name"], r["name"]) for r in stats.reviews(tmp_path, NOW) if r["due"]]  # noqa: E731
    assert due() == [("MAE 692", "Frobenius"), ("MAE 692", "Exact"), ("Other", "Exact")]
    assert len(stats.view(tmp_path, "mae 692", now=NOW)["reviews"]) == 2 and len(stats.view(tmp_path, "mae 692", "exact", "exam", NOW)["reviews"]) == 1
    stats.set_reviews(tmp_path, "mae 692", "exact", False)
    assert due() == [("MAE 692", "Frobenius"), ("Other", "Exact")] and stats.practice(tmp_path, "mae 692", review=True, now=NOW)["title"] == "Frobenius"
    stats.set_reviews(tmp_path, "mae 692", "", False)
    assert due() == [("Other", "Exact")] and stats.practice(tmp_path, "mae 692", review=True, now=NOW) is None
    stats.set_reviews(tmp_path, "mae 692", "", True)
    assert due() == [("MAE 692", "Frobenius"), ("Other", "Exact")], "the topic turned off by itself stays off"


def test_a_review_goes_over_due_topics_even_with_nothing_missed(world):  # noqa: F811
    engine, claude = world
    five = [step(f"s{n}") for n in range(5)]
    save_set(engine.data, "one", {"p1": ("exact", "Exact ODE", five), "p2": ("frobenius", "Case 1", five)},
             {(p, f"s{n}"): {} for p in ("p1", "p2") for n in range(5)}, textbook={"name": "Kreyszig"})
    with pytest.raises(UserError, match="nothing missed"):
        engine.practice_view({"class": "mae 692"})
    shown = engine.practice_view({"class": "mae 692", "review": "1"})
    assert shown["review"] and shown["count"] == 2 and {t["name"] for t in shown["targets"]} == {"Exact", "Frobenius"}
    text = practiced(engine, claude, **{"class": "mae 692", "review": "1"})
    for wanted in ("Review button", "short review", "Title: Review: ", "Exact ODE", "Case 1", "replaces study_plan's allocation."):
        assert wanted in text, wanted
    assert "slip on" not in text and "<missed>" not in text and "weak spots" not in text
    one = engine.practice_view({"class": "mae 692", "topic": "exact", "review": "1"})
    assert [t["name"] for t in one["targets"]] == ["Exact"]


def test_a_review_covers_every_topic_even_when_one_has_many_kinds(tmp_path):
    five = [step(f"s{n}") for n in range(5)]
    miss = {"attempts": 2, "last_wrong": "x"}
    problems = {**{f"p{n}": ("frobenius", f"Case {n}", five) for n in range(8)}, "q": ("exact", "Exact ODE", five), "r": ("separable", "Separable ODE", five)}
    save_set(tmp_path, "one", problems, {(p, f"s{n}"): (miss if p[0] == "p" else {}) for p in problems for n in range(5)})
    plan = stats.practice(tmp_path, "mae 692", review=True, now=NOW)
    assert set(plan["about"]["kinds"][:3]) == {"Case 0", "Exact ODE", "Separable ODE"} and len(plan["about"]["kinds"]) == 6
    assert set(plan["about"]["methods"]) == {"frobenius", "exact", "separable"} and plan["form"]["count"] == 3


@pytest.mark.parametrize("review", [False, True])
def test_concept_questions_come_back_as_concept_questions(world, review):  # noqa: F811
    engine, claude = world
    asked = [step(f"q{n}", "discussion", type="concept_question") for n in range(3)]
    save_set(engine.data, "one", {"p1": ("concept_questions", "Which method", asked), "p2": ("exact", "Exact ODE", [step("a")])},
             {**{("p1", f"q{n}"): {"correct": False, "own": {"work": "Hm"}} for n in range(3)}, ("p2", "a"): {"attempts": 2, "last_wrong": "x"}}, textbook={"name": "Kreyszig"})
    text = practiced(engine, claude, **{"class": "mae 692", "topic": "concept questions", "review": review})
    assert "Kinds of questions, only these, spread across the quiz: concept questions" in text and "step-by-step" not in text and "Number of questions: 4" in text
    mixed = practiced(engine, claude, **{"class": "mae 692", "review": review})
    assert "step-by-step problems and concept questions" in mixed and "Leave out the concept" not in mixed


def exam_class(data, monkeypatch):
    """One topic in each state an exam can show, all in MAE 692."""
    five = [step(f"s{n}") for n in range(5)]
    many = [step(f"s{n}") for n in range(30)]
    miss = {"attempts": 2, "last_wrong": "x"}
    problems = {"weak": ("exact", "Exact ODE", five), "steady": ("bernoulli", "Bernoulli ODE", five), "old": ("separable", "Separable ODE", five),
                "good": ("frobenius", "Case 1", many), "few": ("ode_to_system", "Convert", five[:1]), "new": ("linear_system", "Saddle", five)}
    results = {**{("weak", f"s{n}"): miss for n in range(5)}, **{("steady", f"s{n}"): ({} if n < 3 else miss) for n in range(5)},
               **{("old", f"s{n}"): {} for n in range(5)}, ("few", "s0"): {}, **{("good", f"s{n}"): (miss if n < 14 else {}) for n in range(30)}}
    save_set(data, "one", problems, results, textbook={"name": "Kreyszig"})
    for n in range(30):  # Fourteen misses last month, then sixteen right yesterday.
        past(data, monkeypatch, NOW - (30 if n < 14 else 1) * 86400 + n, "one", "good", f"s{n}", n >= 14, 1)


def test_exam_readiness_goes_by_the_latest_answers_and_what_to_do_first(tmp_path, monkeypatch):
    exam_class(tmp_path, monkeypatch)
    keys = list(stats.class_topics(tmp_path, "mae 692"))
    assert len(keys) == 6
    made = stats.save_exam(tmp_path, "mae 692", "  Final  exam ", "2026-03-25", [*keys, "made up"])
    ahead = stats.readiness(tmp_path, NOW)[0]
    assert (ahead["name"], ahead["days"], ahead["ready"], ahead["class_name"]) == ("Final exam", 7, 1, "MAE 692")
    assert [(r["name"], r["state"]) for r in ahead["rows"]] == [("Exact", "weak"), ("Linear system", "untried"), ("ODE to system", "few"),
                                                               ("Bernoulli", "steady"), ("Separable", "refresh"), ("Frobenius", "ready")]
    good = ahead["rows"][-1]
    assert (good["right"], good["total"]) == (16, 20), "the oldest ten don't count anymore"
    assert stats.view(tmp_path, "mae 692", now=NOW)["exams"][0]["id"] == made["id"] and stats.view(tmp_path, "mae 692", "exact", now=NOW)["exams"] == []
    assert stats.view(tmp_path, "mae 692", now=NOW)["exam_topics"][0] == {"key": "bernoulli", "name": "Bernoulli"}
    later = NOW + 6 * 86400  # It went well on time, so it had a 7 day wait from yesterday.
    assert stats.readiness(tmp_path, later)[0]["ready"] == 0, "ready topics come due for review too"


def test_exams_are_saved_changed_ordered_and_deleted(tmp_path, monkeypatch):
    exam_class(tmp_path, monkeypatch)
    for name, day, topics, wrong in (("", "", ["exact"], "name"), ("Quiz", "soon", ["exact"], "date"), ("Quiz", "", ["nope"], "topic")):
        with pytest.raises(ValueError, match=wrong):
            stats.save_exam(tmp_path, "mae 692", name, day, topics)
    past_one = stats.save_exam(tmp_path, "mae 692", "Midterm", "2026-03-01", ["exact"])
    undated = stats.save_exam(tmp_path, "mae 692", "Someday", "", ["exact"])
    stats.save_exam(tmp_path, "mae 692", "Final", "2026-05-01", ["exact"])
    assert [e["name"] for e in stats.readiness(tmp_path, NOW)] == ["Final", "Someday", "Midterm"]
    stats.save_exam(tmp_path, "mae 692", "Makeup", "2026-03-19", ["frobenius"], undated["id"])
    assert [(e["name"], e["days"]) for e in stats.readiness(tmp_path, NOW)][0] == ("Makeup", 1)
    monkeypatch.setattr(stats.time, "time", lambda: NOW)
    assert stats.coming_up(tmp_path)["exam"] == {"name": "Makeup", "days": 1, "ready": 1, "topics": 1, "class": "mae 692"}
    stats.delete_exam(tmp_path, past_one["id"])
    with pytest.raises(ValueError, match="gone"):
        stats.save_exam(tmp_path, "mae 692", "Midterm", "", ["exact"], past_one["id"])
    assert len(stats.exams(tmp_path)) == 2


def test_practicing_for_an_exam_covers_whats_not_ready_and_a_practice_exam_covers_all(world, monkeypatch):  # noqa: F811
    engine, claude = world
    exam_class(engine.data, monkeypatch)
    monkeypatch.setattr(stats.time, "time", lambda: NOW)
    keys = list(stats.class_topics(engine.data, "mae 692"))
    exam = engine.save_exam({"class": "mae 692", "name": "Final", "date": "2026-03-25", "topics": keys})["id"]
    shown = engine.practice_view({"class": "mae 692", "exam": exam})
    assert [(t["name"], t["tried"]) for t in shown["targets"]] == [("Exact", True), ("Linear system", False), ("ODE to system", True)] and shown["count"] == 4
    text = practiced(engine, claude, **{"class": "mae 692", "exam": exam})
    assert "not ready for" in text and "Title: Practice: Final" in text and "Saddle" in text and "separable" not in text
    one = engine.practice_view({"class": "mae 692", "exam": exam, "topic": "linear system"})
    assert [t["name"] for t in one["targets"]] == ["Linear system"] and one["title"] == "Linear system, for Final" and one["steps"] == []
    mock = engine.practice_view({"class": "mae 692", "exam": exam, "mock": "1"})
    assert mock["mock"] and mock["count"] == 6 and len(mock["targets"]) == 6
    text = practiced(engine, claude, **{"class": "mae 692", "exam": exam, "mock": "1"})
    for wanted in ("practice exam for Final", "exam mode", "gives away the method", "Title: Practice exam: Final", "Exact ODE", "Bernoulli ODE", "Separable ODE", "Case 1", "Convert", "Saddle"):
        assert wanted in text, wanted
    assert "slip on" not in text and "<missed>" not in text and mock["steps"] == [], "a real exam isn't tilted to weak spots"
    ready = engine.save_exam({"class": "mae 692", "name": "Easy", "topics": ["frobenius"]})["id"]
    with pytest.raises(UserError, match="ready"):
        engine.practice_view({"class": "mae 692", "exam": ready})


def test_a_practice_exam_holds_quiz_topics_and_problems_together(world):  # noqa: F811
    engine, claude = world
    save_set(engine.data, "one", {"p1": ("exact", "Exact ODE", [step("a")]), "p2": ("concept_questions", "Which", [step("b", "discussion", type="concept_question")])}, {}, textbook={"name": "Kreyszig"})
    save_set(engine.data, "two", {"p1": ("course_items", "x", [step("q", "numeric", type="course_numeric", objective_text="Units")])}, {})
    exam = engine.save_exam({"class": "mae 692", "name": "Final", "topics": list(stats.class_topics(engine.data, "mae 692"))})["id"]
    shown = engine.practice_view({"class": "mae 692", "exam": exam, "mock": "1"})
    assert shown["kind"] == "worksheet" and len(shown["targets"]) == 3 and shown["count"] == 2, "concept questions are extra"
    text = practiced(engine, claude, **{"class": "mae 692", "exam": exam, "mock": "1"})
    assert "step-by-step problems, concept questions and numeric answers" in text and "put them in the course_items problem" in text and "Units" in text


def test_no_two_page_scripts_use_the_same_name():
    """The page's scripts share one set of names, so a second function quietly replaces the first."""
    web = Path(__file__).resolve().parent.parent / "web"
    names = [n for path in sorted(web.glob("*.js")) for n in re.findall(r"^(?:async )?(?:function|const|let|class) +(\w+)", path.read_text(), re.M)]
    assert len(names) > 100 and sorted({n for n in names if names.count(n) > 1}) == []
