"""GD&T symbols, frames and drawings, and the kinds of questions that use them."""
import json

import pytest

import gdt
import prompts
from course_items import build_course_items, evaluate
from documents import build_blocks
from engine import Engine, UserError
from grade import grade
from library import Library
from methods import NotApplicable
from server import Worker
from verify import verify_plan


@pytest.fixture(scope="module")
def workers():
    pool = {"grade": Worker("grading"), "build": Worker("verification")}
    yield pool
    for worker in pool.values():
        worker.stop()


@pytest.fixture
def engine(tmp_path, workers):
    made = Engine(tmp_path / "data", lambda which, op, args, timeout: workers[which].call(op, args, timeout), lambda event: made.sent.append(event))
    made.sent = []
    return made


def item(kind, **fields):
    return {"kind": kind, "prompt": "A question?", "objective": "Position", "nudge": "n", "method_hint": "m", "own_words": True, **fields}


def steps(*items):
    plan = build_course_items({"items": list(items)}, {})
    verify_plan(plan)  # Every key passes its own check, and a wrong answer doesn't.
    return plan["steps"]


PLATE = {"size": [120, 70], "alt": "A plate with a hole.", "items": [
    {"rect": [20, 15, 70, 35]}, {"circle": [38, 32, 5]}, {"center": [38, 32, 5]},
    {"dim": "x", "from": [20, 15], "to": [38, 27], "at": 7, "text": "18", "basic": True},
    {"leader": [41, 28], "to": [100, 24], "lines": ["[gdt: diameter]10 ±0.1", "[fcf: position | dia 0.25 (M) | A | B]"], "datum": "D"},
    {"datum": "B", "at": [50, 50], "side": "down"}, {"label": "1", "at": [60, 40]}]}


# --- Frames -------------------------------------------------------------------

@pytest.mark.parametrize("frame", [
    "position | dia 0.25 (M) | A | B (M) | C", "position | dia 0.8 (M) | A | B | C // dia 0.25 (M) | A", "flatness | 0.1/25x25",
    "profile of a surface | 0.5 (U) 0.1 | A-B", "position | dia 0.4 (M) (P) 14 | A", "perpendicularity | dia 0 (M) dia 0.1 max | A", "position | sph dia 0.5 | A",
])
def test_frames_that_can_be_drawn(frame):
    gdt.check_rules(gdt.parse(frame))
    assert gdt.check_text(f"See [fcf: {frame}] here.")


@pytest.mark.parametrize("frame, why", [
    ("concentricity | dia 0.1 | A", "starts with one of"), ("position", "needs a tolerance"), ("position | big | A", "isn't a tolerance"),
    ("position | dia 0.1 (Q) | A", "isn't a modifier"), ("position | dia 0.1 (P) | A", "needs a value"), ("position | dia 0.1 | A | B | C | D", "at most three"),
    ("position | dia 0.1 | 5", "isn't a datum"), ("position | dia 0.1 (M) (L) | A", "can't both"),
])
def test_frames_that_are_refused(frame, why):
    with pytest.raises(gdt.GdtError, match=why):
        gdt.parse(frame)


@pytest.mark.parametrize("frame, why", [
    ("flatness | 0.1 | A", "never references a datum"), ("perpendicularity | 0.1", "needs at least one"), ("total runout | 0.1", "needs at least one"),
    ("profile of a surface | 0.1 (M) | A", "can't be modified"), ("cylindricity | dia 0.1", "isn't a diameter"), ("position | dia 0.1 | A | A", "twice"),
])
def test_an_answer_key_has_to_follow_the_standard(frame, why):
    with pytest.raises(gdt.GdtError, match=why):
        gdt.check_rules(gdt.parse(frame))
    with pytest.raises(NotApplicable, match=why):
        steps(item("control_frame", answer=frame))
    gdt.check_text(f"[fcf: {frame}]")  # Still fine in a question about mistakes.


def test_marks_in_text_are_checked_but_quotes_arent():
    for text in ("[gdt: flatnes]", "[gdt: flatness", "[fcf: wobble | 1]"):
        with pytest.raises(NotApplicable):
            steps(item("multiple_choice", options=[text, "b"], correct=1))
    made = steps(item("multiple_choice", options=["[gdt: flatness]", "[gdt: datum A]"], correct=1, sources=[{"quote": "[gdt: whatever the page says"}]))
    assert made[0]["answer"] == "[gdt: datum A]"


def test_a_built_frame_is_compared_by_compartment():
    check = steps(item("control_frame", answer="[fcf: position | dia 0.25 (M) | A | B (M) | C]"))[0]["check"]
    assert grade(check, "position | dia .250 (M) | a | B(M) | C").status == "correct"
    for given, said in (("position | 0.25 (M) | A | B (M) | C", "shape of the tolerance zone"), ("position | dia 0.25 | A | B (M) | C", "modifiers on the tolerance"),
                        ("position | dia 0.25 (M) | B (M) | A | C", "the order of the datum references"), ("position | dia 0.25 (M) | A | B | C", "modifiers on the datum references"),
                        ("perpendicularity | dia 0.5 (M) | A", "geometric characteristic, the tolerance value and the datum references")):
        result = grade(check, given)
        assert result.status == "incorrect" and said in result.message, given
    assert grade(check, "position | | A").status == "restate"


# --- The other kinds ------------------------------------------------------------

def test_matching():
    made = steps(item("match", pairs=[{"left": "[gdt: flatness]", "right": "Flatness"}, {"left": "[gdt: position]", "right": "Position"}], extra=["Runout"]))[0]
    assert sorted(made["options"]) == ["Flatness", "Position", "Runout"]
    right = ",".join(map(str, made["check"]["correct"]))
    assert grade(made["check"], f"match:{right}").status == "correct"
    half = f"match:{made['check']['correct'][0]},{made['options'].index('Runout')}"
    assert grade(made["check"], half).message == "1 of 2 are right." and "Runout" in grade(made["check"], half).readback
    assert grade(made["check"], "match:0,").status == "restate" and grade(made["check"], "nonsense").status == "restate"
    with pytest.raises(NotApplicable, match="the same"):
        steps(item("match", pairs=[{"left": "a", "right": "x"}, {"left": "b", "right": "x"}]))


def test_putting_in_order():
    made = steps(item("order", sequence=["Primary", "Secondary", "Tertiary"]))[0]
    assert made["options"] != ["Primary", "Secondary", "Tertiary"], "never shown already solved"
    assert made["options"] == steps(item("order", sequence=["Primary", "Secondary", "Tertiary"]))[0]["options"], "the same after a rebuild"
    assert grade(made["check"], "order:" + ",".join(map(str, made["check"]["correct"]))).status == "correct"
    wrong = grade(made["check"], "order:" + ",".join(map(str, reversed(made["check"]["correct"]))))
    assert wrong.status == "incorrect" and "from place 1" in wrong.message
    assert grade(made["check"], "order:0,0,1").status == "restate"


def test_finding_the_mistake():
    made = steps(item("find_mistake", lines=["[fcf: flatness | 0.1]", "[fcf: flatness | 0.1 | A]"], wrong=1, why="Form never takes a datum."))[0]
    assert grade(made["check"], "choices:1").status == "correct" and grade(made["check"], "choices:0").status == "incorrect"
    assert "Form never takes a datum." in made["answer"]
    with pytest.raises(NotApplicable, match="why"):
        steps(item("find_mistake", lines=["a", "b"], wrong=1))


BONUS = [{"prompt": "What is the bonus?", "name": "bonus", "formula": "10.3 - 10.1", "answer": 0.2, "unit": "mm", "tolerance": {"absolute": 0.001}},
         {"prompt": "What is the total tolerance?", "formula": "0.25 + bonus", "answer": "0.45", "unit": "mm", "tolerance": {"absolute": 0.001}}]


def test_a_calculation_is_graded_by_part_and_its_arithmetic_is_checked():
    made = steps(item("calculation", parts=BONUS, drawing=PLATE), item("multiple_choice", options=["a", "b"], correct=0))
    assert [s["id"] for s in made] == ["q1", "q2", "q3"] and [s["type"] for s in made][:2] == ["course_calculation"] * 2
    assert made[0]["label"].startswith("A question? Part 1 of 2") and made[1]["label"].startswith("Part 2 of 2")
    assert len(made[0]["figures"]) == 1 and not made[1].get("figures")
    assert grade(made[1]["check"], "0.45").status == "correct"
    with pytest.raises(NotApplicable, match="its formula gives 0.45, not 0.35"):
        steps(item("calculation", parts=[BONUS[0], {**BONUS[1], "answer": 0.35}]))
    with pytest.raises(NotApplicable, match="values named so far"):
        steps(item("calculation", parts=[BONUS[1]]))


@pytest.mark.parametrize("formula", ["__import__('os')", "(1).real", "9**999", "x", "1/0", "'a'*3", "(-8)**0.5", "max([1])"])
def test_a_formula_is_only_arithmetic(formula):
    with pytest.raises(NotApplicable):
        evaluate(formula, {})


def test_formulas_work_out():
    assert evaluate("2*sqrt(0.3^2 + d**2)", {"d": 0.4}) == pytest.approx(1.0) and evaluate("degrees(pi)", {}) == pytest.approx(180)


def test_another_unit_of_the_same_kind_is_converted():
    check = {"kind": "numeric", "value": 12.7, "unit": "mm", "absolute": 0.01, "relative": None}
    assert grade(check, "0.5 in").status == "correct" and grade(check, "1.27\\,\\mathrm{cm}").status == "correct"
    assert grade(check, "0.5").status == "incorrect" and grade(check, "12.7 mm").status == "correct" and grade(check, "12.7 deg").status == "restate"


# --- Drawings and pictures --------------------------------------------------------

def test_a_drawing_is_checked_and_described_in_words():
    made = gdt.drawing(PLATE)
    assert made["kind"] == "drawing" and made["items"][0] == {"rect": [20, 15, 70, 35], "style": "visible"}
    words = gdt.in_words(made)
    assert "A plate with a hole." in words and "position | dia 0.25 (M) | A | B" in words and "datum feature B" in words
    for broken, why in (({"items": [{"rect": [1, 2, 3]}]}, "item 1: rect takes 4 numbers"), ({"alt": ""}, "needs alt"), ({"items": [{"blob": 1}]}, "is one of"),
                        ({"items": [{"dim": "x", "from": [0, 0], "to": [9, 0], "text": "9"}]}, "needs `at`"), ({"items": [{"text": "x", "at": [9000, 0]}]}, "far outside"),
                        ({"items": [{"line": [0, 0, float("nan"), 1]}]}, "4 numbers"), ({"items": [{"text": "[gdt: nope]", "at": [1, 1]}]}, "isn't a symbol")):
        with pytest.raises(gdt.GdtError, match=why):
            gdt.drawing({**PLATE, **broken})


def test_documents_take_drawings_and_symbols():
    built = build_blocks([{"type": "drawing", "drawing": PLATE}, {"type": "text", "text": "Use [gdt: flatness]."}], {}, {})
    assert built["failed"] == [] and built["blocks"][0]["figure"]["kind"] == "drawing"
    assert "A plate with a hole." in prompts._doc_block_text(built["blocks"][0])
    failed = build_blocks([{"type": "text", "text": "[gdt: nope]"}, {"type": "picture", "picture": {"library": "x"}}], {}, {})["failed"]
    assert "isn't a symbol" in failed[0]["reason"] and "library file" in failed[1]["reason"]


@pytest.fixture
def standard(engine, tmp_path):
    """A library document that came with one picture."""
    folder = tmp_path / "S"
    folder.mkdir()
    import zipfile
    from bundle import ZipBundle
    with zipfile.ZipFile(tmp_path / "s.zip", "w") as archive:
        archive.writestr("Std.md", "A hole and its tolerance are shown here in full.\n![Figure 1 The answer](a.png)\n")
        archive.writestr("a.png", b"\x89PNG picture")
    engine.library.add_bundle(ZipBundle(tmp_path / "s.zip"), {"class_name": "Drafting"})
    return engine.library.all()[0]


def test_a_question_can_show_a_library_figure(engine, standard):
    problem = {"statement": "\\text{Q}", "method": "course_items", "section": "1", "topic": "t"}
    shown = item("multiple_choice", options=["a", "b"], correct=0, picture={"library": standard["id"], "figure": "0001.png", "caption": "A hole"})
    made = engine.create_set({"title": "Q", "textbook": {}, "problems": [{**problem, "items": [shown]}]})
    assert made["created"], made
    figure = engine.view(made["set"])["problem"]["steps"][0]["figures"][0]
    assert (figure["kind"], figure["caption"], figure["page"]) == ("picture", "A hole", 1)
    assert engine.source_file(figure["file"]).read_bytes() == b"\x89PNG picture"
    engine.library.delete(standard["id"])
    assert engine.source_file(figure["file"]), "it stays when the file goes"
    lost = engine.create_set({"title": "Q", "textbook": {}, "problems": [{**problem, "items": [shown]}]})
    assert not lost["created"] and "item 1" in lost["failed"][0]["reason"]


def test_a_guide_can_show_one_too_and_says_when_it_cant(engine, standard):
    def make(name):
        return engine.create_doc({"kind": "equation_sheet", "title": "S", "blocks": [{"type": "picture", "picture": {"library": standard["id"], "figure": name}}]})
    assert make("../../meta.json")["created"] is False and "has no picture" in make("0009.png")["failed"][0]["reason"]
    made = make("0001.png")
    assert made["created"] and engine.load_doc(made["doc"])["blocks"][0]["figure"]["caption"] == "Figure 1 The answer"
    assert engine.read_doc(made["doc"])["blocks"][0]["picture"] == {"library": standard["id"], "figure": "0001.png"}


# --- In a worksheet ----------------------------------------------------------------

@pytest.fixture
def quiz(engine):
    items = [item("control_frame", answer="position | dia 0.25 (M) | A", drawing=PLATE), item("order", sequence=["one", "two", "three"]),
             item("match", pairs=[{"left": "a", "right": "x"}, {"left": "b", "right": "y"}]), item("calculation", parts=BONUS),
             item("find_mistake", lines=["right", "wrong"], wrong=1, why="Because."), item("short_answer", answer="Because of [gdt: mmc].", drawing=PLATE)]
    made = engine.create_set({"title": "Kinds", "textbook": {}, "problems": [{"statement": "\\text{K}", "method": "course_items", "section": "1", "topic": "t", "items": items}]})
    assert made["created"], made
    return made["set"]


def test_every_kind_works_through_the_worksheet(engine, quiz):
    def now():
        return engine.view(quiz)["problem"]["steps"][-1]
    first = now()
    assert first["input"] == "control_frame" and first["figures"][0]["kind"] == "drawing" and "answer" not in first and "frame" not in first
    wrong = engine.submit(quiz, "p1", "q1", "flatness | 0.1")["problem"]["steps"][-1]
    assert wrong["feedback"] == "incorrect" and "geometric characteristic" in wrong["message"]
    engine.explain(quiz, "p1", "q1")
    asked = engine.sent[-1]["prompt"]
    assert "[fcf: flatness | 0.1]" in asked and "A plate with a hole." in asked and "is a feature control frame" in asked
    engine.submit(quiz, "p1", "q1", "position | dia 0.25 (M) | A")
    plan = engine.load_set(quiz)["problems"][0]["plan"]["steps"]
    for step_id, word, kind in (("q2", "order", "order"), ("q3", "match", "match")):
        assert now()["input"] == kind and sorted(now()["options"]) and "correct" not in now()
        key = next(s for s in plan if s["id"] == step_id)["check"]["correct"]
        engine.submit(quiz, "p1", step_id, f"{word}:" + ",".join(map(str, key)))
    for step_id, answer in (("q4", "0.2"), ("q5", "0.45 mm"), ("q6", "choices:1")):
        assert now()["id"] == step_id
        engine.submit(quiz, "p1", step_id, answer)
    assert now()["input"] == "discussion"
    engine.own_method(quiz, "p1", "q7", "More material.", "")
    assert "A plate with a hole." in engine.sent[-1]["prompt"]


def test_an_exam_shows_what_was_answered_in_words(engine, quiz):
    engine.exam_start(quiz, None)
    engine.draft(quiz, "p1", "q1", "flatness | 0.1")
    engine.draft(quiz, "p1", "q6", "choices:0")
    engine.exam_submit(quiz)
    rows = engine.view(quiz)["exam"]["problems"][0]["rows"]
    assert rows[0]["answer"] == "[fcf: flatness | 0.1]" and rows[5]["answer"] == "right" and rows[0]["key_format"] == "text"


def test_statistics_know_the_kinds(engine, quiz):
    import stats
    engine.submit(quiz, "p1", "q1", "flatness | 0.1")
    used = stats.answers(engine.data)
    assert stats._item_types(used) == ["control_frame"] and "building feature control frames" in prompts._type_list(["control_frame"])


def test_a_missed_answer_reads_as_words_on_the_statistics_page():
    import stats
    frame, match = steps(item("control_frame", answer="flatness | 0.1"), item("match", pairs=[{"left": "a", "right": "x"}, {"left": "b", "right": "y"}]))
    assert stats._their_answer(frame, {"last_wrong": "flatness | 0.2"}) == {"text": "[fcf: flatness | 0.2]"}
    x, y = (match["options"].index(name) for name in "xy")
    assert stats._their_answer(match, {"last_wrong": f"match:{y},{x}"}) == {"text": "a \u2192 y; b \u2192 x"}


def test_the_form_offers_the_new_kinds():
    from engine import ITEM_TYPES
    from pathlib import Path
    page = (Path(__file__).parent.parent / "web" / "index.html").read_text()
    for kind in ITEM_TYPES:
        assert f'name="new-type" value="{kind}"' in page and kind in prompts.TYPE_NAMES
