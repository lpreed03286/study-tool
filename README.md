# math-worksheet

A local study tool for Claude Code: interactive step-by-step ODE worksheets graded by SymPy, plus
quizzes, study guides and equation sheets for anything you're learning, a personal library, and sources you can check.
It runs on your own computer, on 127.0.0.1, with no accounts or hosting. Your own material stays on
your computer, and anything Claude reads goes to Anthropic under your own Claude account's terms.

## What you need

- [Claude Code](https://claude.com/claude-code), with your own Claude account. The program uses your Claude usage.
- Python 3.10 or newer. The first `/worksheet` sets up SymPy in a private folder, which takes a few minutes and needs internet. On Nix, it uses Nix instead.
- A web browser.
- Optional, for the library: `poppler-utils` for PDFs, and LibreOffice for Word and PowerPoint files.

Developed and tested on Linux. It's written to work on macOS and Windows, but hasn't been tested there.

### On a Mac

The Python that comes with a Mac is 3.9, which is too old. Install a newer one from
[python.org](https://www.python.org/downloads/) or with [Homebrew](https://brew.sh): `brew install python`.
The first `/worksheet` finds either one, even when Claude Code runs from the desktop app or an editor.
For the library, `brew install poppler` reads PDFs, and LibreOffice (`brew install --cask libreoffice`,
or the download from libreoffice.org) converts Word and PowerPoint files; both are found where those put them.
The page opens in your default browser, and works in Safari, Chrome and Firefox. Shortcuts use ⌘ instead of Ctrl.

## Install

At the prompt of a Claude Code terminal session:

```
/plugin install math-worksheet --marketplace lpreed03286/study-tool
```

Answer `y` to add the marketplace, then choose a scope. From a shell, use this instead:

```
claude plugin install math-worksheet --marketplace lpreed03286/study-tool
```

Then start `claude` and type `/worksheet`. Press **Help** on the page for a tour of every feature.

To update later:

```
claude plugin marketplace update study-tool
claude plugin update math-worksheet@study-tool
```

The program starts with an empty library. Nothing of anyone else's comes with it.

## Layout

    hooks/register.tsx      /worksheet, the tools, starts the server, asks Claude
    skills/make-set/        how Claude makes a set and extends the repertoire
    skills/make-quiz/       how Claude makes a quiz on any subject, quoting the student's references
    skills/make-course/     how Claude runs an experimental course, one section at a time
    server/mathparse.py     LaTeX to SymPy
    server/equiv.py         exact equality: disproof by evaluation, then symbolic proof
    server/grade.py         one mathematical check per step type
    server/written.py       credit for written answers, from the points Claude marks
    server/methods.py       the method repertoire; keys computed by SymPy
    server/methods_series.py  Bernoulli, power series and Frobenius; series checked term by term
    server/verify.py        independent verification of every key
    server/engine.py        worksheet rules, progress, error log, coverage
    server/server.py        local web server
    server/worker.py        the process that does the math, so it can be killed
    server/prompts.py       what Claude is asked
    server/library.py       the library: saved text, search and overviews
    server/bundle.py        zips and folders of documents, and the pictures a document shows
    server/search_index.py  ranked search over the saved pages, built in memory
    server/stats.py         the Statistics page's numbers, and the dated history of answers
    server/sources.py       opens each cited page and checks its quote
    server/documents.py     study guides and equation sheets: plots, examples, drawings
    server/courses.py       courses: syllabus rules, unlocking, mastery and the overview
    server/source_map.py    which pages teach each course section, and what each is good for
    server/course_items.py  quiz and course check items, each kind with its own answer key
    server/spaces.py        the test space: a second data folder for trying things out
    server/gdt.py           GD&T symbols, feature control frames and part drawings, checked
    server/topics.py        topics and the areas they belong to, for grouping the home page
    server/system.py        which system this is, and the install command for anything missing
    server/palette.py       the dark theme from a desktop base16 palette, if there is one
    web/                    the page, with MathLive and KaTeX vendored
    tests/                  see below

Your data lives in `~/.local/share/math-worksheet/`, never in this folder, so sharing the program can't share your data:

    sets/         verified problem sets
    progress/     where you are in each set
    error_log.json
    coverage.json which methods were checked against which textbook sections
    repertoire/   methods added after install
    courses/      each course, and a short overview of it that Claude reads first
    doc_questions/ questions you asked on each study guide, with Claude's answers

Two things worth knowing. The address `/worksheet` prints carries a key (`token`); the page keeps it for
that tab and removes it from the address bar, so a bookmark or a new tab needs `/worksheet` again.
Methods Claude adds to `repertoire/` are plain Python that runs with your own permissions whenever a
set is built, once `add_method` has verified them; read one before trusting it if that matters to you.

## The home page

`/worksheet` opens a list of your worksheets, which you can sort. **New** opens a
form, and submitting it sends the request to the open Claude Code session as your
own message. Claude builds and verifies the set with the make-set skill, and the
list picks it up by itself. Any question Claude has appears in the terminal. A
request is saved in `requests.json` until it finishes or you dismiss it.

## Study guides and equation sheets

The **New** form can also make a study guide, with or without example problems, or an
equation sheet, for any class. They open as printable pages. Plots are computed from their
formulas, and an example that uses a repertoire method is built and verified like a
worksheet problem. Everything else is written by Claude and labeled that way, because
SymPy can't check it. Diagrams are simple drawings by Claude, not pictures from a book.

## The library

The **Library** page keeps your files for each topic. Adding a file saves a copy and its text page
by page, with no Claude usage, so it's searchable at once. Word and PowerPoint files are converted
to PDF with LibreOffice, without speaker notes, so they have real page numbers. Claude then indexes each file once.
Scans and handwriting can't be read by those tools, so Claude reads those pages once and saves what it
sees. Each topic gets an overview in `library/classes/`, which Claude reads first, so later work reads only
the pages it needs. Files live in `library/files/`.

A text copy (Markdown or plain text) can keep the PDF it was made from: **Add original PDF** on its row, or
add the PDF as usual and it's matched by name and page count. Sources then get a **PDF** link that opens it
at the cited page, and in Firefox-based browsers at the quote, highlighted. Claude only ever reads the text.

## The test space

**Test space** on the dashboard opens a second, separate library, set of worksheets and statistics, for
trying a feature without touching your own. It can copy a topic from your library, and **Empty it** clears
it. Its data is in a folder beside your own, with `-test` at the end of its name. Claude's tools take
`space: "test"` to work there, and a call that forgets is sent to the space that holds the ids it names.

## Help

The **Help** button on the home page explains every feature, with an example and tips. Its text is in
`web/help.js`, so update it when a feature changes. A test checks that every button it names exists.

## Colors

The page is dark unless you choose light. If `~/.config/stylix/palette.json` holds a dark base16 palette
(Stylix writes one), dark mode uses its colors instead of the built-in ones, read again on every page load,
so a desktop theme switch shows after a refresh. Set `WORKSHEET_PALETTE` to use another file. Light mode and
printing keep their own colors.

## Exporting and importing

Quizzes and checks can also ask for matching, putting in order, finding the mistake, calculations in
parts (the server works each formula out again before it accepts the key) and building a GD&T feature
control frame. Lessons and questions can show part drawings, and figures that came with a library
document. Symbols follow ASME Y14.5-2018, so concentricity and symmetry, which it removed, aren't there.

Adding a newer version of a file replaces the old one: a later edition of a standard, known by its
number, the same file name with new contents under the same topic, or a later v2 or rev B. A file's
text counts as newer when it now comes with its pictures. The old file is set aside for 30 days, and
**Bring back** on the new one undoes it. Documents, worksheets and courses that cite the old file say
they're outdated, with an update button. Quotes that are still in the new version move there without
Claude, and only the ones that read differently are sent to Claude.

The Library page's **Export** saves the files you're showing as one zip, with their text and index,
and **Import** adds such a zip to a library. Importing never lets a zip choose where anything is
written, and it runs nothing inside it. A zip holds your actual files, so share it with care.

## Quick reference

A study guide's **Quick reference** button opens a side panel of tabs for its definitions, equations
and nomenclature, which stay open while you scroll. **Expand** makes it a larger pop-up, which
collapses back to the side panel.

## Questions on a study guide

Each part of a study guide has a **?** button, and **Ask a question** jumps to a Questions box
at the end for the whole guide. A question goes to Claude through the mod, like **Explain why**
on a worksheet, with the guide's text, the part asked about and earlier questions on it. Answers
show under that part, labeled as unchecked, and are saved in `doc_questions/`.

## Sources

Written claims link to a source, and each link opens that page, or the right page of your own
PDF, with the quote listed so you can find the passage. When something is saved, the server opens each cited page and looks for its quote, so a
made-up link or quote is refused. A site that blocks this check is kept and labeled "not
auto-checked". A claim with no source has to be labeled as Claude's own explanation. This is the one
time the server goes online, and only to the pages cited. Copies of your own files go in
`sources/`. Live replies from Claude, such as Explain why, have no sources.

## Skipping

**Skip this part** shows that step's answer, since later steps build on it, and takes it
out of the problem's count. **Skip this problem** takes a problem out of your progress and
exam mode. Both can be undone, keep your work, and leave the error log alone.

## Concept questions

New generated sets start with a few short written questions on when and why methods
apply. They're the one thing here SymPy can't verify: Claude writes the reference
answers and judges your replies by the mathematics, and the page says so.

## Courses (experimental)

A course teaches a topic you're new to, in any subject. **Courses** on the home page lists
them, and the **New** form starts one from a goal of a sentence or more. Claude researches
the topic with checked sources, agrees a teaching style, the kinds of checks, a mastery bar
and pacing with you in the terminal, and saves a syllabus of chapters and sections with
prerequisites. Then **Generate** makes one section at a time: a lesson, which is an ordinary
study guide, and a check, which is an ordinary set.

Each section keeps a list of the pages that teach it: the file and page or the web page, a
checked quote, and what it's good for, such as a definition or an example. Claude finds them
a chapter at a time, in your own files first, and the lesson, the check and any retry all
start from that list. The course page shows it, with any objective that has no source yet.

Each new section's check ends with up to three questions from sections already done, the
missed and the longest unseen first. They're copied from finished checks, so they cost no
Claude usage, and they never count toward the new section.

A section opens only once its prerequisites are mastered or tested out. The server decides
that from your results, never from what Claude says. Everything but a written answer is
graded exactly, with decimals allowed and the unit always stated. Short answers are judged
by Claude and labeled that way. Course misses are kept out of the worksheet error log, so
they don't change how ODE problems are weighted. Deleting a course keeps its lessons and
checks. It's experimental, so the data format may still change.

## Tests

    python=$(nix build --no-link --print-out-paths .#default)/bin/python3
    PYTHONDONTWRITEBYTECODE=1 $python -m pytest -p no:cacheprovider tests -q

    # Browser tests, on either engine:
    python=$(nix build --no-link --print-out-paths .#browserTests)/bin/python3
    export PLAYWRIGHT_BROWSERS_PATH=$(nix build --no-link --print-out-paths .#playwrightBrowsers)
    export PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS=1
    WORKSHEET_BROWSER=firefox PYTHONDONTWRITEBYTECODE=1 $python -m pytest -p no:cacheprovider tests/test_browser.py -q

    # The mod's own hooks:
    claude plugin test .

Set `MATH_WORKSHEET_DATA` to another folder to run against scratch data.

Vendored versions and checksums are in `web/vendor/VERSIONS.txt`.

## If the page is blank

Only the slider and the two collapsible panels show, with "Loading..." under the repertoire:
uBlock Origin is blocking JavaScript on 127.0.0.1. Turn off its JavaScript blocking switch for
this page and reload. Errors the page hits are shown at the top and written to `page.log` in the
data folder.

## License

MIT, see `LICENSE`. MathLive and KaTeX, in `web/vendor/`, are under their own licenses, included beside them.
