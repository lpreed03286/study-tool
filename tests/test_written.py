"""Written answers: points, strictness, partial credit, and one question when an answer is unclear."""
import json

import pytest

import prompts
import written
from engine import UserError
from test_engine import quiz, workers, world  # noqa: F401

POINTS = ["It falls toward Earth", "Its sideways speed carries it past the horizon"]


def marks(*met, **extra):
    return json.dumps({"points": [{"n": n, "point": f"point {n}", "met": m, "quote": ""} for n, m in enumerate(met, 1)],
                       "false": "", "question": "", "reason": "Look at the speed.", **extra})


def short(**extra):
    return {"kind": "short_answer", "prompt": "Why does a satellite stay up?", "objective": "Orbits", "answer": "It falls around Earth.",
            "nudge": "n", "method_hint": "m", "own_words": True, "points": POINTS, **extra}


def made(engine, *items, **extra):
    result = engine.create_set(quiz(list(items), **extra))
    assert result["created"], result
    return result["set"]


def answer(engine, claude, set_id, reply, work="It falls and keeps missing.", step="q1"):
    engine.own_method(set_id, "p1", step, work, "")
    claude.answer(reply)
    return engine.view(set_id)["problem"]["steps"]


@pytest.mark.parametrize("level, met, false, valid, credit", [
    ("strict", ("yes", "yes"), "", True, 1), ("strict", ("yes", "partly"), "", False, 0), ("strict", ("yes", "yes"), "wrong", False, 0),
    ("standard", ("yes", "partly"), "", True, .75), ("standard", ("yes", "no"), "", False, .5), ("standard", ("yes", "yes"), "wrong", True, 1),
    ("lenient", ("yes", "no"), "", True, .5), ("lenient", ("partly", "no"), "", False, .25)])
def test_the_same_marks_score_by_how_strict_it_is(level, met, false, valid, credit):
    got = written.read(marks(*met, false=false), {"points": POINTS}, level, "x", False)
    assert (got["valid"], got["credit"]) == (valid, credit)


@pytest.mark.parametrize("reply", ["no json", "{}", marks("yes"), marks("yes", "maybe"), '{"points": "all"}', '{"points": []}', '{"points": [1, 2]}'])
def test_a_reply_that_cant_be_read_is_no_verdict(reply):
    assert written.read(reply, {"points": POINTS}, "standard", "x", False)["valid"] is None


def test_a_quote_shows_only_if_the_student_wrote_it():
    reply = json.dumps({"points": [{"n": 1, "met": "yes", "quote": "It FALLS, toward earth"}, {"n": 2, "met": "yes", "quote": "sideways speed"}], "reason": "r"})
    got = written.read(reply, {"points": POINTS}, "standard", "it falls toward Earth forever", False)["points"]
    assert [p["quote"] for p in got] == ["It FALLS, toward earth", ""]


def test_unclear_asks_only_when_it_decides_the_result():
    ask = lambda level, *met, final=False: written.read(marks(*met, question="Which way?"), {"points": POINTS}, level, "x", final)  # noqa: E731
    assert ask("standard", "yes", "unclear")["question"] == "Which way?" and ask("standard", "yes", "unclear")["valid"] is None
    assert ask("lenient", "yes", "unclear")["valid"] is True, "half is enough, so it's right either way"
    assert ask("standard", "yes", "unclear", final=True)["credit"] == .75 and ask("strict", "yes", "unclear", final=True)["valid"] is False


def test_partial_credit_in_practice_hides_what_is_missing_until_its_right(world):  # noqa: F811
    engine, claude = world
    set_id = made(engine, short())
    step = engine.view(set_id)["problem"]["steps"][0]
    assert step["grading"] == "standard" and step["point_count"] == 2 and POINTS[0] not in json.dumps(engine.view(set_id))
    step = answer(engine, claude, set_id, marks("yes", "no"))[0]
    assert step["own"]["state"] == "invalid" and step["own"]["credit"] == .5 and step["attempts"] == 1
    assert [p["text"] for p in step["own"]["points"]] == [POINTS[0], ""] and POINTS[1] not in json.dumps(engine.view(set_id))
    step = answer(engine, claude, set_id, marks("yes", "partly"))[0]
    assert step["status"] == "correct" and step["own"]["credit"] == .75 and step["own"]["points"][1]["text"] == POINTS[1]


def test_an_unclear_answer_is_asked_about_once_and_costs_no_try(world):  # noqa: F811
    engine, claude = world
    set_id = made(engine, short(grading="strict"))
    step = answer(engine, claude, set_id, marks("yes", "unclear", question="Do you mean it moves sideways?"))[0]
    assert step["own"]["state"] == "unclear" and "sideways" in step["own"]["reason"] and step["attempts"] == 0
    assert '"unclear"' in claude.asks[-1]["prompt"]
    step = answer(engine, claude, set_id, marks("yes", "unclear", question="Again?"), "It falls, moving sideways")[0]
    assert "You already asked them: Do you mean" in claude.asks[-1]["prompt"] and '"unclear"' not in claude.asks[-1]["prompt"]
    assert step["own"]["state"] == "invalid" and step["attempts"] == 1


def test_strictness_goes_by_the_page_then_the_set_then_the_question(world):  # noqa: F811
    engine, claude = world
    set_id = made(engine, short(grading="strict"), short(prompt="And why not lower?"))
    levels = lambda: engine.view(set_id)["problem"]["steps"][0]["grading"]  # noqa: E731
    assert levels() == "strict" and engine.view(set_id)["set"]["grading"] == "" and engine.view(set_id)["set"]["written"]
    engine.set_grading(set_id, "p1", "lenient")
    assert levels() == "lenient" and engine.view(set_id)["set"]["grading"] == "lenient"
    assert answer(engine, claude, set_id, marks("yes", "no"))[0]["status"] == "correct"
    assert "Grade leniently" in claude.asks[-1]["prompt"]
    engine.set_grading(set_id, "p1", "")
    assert engine.view(set_id)["problem"]["steps"][1]["grading"] == "standard"
    whole = made(engine, short(grading="lenient"), grading="strict")
    assert engine.view(whole)["problem"]["steps"][0]["grading"] == "strict"
    with pytest.raises(UserError, match="strict"):
        engine.set_grading(set_id, "p1", "brutal")
    exact = made(engine, {"kind": "multiple_choice", "prompt": "?", "objective": "o", "options": ["a", "b"], "correct": 0, "nudge": "n", "method_hint": "m", "own_words": True})
    assert not engine.view(exact)["set"]["written"]


def test_an_exam_adds_up_partial_credit_and_never_asks(world):  # noqa: F811
    engine, claude = world
    set_id = made(engine, short(), short(prompt="Why not lower?"), short(prompt="Why not higher?"))
    engine.exam_start(set_id, None)
    assert engine.view(set_id)["problem"]["steps"][0]["grading"] == "standard"
    with pytest.raises(UserError):
        engine.set_grading(set_id, "p1", "lenient")
    for step in ("q1", "q2", "q3"):
        engine.exam_own(set_id, "p1", step, "It falls.", "")
    engine.exam_submit(set_id)
    asks = claude.asks[-3:]
    assert all('"unclear"' not in ask["prompt"] for ask in asks)
    for ask, reply in zip(asks, (marks("yes", "partly"), marks("yes", "no"), marks("yes", "yes"))):
        engine.ask_result(ask["id"], reply)
    exam = engine.view(set_id)["exam"]
    assert exam["score"]["correct"] == 2.25 and exam["score"]["total"] == 3 and exam["score"]["pending"] == 0
    assert [row["status"] for row in exam["problems"][0]["rows"]] == ["correct", "incorrect", "correct"]
    assert exam["problems"][0]["rows"][1]["points"][1]["text"] == POINTS[1], "an exam is over, so it says what was missing"


@pytest.mark.parametrize("extra, wrong", [({"points": ["x"] * 6}, "points"), ({"points": [""]}, "points"), ({"points": "one"}, "points"),
                                          ({"mistakes": [1]}, "mistakes"), ({"grading": "harsh"}, "grading")])
def test_bad_grading_fields_are_refused_with_the_reason(world, extra, wrong):  # noqa: F811
    engine, _ = world
    with_reason = engine.create_set(quiz([short(**extra)]))
    assert not with_reason["created"] and wrong in with_reason["failed"][0]["reason"]


def test_a_question_saved_without_points_gets_them_from_the_reference(world):  # noqa: F811
    engine, claude = world
    set_id = made(engine, {k: v for k, v in short().items() if k != "points"})
    step = answer(engine, claude, set_id, marks("yes", "yes"))[0]
    assert "First list the separate points" in claude.asks[-1]["prompt"]
    assert step["status"] == "correct" and [p["text"] for p in step["own"]["points"]] == ["point 1", "point 2"]


def test_the_prompt_carries_the_points_mistakes_and_passage():
    step = {"id": "q", "label": "Why?", "prompt": "", "answer": "A", "check": {"kind": "discussion", "concept": True}, "points": POINTS,
            "mistakes": ["No gravity up there"], "sources": [{"title": "Notes", "quote": "It is always falling"}]}
    text = prompts.concept_answer({"textbook": {}}, {"method": "course_items", "statement": "s", "topic": "t"}, step, "x", "strict")["prompt"]
    for wanted in (f"1. {POINTS[0]}\n2. {POINTS[1]}", "No gravity up there", "It is always falling", "Grade strictly"):
        assert wanted in text, wanted


def test_the_form_passes_strictness_only_with_written_questions(world):  # noqa: F811
    engine, _ = world
    form = {"kind": "quiz", "subject": "HIST 201", "topics": "Reconstruction", "types": ["short_answer"], "grading": "strict"}
    asked = prompts.new_set(engine._clean_form(form), "r")
    assert 'Pass grading "strict" to create_set' in asked
    assert "grading" not in prompts.new_set(engine._clean_form({**form, "types": ["multiple_choice"]}), "r")
    assert "grading" not in prompts.new_set(engine._clean_form({**form, "grading": ""}), "r")
    with pytest.raises(UserError, match="grading"):
        engine._clean_form({**form, "grading": "harsh"})
