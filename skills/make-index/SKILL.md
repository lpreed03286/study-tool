---
name: make-index
description: Index files the student added to their library, so later documents can find things without rereading them. Use when a request names library files to index.
---

# Indexing library files

The tools are `mcp__math-worksheet__library_*`. Load them with ToolSearch if they aren't listed. The student never sees this index. It exists so that later work costs fewer tokens, so keep it short and spend as little as you can making it.

Each file's text is already saved and searchable, so the index only has to tell a future you where to look.

## For each file

1. Call `library_pending` with the file ids to see each file's size and any pictures to read.
2. Call `library_read` with `outline: true`. This gives the first line of every page, which on slides is usually the title, and it's often enough on its own.
3. Read only what you need to name the topics correctly. Use `library_read` on the table of contents, the first few pages and any pages the outline leaves unclear. Don't read everything, and for a long file such as a textbook, rely on the outline and a few samples.
4. Call `library_save_index` with the following:
   - `summary`: one or two sentences on what the file is and what it covers.
   - `topics`: `{"topic": "...", "pages": "12-18"}` entries, using the terms the material uses. Prefer about 5 to 25 for a typical file, with enough detail to find things.
   - `descriptions`: see below.
   - `name`: a new name whenever the current one doesn't say what the file is, such as a scanner or camera name ("CamScanner 12-5-26 19.17_3.JPG", "IMG_2041.jpg") or a bare page range ("41-64.pdf"). Name it by its source, chapter and section and what's on it, so the student can find it when picking references, for example "Kreyszig 10e 5.3 p182 - indicial equation, three cases" or "Kreyszig 10e Ch 2 pp41-64 - 2.1-2.4 second-order linear ODEs". Pages from one book should share a prefix so they sort together. Leave it out when the name is already relevant, like "MAE 754 Lecture notes Chapter 2 v7.pdf" or "Homework_3_LReed_Problem_1.pdf".
   - `request_id`, if the request names one.

## Files that came together

A zip or a folder can bring many documents at once. `library_pending` then gives each one's `folder`, where it was, which often says more than its name.

- **File first, index after.** If they're waiting under Unsorted, names, folders and a short look at an outline are usually enough to choose topics. Do that for all of them first, so the library is in order early.
- **More than 20 files:** once they're filed, tell the student how many there are and ask whether to index them all now or only some. Everything is searchable without an index. If the request says they pressed Index all, they've seen the number and the picture pages, so don't ask.
- **`figures`** is how many pictures are kept with a document. Their captions are in its text already, so don't open them to index it.

## Sorting files the student didn't describe

If the request says the files are waiting under Unsorted, also decide what each one is, from what you read while indexing. Call `library_overview` with no class for the student's topics. Then call `library_set_topic` with:

- `topic`: one of their topics, spelled exactly the same, when the file fits it. Otherwise a short new name, like a course ("MAE 692") or a subject ("Orbital mechanics").
- `area`: a broad shelf such as Math, Science, Engineering, Languages or Work, matching the area their topic already has.
- `doc_type`: the closest entry from the tool's list.

If the answer has `kept_as_original_pdf_of`, that PDF now sits beside the text copy the student already has, so don't index it.

Files that belong together go in one call. Tell the student in a line where each file went, so they can move one if it's wrong.

## Pages that are pictures

`pictures_to_read` lists pages whose words couldn't be extracted, like scans, handwriting or image-only slides. Each has to be read once, and then never again:

- Open the page with the Read tool at `path_for_read_tool`, using `pages` for a PDF.
- Pass `{"page": 7, "text": "..."}` in `descriptions`. Write out any handwriting and equations word for word in LaTeX where you can, and describe any figures. Mark anything you can't read as `[unclear]` rather than guessing, since later documents will rely on this.

These pages cost far more tokens than text. **If the files in the request have more than 30 such pages between them, ask the student first**, and tell them how many there are. Pass `descriptions` in batches of up to 20 pages, calling `library_save_index` after each batch, so an interruption doesn't lose work. If a page is just a photo or video still with nothing to learn from, say that in a few words.

## Finish

Tell the student in a line or two what was indexed, how many picture pages were read, and anything you couldn't read.

## Never

Never commit or push with git for the student.
