# GD&T symbols, frames, part drawings and library figures

Everything here is checked when it's saved, and a mistake is refused with the reason. The page draws it, so it follows the student's theme and prints well.

## Symbols and frames in any text

They work in prompts, options, answers, points, lesson text, tables and definitions.

- One symbol: `[gdt: flatness]`. Names: straightness, flatness, circularity, cylindricity, profile of a line, profile of a surface, angularity, perpendicularity, parallelism, position, circular runout, total runout, mmc, lmc, translation, projected, free state, tangent plane, unequal, independency, statistical, continuous feature, diameter, square, arc length, dimension origin, between, all around, all over, dynamic, from-to, counterbore, spotface, countersink, depth, and `datum A` for a datum feature symbol.
- A feature control frame: `[fcf: position | dia 0.25 (M) | A | B (M) | C]`.
  - Tolerance: a number, with `dia` or `sph dia` first for a round zone, then modifiers: `(M)`, `(L)`, `(P) 14` projected by 14, `(U) 0.1` unequally disposed, `(T)`, `(F)`, `(ST)`, `(DYN)`. Per unit: `0.1/25` or `0.1/25x25`. A limit after zero at MMC: `dia 0 (M) dia 0.1 max`.
  - Datums: `A`, `B (M)`, `A-B`, `C (TR)`.
  - A second row follows `//`. Without its own characteristic it's a composite frame. With one, it's two single-segment frames.

A symbol's name is readable to a screen reader and in the page's code, so for "what is this symbol?" put it in a `match` or in the prompt, never with its name beside it.

The symbols follow ASME Y14.5-2018. Concentricity and symmetry aren't in it, so there's no symbol for them. If the student's references are an older edition, describe those two in words.

An answer key for `control_frame` is also checked against the standard's rules: no datums on a form tolerance, at least one on orientation and runout, and no (M) or (L) on circularity, cylindricity, profile or runout. Wrong frames are allowed everywhere else, since `find_mistake` needs them.

## A part drawing

```json
"drawing": {"size": [120, 70], "alt": "Front view of a plate with two holes", "items": [
  {"rect": [20, 15, 70, 35]},
  {"circle": [38, 32, 5]}, {"center": [38, 32, 5]},
  {"dim": "x", "from": [20, 15], "to": [38, 27], "at": 7, "text": "18", "basic": true},
  {"dim": "y", "from": [20, 15], "to": [20, 50], "at": 8, "text": "35 \u00b10.5"},
  {"leader": [41.5, 28.5], "to": [100, 24], "lines": ["[gdt: diameter]10 +0.2/-0", "[fcf: position | dia 0.25 (M) | A | B | C]"]},
  {"datum": "B", "at": [50, 50], "side": "down"}]}
```

Coordinates are in the part's own units, x to the right and **y down**. Letters are sized from `size`, so make it fit the part with about a third extra on the sides where dimensions go. Work the coordinates out from the real dimensions, so the drawing is to scale.

| Item | Fields |
| --- | --- |
| Geometry | `line` [x1, y1, x2, y2], `rect` [x, y, width, height], `circle` [x, y, radius], `arc` [x, y, radius, from, to] in degrees clockwise from the right, `path` [[x, y], ...] with `closed`. `style`: visible, hidden, center, phantom or thin. `hatch: true` for a cut section |
| `center` | [x, y, radius]: center marks on a hole |
| `dim` | `"x"` or `"y"`, `from` and `to` (the points measured), `at` (where the dimension line goes: a y for x, an x for y), `text`, `basic` for a box around it, `lines` and `datum` to put under it |
| `angle` | [x, y, radius, from, to], `text`, `basic` |
| `leader` | The point it touches, `to` (where the text starts), `lines`, `datum` hanging under the last line, `all_around`, `all_over`, or `dot` for a point inside a surface |
| `datum` | The letter, `at` (a point on the surface), `side` it points away to |
| `frame`, `text`, `label` | The content and `at`. A `label` is a balloon like 1, for "which of these" questions |

- A datum on a feature of size hangs from its dimension or frame (`datum` on the `dim` or `leader`), not on its surface. That difference is a real GD&T rule, so draw it right.
- Keep a drawing to what the question needs. Spread the dimensions out so nothing overlaps: leave 8 or more units between rows on a drawing 120 wide.
- `alt` says what's shown without giving the answer away.
- Every number in the drawing has to agree with the prompt and the answer.

## A figure from the library

`library_read` lists the figures on each page it returns, with a caption and `path_for_read_tool`. Use one with `"picture": {"library": "file id", "figure": "0012.png"}`, where `figure` is the end of that path.

- **Look at it first** with the Read tool, and check that it shows what the question is about.
- The figure's caption is shown under it. If that gives the answer away, pass your own `caption`, or `""`.
- The question still quotes a passage in `sources`, like any other.
- Prefer the document's own figure when one shows exactly what you need, and a `drawing` when you need different numbers.
