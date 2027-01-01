"""GD&T symbols, feature control frames and part drawings, as Claude writes them.

Any text can hold [gdt: flatness] for one symbol, or a whole frame:
    [fcf: position | dia 0.25 (M) | A | B (M) | C]
A second row follows //. It shares the first row's symbol (a composite frame) unless it names its own.
The page draws them from web/gdt.js, to the proportions in ASME Y14.5-2018. This file checks them, so a
typo is refused when it's saved and never reaches the student, and compares a student's frame to the key.
"""
from __future__ import annotations

import math
import re

FORM = ("straightness", "flatness", "circularity", "cylindricity")
ORIENTATION = ("angularity", "perpendicularity", "parallelism")
PROFILE = ("profile of a line", "profile of a surface")
RUNOUT = ("circular runout", "total runout")
CHARACTERISTICS = (*FORM, *PROFILE, *ORIENTATION, "position", *RUNOUT)
SYMBOLS = (*CHARACTERISTICS, "mmc", "lmc", "translation", "projected", "free state", "tangent plane", "unequal", "independency",
           "statistical", "continuous feature", "diameter", "square", "arc length", "dimension origin", "between", "all around",
           "all over", "dynamic", "from-to", "counterbore", "spotface", "countersink", "depth")
MARK = re.compile(r"\[(fcf|gdt):([^\]\[]*)\]")
NUMBER = r"\d*\.?\d+"
TOLERANCE = re.compile(rf"(?P<zone>(?:sph )?dia )?(?P<value>{NUMBER})(?P<per>/(?:dia )?{NUMBER}(?:x{NUMBER})?)?(?P<mods>(?: ?\([A-Z]+\)(?: {NUMBER})?)*)(?P<most> (?:dia )?{NUMBER} max)?", re.I)
DATUM = re.compile(r"(?P<letters>[A-Z]{1,2}(?:-[A-Z]{1,2})*)(?P<mods>(?: ?\((?:M|L|F|TR)\))*)", re.I)
MODIFIER = re.compile(rf"\(([A-Z]+)\)(?: ({NUMBER}))?", re.I)
TOLERANCE_MODIFIERS = {"M", "L", "P", "F", "T", "U", "ST", "DYN"}
NEEDS_VALUE = {"P", "U"}
MAX_ROWS = 4

STYLES = ("visible", "hidden", "center", "phantom", "thin")
MAX_DRAWING_ITEMS = 150
MAX_TEXT = 200


class GdtError(ValueError):
    """What's wrong with a symbol, frame or drawing, for Claude to fix."""


def _modifiers(text: str, allowed: set[str]) -> dict[str, float | None]:
    found = {}
    for name, value in MODIFIER.findall(text):
        name = name.upper()
        if name not in allowed:
            raise GdtError(f"({name}) isn't a modifier that goes there. Use {', '.join(f'({m})' for m in sorted(allowed))}")
        if name in NEEDS_VALUE and not value:
            raise GdtError(f"({name}) needs a value after it, like ({name}) 12.5")
        if value and name not in NEEDS_VALUE:
            raise GdtError(f"({name}) doesn't take a value")
        found[name] = float(value) if value else None
    if {"M", "L"} <= set(found):
        raise GdtError("(M) and (L) can't both apply")
    return found


def _row(text: str, first: bool) -> dict:
    cells = [" ".join(cell.split()) for cell in text.split("|")]
    symbol = cells.pop(0).lower() if cells[0].lower() in CHARACTERISTICS else ""
    if first and not symbol:
        raise GdtError(f"a feature control frame starts with one of: {', '.join(CHARACTERISTICS)}. This starts with {cells[0]!r}")
    if not cells:
        raise GdtError("a feature control frame needs a tolerance, like position | dia 0.25 (M) | A | B | C")
    match = TOLERANCE.fullmatch(cells[0])
    if not match:
        raise GdtError(f"{cells[0]!r} isn't a tolerance. Write it like 0.2, dia 0.25 (M), dia 0.4 (P) 14 or 0.1/25")
    if len(cells) > 4:
        raise GdtError("a feature control frame has at most three datum references")
    datums = []
    for cell in cells[1:]:
        datum = DATUM.fullmatch(cell)
        if not datum:
            raise GdtError(f"{cell!r} isn't a datum reference. Write it like A, B (M) or A-B")
        datums.append({"letters": datum["letters"].upper(), "modifiers": _modifiers(datum["mods"], {"M", "L", "F", "TR"})})
    return {"symbol": symbol, "zone": (match["zone"] or "").strip().lower(), "value": float(match["value"]),
            "per": (match["per"] or "").lower().replace(" ", ""), "modifiers": _modifiers(match["mods"], TOLERANCE_MODIFIERS),
            "most": (match["most"] or "").strip().lower(), "datums": datums}


def parse(frame: str) -> list[dict]:
    """A frame's rows. Each keeps the symbol it shows, or "" when it shares the one above."""
    rows = str(frame).split("//")
    if len(rows) > MAX_ROWS:
        raise GdtError(f"a frame has at most {MAX_ROWS} rows")
    return [_row(row, number == 0) for number, row in enumerate(rows)]


def check_rules(rows: list[dict]) -> None:
    """What ASME Y14.5-2018 never allows, so a wrong frame can't be saved as a right answer.
    Questions about mistakes need wrong frames, so this is only for answer keys."""
    symbol = ""
    for row in rows:
        symbol = row["symbol"] or symbol
        letters = [datum["letters"] for datum in row["datums"]]
        if symbol in FORM and letters:
            raise GdtError(f"{symbol} is a form tolerance, which never references a datum")
        if symbol in (*ORIENTATION, *RUNOUT) and not letters:
            raise GdtError(f"{symbol} needs at least one datum reference")
        if symbol in ("circularity", "cylindricity", *PROFILE, *RUNOUT):
            if {"M", "L"} & set(row["modifiers"]):
                raise GdtError(f"a {symbol} tolerance can't be modified to MMC or LMC")
        if symbol in ("flatness", "circularity", "cylindricity", *PROFILE, *RUNOUT) and row["zone"]:
            raise GdtError(f"a {symbol} tolerance zone isn't a diameter")
        if len(set(letters)) != len(letters):
            raise GdtError("a datum is referenced twice")


def check_text(text: str) -> str:
    """Every symbol and frame in a piece of text has to be one the page can draw."""
    text = str(text)
    for kind, inside in MARK.findall(text):
        if kind == "fcf":
            parse(inside)
        elif " ".join(inside.split()).lower() not in SYMBOLS and not re.fullmatch(r"\s*datum [A-Z]{1,2}\s*", inside):
            raise GdtError(f"[gdt:{inside}] isn't a symbol. Use one of: {', '.join(SYMBOLS)}, or datum A")
    rest = MARK.sub("", text)
    if re.search(r"\[(?:fcf|gdt):", rest):
        raise GdtError("a [fcf: or [gdt: mark isn't closed with ]")
    return text


def check_all(value) -> None:
    """check_text for every string inside an item or block."""
    if isinstance(value, str):
        check_text(value)
    elif isinstance(value, dict):
        for key, inner in value.items():
            if key not in ("sources", "svg"):  # A quote is copied as it stands.
                check_all(inner)
    elif isinstance(value, list):
        for inner in value:
            check_all(inner)


def differences(theirs: list[dict], key: list[dict]) -> list[str]:
    """The compartments of a one-row frame that aren't right, in the order they're read."""
    mine, right, wrong = theirs[0], key[0], []
    if len(theirs) != len(key):
        wrong.append("the number of rows")
    if mine["symbol"] != right["symbol"]:
        wrong.append("the geometric characteristic")
    if mine["zone"] != right["zone"]:
        wrong.append("the shape of the tolerance zone")
    if not math.isclose(mine["value"], right["value"], rel_tol=1e-9) or mine["per"] != right["per"] or mine["most"] != right["most"]:
        wrong.append("the tolerance value")
    if mine["modifiers"] != right["modifiers"]:
        wrong.append("the modifiers on the tolerance")
    a, b = ([d["letters"] for d in row["datums"]] for row in (mine, right))
    if a != b:
        wrong.append("the order of the datum references" if sorted(a) == sorted(b) else "the datum references")
    elif [d["modifiers"] for d in mine["datums"]] != [d["modifiers"] for d in right["datums"]]:
        wrong.append("the modifiers on the datum references")
    return wrong


# --- Drawings ------------------------------------------------------------------

def _numbers(value, count: int, what: str) -> list[float]:
    if not isinstance(value, list) or len(value) != count or not all(
            isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) for n in value):
        raise GdtError(f"{what} takes {count} numbers")
    return [round(float(n), 4) for n in value]


def _text(value, what: str) -> str:
    text = str(value if value is not None else "").strip()
    if not text or len(text) > MAX_TEXT:
        raise GdtError(f"{what} needs text of at most {MAX_TEXT} characters")
    return check_text(text)


def _style(item: dict, out: dict) -> dict:
    style = item.get("style", "visible")
    if style not in STYLES:
        raise GdtError(f"style is one of: {', '.join(STYLES)}")
    return {**out, "style": style, **({"hatch": True} if item.get("hatch") else {})}


def _leader(item: dict) -> dict:
    lines = item.get("lines") or []
    if not isinstance(lines, list) or not 1 <= len(lines) <= 6:
        raise GdtError("a leader needs 1 to 6 lines")
    return {"leader": _numbers(item["leader"], 2, "leader"), "to": _numbers(item.get("to"), 2, "a leader's to"),
            "lines": [_text(line, "a leader's line") for line in lines],
            **({"datum": _letter(item["datum"])} if item.get("datum") else {}),
            **{flag: True for flag in ("dot", "all_around", "all_over") if item.get(flag)}}


def _letter(value) -> str:
    if not re.fullmatch(r"[A-Z]{1,2}", str(value)):
        raise GdtError("a datum is one or two capital letters")
    return str(value)


def _dimension(item: dict) -> dict:
    if item["dim"] not in ("x", "y"):
        raise GdtError('dim is "x" for a horizontal dimension or "y" for a vertical one')
    at = item.get("at")
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at):
        raise GdtError("a dimension needs `at`: where its dimension line goes, as a y for dim x and an x for dim y")
    return {"dim": item["dim"], "from": _numbers(item.get("from"), 2, "a dimension's from"), "to": _numbers(item.get("to"), 2, "a dimension's to"),
            "at": round(float(at), 4), "text": _text(item.get("text"), "a dimension"),
            **({"basic": True} if item.get("basic") else {}),
            **({"lines": [_text(line, "a line under a dimension") for line in item["lines"][:4]]} if item.get("lines") else {}),
            **({"datum": _letter(item["datum"])} if item.get("datum") else {})}


def _item(item: dict) -> dict:
    if not isinstance(item, dict):
        raise GdtError("each drawing item is an object")
    if "line" in item:
        return _style(item, {"line": _numbers(item["line"], 4, "line")})
    if "rect" in item:
        return _style(item, {"rect": _numbers(item["rect"], 4, "rect")})
    if "circle" in item:
        return _style(item, {"circle": _numbers(item["circle"], 3, "circle")})
    if "arc" in item:
        return _style(item, {"arc": _numbers(item["arc"], 5, "arc")})
    if "path" in item:
        points = item["path"]
        if not isinstance(points, list) or not 2 <= len(points) <= 200:
            raise GdtError("a path takes 2 to 200 points")
        return _style(item, {"path": [_numbers(point, 2, "a path's point") for point in points], "closed": bool(item.get("closed"))})
    if "center" in item:
        return {"center": _numbers(item["center"], 3, "center")}
    if "dim" in item:
        return _dimension(item)
    if "angle" in item:
        return {"angle": _numbers(item["angle"], 5, "angle"), "text": _text(item.get("text"), "an angle"), **({"basic": True} if item.get("basic") else {})}
    if "leader" in item:
        return _leader(item)
    if "datum" in item:
        side = item.get("side", "down")
        if side not in ("down", "up", "left", "right"):
            raise GdtError("a datum's side is down, up, left or right: the way the symbol points away from the part")
        return {"datum": _letter(item["datum"]), "at": _numbers(item.get("at"), 2, "a datum's at"), "side": side}
    if "frame" in item:
        parse(item["frame"])
        return {"frame": str(item["frame"]), "at": _numbers(item.get("at"), 2, "a frame's at")}
    if "label" in item:
        return {"label": _text(item["label"], "a label")[:3], "at": _numbers(item.get("at"), 2, "a label's at")}
    if "text" in item:
        return {"text": _text(item["text"], "text"), "at": _numbers(item.get("at"), 2, "a text's at")}
    raise GdtError("each drawing item is one of: line, rect, circle, arc, path, center, dim, angle, leader, datum, frame, label, text")


def drawing(raw: dict) -> dict:
    """A part drawing, checked. The units are the part's own, x to the right and y down."""
    if not isinstance(raw, dict):
        raise GdtError("a drawing is an object with size, alt and items")
    size = _numbers(raw.get("size"), 2, "size")
    if min(size) <= 0:
        raise GdtError("size is the drawing's width and height")
    alt = str(raw.get("alt") or "").strip()
    if not alt:
        raise GdtError("a drawing needs alt: what it shows, in a sentence or two, without giving an answer away")
    items = raw.get("items") or []
    if not 1 <= len(items) <= MAX_DRAWING_ITEMS:
        raise GdtError(f"a drawing takes 1 to {MAX_DRAWING_ITEMS} items")
    checked = []
    for number, item in enumerate(items, 1):
        try:
            checked.append(_item(item))
        except GdtError as reason:
            raise GdtError(f"drawing item {number}: {reason}") from None
    reach = [n for item in checked for key, value in item.items() if key in ("line", "rect", "from", "to", "leader", "at") and isinstance(value, list) for n in value]
    if any(not -max(size) <= n <= 2 * max(size) for n in reach):
        raise GdtError("something is drawn far outside the drawing's size")
    return {"kind": "drawing", "size": size, "alt": alt, "caption": check_text(str(raw.get("caption") or "").strip()), "items": checked}


def in_words(figure: dict) -> str:
    """What a drawing or picture shows, for Claude when it judges or explains an answer."""
    if figure.get("kind") == "picture":
        return f"a picture from {figure['name']}: {figure.get('caption', '')}"
    if figure.get("kind") != "drawing":
        return ""
    words = []
    for item in figure["items"]:
        words += [str(item[key]) for key in ("text", "frame", "label") if key in item] + item.get("lines", []) \
            + ([f"datum feature {item['datum']}"] if "datum" in item else [])
    return f"a drawing. {figure['alt']} It's marked: {'; '.join(words)}"
