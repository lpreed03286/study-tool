---
name: make-quiz
description: Make a quiz on any subject, not just math, with multiple choice, short answer or numeric questions, drawn from the student's reference files when they gave any. Use whenever the student asks for a quiz, review questions, multiple choice or practice questions on a non-ODE topic, or the worksheet page's New form asks for a quiz.
---

# Making a quiz

The tools are `mcp__math-worksheet__*`. Load them with ToolSearch if they aren't listed. A quiz is an ordinary worksheet set whose problems use the `course_items` method, so it opens, grades, gives hints and runs in exam mode like any worksheet. It needs no `check_coverage` or `record_coverage`.

## 1. Find out what the references are

The student's **references** are the files they gave you for this quiz: a library topic picked on the form, files uploaded with the form, library files they named, or PDFs and photos they listed or attached. If there are any, **every question comes from them.** That's the whole point: it keeps the quiz to what their own material actually says, in its own terms, and keeps out mistakes from memory.

- Library topic: `library_overview` for that topic (it's `class_name` in the tools), then `library_search` and `library_read` for the pages you need. Read the actual pages a question comes from. Never write a question from an overview or a search snippet alone.
- PDFs and photos: read them directly.
- A file that isn't a PDF or photo and isn't in the library (a Word file, say) can't be quoted. Ask the student to add it to their library first.

If there are no references, ask once in the terminal whether they have notes, slides or a textbook to use. If they don't, use web sources as in make-doc step 6, and say the quiz isn't from their own material.

## 2. Plan the questions

- Count: what they asked for, or 10. At most 20 items per problem, so split a longer quiz into one problem per topic or reference section.
- If the request says it's practice for the student's weak spots, a review or a practice exam, cover only what it lists, and use the section and objective names it gives exactly.
- Cover the references evenly unless they named a focus. Don't pile questions onto the first few pages.
- Kinds from the form: use only the kinds the request lists (multiple choice, true or false, written answers, numeric answers, calculations, matching, putting in order, finding the mistake, feature control frames), spread fairly evenly across them. With none named, mix multiple choice and written answers, about two thirds multiple choice, and use numeric for any question with a computed number.
- Difficulty: `textbook` asks what the references state; `easier` asks recall of terms and plain facts; `harder` asks to apply, compare or spot an exception the references describe; `challenge` combines ideas from two or more places in them. Harder means more thinking, never trick wording.

## 3. Write each item from a passage

Work passage first: find the passage, then write the question it answers. Don't write a question and then go looking for support.

- **The answer has to be in the quoted passage.** Someone reading only the quote should be able to see that the right answer is right. If it takes a step of reasoning beyond the quote, the reasoning has to follow from the quote alone.
- Use the reference's own terms, names, dates and numbers. Don't swap in a synonym, update a figure or "correct" the reference. If you think a reference is wrong, tell the student in the terminal and leave the question out.
- **Multiple choice:** 4 options unless the topic only has fewer. One right answer, unless the passage lists several (then use several `correct` indices and say "Choose all that apply"). Wrong options should be plausible: things from elsewhere in the references, or common confusions. None of them may be right under some reading of the references, and none is "all of the above" or "none of the above". Vary where the right answer sits.
- **True or false:** a `multiple_choice` item with `options: ["True", "False"]` and the prompt as a statement. The statement is either the passage's claim or a clear change to it, never a half-truth or a trick of wording.
- **Short answer (written):** answerable in a sentence or two. The reference `answer` is close to the passage's wording. Also give:
  - `points`: the 1 to 5 separate things a complete answer has to say, each one short sentence. Claude marks each point and the server adds up the credit. Include only what the prompt asks for, so nobody loses credit for something they weren't asked. If the prompt wants two reasons, say "two" in it.
  - `mistakes` (optional): wrong ideas students often have here.
  - `grading`: how strict to be with this question. `strict` is pass or fail with every point needed, for definitions, rules, safety limits and anything that's wrong if it's nearly right. `standard` gives partial credit and counts as right from 75%, for most explanations. `lenient` credits the main idea and counts as right from half, for opinions, comparisons and first looks at a topic.
  - If the student chose one strictness for the whole quiz, pass it to `create_set` as `grading` and leave it off the questions.
- **Numeric:** `answer`, `unit` and a `tolerance`, with the number from the references or computed from values in them.
- **Numeric with a `formula`:** if the number is worked out, add the arithmetic, like `"formula": "10.4 - 10.1"`. The server works it out again and refuses an answer that doesn't agree. A student may answer in another unit of the same kind (in for mm), and it's converted.
- **`calculation`:** one problem in up to 8 `parts`, each graded by itself. A part is `{"prompt", "formula", "answer", "unit", "tolerance", "name"}`, where `name` lets a later formula use its value: `"name": "bonus"`, then `"formula": "0.2 + bonus"`. Put the given values in the item's own `prompt`.
- **`match`:** `pairs` of `{"left", "right"}`, 2 to 8, plus optional `extra` wrong rights. Each right goes with exactly one left. Good for symbols and their names, or terms and what they control.
- **`order`:** `sequence`, 3 to 8 entries in the right order. The page mixes them. Use it only where the reference fixes the order.
- **`find_mistake`:** `lines`, 2 to 8 statements, frames or steps with exactly one wrong, `wrong` as its index, and `why`, which says what's wrong and what it should be.
- **`control_frame`:** the student builds a one-row feature control frame. `answer` is the frame, like `"position | dia 0.25 (M) | A | B | C"`. The prompt has to give everything needed for exactly one right frame: the characteristic's purpose, the tolerance, the material condition and the datums in order.
- **Any item** can have a `drawing` of a part or a `picture` from a library document beside it, and GD&T symbols in its text. **Read `drawings.md` in this skill's folder before writing any of these.**
- `nudge` points to where in the material to look without giving the answer. `method_hint` names the idea or term. `objective` is the topic or reference section, so results group by it.

## 4. Cite every item

With references, each item's `sources` quotes the reference it came from:

```json
{"title": "Week 3 lecture slides", "library": "file id", "page": 12, "quote": "word-for-word passage that makes the answer right"}
```

For a PDF or photo that isn't in the library, use `"file": "/path/to/notes.pdf"` instead of `library`. The quote is 4 to 60 words, copied exactly, and is the passage the answer comes from. `own_words` doesn't count when there are references, and neither do web sources.

Pass the references to `create_set` as well, so the server enforces this:

```json
"references": [{"library_class": "HIST 201"}, {"file": "/home/me/reading.pdf"}]
```

A request from the New form brings its files along anyway. The server refuses any item that doesn't cite a reference, or whose quote isn't on the page it names. Fix the item by finding the right passage, or drop it and write another. **Never reword a quote to get it accepted**, and never cite a page you didn't read.

## 5. Build the set

```json
{"title": "HIST 201 quiz: Reconstruction", "textbook": {"name": "HIST 201"}, "difficulty": "textbook",
 "request_id": "...", "references": [{"library_class": "HIST 201"}],
 "problems": [{"statement": "\\text{Reconstruction}", "method": "course_items", "section": "Week 3", "topic": "Reconstruction",
   "items": [
     {"kind": "multiple_choice", "prompt": "Which amendment abolished slavery?", "objective": "Reconstruction amendments",
      "options": ["Thirteenth", "Fourteenth", "Fifteenth", "Nineteenth"], "correct": 0,
      "nudge": "It was the first of the three.", "method_hint": "The Reconstruction amendments, in order.",
      "sources": [{"title": "Week 3 slides", "library": "f1a2", "page": 4, "quote": "..."}]},
     {"kind": "short_answer", "prompt": "What did the Freedmen's Bureau do?", "objective": "Freedmen's Bureau",
      "answer": "...", "points": ["...", "..."], "grading": "standard", "nudge": "...", "method_hint": "...", "sources": [...]}]}]}
```

`textbook.name` is the topic or the main reference, since the page shows it. `section` is the reference's chapter, week or section, or the topic if it has none: one per problem, so a quiz over three sections is three problems. If one problem truly spans several, list them separated by commas (`"2.5, 2.10, 4.3"`), and the page keeps each one separate. `statement` is a short `\text{...}` title for the group.

It's all or nothing: if any item fails, `failed` says which and why, and nothing is saved. Fix those and call again.

## 6. Report

Say in 2 or 3 lines how many questions there are by kind, which references and pages they came from, and the `grounding` counts from the result: how many quotes the server found on the page, and how many it couldn't check (pictures or handwriting), which the student can open from the question. Call `open_worksheet` unless the request came from the page's form.

## Never

Never write a question from memory when there are references. Never commit or push with git for the student. If they want to, give them the commands.
