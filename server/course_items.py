"""Quiz and course check items. Short answers are judged by Claude, like concept questions. Every other
kind is graded exactly by the server: multiple choice, numeric, matching, putting in order, finding a
mistake, calculations in parts, and building a feature control frame. A section's math practice uses
the ordinary repertoire methods instead, so this needs no repertoire check."""
from __future__ import annotations

import ast
import math
import random
import re

import gdt
import written
from methods import NotApplicable, make_step

KINDS = ("multiple_choice", "numeric", "short_answer", "match", "order", "find_mistake", "calculation", "control_frame")
MAX_PARTS = 8
MAX_ITEMS = 20
MAX_OPTIONS = 8
ITEM_FIELDS = ("prompt", "objective", "nudge", "method_hint")


def slug(text: str, limit: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:limit].strip("-") or "objective"


def _number(value, what: str) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        raise NotApplicable(f"{what} has to be a number, like 9.81 or 1.5e-3")
    if not math.isfinite(number):
        raise NotApplicable(f"{what} has to be a finite number")
    return number


FUNCTIONS = {"sqrt": math.sqrt, "abs": abs, "min": min, "max": max, "sin": math.sin, "cos": math.cos, "tan": math.tan,
             "asin": math.asin, "acos": math.acos, "atan": math.atan, "hypot": math.hypot, "radians": math.radians, "degrees": math.degrees}
OPERATORS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}


def evaluate(formula: str, values: dict[str, float]) -> float:
    """Arithmetic only, so the answer key's own numbers can be checked by working them out again."""
    def work(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in {**values, "pi": math.pi}:
            return {**values, "pi": math.pi}[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](work(node.left), work(node.right))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            power = work(node.right)
            if abs(power) > 20:
                raise NotApplicable("a power in the formula is too large")
            return work(node.left) ** power
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -work(node.operand) if isinstance(node.op, ast.USub) else work(node.operand)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and not node.keywords:
            return float(FUNCTIONS[node.func.id](*map(work, node.args)))
        known = ", ".join(values) or "none yet"
        raise NotApplicable(f"the formula can only use numbers, + - * / **, {', '.join(FUNCTIONS)}, pi and the values named so far ({known})")

    if len(str(formula)) > 300:
        raise NotApplicable("the formula is too long")
    try:
        result = work(ast.parse(str(formula).strip().replace("^", "**"), mode="eval").body)
    except (SyntaxError, ZeroDivisionError, ValueError, TypeError, OverflowError) as problem:
        raise NotApplicable(f"the formula {formula!r} can't be worked out: {problem}") from None
    if isinstance(result, complex) or not math.isfinite(result):
        raise NotApplicable(f"the formula {formula!r} doesn't give a number")
    return result


def _shuffled(things: list, seed: str) -> list:
    """Mixed up the same way every time, and never left in the order of the key."""
    mixed = list(things)
    shuffle = random.Random(seed)
    for _ in range(20):
        shuffle.shuffle(mixed)
        if mixed != things:
            break
    return mixed


def _texts(value, what: str, least: int, most: int) -> list[str]:
    found = [str(entry).strip() for entry in value] if isinstance(value, list) else []
    if not least <= len(found) <= most or not all(found):
        raise NotApplicable(f"{what} takes {least} to {most} non-empty entries")
    if len(set(found)) != len(found):
        raise NotApplicable(f"two entries in {what} are the same")
    return found


def _match_step(step_id: str, item: dict) -> dict:
    pairs = item.get("pairs") or []
    if not isinstance(pairs, list) or not all(isinstance(pair, dict) for pair in pairs):
        raise NotApplicable('`pairs` is a list like {"left": "...", "right": "..."}')
    left = _texts([pair.get("left") or "" for pair in pairs], "the left of `pairs`", 2, MAX_OPTIONS)
    right = _texts([pair.get("right") or "" for pair in pairs], "the right of `pairs`", 2, MAX_OPTIONS)
    extra = [str(entry).strip() for entry in item.get("extra") or []]
    everything = _texts([*right, *extra], "the right of `pairs` with `extra`", 2, MAX_OPTIONS + 4)
    options = _shuffled(everything, item["prompt"])
    step = make_step(step_id, "course_match", item["prompt"], "Choose what goes with each one.",
                     "; ".join(f"{a} \u2192 {b}" for a, b in zip(left, right)),
                     {"kind": "match", "left": left, "options": options, "correct": [options.index(entry) for entry in right]},
                     item["nudge"], item["method_hint"], item.get("note", ""))
    return {**step, "left": left, "options": options}


def _order_step(step_id: str, item: dict) -> dict:
    sequence = _texts(item.get("sequence"), "`sequence`", 3, MAX_OPTIONS)
    options = _shuffled(sequence, item["prompt"])
    step = make_step(step_id, "course_order", item["prompt"], "Put these in order, first at the top.",
                     "; ".join(f"{number}. {entry}" for number, entry in enumerate(sequence, 1)),
                     {"kind": "order", "options": options, "correct": [options.index(entry) for entry in sequence]},
                     item["nudge"], item["method_hint"], item.get("note", ""))
    return {**step, "options": options}


def _mistake_step(step_id: str, item: dict) -> dict:
    lines = _texts(item.get("lines"), "`lines`", 2, MAX_OPTIONS)
    wrong, why = item.get("wrong"), str(item.get("why") or "").strip()
    if isinstance(wrong, bool) or not isinstance(wrong, int) or not 0 <= wrong < len(lines):
        raise NotApplicable(f"`wrong` has to be the index of the line with the mistake, from 0 to {len(lines) - 1}")
    if not why:
        raise NotApplicable("`why` has to say what's wrong with that line and what it should be")
    step = make_step(step_id, "course_find_mistake", item["prompt"], "One of these is wrong. Choose it.", f"{lines[wrong]}: {why}",
                     {"kind": "multiple_choice", "options": lines, "correct": [wrong]}, item["nudge"], item["method_hint"], why)
    return {**step, "options": lines, "multi": False}


def _frame_step(step_id: str, item: dict) -> dict:
    answer = " ".join(str(item.get("answer") or "").split())
    answer = re.sub(r"^\[fcf:\s*|\]$", "", answer)
    rows = gdt.parse(answer)
    if len(rows) != 1:
        raise NotApplicable("the student builds a frame with one row, so `answer` has to be one too")
    gdt.check_rules(rows)
    return make_step(step_id, "course_control_frame", item["prompt"], "Build the feature control frame.", f"[fcf: {answer}]",
                     {"kind": "control_frame", "frame": answer}, item["nudge"], item["method_hint"], item.get("note", ""))


def _calculation_steps(first: int, item: dict) -> list[dict]:
    """One question worked out in parts. Each part is graded by itself, and its formula has to give its answer."""
    parts, values = item.get("parts") or [], {}
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise NotApplicable(f"a calculation takes 1 to {MAX_PARTS} `parts`")
    steps = []
    for number, part in enumerate(parts, 1):
        where = f"part {number}"
        missing = [name for name in ("prompt", "answer", "formula") if not str(part.get(name) if part.get(name) is not None else "").strip()]
        if missing:
            raise NotApplicable(f"{where} has no {', '.join(missing)}")
        name = str(part.get("name") or "")
        if name and (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or name in FUNCTIONS or name in values):
            raise NotApplicable(f"{where}: name has to be a new word like bonus, to use in later formulas")
        step = _numeric_step(f"q{first + number - 1}", {**item, **part, "nudge": part.get("nudge") or item["nudge"],
                                                          "method_hint": part.get("method_hint") or item["method_hint"]}, values, where)
        if name:
            values[name] = evaluate(part["formula"], values)
        step["label"] = f"{item['prompt']} Part {number} of {len(parts)}: {part['prompt']}" if number == 1 else f"Part {number} of {len(parts)}: {part['prompt']}"
        step["prompt"] = f"Give the answer in {step['unit']}." if step["unit"] else "Enter a number."
        step["note"] = step["note"] or f"{part['formula']} = {step['answer']}"
        steps.append({**step, "type": "course_calculation"})
    return steps


def _choice_step(step_id: str, item: dict) -> dict:
    options = [str(o).strip() for o in item.get("options") or []]
    if not 2 <= len(options) <= MAX_OPTIONS or not all(options):
        raise NotApplicable(f"multiple choice takes 2 to {MAX_OPTIONS} non-empty options")
    if len(set(options)) != len(options):
        raise NotApplicable("two options are the same")
    correct = item.get("correct")
    correct = sorted({int(c) for c in (correct if isinstance(correct, list) else [correct])}) if correct is not None else []
    if not correct or any(not 0 <= c < len(options) for c in correct):
        raise NotApplicable(f"`correct` has to be the index or indices of the right options, from 0 to {len(options) - 1}")
    key = "; ".join(options[c] for c in correct)
    step = make_step(step_id, "course_choice", item["prompt"], item["prompt"], key,
                     {"kind": "multiple_choice", "options": options, "correct": correct},
                     item["nudge"], item["method_hint"], item.get("note", ""))
    step["answer_format"] = "text"
    step["options"] = options
    step["multi"] = len(correct) > 1
    return step


def _numeric_step(step_id: str, item: dict, values: dict | None = None, where: str = "this item") -> dict:
    value = _number(item.get("answer"), "`answer`")
    tolerance = item.get("tolerance") or {}
    absolute, relative = tolerance.get("absolute"), tolerance.get("relative")
    if (absolute is None) == (relative is None):
        raise NotApplicable('give `tolerance` as {"absolute": 0.01} or {"relative": 0.02}, one of the two')
    amount = _number(absolute if absolute is not None else relative, "the tolerance")
    if amount < 0 or (relative is not None and amount >= 1):
        raise NotApplicable("the tolerance has to be at least 0, and a relative one under 1")
    if str(item.get("formula") or "").strip():
        worked = evaluate(item["formula"], values or {})
        if abs(worked - value) > (amount if absolute is not None else amount * abs(value)) * (1 + 1e-9) + 1e-12 * max(1.0, abs(value)):
            raise NotApplicable(f"{where}: its formula gives {worked:g}, not {value:g}. Fix whichever is wrong")
    unit = str(item.get("unit") or "").strip()
    prompt = item["prompt"]
    if unit and unit.lower() not in prompt.lower():
        # The student has to know what to enter, so the unit is always stated.
        prompt = f"{prompt} Give the answer in {unit}."
    key = str(item["answer"]).strip() + (f" {unit}" if unit else "")
    check = {"kind": "numeric", "value": value, "unit": unit,
             "absolute": amount if absolute is not None else None, "relative": amount if relative is not None else None}
    step = make_step(step_id, "course_numeric", item["prompt"], prompt, key, check,
                     item["nudge"], item["method_hint"], item.get("note", ""))
    step["answer_format"] = "text"
    step["unit"] = unit
    return step


def _short_step(step_id: str, item: dict) -> dict:
    answer = str(item.get("answer") or "").strip()
    if not answer:
        raise NotApplicable("a short answer needs a reference `answer`")
    step = make_step(step_id, "course_short_answer", item["prompt"], "Answer in a sentence or two.", answer,
                     {"kind": "discussion", "concept": True}, item["nudge"], item["method_hint"])
    step["answer_format"] = "text"
    step["figures"] = []
    try:
        return {**step, **written.check_item(item)}
    except ValueError as problem:
        raise NotApplicable(str(problem)) from None


BUILDERS = {"multiple_choice": _choice_step, "numeric": _numeric_step, "short_answer": _short_step,
            "match": _match_step, "order": _order_step, "find_mistake": _mistake_step, "control_frame": _frame_step}


def _figures(item: dict) -> list[dict]:
    """A drawing Claude described, or a picture from the library, which the server has already copied."""
    found = [gdt.drawing(item["drawing"])] if item.get("drawing") else []
    if item.get("picture"):
        if item["picture"].get("kind") != "picture":
            raise NotApplicable("a picture can only come from a library file, and this couldn't be looked up")
        found.append(item["picture"])
    return found


def build_course_items(spec: dict, notation: dict) -> dict:
    items = spec.get("items") or []
    if not 1 <= len(items) <= MAX_ITEMS:
        raise NotApplicable(f"it takes from 1 to {MAX_ITEMS} entries in `items`")
    steps = []
    for number, item in enumerate(items, 1):
        kind = item.get("kind")
        if kind not in KINDS:
            raise NotApplicable(f"item {number}: kind has to be one of {', '.join(KINDS)}")
        missing = [name for name in ITEM_FIELDS if not str(item.get(name) or "").strip()]
        if missing:
            raise NotApplicable(f"item {number} has no {', '.join(missing)}")
        try:
            gdt.check_all(item)
            first = len(steps) + 1
            made = _calculation_steps(first, item) if kind == "calculation" else [BUILDERS[kind](f"q{first}", item)]
            figures = _figures(item)
        except (NotApplicable, gdt.GdtError) as reason:
            raise NotApplicable(f"item {number}: {reason}") from None
        made[0]["figures"] = figures  # A calculation shows its drawing once, above its first part.
        for step in made:
            step["answer_format"] = "text"
            step["objective"] = slug(item["objective"])
            step["objective_text"] = str(item["objective"]).strip()
            step["sources"] = item.get("sources") or []
            step["own_words"] = bool(item.get("own_words"))
            steps.append(step)
    return {"kind": "course", "method": "course_items", "steps": steps}


SAMPLES = [
    {"statement": "\\text{Check}", "items": [
        {"kind": "multiple_choice", "prompt": "Which law says orbits are ellipses?", "objective": "Kepler's laws",
         "options": ["First", "Second", "Third"], "correct": 0, "nudge": "Count them.", "method_hint": "The first one.",
         "own_words": True},
        {"kind": "numeric", "prompt": "Gravity at Earth's surface.", "objective": "Gravity", "answer": "9.81",
         "unit": "m/s^2", "tolerance": {"absolute": 0.05}, "nudge": "About ten.", "method_hint": "g.", "own_words": True}]},
    {"statement": "\\text{Check}", "items": [
        {"kind": "short_answer", "prompt": "Why does a satellite stay up?", "objective": "Orbits",
         "answer": "It falls around the Earth: its sideways speed carries it past the horizon as it falls.",
         "nudge": "It is falling.", "method_hint": "Sideways speed.", "own_words": True}]},
]
