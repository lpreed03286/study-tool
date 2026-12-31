"""How written answers are graded. Claude marks each point a complete answer needs, and this adds up
the credit, so how strict a question is stays a rule here and not a mood of the grader."""
from __future__ import annotations

import json
import re

# "passes" is the share of the points that counts as right. Strict has no partial credit at all.
LEVELS = {"strict": {"passes": 1.0, "partial": False}, "standard": {"passes": 0.75, "partial": True},
          "lenient": {"passes": 0.5, "partial": True}}
DEFAULT = "standard"
WORTH = {"yes": 1.0, "partly": 0.5, "no": 0.0}
MAX_POINTS = 5
MAX_CHARS = 300


def check_item(item: dict) -> dict:
    """The grading fields of a written question. Raises ValueError with what to fix."""
    kept: dict = {}
    for name, most in (("points", MAX_POINTS), ("mistakes", MAX_POINTS)):
        given = item.get(name)
        if given in (None, []):
            continue
        if not isinstance(given, list) or len(given) > most or not all(isinstance(p, str) and 0 < len(p.strip()) <= MAX_CHARS for p in given):
            raise ValueError(f"`{name}` has to be a list of 1 to {most} short sentences, each under {MAX_CHARS} characters")
        kept[name] = [p.strip() for p in given]
    if item.get("grading"):
        kept["grading"] = check_level(item["grading"])
    return kept


def check_level(level) -> str:
    """A level, or "" for each question's own."""
    if level and level not in LEVELS:
        raise ValueError(f"`grading` has to be one of {', '.join(LEVELS)}")
    return level or ""


def level_for(step: dict, chosen: str) -> str:
    """What the student chose for the whole set wins over the question's own."""
    return chosen or step.get("grading") or DEFAULT


def score(points: list[dict], false: str, level: str) -> dict:
    """The credit from 0 to 1, and whether it counts as right."""
    rule = LEVELS[level]
    share = sum(WORTH[p["met"]] for p in points) / len(points)
    if not rule["partial"]:
        right = all(p["met"] == "yes" for p in points) and not false
        return {"credit": float(right), "valid": right}
    return {"credit": round(share, 2), "valid": share >= rule["passes"] - 1e-9}


def _flat(text) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").lower()).split())


def _points(reply: dict, step: dict, work: str) -> list[dict] | None:
    """Every point with its mark, or None if Claude left one out or used a mark there isn't."""
    given = reply.get("points")
    if not isinstance(given, list) or not all(isinstance(p, dict) for p in given):
        return None
    known = step.get("points")
    if known:
        marked = {str(p.get("n")): p for p in given}
        rows = [(text, marked.get(str(n))) for n, text in enumerate(known, 1)]
    else:
        rows = [(str(p.get("point") or "").strip(), p) for p in given[:MAX_POINTS]]
    if not rows or any(p is None or not text or p.get("met") not in (*WORTH, "unclear") for text, p in rows):
        return None
    written = _flat(work)
    # A quote is only shown if the student really wrote it.
    return [{"text": text, "met": p["met"], "quote": str(p["quote"]).strip() if _flat(p.get("quote")) and _flat(p["quote"]) in written else ""}
            for text, p in rows]


def read(text: str, step: dict, level: str, work: str, final: bool) -> dict:
    """Claude's reply as a verdict. "valid" is None when it can't be read, so it costs no try.
    "question" is set when the answer could be read both ways and the student hasn't been asked yet."""
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    try:
        reply = json.loads(match.group()) if match else {}
    except json.JSONDecodeError:
        reply = {}
    reason = str(reply.get("reason") or "").strip()
    if "points" not in reply and isinstance(reply.get("valid"), bool):
        return {"valid": reply["valid"], "reason": reason, "credit": float(reply["valid"]), "points": [], "question": ""}
    points = _points(reply, step, work)
    if points is None:
        return {"valid": None, "reason": "Claude's reply couldn't be read as a verdict. Try again.", "credit": 0.0, "points": [], "question": ""}
    false, question = str(reply.get("false") or "").strip(), str(reply.get("question") or "").strip()

    def as_if(mark: str) -> list[dict]:
        return [{**p, "met": mark if p["met"] == "unclear" else p["met"]} for p in points]

    if any(p["met"] == "unclear" for p in points):
        # Only worth asking if the answer changes the result.
        if question and not final and score(as_if("yes"), false, level)["valid"] != score(as_if("no"), false, level)["valid"]:
            return {"valid": None, "reason": question, "credit": 0.0, "points": [], "question": question}
        points = as_if("partly")
    return {**score(points, false, level), "reason": reason, "points": points, "question": ""}


def for_page(own: dict | None, solved: bool) -> dict | None:
    """Until the question is solved, a missing point says only that it's missing, since they'll try again."""
    if not own or solved or not own.get("points"):
        return own
    return {**own, "points": [p if p["met"] == "yes" else {**p, "text": ""} for p in own["points"]]}
