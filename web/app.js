"use strict";

const params = new URLSearchParams(location.search);
// The key comes in the address once, from /worksheet. The page keeps it for this tab and takes
// it out of the address bar, so history, bookmarks and screenshots never hold it.
const TOKEN = params.get("token") || sessionStorage.getItem("worksheet-token") || "";
if (params.has("token")) {
  try { sessionStorage.setItem("worksheet-token", TOKEN); } catch { /* private window: the links still carry it */ }
  params.delete("token");
  const rest = params.toString();
  history.replaceState(null, "", `${location.pathname}${rest ? `?${rest}` : ""}${location.hash}`);
}
const ML = window.MathfieldElement;
ML.fontsDirectory = "/vendor/mathlive/fonts";
ML.soundsDirectory = null;
if (window.mathVirtualKeyboard) window.mathVirtualKeyboard.container = null;

const DOC_ID = params.get("doc");
// The same as topics.py's topic_key, so a topic groups however it's capitalised or punctuated.
const topicKey = (name) => String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const LIBRARY_PAGE = params.has("library");
const HELP_PAGE = params.has("help");
const STATISTICS_PAGE = params.has("statistics");
const COURSE_ID = params.get("course");
const COURSES_PAGE = params.has("courses");
// An old link to the full list or one topic opens the dashboard with that topic chosen.
const MATERIALS_PAGE = !LIBRARY_PAGE && (params.has("all") || params.has("topic"));
const state = { view: null, setId: params.get("set") || null, focused: null, timerHandle: null, draftTimers: new Map() };

const $ = (id) => document.getElementById(id);
const CONCEPT_METHOD = "concept_questions";

const CHEAT = [
  ["\\frac{a}{b}", "\\frac{a}{b}", "fraction"],
  ["x^{2}", "x^{2}", "power"],
  ["c_{1}", "c_{1}", "subscript"],
  ["e^{rt}", "e^{rt}", "exponential"],
  ["\\sin x", "\\sin x", "sine"],
  ["\\cos x", "\\cos x", "cosine"],
  ["\\tan x", "\\tan x", "tangent"],
  ["\\ln x", "\\ln x", "natural log"],
  ["y'", "y'", "first derivative"],
  ["y''", "y''", "second derivative"],
  ["\\int f\\,dx", "\\int f\\,dx", "integral"],
  ["\\sqrt{x}", "\\sqrt{x}", "square root"],
  ["|x|", "|x|", "absolute value"],
  ["\\pm", "\\pm", "plus or minus"],
  ["\\Delta", "\\Delta", "Delta"],
  ["\\begin{pmatrix}a\\\\b\\end{pmatrix}", "\\begin{pmatrix}#?\\\\#?\\end{pmatrix}", "column vector"],
  ["\\alpha", "\\alpha", "alpha"],
  ["\\beta", "\\beta", "beta"],
  ["\\lambda", "\\lambda", "lambda"],
  ["\\mu", "\\mu", "mu"],
  ["\\omega", "\\omega", "omega"],
  ["\\theta", "\\theta", "theta"],
  ["\\pi", "\\pi", "pi"],
];

// --- Talking to the server ---------------------------------------------------

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers: { "X-Worksheet-Token": TOKEN, "Content-Type": "application/json" },
    });
  } catch {
    throw new Error("The worksheet server isn't running. Start it from Claude Code with /worksheet. Your progress is saved.");
  }
  $("restart-note").hidden = !response.headers.get("X-Worksheet-Restart");
  if (response.status === 403) {
    throw new Error("This tab isn't connected to the worksheet server. Open the page again from Claude Code with /worksheet.");
  }
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Something went wrong.");
  return body;
}

const act = (body) => api("/api/action", {
  method: "POST",
  body: JSON.stringify({ set: state.setId, problem: state.view && state.view.active, ...body }),
});

async function run(body, button) {
  if (button) button.disabled = true;
  try {
    const reply = await act(body);
    if (reply.view) render(reply.view);
    return reply;
  } catch (error) {
    toast(error.message);
  } finally {
    if (button) button.disabled = false;
  }
  return null;
}

async function waitForAsk(askId) {
  while (true) {
    await new Promise((done) => setTimeout(done, 1000));
    const { state: askState } = await api(`/api/ask?id=${askId}`);
    if (askState !== "pending") return;
  }
}

async function runAsk(body, button, label) {
  const original = button.textContent;
  button.disabled = true;
  button.textContent = label;
  try {
    const reply = await act(body);
    if (reply.view) render(reply.view);
    if (reply.ask) {
      await waitForAsk(reply.ask);
      await refresh();
    }
  } catch (error) {
    toast(error.message);
    button.disabled = false;
    button.textContent = original;
  }
}

async function refresh(problem) {
  const query = new URLSearchParams({ set: state.setId });
  if (problem) query.set("problem", problem);
  render(await api(`/api/view?${query}`));
}

// --- Rendering math ----------------------------------------------------------

function renderTex(tex, display = false) {
  try {
    return window.katex.renderToString(tex, { throwOnError: false, displayMode: display, strict: false });
  } catch {
    return "";
  }
}

// Text with $...$ math. Escapes the text around the math.
function richText(text) {
  const pieces = String(text).split(/(\$[^$]+\$|\[(?:fcf|gdt):[^\][]*\])/g);
  return pieces.map((piece) => {
    if (/^\[(fcf|gdt):/.test(piece)) return gdtInline(piece);
    if (piece.length > 2 && piece.startsWith("$") && piece.endsWith("$")) return renderTex(piece.slice(1, -1));
    return escapeHtml(piece);
  }).join("");
}

function escapeHtml(text) {
  const node = document.createElement("span");
  node.textContent = text;
  return node.innerHTML;
}

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key === "html") node.innerHTML = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value);
  }
  for (const child of children) if (child) node.append(child);
  return node;
}

// --- The page ----------------------------------------------------------------

function render(view) {
  const focusInfo = rememberFocus();
  state.view = view;
  renderHeader(view);
  renderMain(view);
  restoreFocus(focusInfo);
  const waiting = view.problem && (view.problem.steps || []).find((step) => step.explaining);
  if (waiting) watchExplanation(waiting.explaining);
}

function watchExplanation(askId) {
  if (state.watching === askId) return;
  state.watching = askId;
  waitForAsk(askId)
    .then(showReadyExplanation)
    .catch((error) => toast(error.message))
    .finally(() => {
      if (state.watching === askId) state.watching = null;
    });
}

// Adds the explanation in place. A full redraw would move the cursor and clear what they're typing.
async function showReadyExplanation() {
  const view = await api(`/api/view?${new URLSearchParams({ set: state.setId })}`);
  const card = document.querySelector("article[data-open-step]");
  const step = card && view.problem && (view.problem.steps || []).find((candidate) => candidate.id === card.dataset.openStep);
  if (!step || !state.view.problem || view.problem.id !== state.view.problem.id) return;
  const parts = card.querySelector("[data-explanation]") ? [] : explainParts(step);
  const waiting = card.querySelector("[data-explaining]");
  if (waiting) waiting.replaceWith(...parts);
  else if (card.querySelector(".feedback")) card.querySelector(".feedback").after(...parts);
  const button = card.querySelector("[data-action='explain']");
  const next = explainButton(step);
  if (button && next) button.replaceWith(next);
}

function rememberFocus() {
  const active = document.activeElement;
  if (active && active.tagName === "MATH-FIELD") return active.dataset.stepKey;
  return null;
}

function restoreFocus(key) {
  const open = document.querySelector("math-field[data-open='true']");
  const same = key && document.querySelector(`math-field[data-step-key="${CSS.escape(key)}"]`);
  const target = same || open;
  if (target) requestAnimationFrame(() => target.focus());
}

function renderHeader(view) {
  const picker = $("set-picker");
  picker.replaceChildren(...view.sets.map((s) => el("option", { value: s.id, text: s.title, selected: s.id === view.set.id })));
  $("book").textContent = [bookName(view.set.textbook), DIFFICULTY_NAMES[view.set.difficulty]].filter(Boolean).join(" \u00b7 ");

  const exam = view.exam;
  const examRunning = exam && !exam.submitted;
  $("exam-toggle").checked = Boolean(exam);
  $("fade-row").hidden = Boolean(exam);

  const showResults = exam && exam.submitted;
  $("tabs").hidden = Boolean(showResults);
  $("tabs").replaceChildren(...view.tabs.map((tab) => {
    const selected = tab.id === view.active;
    const count = examRunning ? "" : tab.unverified ? "not verified" : tab.skipped ? "skipped" : `${tab.done}/${tab.total}`;
    return el("button", {
      class: `tab${tab.complete && !examRunning ? " complete" : ""}${tab.skipped ? " skipped" : ""}`, role: "tab",
      "aria-selected": selected ? "true" : "false", "data-tab": tab.id,
      onclick: () => selectTab(tab.id),
    }, document.createTextNode(tab.review ? "Review" : `Problem ${tab.number}`), el("span", { class: "count", text: count }));
  }));

  const problem = view.problem;
  if (problem && !exam && !problem.unverified && !problem.skipped) {
    $("fade").value = problem.fade;
    $("fade-value").textContent = `${problem.fade}%`;
    $("fade-count").textContent = problem.final_only ? "" : `${problem.prefill_count} of ${problem.total} steps start filled in`;
    $("answer-mode").value = problem.final_only ? "final" : "steps";
    // Pre-filling hands out early steps, which final-answer mode doesn't ask for.
    $("fade").disabled = Boolean(problem.final_only);
  }
  $("grading-label").hidden = !view.set.written;
  $("grading").value = view.set.grading || "";
  $("answer-mode-label").hidden = !(problem && problem.final_available);
  manageTimer(exam);
}

async function selectTab(id) {
  await saveVisibleDrafts();
  run({ action: "tab", problem: id });
}

function renderMain(view) {
  const main = $("main");
  if (view.exam && view.exam.submitted) {
    main.replaceChildren(examResults(view.exam));
    return;
  }
  const problem = view.problem;
  if (!problem) {
    main.replaceChildren(el("p", { class: "muted", text: "This set has no problems yet." }));
    return;
  }
  const waiting = view.set.updating && view.set.updating.state === "waiting";
  const notices = view.exam ? [] : [updatingNotice(view.set.updating), !waiting && outdatedNotice("set", view.set.id, view.set.outdated)].filter(Boolean);
  const parts = [...notices, problemCard(problem, Boolean(view.exam))];
  if (problem.skipped) {
    const back = el("button", { type: "button", class: "primary", text: "Bring it back", "data-action": "unskip-problem" });
    back.addEventListener("click", () => run({ action: "unskip_problem" }, back));
    parts.push(el("div", { class: "note-box", "data-skipped-problem": "true" },
      el("p", { text: "You skipped this problem. It doesn't count toward your progress or appear in exam mode, and any work on it is saved." }),
      el("div", { class: "actions" }, back)));
    main.replaceChildren(...parts);
    return;
  }
  if (problem.unverified) {
    parts.push(el("div", { class: "feedback incorrect", text: "This problem's saved answer key doesn't match what was verified, so it won't be shown or graded. Ask Claude to regenerate it." }));
    main.replaceChildren(...parts);
    return;
  }
  if (problem.final_only && !problem.complete && !view.exam) {
    parts.push(el("p", { class: "muted", "data-final-only": "true",
      text: "Final answer only: work it out on paper and enter just the answer. The worked solution appears when you're done. To check your work along the way, switch Answer back to Step by step." }));
  }
  for (const step of problem.steps) parts.push(stepCard(step, problem));
  if (view.exam) {
    parts.push(el("div", { class: "actions" },
      el("button", { class: "primary", text: "Submit exam for grading", onclick: submitExam })));
  } else {
    const remaining = problem.total - problem.steps.length;
    if (remaining > 0) parts.push(el("p", { class: "remaining", text: `${remaining} more step${remaining === 1 ? "" : "s"} after this` }));
    if (problem.complete) parts.push(solutionCard(problem));
    // Adding a typed ODE problem only makes sense for a worksheet, not a course check.
    if (!view.set.course) parts.push(addProblemCard());
  }
  main.replaceChildren(...parts);
}

function problemCard(problem, inExam) {
  const conditions = (problem.ic || []).join(",\\quad ");
  const statement = problem.statement + (conditions ? `,\\quad ${conditions}` : "");
  const card = el("section", { class: "problem-card" },
    el("div", { class: "statement", html: renderTex(statement, true) }));
  const course = state.view && state.view.set.course;
  if (course) return courseProblemCard(card, problem, course, inExam);
  const facts = [problem.topic, problem.section && `Section ${problem.section}`].filter(Boolean).join(" · ");
  if (problem.context) card.append(el("p", { class: "context", html: richText(problem.context) }));
  // In an exam, choosing the method is part of the question, so its name stays off the page.
  if (!inExam && (facts || problem.method)) {
    const meta = el("div", { class: "meta", text: facts });
    meta.append(el("span", { class: "chip", text: methodName(problem.method) }));
    if (problem.origin === "generated") meta.append(el("span", { class: "chip warn", text: "generated: confirm the topic matches your book" }));
    card.append(meta);
  }
  if (!inExam && problem.book && problem.method !== CONCEPT_METHOD) card.append(bookPanel(problem));
  if (!inExam && !problem.skipped && !problem.unverified) {
    const skip = el("button", { type: "button", class: "skip-problem", text: "Skip this problem", "data-action": "skip-problem" });
    skip.addEventListener("click", () => run({ action: "skip_problem" }, skip));
    card.append(skip);
  }
  return card;
}

// A course set says which course and section it's for, instead of a textbook.
function courseProblemCard(card, problem, course, inExam) {
  const where = course.role === "placement" ? "Placement quiz" : course.section_title || course.section;
  const meta = el("div", { class: "meta" },
    el("a", { href: courseAddress(course.id), "data-course-link": course.id, text: course.title || "Course" }),
    document.createTextNode(where ? ` · ${where}` : ""),
    el("span", { class: "chip experimental", text: "Experimental course" }));
  card.append(meta);
  if (course.role === "placement" && !inExam) {
    card.append(el("p", { class: "muted", text: "Placement only counts in Exam mode, so turn on Exam mode to take it." }));
  }
  if (problem.review) {
    card.append(el("p", { class: "muted", "data-review-note": "", text: "These come from sections you've already done, to keep them fresh. They don't count toward this section." }));
  } else if (course.role === "check" && !inExam) {
    card.append(el("p", { class: "muted", "data-first-try": "", text: "Only your first try at each question counts. You can keep trying after that, to learn it." }));
  }
  if (!inExam && !problem.skipped && !problem.unverified) {
    const skip = el("button", { type: "button", class: "skip-problem", text: "Skip this problem", "data-action": "skip-problem" });
    skip.addEventListener("click", () => run({ action: "skip_problem" }, skip));
    card.append(skip);
  }
  return card;
}

function methodName(id) {
  return String(id || "").replaceAll("_", " ");
}

function bookPanel(problem) {
  const book = problem.book;
  const title = book.book ? `How ${book.book} does this` : "How this method works";
  const panel = el("details", { class: "own-method" }, el("summary", { text: title }));
  if (book.summary) {
    panel.append(el("div", { class: "note-box" },
      el("p", { html: richText(book.summary) }),
      el("p", { class: "muted", text: book.source === "pdf" ? "From the pages you provided." : "From general knowledge of the book, not its pages. Check it against your copy." }),
      sourceRow(book)));
  }
  if (problem.walkthrough) {
    panel.append(el("div", { class: "note-box" }, ...paragraphs(problem.walkthrough)));
  } else {
    const button = el("button", { text: "Ask Claude to walk through the method", style: "margin-top:8px" });
    button.addEventListener("click", () => runAsk({ action: "walkthrough" }, button, "Asking Claude..."));
    panel.append(button);
    if (problem.walkthrough_error) panel.append(el("p", { class: "muted", text: problem.walkthrough_error }));
  }
  return panel;
}

function paragraphs(text) {
  return String(text).split(/\n\s*\n/).map((part) => el("p", { html: richText(part) }));
}

function renderAnswer(answer, format) {
  return format === "text" ? el("p", { html: richText(answer) }) : el("div", { html: renderTex(answer, true) });
}

function figureList(step) {
  return (step.figures || []).map(renderFigure);
}

function stepCard(step, problem) {
  if (step.status === "prefilled") {
    return el("article", { class: "step prefilled" },
      stepTitle(step, "Pre-filled"),
      el("div", { class: "locked" }, renderAnswer(step.answer, step.answer_format)),
      ...figureList(step), sourceRow(step));
  }
  if (step.status === "skipped") {
    const undo = el("button", { type: "button", text: "Undo skip", "data-action": "unskip" });
    undo.addEventListener("click", () => run({ action: "unskip_step", step: step.id }, undo));
    return el("article", { class: "step prefilled", "data-skipped-step": step.id },
      stepTitle(step, "Skipped"),
      el("div", { class: "locked" }, renderAnswer(step.answer, step.answer_format)),
      ...figureList(step), sourceRow(step),
      el("div", { class: "actions" }, undo));
  }
  if (step.status === "correct") return correctCard(step);
  if (step.status === "exam") return examCard(step, problem);
  // A final answer has to say what's being asked for, so approach mode's hidden instructions don't apply.
  if (problem.approach && !problem.final_only && recall(approachKey(step)) !== "shown") return approachCard(step, problem);
  return openCard(step, problem);
}

// Approach mode: a step's name and instructions stay hidden until asked for, so the
// student decides what comes next before being told.
function approachKey(step) {
  return `worksheet-approach/${state.setId}/${state.view.active}/${step.id}`;
}

function approachCard(step, problem) {
  const number = problem.steps.indexOf(step) + 1;
  const card = el("article", { class: "step open", "data-open-step": step.id, "data-approach": step.id },
    el("h3", { text: `Step ${number} of ${problem.total}: what comes next?` }));
  const show = el("button", { text: "Hint: show this step", "data-action": "show-step" });
  show.addEventListener("click", () => {
    remember(approachKey(step), "shown");
    card.replaceWith(openCard(step, problem));
  });
  if (step.input && step.input !== "math") {
    card.append(el("p", { class: "prompt", text: "Decide how you would continue from here, then show the step to answer it." }),
      el("div", { class: "actions" }, show));
    return card;
  }
  card.append(el("p", { class: "prompt", text: "Decide how you would continue from here, then work it out and enter the result. If you're not sure what this step is, show it." }));
  const { field, preview } = mathField(step, step.draft, (latex) => queueDraft(step.id, latex));
  field.dataset.open = "true";
  card.append(field, preview);
  const submit = el("button", { class: "primary", text: "Submit", "data-action": "submit" });
  const send = () => run({ action: "submit", step: step.id, latex: field.value }, submit);
  submit.addEventListener("click", send);
  field.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  });
  card.append(el("div", { class: "actions" }, submit, show));
  const feedback = feedbackBox(step);
  if (feedback) card.append(feedback);
  return card;
}

function stepTitle(step, word) {
  const title = el("h3", { html: richText(step.label) });
  if (word) title.append(el("span", { class: "status-word", text: ` ${word}` }));
  return title;
}

// Graded by the server on what was picked or built, so the answer reads as text and not as an equation.
const EXACT_INPUTS = ["multiple_choice", "numeric", "match", "order", "control_frame"];

function correctCard(step) {
  const card = el("article", { class: "step correct" }, stepTitle(step, "Correct"));
  if (EXACT_INPUTS.includes(step.input)) {
    card.append(el("div", { class: "locked course-answer", html: richText(step.readback || step.draft) }));
  } else if (step.input !== "discussion") card.append(el("div", { class: "locked", html: renderTex(step.draft || step.readback, true) }));
  card.append(...figureList(step));
  const chips = el("div", { class: "meta" });
  if (step.hint_level) chips.append(el("span", { class: "chip", text: `hints used: level ${step.hint_level}` }));
  if (step.confidence === "numeric") chips.append(el("span", { class: "chip", text: "confirmed numerically, no symbolic proof" }));
  if (step.confidence === "string") chips.append(el("span", { class: "chip warn", text: "matched as text, couldn't parse as math" }));
  if (step.confidence && step.confidence.startsWith("own method")) chips.append(el("span", { class: "chip", text: step.confidence }));
  if (chips.childNodes.length) card.append(chips);
  if (step.own && step.own.reason) {
    card.append(el("div", { class: "note-box" }, step.own.credit < 1 && el("strong", { text: `${creditText(step.own)} credit. ` }), el("span", { html: richText(step.own.reason) })));
  }
  const points = pointList(step.own);
  if (points) card.append(points);
  if (step.own && step.own.work) card.append(el("div", { class: "note-box" }, el("h4", { text: step.input === "discussion" ? "What you wrote" : "Your method" }), el("p", { html: richText(step.own.work) })));
  const citation = sourceRow(step);
  if (citation) card.append(citation);
  return card;
}

// MathLive refuses some settings until the element is in the page.
function newField(label, initial) {
  const field = new ML();
  field.setAttribute("aria-label", label);
  field.textContent = initial || "";
  field.mathVirtualKeyboardPolicy = "manual";
  // By default a digit ends an exponent, so e^2x would silently become e^2 * x.
  field.smartSuperscript = false;
  field.smartMode = false;
  field.mathModeSpace = "\\,";
  field.addEventListener("mount", () => {
    field.menuItems = [];
    // Plain \\int, not the default with two empty limit boxes.
    field.inlineShortcuts = { ...field.inlineShortcuts, int: "\\int", pm: "\\pm" };
  });
  return field;
}

function mathField(step, initial, onChange) {
  const key = `${state.view.active}/${step.id}`;
  const field = newField(`Answer for ${step.label}`, initial);
  field.dataset.stepKey = key;
  field.dataset.step = step.id;
  const preview = el("div", { class: "preview", "data-preview": step.id, html: initial ? renderTex(initial, true) : "" });
  field.addEventListener("input", () => {
    preview.innerHTML = field.value ? renderTex(field.value, true) : "";
    if (onChange) onChange(field.value);
  });
  field.addEventListener("focus", () => { state.focused = field; });
  return { field, preview };
}

function queueDraft(stepId, latex) {
  clearTimeout(state.draftTimers.get(stepId));
  const problem = state.view.active;
  state.draftTimers.set(stepId, setTimeout(() => {
    act({ action: "draft", problem, step: stepId, latex }).catch(() => {});
  }, 500));
}

// Sends what's in the boxes right now, so nothing typed in the last moment is lost.
function saveVisibleDrafts() {
  const saves = [];
  for (const box of document.querySelectorAll("textarea[data-exam-discussion]")) {
    clearTimeout(state.draftTimers.get(`discussion-${box.dataset.examDiscussion}`));
    saves.push(act({ action: "exam_own", step: box.dataset.examDiscussion, work: box.value, result: "" }).catch(() => {}));
  }
  for (const box of document.querySelectorAll("input[data-numeric]")) {
    clearTimeout(state.draftTimers.get(box.dataset.numeric));
    saves.push(act({ action: "draft", step: box.dataset.numeric, latex: box.value }).catch(() => {}));
  }
  for (const field of document.querySelectorAll("math-field[data-step]")) {
    if ((field.dataset.open === "true" || field.dataset.exam === "true") && field.value) {
      clearTimeout(state.draftTimers.get(field.dataset.step));
      saves.push(act({ action: "draft", step: field.dataset.step, latex: field.value }).catch(() => {}));
    }
  }
  return Promise.all(saves);
}

function choiceInput(step, name, onPick) {
  const group = el("fieldset", { class: "choices", "data-choices": step.id });
  group.append(el("legend", { class: "muted", text: "Choose one" }));
  for (const option of step.options) {
    const input = el("input", { type: "radio", name, value: option, checked: option === step.draft });
    input.addEventListener("change", () => onPick(option));
    group.append(el("label", { class: "choice" }, input, document.createTextNode(option.replace(/^\\text\{|\}$/g, ""))));
  }
  return group;
}

// Course items: the server grades option indices, so options can hold math.
function pickedOptions(draft) {
  const match = /choices:([\d,]*)/.exec(draft || "");
  return match ? match[1].split(",").filter(Boolean).map(Number) : [];
}

function optionsInput(step, name, onChange) {
  const group = el("fieldset", { class: "choices", "data-choices": step.id });
  group.append(el("legend", { class: "muted", text: step.multi ? "Choose all that apply" : "Choose one" }));
  const chosen = new Set(pickedOptions(step.draft));
  step.options.forEach((option, index) => {
    const input = el("input", { type: step.multi ? "checkbox" : "radio", name, value: String(index), checked: chosen.has(index) });
    input.addEventListener("change", () => {
      const picked = [...group.querySelectorAll("input")].filter((box) => box.checked).map((box) => box.value);
      onChange(picked.length ? `choices:${picked.join(",")}` : "");
    });
    group.append(el("label", { class: "choice" }, input, el("span", { html: richText(option) })));
  });
  return group;
}

function numericInput(step, onChange) {
  const input = el("input", { type: "text", inputmode: "decimal", class: "numeric-input", "data-numeric": step.id,
    "aria-label": step.unit ? `Answer in ${step.unit}` : "Answer", autocomplete: "off" });
  input.value = step.draft || "";
  input.addEventListener("input", () => onChange(input.value));
  return { input, row: el("div", { class: "numeric-row" }, input, step.unit && el("span", { class: "unit", text: step.unit })) };
}

// What the options say is listed by letter, since a menu can't show a symbol or an equation.
function matchInput(step, onChange) {
  const letter = (index) => String.fromCharCode(65 + index);
  const before = /^match:([\d,]*)$/.exec(step.draft || "");
  const picked = before ? before[1].split(",") : [];
  const rows = step.left.map((name, index) => {
    const select = el("select", { "aria-label": `Goes with ${name}`, "data-match": index }, el("option", { value: "", text: "Choose" }),
      ...step.options.map((_, at) => el("option", { value: at, text: letter(at) })));
    select.value = picked[index] || "";
    select.addEventListener("change", () => onChange(`match:${rows.map((row) => row.querySelector("select").value).join(",")}`));
    return el("div", { class: "match-row" }, select, el("span", { html: richText(name) }));
  });
  return el("div", { class: "match", "data-matching": step.id }, el("div", { class: "match-left" }, ...rows),
    el("ol", { class: "match-options", type: "A" }, ...step.options.map((option) => el("li", { html: richText(option) }))));
}

function orderInput(step, onChange) {
  const before = /^order:([\d,]+)$/.exec(step.draft || "");
  let order = before ? before[1].split(",").map(Number) : step.options.map((_, index) => index);
  const list = el("ol", { class: "order", "data-ordering": step.id });
  const draw = () => list.replaceChildren(...order.map((option, place) => {
    const move = (by, name, sign) => el("button", { type: "button", "aria-label": `${name} ${place + 1}`, "data-move": name, disabled: !(place + by in order), text: sign, onclick: () => {
      [order[place], order[place + by]] = [order[place + by], order[place]];
      draw();
      const again = list.children[place + by].querySelector(`[data-move="${name}"]`);
      (again.disabled ? list.children[place + by].querySelector("button:not(:disabled)") : again).focus();
      onChange(`order:${order.join(",")}`);
    } });
    return el("li", {}, el("div", { class: "order-row" }, move(-1, "Up", "\u2191"), move(1, "Down", "\u2193"), el("span", { html: richText(step.options[option]) })));
  }));
  draw();
  return { list, value: () => `order:${order.join(",")}` };
}

// A feature control frame, one compartment at a time, drawn as it's built.
function frameInput(step, onChange) {
  const [symbol = "", tolerance = "", ...datums] = (step.draft || "").split("|").map((cell) => cell.trim());
  const read = /^(dia )?([\d.]*)((?: \([A-Z]+\)(?: [\d.]+)?)*)$/.exec(tolerance) || [];
  const marks = [...(read[3] || "").matchAll(/\(([A-Z]+)\)(?: ([\d.]+))?/g)];
  const choose = (name, label, options, value) => {
    const select = el("select", { "data-frame": name, "aria-label": label }, ...options.map(([key, text]) => el("option", { value: key, text })));
    select.value = value || "";
    return select;
  };
  const material = (name, label, value) => choose(name, label, [["", "no modifier"], ["(M)", "(M) maximum material"], ["(L)", "(L) least material"]], value);
  const characteristic = choose("symbol", "Geometric characteristic", [["", "Characteristic"], ...GDT_CHARACTERISTICS.map((name) => [name, name])], symbol);
  const zone = el("input", { type: "checkbox", "data-frame": "zone", checked: Boolean(read[1]) });
  const value = el("input", { type: "text", inputmode: "decimal", class: "numeric-input", "data-frame": "value", "aria-label": "Tolerance value", placeholder: "0.25", autocomplete: "off" });
  value.value = read[2] || "";
  const condition = material("condition", "Modifier on the tolerance", (marks.find((mark) => "ML".includes(mark[1])) || [""])[0]);
  const other = marks.find((mark) => !"ML".includes(mark[1])) || [];
  const extra = choose("extra", "Another modifier", [["", "nothing else"], ["(P)", "(P) projected, by"], ["(U)", "(U) unequally disposed, by"], ["(T)", "(T) tangent plane"], ["(F)", "(F) free state"]], other[1] && `(${other[1]})`);
  const amount = el("input", { type: "text", inputmode: "decimal", class: "numeric-input", "data-frame": "amount", "aria-label": "How much", autocomplete: "off" });
  amount.value = other[2] || "";
  const places = ["Primary datum", "Secondary datum", "Tertiary datum"].map((name, index) => {
    const [, letters = "", mark = ""] = /^([A-Z-]*) ?(\([ML]\))?$/.exec(datums[index] || "") || [];
    const letter = el("input", { type: "text", class: "datum-input", maxlength: 5, "data-frame": `datum${index}`, "aria-label": name, autocomplete: "off" });
    letter.value = letters;
    return { name, letter, mark: material(`mark${index}`, `Modifier on the ${name.toLowerCase()}`, mark) };
  });
  const preview = el("div", { class: "frame-preview", "data-frame-preview": step.id, "aria-live": "polite" });
  const build = () => {
    const needs = ["(P)", "(U)"].includes(extra.value);
    amount.hidden = !needs;
    const number = value.value.trim();
    const cells = [characteristic.value, [zone.checked && "dia", number, condition.value, extra.value, needs && amount.value.trim()].filter(Boolean).join(" ")];
    for (const place of places) {
      const letters = place.letter.value.trim().toUpperCase();
      if (letters) cells.push([letters, place.mark.value].filter(Boolean).join(" "));
    }
    const whole = characteristic.value && /^\d*\.?\d+$/.test(number);
    preview.innerHTML = whole ? gdtInline(`[fcf: ${cells.join(" | ").replace(/[\][]/g, "")}]`) : "";
    if (!whole) preview.textContent = "Choose a characteristic and enter a tolerance to see the frame.";
    return whole ? cells.join(" | ") : "";
  };
  const box = el("div", { class: "frame-builder", "data-frame-builder": step.id },
    el("div", { class: "frame-row" }, characteristic),
    el("div", { class: "frame-row" }, el("span", { class: "frame-name", text: "Tolerance" }), el("label", { class: "check" }, zone, document.createTextNode(" \u2300")), value, condition, extra, amount),
    ...places.map((place) => el("div", { class: "frame-row" }, el("span", { class: "frame-name", text: place.name }), place.letter, place.mark)), preview);
  box.addEventListener("input", () => onChange(build()));
  build();
  return { box, value: build };
}

// The input for one of these questions, and how to read it when Submit is pressed.
function exactInput(step, onChange) {
  if (step.input === "match") {
    let picked = step.draft || "";
    return { node: matchInput(step, (value) => { picked = value; onChange(value); }), value: () => (/^match:\d+(,\d+)*$/.test(picked) ? picked : ""), missing: "Choose something for every one first." };
  }
  if (step.input === "order") {
    const { list, value } = orderInput(step, onChange);
    return { node: list, value, missing: "" };
  }
  const { box, value } = frameInput(step, onChange);
  return { node: box, value, missing: "Choose a characteristic and enter a tolerance first." };
}

function exactCard(step) {
  const card = el("article", { class: "step open", "data-open-step": step.id }, stepTitle(step), ...figureList(step), el("p", { class: "prompt", html: richText(step.prompt) }));
  const input = exactInput(step, (value) => queueDraft(step.id, value));
  const submit = el("button", { class: "primary", text: "Submit", "data-action": "submit" });
  submit.addEventListener("click", () => {
    const latex = input.value();
    return latex ? run({ action: "submit", step: step.id, latex }, submit) : toast(input.missing);
  });
  card.append(input.node, el("div", { class: "actions" }, submit, hintButton(step), skipButton(step), explainButton(step)));
  const feedback = feedbackBox(step);
  if (feedback) card.append(feedback);
  card.append(...explainParts(step), ...hintBoxes(step));
  return card;
}

function multipleChoiceCard(step) {
  const card = el("article", { class: "step open", "data-open-step": step.id }, stepTitle(step), ...figureList(step));
  card.append(el("p", { class: "prompt", html: richText(step.prompt) }));
  let picked = step.draft;
  card.append(optionsInput(step, `choice-${step.id}`, (value) => { picked = value; queueDraft(step.id, value); }));
  const submit = el("button", { class: "primary", text: "Submit", "data-action": "submit" });
  submit.addEventListener("click", () => {
    if (!picked) return toast(step.multi ? "Choose at least one first." : "Choose one first.");
    run({ action: "submit", step: step.id, latex: picked }, submit);
    return null;
  });
  card.append(el("div", { class: "actions" }, submit, hintButton(step), skipButton(step), explainButton(step)));
  const feedback = feedbackBox(step);
  if (feedback) card.append(feedback);
  card.append(...explainParts(step), ...hintBoxes(step));
  return card;
}

function numericCard(step) {
  const card = el("article", { class: "step open", "data-open-step": step.id }, stepTitle(step), ...figureList(step));
  card.append(el("p", { class: "prompt", html: richText(step.prompt) }));
  const { input, row } = numericInput(step, (value) => queueDraft(step.id, value));
  card.append(row);
  const submit = el("button", { class: "primary", text: "Submit", "data-action": "submit" });
  const send = () => (input.value.trim() ? run({ action: "submit", step: step.id, latex: input.value }, submit) : toast("Enter a number first."));
  submit.addEventListener("click", send);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      send();
    }
  });
  card.append(el("div", { class: "actions" }, submit, hintButton(step), skipButton(step), explainButton(step)));
  const feedback = feedbackBox(step);
  if (feedback) card.append(feedback);
  card.append(...explainParts(step), ...hintBoxes(step));
  return card;
}

function hintBoxes(step) {
  return (step.hints || []).map((hint) => {
    const box = el("div", { class: "note-box", "data-hint": hint.level }, el("h4", { text: hint.name }));
    box.append(hint.math ? el("div", { html: renderTex(hint.math, true) }) : el("p", { html: richText(hint.text) }));
    return box;
  });
}

function skipButton(step) {
  const skip = el("button", { type: "button", text: "Skip this part", "data-action": "skip" });
  skip.addEventListener("click", () => run({ action: "skip_step", step: step.id }, skip));
  return skip;
}

function hintButton(step) {
  const level = step.hint_level || 0;
  if (level >= 3) return null;
  const hint = el("button", { text: ["Hint: nudge", "Hint: method", "Hint: answer"][level], "data-action": "hint" });
  hint.addEventListener("click", () => run({ action: "hint", step: step.id }, hint));
  return hint;
}

function feedbackBox(step) {
  if (!step.message || !step.feedback || step.feedback === "correct") return null;
  const box = el("div", { class: `feedback ${step.feedback}`, html: richText(step.message) });
  if (step.readback && step.input === "math") box.append(el("span", { class: "readback", html: `Read as: ${renderTex(step.readback)}` }));
  return box;
}

function explainParts(step) {
  const parts = (step.explanations || []).map((entry) => el("div", { class: "note-box", "data-explanation": "true" },
    el("h4", { text: entry.from === "sympy" ? "What SymPy found" : "Why this is wrong" }),
    ...paragraphs(entry.text)));
  if (step.explaining) {
    parts.push(el("div", { class: "note-box explaining", role: "status", "data-explaining": "true" },
      el("span", { class: "spinner", "aria-hidden": "true" }),
      el("span", { text: "Claude is working out why. It will appear here when it's ready, and you can keep working." })));
  }
  return parts;
}

function explainButton(step) {
  if (!step.can_explain) return null;
  const explain = el("button", { text: step.explaining ? "Explaining..." : "Explain why", "data-action": "explain" });
  explain.addEventListener("click", async () => {
    const reply = await run({ action: "explain", step: step.id }, explain);
    if (reply && reply.ask) watchExplanation(reply.ask);
  });
  if (step.explaining || (step.explanations && step.explanations.length)) explain.disabled = true;
  return explain;
}

function choiceCard(step) {
  const card = el("article", { class: "step open", "data-open-step": step.id }, stepTitle(step));
  card.append(el("p", { class: "prompt", html: richText(step.prompt) }));
  let picked = step.draft;
  card.append(choiceInput(step, `choice-${step.id}`, (option) => { picked = option; }));
  const submit = el("button", { class: "primary", text: "Submit", "data-action": "submit" });
  submit.addEventListener("click", () => {
    if (!picked) return toast("Choose one first.");
    run({ action: "submit", step: step.id, latex: picked }, submit);
    return null;
  });
  card.append(el("div", { class: "actions" }, submit, hintButton(step), skipButton(step), explainButton(step)));
  const feedback = feedbackBox(step);
  if (feedback) card.append(feedback);
  card.append(...explainParts(step), ...hintBoxes(step));
  return card;
}

const GRADING_NAMES = { strict: "Strict: every point has to be right", standard: "Partial credit: right from 75%", lenient: "Lenient: right from half the points" };
const POINT_NAMES = { yes: "Got it", partly: "Partly", no: "Missing" };

// Said before they answer, since how much to write depends on it.
function gradedHow(step) {
  if (!step.grading) return null;
  const count = step.point_count ? `${step.point_count} point${step.point_count === 1 ? "" : "s"} to make. ` : "";
  return el("p", { class: "muted graded-how", text: `${count}${GRADING_NAMES[step.grading]}.` });
}

// Each point with the student's own words that earned it. One without its text is still theirs to find.
function pointList(own) {
  if (!own || !(own.points || []).length) return null;
  return el("ul", { class: "points" }, ...own.points.map((point) => el("li", { "data-met": point.met },
    el("span", { class: "point-mark", text: POINT_NAMES[point.met] }),
    el("span", {}, el("span", { html: point.text ? richText(point.text) : point.met === "partly" ? "A point you only partly made" : "A point you haven't made yet" }),
      point.quote && el("span", { class: "point-quote", text: `You wrote: ${point.quote}` })))));
}

const creditText = (own) => `${Math.round(100 * own.credit)}%`;

function discussionCard(step) {
  const card = el("article", { class: "step open", "data-open-step": step.id }, stepTitle(step));
  card.append(...figureList(step));
  card.append(el("p", { class: "prompt", html: richText(step.prompt) }));
  const own = step.own;
  const work = el("textarea", { "data-discussion": step.id, placeholder: step.placeholder || "Write your discussion. Use $...$ for math." });
  work.value = (own && own.work) || "";
  const submit = el("button", { class: "primary", text: "Submit for Claude to read", "data-action": "own" });
  submit.addEventListener("click", () => runAsk({ action: "own", step: step.id, work: work.value, result: "" }, submit, "Claude is reading..."));
  card.append(...[gradedHow(step)].filter(Boolean), work, el("div", { class: "actions" }, submit, hintButton(step), skipButton(step)));
  if (own && own.state === "invalid") {
    const partial = own.credit > 0 && own.credit < 1 ? `<strong>${creditText(own)} so far.</strong> ` : "";
    card.append(el("div", { class: "feedback incorrect", html: partial + richText(own.reason) }), ...[pointList(own)].filter(Boolean));
  }
  if (own && own.state === "unclear") {
    card.append(el("div", { class: "feedback restate" }, el("strong", { text: "Claude isn't sure what you meant. " }), el("span", { html: richText(own.reason) }),
      el("span", { class: "readback", text: "Add to your answer above and submit it again. This didn't count as a try." })));
  }
  if (own && own.state === "pending") card.append(el("p", { class: "muted", text: "Waiting on Claude." }));
  card.append(...hintBoxes(step));
  return card;
}

function openCard(step, problem) {
  if (step.input === "choice") return choiceCard(step);
  if (step.input === "multiple_choice") return multipleChoiceCard(step);
  if (step.input === "numeric") return numericCard(step);
  if (EXACT_INPUTS.includes(step.input)) return exactCard(step);
  if (step.input === "discussion") return discussionCard(step);
  const card = el("article", { class: "step open", "data-open-step": step.id }, stepTitle(step));
  card.append(el("p", { class: "prompt", html: richText(step.prompt) }));
  card.append(...figureList(step));
  const { field, preview } = mathField(step, step.draft, (latex) => queueDraft(step.id, latex));
  field.dataset.open = "true";
  card.append(field, preview);

  const submit = el("button", { class: "primary", text: "Submit", "data-action": "submit" });
  const send = () => run({ action: "submit", step: step.id, latex: field.value }, submit);
  submit.addEventListener("click", send);
  field.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  });

  card.append(el("div", { class: "actions" }, submit, hintButton(step), skipButton(step), explainButton(step)));
  const feedback = feedbackBox(step);
  if (feedback) card.append(feedback);
  card.append(...explainParts(step), ...hintBoxes(step));
  card.append(ownMethodPanel(step, problem));
  return card;
}

function ownMethodPanel(step, problem, inExam = false) {
  const own = step.own;
  const panel = el("details", { class: "own-method", open: Boolean(own && (own.state === "invalid" || own.state === "pending")) },
    el("summary", { text: "My own method" }));
  const work = el("textarea", { "data-own-work": step.id, placeholder: "Write your reasoning. Use $...$ for math." });
  work.value = (own && own.work) || "";
  const label = el("label", { text: "Your result for this step (optional, but SymPy will check it)" });
  const { field, preview } = mathField({ ...step, id: `${step.id}-own` }, own && own.result);
  const send = el("button", { text: inExam ? "Save for grading" : "Check my method", "data-action": "own" });
  send.addEventListener("click", () => {
    if (inExam) {
      run({ action: "exam_own", step: step.id, work: work.value, result: field.value }, send);
    } else {
      runAsk({ action: "own", step: step.id, work: work.value, result: field.value }, send, "Claude is checking...");
    }
  });
  panel.append(work, label, field, preview, send);
  if (own && own.state === "invalid") {
    panel.append(el("div", { class: "feedback incorrect", html: richText(own.reason) }));
  } else if (own && inExam) {
    panel.append(el("p", { class: "muted", text: "Saved. Claude will judge this when the exam is submitted." }));
  } else if (own && own.state === "pending") {
    panel.append(el("p", { class: "muted", text: "Waiting on Claude." }));
  }
  return panel;
}

function examCard(step, problem) {
  const card = el("article", { class: "step open" }, stepTitle(step));
  if (step.input === "discussion") {
    card.append(...figureList(step), el("p", { class: "prompt", html: richText(step.prompt) }));
    const work = el("textarea", { "data-exam-discussion": step.id, placeholder: step.placeholder || "Write your discussion. Use $...$ for math." });
    if (gradedHow(step)) card.append(gradedHow(step));
    work.value = (step.own && step.own.work) || "";
    const key = `discussion-${step.id}`;
    work.addEventListener("input", () => {
      clearTimeout(state.draftTimers.get(key));
      state.draftTimers.set(key, setTimeout(() => act({ action: "exam_own", step: step.id, work: work.value, result: "" }).catch(() => {}), 500));
    });
    card.append(work);
    return card;
  }
  if (EXACT_INPUTS.includes(step.input)) card.append(...figureList(step));
  card.append(el("p", { class: "prompt", html: richText(step.prompt) }));
  if (["match", "order", "control_frame"].includes(step.input)) {
    card.append(exactInput(step, (value) => queueDraft(step.id, value)).node);
    return card;
  }
  if (step.input === "choice") {
    card.append(choiceInput(step, `exam-${state.view.active}-${step.id}`, (option) => {
      act({ action: "draft", step: step.id, latex: option }).catch(() => {});
    }));
    return card;
  }
  if (step.input === "multiple_choice") {
    card.append(optionsInput(step, `exam-${state.view.active}-${step.id}`, (value) => {
      act({ action: "draft", step: step.id, latex: value }).catch(() => {});
    }));
    return card;
  }
  if (step.input === "numeric") {
    const { input, row } = numericInput(step, (value) => queueDraft(step.id, value));
    input.dataset.exam = "true";
    card.append(row);
    return card;
  }
  const { field, preview } = mathField(step, step.draft, (latex) => queueDraft(step.id, latex));
  field.dataset.exam = "true";
  card.append(field, preview, ownMethodPanel(step, problem, true));
  return card;
}

function solutionCard(problem) {
  const card = el("section", { class: "solution-card", "data-solution": "true" }, el("h2", { text: "Worked solution" }));
  for (const row of problem.solution) {
    const item = el("div", { class: "solution-row" }, el("h4", { html: richText(row.label) }),
      el("div", { class: "ans" }, renderAnswer(row.answer, row.answer_format)), ...(row.figures || []).map(renderFigure));
    if (row.note) item.append(el("div", { class: "why", html: richText(row.note) }));
    const citation = sourceRow(row);
    if (citation) item.append(citation);
    if (row.own) item.append(el("div", { class: "why", html: `${row.kind === "discussion" ? "You wrote" : "You used your own method"}: ${richText(row.own)}` }));
    card.append(item);
  }
  const methodSources = problem.book ? sourceRow(problem.book) : null;
  if (methodSources && problem.method !== CONCEPT_METHOD) card.append(el("div", { class: "solution-method" }, el("h4", { text: "About this method" }), methodSources));
  const verified = problem.verified || {};
  if (problem.solution.some((row) => row.status === "skipped")) card.append(el("p", { class: "muted", text: "Includes the parts you skipped." }));
  if (problem.solution.some((row) => row.status === "not_needed")) card.append(el("p", { class: "muted", text: "Includes the steps you didn't have to enter in final-answer mode." }));
  const routes = [
    verified.residual && `substitution into the ODE ${verified.residual}`,
    verified.checkodesol && `checkodesol ${verified.checkodesol}`,
    verified.matrix_exponential && `matrix exponential ${verified.matrix_exponential}`,
    verified.dsolve && `dsolve ${verified.dsolve}`,
    verified.classification,
    verified.numeric && `numeric integration ${verified.numeric}`,
  ].filter(Boolean).join("; ");
  card.append(el("p", { class: "verified", text: verified.concept ? `${verified.concept}.` : `Answer key verified before you saw it: ${routes}.` }));
  return card;
}

function addProblemCard() {
  const panel = el("details", { class: "own-method problem-card" }, el("summary", { text: "Type in a new problem for this set" }));
  const statement = newField("New problem", "");
  const conditions = el("input", { type: "text", placeholder: "Initial conditions (optional), like y(0)=1, y'(0)=0", style: "width:100%;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:var(--panel);color:inherit" });
  const method = el("select", { "aria-label": "Method" });
  fillMethods(method);
  const add = el("button", { class: "primary", text: "Verify and add" });
  add.addEventListener("click", async () => {
    add.disabled = true;
    add.textContent = "Verifying with SymPy...";
    const ic = conditions.value.split(",").map((part) => part.trim()).filter(Boolean);
    const current = state.view.problem || {};
    await run({ action: "add_problem", spec: { statement: statement.value, ic, method: method.value, section: current.section || "", topic: current.topic || "" } });
    add.disabled = false;
    add.textContent = "Verify and add";
  });
  panel.append(el("div", { class: "add-form" }, el("label", { text: "ODE" }), statement,
    el("label", { text: "Initial conditions" }), conditions, el("label", { text: "Method" }), method, add));
  return panel;
}

async function fillMethods(select) {
  const { methods } = await api("/api/methods");
  select.replaceChildren(...methods.filter((m) => m.id !== CONCEPT_METHOD).map((m) => el("option", { value: m.id, text: m.name })));
}

// --- Figures ----------------------------------------------------------------

const SUBSCRIPTS = { 0: "\u2080", 1: "\u2081", 2: "\u2082", 3: "\u2083" };
const SVG_NS = "http://www.w3.org/2000/svg";

function plainName(name) {
  return String(name).replace(/_(\d)/g, (_, digit) => SUBSCRIPTS[digit] || digit);
}

function svgEl(tag, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function niceTicks(low, high, count = 5) {
  const span = high - low || 1;
  const raw = span / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const unit = [1, 2, 5, 10].map((m) => m * power).find((m) => raw <= m) || 10 * power;
  const ticks = [];
  for (let v = Math.ceil(low / unit) * unit; v <= high + unit * 1e-9; v += unit) ticks.push(Math.abs(v) < unit * 1e-9 ? 0 : v);
  return ticks;
}

function tickText(value) {
  const size = Math.abs(value);
  if (size >= 1000 || (size > 0 && size < 0.01)) return value.toExponential(0);
  return String(Number(value.toPrecision(3)));
}

function polyline(points, x, y) {
  return points.map(([a, b]) => `${x(a).toFixed(1)},${y(b).toFixed(1)}`).join(" ");
}

function arrowHead(points, x, y, klass) {
  if (points.length < 3) return null;
  const mid = Math.floor(points.length / 2);
  const [ax, ay] = [x(points[mid - 1][0]), y(points[mid - 1][1])];
  const [bx, by] = [x(points[mid][0]), y(points[mid][1])];
  const length = Math.hypot(bx - ax, by - ay);
  if (length < 0.01) return null;
  const [ux, uy] = [(bx - ax) / length, (by - ay) / length];
  const tip = `${bx.toFixed(1)},${by.toFixed(1)}`;
  const left = `${(bx - 8 * ux - 4 * uy).toFixed(1)},${(by - 8 * uy + 4 * ux).toFixed(1)}`;
  const right = `${(bx - 8 * ux + 4 * uy).toFixed(1)},${(by - 8 * uy - 4 * ux).toFixed(1)}`;
  return svgEl("polygon", { points: `${tip} ${left} ${right}`, class: klass });
}

function legendRow(entries) {
  const row = el("div", { class: "fig-legend" });
  for (const [klass, name] of entries) {
    const key = svgEl("svg", { width: 20, height: 10, "aria-hidden": "true" });
    key.append(svgEl("line", { x1: 0, x2: 20, y1: 5, y2: 5, class: klass }));
    row.append(el("span", {}, key, document.createTextNode(` ${name}`)));
  }
  return row;
}

function renderFigure(figure) {
  if (figure.kind === "drawing" || figure.kind === "picture") {
    return el("figure", { class: `figure ${figure.kind}`, "data-figure": figure.kind },
      figure.kind === "drawing" ? gdtDrawing(figure) : el("img", { src: `/source/${figure.file}?${new URLSearchParams({ token: TOKEN })}`, alt: figure.alt }),
      figure.caption && el("p", { class: "fig-caption", html: richText(figure.caption) }),
      figure.kind === "picture" && el("p", { class: "fig-caption", text: `From ${figure.name}, page ${figure.page}` }));
  }
  const box = el("figure", { class: "figure", "data-figure": figure.kind });
  if (figure.title) box.append(el("figcaption", { class: "fig-title", text: figure.title }));
  box.append(figure.kind === "phase" ? phaseChart(figure) : lineChart(figure));
  if (figure.caption) box.append(el("p", { class: "fig-caption", text: figure.caption }));
  return box;
}

function phaseChart(figure) {
  const size = 420;
  const pad = 34;
  const w = figure.window;
  const x = (v) => pad + ((v + w) / (2 * w)) * (size - pad - 10);
  const y = (v) => size - pad - ((v + w) / (2 * w)) * (size - pad - 10);
  const svg = svgEl("svg", { viewBox: `0 0 ${size} ${size}`, class: "chart", role: "img", "aria-label": figure.alt || "Phase portrait" });
  const clipId = `clip-${Math.random().toString(36).slice(2)}`;
  const clip = svgEl("clipPath", { id: clipId });
  clip.append(svgEl("rect", { x: x(-w), y: y(w), width: x(w) - x(-w), height: y(-w) - y(w) }));
  svg.append(clip);
  for (const tick of niceTicks(-w, w)) {
    svg.append(svgEl("line", { x1: x(tick), x2: x(tick), y1: y(-w), y2: y(w), class: tick === 0 ? "axis" : "grid" }));
    svg.append(svgEl("line", { x1: x(-w), x2: x(w), y1: y(tick), y2: y(tick), class: tick === 0 ? "axis" : "grid" }));
    svg.append(svgEl("text", { x: x(tick), y: y(-w) + 15, class: "tick", "text-anchor": "middle" }, tickText(tick)));
    svg.append(svgEl("text", { x: x(-w) - 6, y: y(tick) + 4, class: "tick", "text-anchor": "end" }, tickText(tick)));
  }
  const body = svgEl("g", { "clip-path": `url(#${clipId})` });
  for (const [dx, dy] of figure.eigen || []) {
    const scale = 3 * w / Math.hypot(dx, dy);
    body.append(svgEl("line", { x1: x(-dx * scale), y1: y(-dy * scale), x2: x(dx * scale), y2: y(dy * scale), class: "eigenline" }));
  }
  for (const path of figure.paths) {
    body.append(svgEl("polyline", { points: polyline(path, x, y), class: "trajectory" }));
    const head = arrowHead(path, x, y, "arrow");
    if (head) body.append(head);
  }
  if (figure.ic_path) {
    body.append(svgEl("polyline", { points: polyline(figure.ic_path, x, y), class: "highlight" }));
    const head = arrowHead(figure.ic_path, x, y, "highlight-arrow");
    if (head) body.append(head);
    body.append(svgEl("circle", { cx: x(figure.ic[0]), cy: y(figure.ic[1]), r: 4, class: "highlight-dot" }));
  }
  body.append(svgEl("circle", { cx: x(0), cy: y(0), r: 3.5, class: "origin" }));
  svg.append(body);
  svg.append(svgEl("text", { x: x(w), y: y(-w) + 28, class: "axis-name", "text-anchor": "end" }, plainName(figure.x)));
  svg.append(svgEl("text", { x: x(-w) - 26, y: y(w) + 4, class: "axis-name" }, plainName(figure.y)));

  const readout = el("div", { class: "fig-readout", text: "Point at the plot for coordinates." });
  svg.addEventListener("pointermove", (event) => {
    const box = svg.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * size;
    const py = ((event.clientY - box.top) / box.height) * size;
    const vx = ((px - pad) / (size - pad - 10)) * 2 * w - w;
    const vy = ((size - pad - py) / (size - pad - 10)) * 2 * w - w;
    if (Math.abs(vx) <= w && Math.abs(vy) <= w) readout.textContent = `${plainName(figure.x)} = ${vx.toFixed(2)},  ${plainName(figure.y)} = ${vy.toFixed(2)}`;
  });
  const legend = [["trajectory", "Solution curves"]];
  if ((figure.eigen || []).length) legend.push(["eigenline", "Eigenvector directions"]);
  if (figure.ic_path) legend.push(["highlight", "Your initial value problem"]);
  return el("div", {}, legendRow(legend), svg, readout);
}

const END_LABEL_CHARS = 5;

function lineChart(figure) {
  const width = 560;
  const height = 300;
  const margin = { left: 52, right: 44, top: 12, bottom: 36 };
  const all = figure.series.flatMap((s) => s.points);
  const xs = all.map((p) => p[0]);
  const ys = all.map((p) => p[1]);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  let [y0, y1] = [Math.min(...ys, 0), Math.max(...ys, 0)];
  const room = (y1 - y0) * 0.06 || 1;
  y0 -= room;
  y1 += room;
  const scale = figure.log_x ? Math.log10 : (v) => v;
  const unscale = figure.log_x ? (v) => 10 ** v : (v) => v;
  const [s0, s1] = [scale(x0), scale(x1)];
  const x = (v) => margin.left + ((scale(v) - s0) / (s1 - s0 || 1)) * (width - margin.left - margin.right);
  const y = (v) => height - margin.bottom - ((v - y0) / (y1 - y0)) * (height - margin.top - margin.bottom);
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, class: "chart", role: "img", "aria-label": figure.alt || figure.title || "Line chart" });
  for (const tick of niceTicks(y0, y1)) {
    svg.append(svgEl("line", { x1: x(x0), x2: x(x1), y1: y(tick), y2: y(tick), class: tick === 0 ? "axis" : "grid" }));
    svg.append(svgEl("text", { x: x(x0) - 6, y: y(tick) + 4, class: "tick", "text-anchor": "end" }, tickText(tick)));
  }
  const xTicks = figure.log_x ? [0.01, 0.1, 1, 10, 100].filter((v) => v >= x0 && v <= x1) : niceTicks(x0, x1, 6);
  for (const tick of xTicks) {
    if (figure.log_x) svg.append(svgEl("line", { x1: x(tick), x2: x(tick), y1: y(y1), y2: y(y0), class: "grid" }));
    svg.append(svgEl("text", { x: x(tick), y: height - margin.bottom + 16, class: "tick", "text-anchor": "middle" }, tickText(tick)));
  }
  svg.append(svgEl("text", { x: x(x1), y: height - 4, class: "axis-name", "text-anchor": "end" }, plainName(figure.x) + (figure.log_x ? " (log scale)" : "")));
  const ends = figure.series.map((series) => y(series.points[series.points.length - 1][1]));
  // Converging curves would stack their labels, and the legend already names them.
  // A long name would run off the edge, and the legend already names them too.
  const labelsFit = ends.every((a, i) => ends.every((b, j) => i === j || Math.abs(a - b) >= 15))
    && figure.series.every((series) => plainName(series.name).length <= END_LABEL_CHARS);
  figure.series.forEach((series, index) => {
    svg.append(svgEl("polyline", { points: polyline(series.points, x, y), class: `series series-${index + 1}` }));
    const last = series.points[series.points.length - 1];
    if (labelsFit) svg.append(svgEl("text", { x: x(last[0]) + 6, y: y(last[1]) + 4, class: "end-label" }, plainName(series.name)));
  });
  if (figure.marker) svg.append(svgEl("circle", { cx: x(figure.marker[0]), cy: y(figure.marker[1]), r: 4, class: "highlight-dot" }));
  const crosshair = svgEl("line", { y1: y(y1), y2: y(y0), class: "crosshair", visibility: "hidden" });
  svg.append(crosshair);
  const readout = el("div", { class: "fig-readout", text: `Point at the plot to read values, or open the table below.` });
  const base = figure.series[0].points;
  const show = (index) => {
    const at = base[index][0];
    crosshair.setAttribute("x1", x(at));
    crosshair.setAttribute("x2", x(at));
    crosshair.setAttribute("visibility", "visible");
    const values = figure.series.map((s) => `${plainName(s.name)} = ${s.points[index][1].toFixed(3)}`);
    readout.textContent = `${plainName(figure.x)} = ${at.toFixed(3)}:  ${values.join(",  ")}`;
  };
  svg.addEventListener("pointermove", (event) => {
    const box = svg.getBoundingClientRect();
    const value = unscale((((event.clientX - box.left) / box.width) * width - margin.left) / (width - margin.left - margin.right) * (s1 - s0) + s0);
    let index = 0;
    base.forEach((point, k) => { if (Math.abs(point[0] - value) < Math.abs(base[index][0] - value)) index = k; });
    show(index);
  });
  svg.addEventListener("pointerleave", () => crosshair.setAttribute("visibility", "hidden"));

  const table = el("table", { class: "score" });
  table.append(el("tr", {}, el("th", { text: plainName(figure.x) }), ...figure.series.map((s) => el("th", { text: plainName(s.name) }))));
  const stride = Math.max(1, Math.floor(base.length / 12));
  for (let k = 0; k < base.length; k += stride) {
    table.append(el("tr", {}, el("td", { text: tickText(base[k][0]) }), ...figure.series.map((s) => el("td", { text: s.points[k][1].toFixed(3) }))));
  }
  const legend = figure.series.length > 1 ? legendRow(figure.series.map((s, i) => [`series series-${i + 1}`, plainName(s.name)])) : null;
  return el("div", {}, legend, svg, readout, el("details", { class: "fig-table" }, el("summary", { text: "Show as a table" }), table));
}

// --- Exam --------------------------------------------------------------------

function manageTimer(exam) {
  clearInterval(state.timerHandle);
  const timer = $("timer");
  if (!exam || exam.submitted) {
    timer.hidden = true;
    return;
  }
  timer.hidden = false;
  const clockSkew = Date.now() / 1000 - exam.now;
  const tick = () => {
    const elapsed = Date.now() / 1000 - clockSkew - exam.started_at;
    if (exam.limit_seconds) {
      const left = Math.max(0, exam.limit_seconds - elapsed);
      timer.textContent = `${clock(left)} left`;
      if (left <= 0) {
        clearInterval(state.timerHandle);
        submitExam();
      }
    } else {
      timer.textContent = clock(elapsed);
    }
  };
  tick();
  state.timerHandle = setInterval(tick, 1000);
}

function clock(seconds) {
  const whole = Math.floor(seconds);
  const minutes = Math.floor(whole / 60);
  return `${String(minutes).padStart(2, "0")}:${String(whole % 60).padStart(2, "0")}`;
}

async function submitExam() {
  await saveVisibleDrafts();
  toast("Grading with SymPy...");
  await run({ action: "exam_submit" });
  $("toast").hidden = true;
  pollExamPending();
}

function pollExamPending() {
  const exam = state.view && state.view.exam;
  if (exam && exam.submitted && exam.score.pending > 0) {
    setTimeout(async () => {
      await refresh();
      pollExamPending();
    }, 2000);
  }
}

function examResults(exam) {
  const score = exam.score;
  const percent = score.total ? Math.round((100 * score.correct) / score.total) : 0;
  const wrapper = el("div", { "data-exam-results": "true" });
  const summary = el("section", { class: "solution-card" }, el("h2", { text: "Exam results" }),
    el("p", { class: "score-big", text: `${score.correct} / ${score.total} (${percent}%)` }),
    el("p", { class: "muted", text: `Time used: ${clock(score.seconds)}${score.pending ? `. Claude is still judging ${score.pending} step(s).` : ""}` }));
  const byType = el("table", { class: "score" }, el("tr", {}, el("th", { text: "Step type" }), el("th", { text: "Score" })));
  for (const [type, row] of Object.entries(score.by_type).sort((a, b) => a[1].correct / a[1].total - b[1].correct / b[1].total)) {
    byType.append(el("tr", {}, el("td", { text: methodName(type) }), el("td", { text: `${row.correct} / ${row.total}` })));
  }
  summary.append(byType);
  wrapper.append(summary);
  for (const problem of exam.problems) {
    const card = el("section", { class: "problem-card" }, el("h3", { text: `Problem ${problem.number}` }),
      el("div", { class: "statement", html: renderTex(problem.statement, true) }));
    for (const row of problem.rows) {
      const good = row.status === "correct";
      const partial = row.credit > 0 && row.credit < 1 ? ` (${creditText(row)} credit)` : "";
      const item = el("div", { class: `result-row ${good ? "correct" : "wrong"}` },
        el("div", {}, el("span", { html: richText(row.label) }),
          el("span", { class: "mark", text: row.pending ? "  Waiting on Claude" : good ? `  Correct${partial}` : row.status === "blank" ? "  Blank" : `  Not correct${partial}` })));
      if (row.answer) item.append(el("div", { html: `You ${row.key_format === "text" ? "answered" : "wrote"}: ${row.key_format === "text" ? richText(row.answer) : renderTex(row.answer)}` }));
      if (row.work) item.append(el("div", { html: `You wrote: ${richText(row.work)}` }));
      const points = pointList(row);
      if (points) item.append(points);
      if (good && partial && row.message) item.append(el("div", { class: "muted", html: richText(row.message) }));
      if (!good && !row.pending) {
        item.append(el("div", { html: `Correct: ${row.key_format === "text" ? richText(row.key) : renderTex(row.key)}` }));
        if (row.message && row.status !== "blank") item.append(el("div", { class: "muted", html: richText(row.message) }));
        const citation = sourceRow(row);
        if (citation) item.append(citation);
      }
      card.append(item);
    }
    wrapper.append(card);
  }
  wrapper.append(el("div", { class: "actions" },
    el("button", { class: "primary", text: "Back to practice", onclick: () => run({ action: "exam_close" }) })));
  return wrapper;
}

// --- Fixed controls ----------------------------------------------------------

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.hidden = false;
  clearTimeout(node.hideTimer);
  node.hideTimer = setTimeout(() => { node.hidden = true; }, 6000);
}

// Which tab each page sits under. A course is part of Courses, and the full list or one topic is part of the dashboard.
const PAGE_TABS = { home: "dashboard", library: "library", courses: "dashboard", course: "dashboard", statistics: "statistics", help: "help" };

function setupTabs() {
  const hrefs = { dashboard: homeAddress(), library: `?${new URLSearchParams({ token: TOKEN, library: "1" })}`,
    statistics: statisticsAddress(), help: `?${new URLSearchParams({ token: TOKEN, help: "1" })}` };
  const current = PAGE_TABS[document.documentElement.dataset.page];
  for (const tab of document.querySelectorAll("#page-tabs a[data-tab]")) {
    if (!hrefs[tab.dataset.tab]) continue;
    tab.href = hrefs[tab.dataset.tab];
    if (tab.dataset.tab === current) tab.setAttribute("aria-current", "page");
  }
}

const SUN_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">'
  + '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
const MOON_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
  + '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';

function setupTheme() {
  setupTabs();
  const button = $("theme-toggle");
  // A sun to go light from dark, a moon to go dark from light.
  const label = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    button.innerHTML = dark ? SUN_ICON : MOON_ICON;
    button.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    button.title = dark ? "Switch to light mode" : "Switch to dark mode";
  };
  label();
  button.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("worksheet-theme", next); } catch { /* It just won't be remembered. */ }
    label();
  });
}

function setupControls() {
  setupTheme();
  $("home-link").href = homeAddress();
  $("home-link").addEventListener("click", async (event) => {
    event.preventDefault();
    await saveVisibleDrafts();
    location.href = homeAddress();
  });
  $("set-picker").addEventListener("change", async (event) => {
    saveVisibleDrafts();
    state.setId = event.target.value;
    params.set("set", state.setId);
    history.replaceState(null, "", `?${params}`);
    await refresh();
  });

  let fadeTimer;
  $("fade").addEventListener("input", (event) => {
    $("fade-value").textContent = `${event.target.value}%`;
    clearTimeout(fadeTimer);
    fadeTimer = setTimeout(() => run({ action: "fade", fade: Number(event.target.value) }), 80);
  });

  $("answer-mode").addEventListener("change", async (event) => {
    await saveVisibleDrafts();
    run({ action: "final_only", on: event.target.value === "final" });
  });

  $("grading").addEventListener("change", async (event) => {
    await saveVisibleDrafts();
    run({ action: "grading", level: event.target.value });
  });

  $("exam-toggle").addEventListener("change", (event) => {
    const running = state.view && state.view.exam;
    if (event.target.checked && !running) {
      event.target.checked = false;
      $("exam-dialog").showModal();
    } else if (!event.target.checked && running) {
      event.target.checked = true;
      if (running.submitted || confirm("Leave the exam? Your exam answers will be discarded and nothing will be graded.")) {
        run({ action: "exam_close" });
      }
    }
  });

  $("exam-dialog").addEventListener("close", () => {
    if ($("exam-dialog").returnValue === "start") {
      const minutes = Number($("exam-minutes").value) || null;
      saveVisibleDrafts();
      run({ action: "exam_start", minutes });
    }
  });

  $("cheat-grid").append(...CHEAT.map(([shown, insert, name]) => el("button", {
    class: "cheat-item", title: name, type: "button",
    onclick: () => {
      const field = state.focused && document.contains(state.focused) ? state.focused : document.querySelector("math-field[data-open='true']");
      if (!field) return;
      field.focus();
      field.executeCommand(["insert", insert]);
    },
  }, el("span", { html: renderTex(shown) }), el("code", { text: insert }))));
  window.addEventListener("beforeunload", saveVisibleDrafts);
}

async function fillRepertoire() {
  try {
    const { methods } = await api("/api/methods");
    $("repertoire-list").replaceChildren(...methods.map((m) => el("div", { class: "method-row" },
      el("b", { text: m.name + (m.origin === "added" ? " (added)" : "") }),
      el("span", { class: "muted", text: `${m.handles}. Limits: ${m.limits}.` }))));
  } catch {
    $("repertoire-list").textContent = "Couldn't load the repertoire.";
  }
}

// --- The home page -----------------------------------------------------------

const POLL_MS = 3000;
const DIFFICULTY_NAMES = { easier: "Easier", harder: "Harder", challenge: "Challenge" };
const SORTS = {
  recent: (a, b) => (b.last_opened || b.created_at) - (a.last_opened || a.created_at),
  newest: (a, b) => b.created_at - a.created_at,
  title: (a, b) => a.title.localeCompare(b.title),
  progress: (a, b) => finished(a) - finished(b),
};
const finished = (item) => (item.problems ? item.done / item.problems : item.sections ? item.done / item.sections : 1);
const KIND_NAMES = { study_guide: "Study guide", equation_sheet: "Equation sheet" };
// What each kind of thing on the home page is called, for a topic's summary line.
const KIND_NOUNS = { worksheet: ["worksheet", "worksheets"], quiz: ["quiz", "quizzes"], study_guide: ["study guide", "study guides"],
  equation_sheet: ["equation sheet", "equation sheets"], course: ["course", "courses"] };
const homeKind = (item) => (item.phase ? "course" : item.kind || (item.quiz ? "quiz" : "worksheet"));
const COURSE_ASK_NAMES = { next_section: "Making section", retry_check: "Retry check for section",
  edit_syllabus: "Editing the syllabus", change_plan: "Changing the plan" };
const isCourseRequest = (request) => request.form.kind === "course" || Boolean(COURSE_ASK_NAMES[request.form.kind]);
// A course's own steps show on its page; starting one shows on the dashboard like anything else being made.
const isCourseStep = (request) => Boolean(COURSE_ASK_NAMES[request.form.kind]);
const home = { library: null, waiting: new Set(), pollTimer: null,
  forcedTopic: MATERIALS_PAGE && params.get("topic") ? topicKey(params.get("topic")) : null };
// selecting: Select mode, where rows tick instead of opening; picked: the ticked rows' pickKey values.
const dash = { query: "", files: null, shown: 20, selecting: false, picked: new Set() };

const homeAddress = () => `?${new URLSearchParams({ token: TOKEN })}`;
const setAddress = (id) => `?${new URLSearchParams({ token: TOKEN, set: id })}`;
const shortDate = (seconds) => new Date(seconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });

function bookName(book) {
  if (!book) return "";
  return [book.name, book.edition && `${book.edition} ed.`].filter(Boolean).join(", ");
}

function setRow(set) {
  // A quiz's sections are just its groups, so its topic says more.
  const book = bookName(set.textbook);
  const details = [set.topic && topicKey(set.topic) !== topicKey(set.textbook && set.textbook.name) && set.topic, book,
    !set.quiz && set.sections.length && `Sections ${set.sections.join(", ")}`].filter(Boolean).join(" \u00b7 ");
  const when = set.last_opened ? `Last opened ${shortDate(set.last_opened)}` : `Made ${shortDate(set.created_at)}`;
  return el("a", { class: "set-row", href: setAddress(set.id), "data-set": set.id },
    el("div", { class: "info" },
      el("span", { class: "name", text: set.title }),
      set.quiz && el("span", { class: "chip", text: "Quiz" }),
      DIFFICULTY_NAMES[set.difficulty] && el("span", { class: "chip", text: DIFFICULTY_NAMES[set.difficulty] }),
      set.outdated && outdatedChip(),
      el("div", { class: "muted", text: details })),
    el("div", { class: "status" },
      el("div", { text: `${set.done} of ${set.problems} done${set.skipped ? ` \u00b7 ${set.skipped} skipped` : ""}` }),
      el("div", { class: "muted", text: when })));
}

function docRow(doc) {
  const details = [doc.subject, bookName(doc.textbook), itemSections(doc).length && `Sections ${itemSections(doc).join(", ")}`]
    .filter(Boolean).join(" \u00b7 ");
  return el("a", { class: "set-row", href: `?${new URLSearchParams({ token: TOKEN, doc: doc.id })}`, "data-doc": doc.id },
    el("div", { class: "info" },
      el("span", { class: "name", text: doc.title }),
      el("span", { class: "chip", text: KIND_NAMES[doc.kind] }),
      doc.outdated && outdatedChip(),
      el("div", { class: "muted", text: details })),
    el("div", { class: "status" }, el("div", { class: "muted", text: `Made ${shortDate(doc.created_at)}` })));
}

const outdatedChip = () => el("span", { class: "chip warn", "data-outdated": "true", text: "Outdated" });

// Shown on anything that cites a file with a newer version in the library.
function outdatedNotice(kind, id, outdated) {
  if (!outdated || !outdated.length) return null;
  const button = el("button", { type: "button", class: "primary", text: "Update to the new version", "data-action": "update-sources" });
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const done = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "update_sources", kind, id }) });
      const changed = done.changed === 1 ? "1 passage reads" : `${done.changed} passages read`;
      remember("worksheet-updated", !done.changed ? "Updated. Everything it quotes is in the new version word for word."
        : done.asked ? `${changed} differently now, so Claude is going over that part. The rest is updated.`
          : `Updated. ${changed} differently now, so Claude looks those up again for the next lesson.`);
      location.reload();
    } catch (error) {
      button.disabled = false;
      toast(error.message);
    }
  });
  const what = outdated.map((pair) => (pair.old_name === pair.new_name ? `${pair.new_name} has a newer copy`
    : `${pair.old_name} was replaced by ${pair.new_name}`)).join("; ");
  return el("div", { class: "note-box doc-revising", "data-outdated-notice": "true" }, el("span", { text: `This is outdated. ${what} in your library.` }), button);
}

// What the update did is said after the page has reloaded.
function sayUpdated() {
  const said = recall("worksheet-updated");
  if (!said) return;
  remember("worksheet-updated", "");
  toast(said);
}

function updatingNotice(updating) {
  if (!updating) return null;
  const stopped = updating.state === "failed";
  return el("div", { class: `note-box doc-revising${stopped ? " stopped" : ""}`, "data-updating": updating.state },
    el("span", { text: stopped ? `The update didn't finish: ${updating.reason}`
      : "Claude is updating the questions whose source changed. Reload this page once it says it's done." }),
    stopped && el("button", { type: "button", text: "Try again", onclick: () => changeRevision("retry_request", updating.id) }),
    stopped && el("button", { type: "button", text: "Dismiss", onclick: () => changeRevision("dismiss_request", updating.id) }));
}

function requestRow(request) {
  const { form } = request;
  const stopped = request.state === "failed";
  const name = form.kind === "course" ? form.goal
    : form.kind === "revise_doc" ? `Changes to ${form.title}`
      : form.kind === "update_set" ? `Update of ${form.title}`
      : form.practice ? `${form.practice.mock ? "Practice exam" : form.practice.review ? "Review" : "Practice"}: ${form.practice.title}`
      : COURSE_ASK_NAMES[form.kind] ? [COURSE_ASK_NAMES[form.kind], form.section].filter(Boolean).join(" ")
        : [form.topics || "Your own problems", bookName({ name: form.book, edition: form.edition })].filter(Boolean).join(" \u00b7 ");
  const message = stopped ? `This didn't finish: ${request.reason}` : "Claude is making this. If it has a question, it'll ask in your terminal.";
  return el("div", { class: `set-row pending${stopped ? " stopped" : ""}`, "data-request": request.id },
    el("div", { class: "info" },
      el("span", { class: "name", text: name }),
      KIND_NAMES[form.kind] && el("span", { class: "chip", text: KIND_NAMES[form.kind] }),
      form.kind === "course" && el("span", { class: "chip experimental", text: "Course, experimental" }),
      !KIND_NAMES[form.kind] && DIFFICULTY_NAMES[form.difficulty] && el("span", { class: "chip", text: DIFFICULTY_NAMES[form.difficulty] }),
      el("div", { class: "muted", text: message })),
    el("div", { class: "actions" },
      stopped && el("button", { type: "button", text: "Try again", onclick: () => changeRequest("retry_request", request.id) }),
      el("button", { type: "button", text: "Dismiss", onclick: () => changeRequest("dismiss_request", request.id) })));
}

function renderHome(library) {
  home.library = library;
  const waiting = new Set(library.requests.filter((r) => r.state === "waiting" && r.form.kind !== "index" && !isCourseStep(r)).map((r) => r.id));
  if ([...home.waiting].some((id) => !waiting.has(id))) toast("It's ready, and it's in your list now.");
  home.waiting = waiting;
  renderDashboard(library);
  clearTimeout(home.pollTimer);
  if (waiting.size) home.pollTimer = setTimeout(() => loadHome().catch((error) => toast(error.message)), POLL_MS);
}

// --- The dashboard: search, filters and one sorted list of everything ---

const LIST_PAGE = 20;
const DASH_FILTERS = [["area", "Area", "All areas"], ["topic", "Topic", "All topics"], ["kind", "Type", "All types"],
  ["section", "Section", "All sections"]];
const KIND_OPTIONS = [["worksheet", "Worksheets"], ["quiz", "Quizzes"], ["study_guide", "Study guides"],
  ["equation_sheet", "Equation sheets"], ["course", "Courses"]];
const SORT_OPTIONS = [["recent", "Recently used"], ["newest", "Newest"], ["title", "Name"], ["progress", "Least finished"]];
const dashChoice = (name) => recall(`worksheet-dash-${name}`) || "";
// A set's sections are a list; a course's "sections" is how many it has, so it has none to filter by.
const itemSections = (item) => (Array.isArray(item.sections) ? item.sections : []);

function homeRow(item) {
  const row = item.phase ? courseRow(item) : item.kind ? docRow(item) : setRow(item);
  return dash.selecting ? pickableRow(item, row) : row;
}

// "set:<id>" or "doc:<id>", or "" for a course or an item of one: those are deleted from the course's page.
function pickKey(item) {
  const courses = (home.library && home.library.courses) || [];
  if (item.phase || (item.course && courses.some((course) => course.id === item.course))) return "";
  return `${item.kind ? "doc" : "set"}:${item.id}`;
}

// In Select mode a row ticks instead of opening.
function pickableRow(item, row) {
  const key = pickKey(item);
  row.classList.add("picking");
  row.addEventListener("click", (event) => {
    event.preventDefault();
    if (!key) return;
    if (dash.picked.has(key)) dash.picked.delete(key);
    else dash.picked.add(key);
    renderDashboard(home.library);
  });
  if (!key) {
    row.classList.add("unpickable");
    row.title = item.phase ? "Delete a course from its own page." : "This belongs to a course. Delete it with the course, from the course's page.";
    return row;
  }
  row.prepend(el("input", { type: "checkbox", class: "pick", checked: dash.picked.has(key), tabindex: "-1", "aria-label": `Select ${item.title}` }));
  return row;
}

async function deletePicked() {
  const items = [...dash.picked].map((key) => { const [kind, id] = key.split(":"); return { kind, id }; });
  const noun = items.length === 1 ? "this item" : `these ${items.length} items`;
  if (!items.length || !confirm(`Delete ${noun}? Any progress and saved questions go with them, and this can't be undone.`)) return;
  try {
    const library = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "delete_items", items }) });
    dash.picked.clear();
    dash.selecting = false;
    renderHome(library);
    toast(items.length === 1 ? "Deleted." : `Deleted ${items.length} items.`);
  } catch (error) {
    toast(error.message);
  }
}

function dashSelect(name) {
  return $("main").querySelector(`[data-dash="${name}"]`);
}

function buildDashboard() {
  const search = el("input", { type: "search", id: "dash-search", placeholder: "Search titles, topics, sections and library files",
    "aria-label": "Search everything", autocomplete: "off" });
  search.addEventListener("input", () => {
    dash.query = search.value.trim();
    dash.shown = LIST_PAGE;
    if (dash.query && !dash.files) {
      dash.files = [];
      api("/api/files").then(({ files }) => { dash.files = files; renderDashboard(home.library); }).catch(() => {});
    }
    renderDashboard(home.library);
  });
  const changed = (name, select) => () => {
    remember(`worksheet-dash-${name}`, select.value);
    if (name === "area") remember("worksheet-dash-topic", "");
    if (name === "area" || name === "topic") remember("worksheet-dash-section", "");
    dash.shown = LIST_PAGE;
    renderDashboard(home.library);
  };
  // Each menu's first choice ("All areas") names it, so the label is only for screen readers and the tooltip.
  const menus = DASH_FILTERS.map(([name, label]) => {
    const select = el("select", { "data-dash": name, "aria-label": label, title: label });
    select.addEventListener("change", changed(name, select));
    return el("label", { "data-dash-label": name }, select);
  });
  const sort = el("select", { "data-dash": "sort" }, ...SORT_OPTIONS.map(([value, text]) => el("option", { value, text })));
  sort.value = dashChoice("sort") || "recent";
  sort.addEventListener("change", changed("sort", sort));
  const box = el("div", { class: "dashboard" },
    el("div", { class: "dash-search-row" },
      el("label", { class: "dash-search" }, search),
      el("button", { type: "button", class: "dash-select", text: "Select", onclick: () => {
        dash.selecting = !dash.selecting;
        dash.picked.clear();
        renderDashboard(home.library);
      } })),
    el("div", { class: "dash-toolbar" }, ...menus, el("label", {}, document.createTextNode("Sort "), sort)),
    el("div", { class: "dash-making" }),
    el("div", { class: "dash-list" }),
    el("button", { type: "button", class: "dash-more-button", hidden: true, onclick: () => { dash.shown += LIST_PAGE; renderDashboard(home.library); } }),
    el("div", { class: "dash-files" }));
  $("main").replaceChildren(box);
  return box;
}

// Fills a filter menu, keeps what's chosen if it's still there, and returns the choice.
function fillDashMenu(name, empty, options) {
  const select = dashSelect(name);
  const wanted = select.dataset.filled ? select.value : dashChoice(name);
  select.replaceChildren(el("option", { value: "", text: empty }), ...options.map(([value, text]) => el("option", { value, text })));
  select.dataset.filled = "1";
  select.value = options.some(([value]) => value === wanted) ? wanted : "";
  return select.value;
}

function renderDashboard(library) {
  $("home-title").textContent = "Dashboard";
  document.title = "Study dashboard";
  const box = $("main").querySelector(".dashboard") || buildDashboard();
  const everything = [...library.sets, ...library.docs, ...(library.courses || [])];
  const shelves = library.topics || [];
  // A topic from a link (?topic=...) is chosen once, then the menus take over.
  if (home.forcedTopic) {
    remember("worksheet-dash-topic", home.forcedTopic);
    remember("worksheet-dash-area", "");
    home.forcedTopic = null;
  }
  const areaOf = topicAreas();
  const areas = [...new Set([...everything, ...shelves].map((item) => item.area || areaOf.get(topicKey(item.topic))).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b));
  const area = fillDashMenu("area", "All areas", areas.map((name) => [name, name]));
  const topics = new Map();
  for (const item of [...everything, ...shelves]) {
    const key = topicKey(item.topic);
    if (!key || topics.has(key)) continue;
    if (area && (item.area || areaOf.get(key)) !== area) continue;
    topics.set(key, item.topic);
  }
  const topic = fillDashMenu("topic", "All topics",
    [...topics].sort((a, b) => a[1].localeCompare(b[1], undefined, { numeric: true })));
  const kind = fillDashMenu("kind", "All types", KIND_OPTIONS);
  const sections = topic ? [...new Set(everything.filter((item) => topicKey(item.topic) === topic).flatMap(itemSections))]
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true })) : [];
  const section = fillDashMenu("section", "All sections", sections.map((value) => [value, value]));
  box.querySelector('[data-dash-label="area"]').hidden = !areas.length;
  box.querySelector('[data-dash-label="section"]').hidden = !sections.length;

  const words = dash.query.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (text) => words.every((word) => text.toLowerCase().includes(word));
  const items = everything.filter((item) => (!area || (item.area || areaOf.get(topicKey(item.topic))) === area)
    && (!topic || topicKey(item.topic) === topic) && (!kind || homeKind(item) === kind)
    && (!section || itemSections(item).includes(section))
    && (!words.length || matches([item.title, item.topic, item.area, KIND_NOUNS[homeKind(item)][0], bookName(item.textbook),
      ...itemSections(item)].filter(Boolean).join(" "))));
  items.sort(SORTS[dashSelect("sort").value] || SORTS.recent);

  const making = library.requests.filter((request) => request.form.kind !== "index" && !isCourseStep(request));
  box.querySelector(".dash-making").replaceChildren(...(making.length ? [el("h2", { text: "Being made" }), ...making.map(requestRow)] : []));

  const filtered = Boolean(words.length || area || topic || kind || section);
  const clear = el("button", { type: "button", text: "Clear search and filters", onclick: () => {
    for (const [name] of DASH_FILTERS) remember(`worksheet-dash-${name}`, "");
    for (const [name] of DASH_FILTERS) delete dashSelect(name).dataset.filled;
    $("dash-search").value = "";
    dash.query = "";
    renderDashboard(home.library);
  } });
  const empty = everything.length ? [el("p", { class: "muted", text: "Nothing matches." }), clear]
    : [el("p", { class: "muted", text: "Nothing here yet. Press New to make your first worksheet, quiz, guide or course." })];
  const count = filtered && items.length ? [el("p", { class: "library-count", text: `${items.length} of ${everything.length}` })] : [];
  // Something deleted elsewhere, or by Claude, can't stay ticked.
  const keys = new Set(everything.map(pickKey));
  for (const key of [...dash.picked]) if (!keys.has(key)) dash.picked.delete(key);
  box.querySelector(".dash-select").textContent = dash.selecting ? "Done" : "Select";
  const shownKeys = items.slice(0, dash.shown).map(pickKey).filter(Boolean);
  const bar = dash.selecting ? [el("div", { class: "pick-bar" },
    el("span", { text: `${dash.picked.size} selected` }),
    el("button", { type: "button", text: "Select all shown", disabled: !shownKeys.length,
      onclick: () => { for (const key of shownKeys) dash.picked.add(key); renderDashboard(home.library); } }),
    el("button", { type: "button", text: "Clear selection", disabled: !dash.picked.size,
      onclick: () => { dash.picked.clear(); renderDashboard(home.library); } }),
    el("span", { class: "spacer" }),
    el("button", { type: "button", class: "danger", text: "Delete", "data-action": "delete-picked", disabled: !dash.picked.size, onclick: deletePicked }))] : [];
  box.querySelector(".dash-list").replaceChildren(...bar, ...(items.length ? [...count, ...items.slice(0, dash.shown).map(homeRow)] : empty));
  const more = box.querySelector(".dash-more-button");
  more.hidden = items.length <= dash.shown;
  more.textContent = `Show more (${items.length - dash.shown} left)`;

  const files = words.length ? (dash.files || []).filter((file) => (!topic || topicKey(file.class) === topic)
    && matches(`${file.name} ${file.class} ${file.subject} ${file.doc_type}`)).slice(0, 8) : [];
  const inside = words.length && el("a", { class: "dash-more", text: `Search inside your library files for “${dash.query}”`,
    href: `?${new URLSearchParams({ token: TOKEN, library: "1", q: dash.query })}` });
  box.querySelector(".dash-files").replaceChildren(
    ...(files.length ? [el("h2", { text: "Library files" }), ...files.map((file) => el("a", { class: "set-row", href: fileAddress(file), target: "_blank", rel: "noopener noreferrer" },
      el("div", { class: "info" }, el("span", { class: "name", text: file.name }), el("div", { class: "muted", text: [file.class, file.doc_type].filter(Boolean).join(" · ") }))))] : []),
    ...(inside ? [el("p", {}, inside)] : []));
}

async function loadHome() {
  renderHome(await api("/api/library"));
}

// Shown on the dashboard, because a review only helps if you see that it's due.
async function showDue() {
  const { due, exam } = await api("/api/due");
  const box = $("main").querySelector(".dashboard");
  if (due) box.prepend(el("a", { class: "due-note", href: statisticsAddress(), text: `${due} topic${due === 1 ? " is" : "s are"} due for review` }));
  if (exam) {
    box.prepend(el("a", { class: "due-note", href: statisticsAddress({ class: exam.class }),
      text: `${exam.name} is ${inDays(exam.days)}: ${exam.ready} of ${exam.topics} topics ready` }));
  }
}

async function changeRequest(action, id) {
  home.waiting.delete(id);
  courses.waiting.delete(id);
  try {
    const library = await api("/api/action", { method: "POST", body: JSON.stringify({ action, id }) });
    await afterRequest(library);
  } catch (error) {
    toast(error.message);
  }
}

async function afterRequest(library) {
  if (COURSE_ID) return loadCourse();
  if (COURSES_PAGE) return loadCourses();
  return renderHome(library);
}

async function openNewForm(preset = {}) {
  $("new-form").reset();
  $("new-error").hidden = true;
  newUpload.chosen = [];
  sectionTicks.clear();
  showNewFiles();
  $("new-progress").hidden = true;
  // The lists of what exists come first, so the form never opens half filled.
  if (!home.library) {
    try { home.library = await api("/api/library"); } catch { /* The form still works with nothing to pick from. */ }
  }
  fillPicks();
  if (preset.topic) choosePick("topic", preset.topic, preset.area);
  if (COURSES_PAGE) $("new-kind").value = "course";
  if (preset.kind) $("new-kind").value = preset.kind;
  showKindFields();
  syncReveals();
  fillLibraryClasses();
  $("new-dialog").showModal();
  $("new-kind").focus();
}

// Files dropped on the New form, and each library class's details, so they can be filed with it.
const newUpload = { chosen: [], classes: {} };
const NEW_DROP_TEXT = "Reference files (optional): drop them here, or click to choose. They're added to your library too.";

function showNewFiles() {
  $("new-drop-text").textContent = newUpload.chosen.length ? MORE_FILES_TEXT : NEW_DROP_TEXT;
  drawChosenFiles("new-chosen", newUpload.chosen, showNewFiles);
}

// Saves the chosen files to the library under the chosen library topic, or the form's topic, and returns their ids.
async function uploadNewFiles() {
  if (!$("new-upload-on").checked || !newUpload.chosen.length) return [];
  const chosenClass = $("new-library-on").checked ? $("new-library-class").value : "";
  const details = chosenClass
    ? { ...newUpload.classes[chosenClass], doc_type: "Reference" }
    : { class_name: topicDecided() ? UNSORTED_TOPIC : topicValue(), subject: areaValue(), doc_type: "Reference" };
  if (!details.class_name && !details.class_number) {
    throw new Error("Choose or type a topic, so your files can be filed in your library.");
  }
  const progress = $("new-progress");
  progress.hidden = false;
  progress.replaceChildren();
  const ids = [];
  for (const file of newUpload.chosen) {
    const row = el("li", { text: `${file.name}: saving and reading...` });
    progress.append(row);
    try {
      const entry = await uploadOne(file, details);
      ids.push(entry.id);
      row.textContent = `${file.name}: ${entry.duplicate ? "already in your library" : "added to your library"}.`;
    } catch (error) {
      row.textContent = `${file.name}: ${error.message}`;
      row.className = "failed";
      throw new Error(`${file.name} couldn't be added, so nothing was asked for. ${error.message}`);
    }
  }
  return ids;
}

// Each topic's area, from everything that has one.
function topicAreas() {
  const areas = new Map();
  const library = home.library || {};
  for (const item of [...(library.sets || []), ...(library.docs || []), ...(library.courses || []), ...(library.topics || [])]) {
    if (topicKey(item.topic) && item.area && !areas.has(topicKey(item.topic))) areas.set(topicKey(item.topic), item.area);
  }
  return areas;
}

// --- The New form's picks: a list of what exists, or a box to type something new ---

// Claude reads the references and picks the topic, or makes one; uploads wait under Unsorted until then.
const DECIDE_TOPIC = "__decide__";
const UNSORTED_TOPIC = "Unsorted";
const topicDecided = () => !pickIsNew("topic") && $("new-topic-pick").value === DECIDE_TOPIC;
const pickBox = (name) => document.querySelector(`#new-form [data-pick="${name}"]`);
const pickIsNew = (name) => pickBox(name).dataset.none === "1" || pickBox(name).querySelector(".pick-toggle input").checked;
const books = [];
// Sections ticked so far, kept when the list changes with the topic or textbook.
const sectionTicks = new Set();

function showPick(name) {
  const box = pickBox(name);
  const none = box.dataset.none === "1";
  const isNew = pickIsNew(name);
  // Sections stay choosable beside something new; the others are one or the other.
  // Letting Claude choose the sections puts the list and the box away.
  const decided = name === "topics" && sectionsDecided();
  box.querySelector(".pick-choose").hidden = decided || (name === "topics" ? none : isNew);
  box.querySelector(".pick-toggle").hidden = decided || none;
  box.querySelector(".pick-new").hidden = decided || !isNew;
  // With nothing to tick, the box's own label is enough.
  if (name === "topics") box.querySelector(".field-label").hidden = none;
  if (name === "topic") showAreaPick();
}

function fillPick(name, options, empty) {
  const box = pickBox(name);
  const select = box.querySelector("select");
  select.replaceChildren(el("option", { value: "", text: empty }), ...options.map(([value, text]) => el("option", { value, text })));
  box.dataset.none = options.length ? "" : "1";
  showPick(name);
}

function fillPicks() {
  const library = home.library || {};
  const made = [...(library.sets || []), ...(library.docs || []), ...(library.courses || [])];
  const topics = new Map();
  for (const name of [...(library.known_topics || []), ...made.map((item) => item.topic)]) {
    if (topicKey(name) && !topics.has(topicKey(name))) topics.set(topicKey(name), name);
  }
  fillPick("topic", [[DECIDE_TOPIC, "Let Claude decide from my files"],
    ...[...topics.values()].sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).map((name) => [name, name])], "No topic");
  fillPick("area", (library.areas || []).map((name) => [name, name]), "No area");
  books.length = 0;
  for (const item of made) {
    const book = item.textbook || {};
    if (book.name && !books.some((b) => b.name === book.name && (b.edition || "") === (book.edition || ""))) books.push({ name: book.name, edition: book.edition || "" });
  }
  fillPick("book", books.map((book, index) => [String(index), bookName(book)]), "Choose a textbook");
  fillSections();
}

// A topic from "New on this": chosen from the list if it's there, or typed in as new.
function choosePick(name, value, area) {
  const select = pickBox(name).querySelector("select");
  const match = [...select.options].find((option) => option.value && topicKey(option.value) === topicKey(value));
  if (match) {
    select.value = match.value;
  } else {
    pickBox(name).querySelector(".pick-toggle input").checked = true;
    $("new-subject").value = value;
    if (area) choosePickArea(area);
  }
  showPick(name);
  fillSections();
}

function choosePickArea(area) {
  const select = $("new-area-pick");
  const match = [...select.options].find((option) => option.value === area);
  if (match) select.value = area;
  else { $("new-area-new").checked = true; $("new-area").value = area; }
  showPick("area");
}

// An existing topic already has its area, so Area is asked only for a new topic or a course.
function showAreaPick() {
  const kind = $("new-kind").value;
  $("new-area-box").hidden = !(kind === "course" || pickIsNew("topic"));
}

function topicValue() {
  if (topicDecided()) return "";
  return (pickIsNew("topic") ? $("new-subject").value : $("new-topic-pick").value).trim();
}

function areaValue() {
  if (!$("new-area-box").hidden) return (pickIsNew("area") ? $("new-area").value : $("new-area-pick").value).trim();
  return topicAreas().get(topicKey(topicValue())) || "";
}

function bookValue() {
  if (!$("new-book-on").checked) return { name: "", edition: "" };
  if (pickIsNew("book")) return { name: $("new-book").value.trim(), edition: $("new-edition").value.trim() };
  // Nothing chosen is "", which Number would read as the first textbook.
  const chosen = $("new-book-pick").value;
  return (chosen !== "" && books[Number(chosen)]) || { name: "", edition: "" };
}

// Sections used before on this topic or textbook, to tick instead of typing again.
function fillSections() {
  const library = home.library || {};
  const topic = topicKey(topicValue());
  const book = bookValue().name;
  const box = $("new-section-choices");
  const seen = new Set();
  for (const item of [...(library.sets || []), ...(library.docs || [])]) {
    if (!(topic && topicKey(item.topic) === topic) && !(book && item.textbook && item.textbook.name === book)) continue;
    for (const section of itemSections(item)) seen.add(String(section));
  }
  const sections = [...seen].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  box.replaceChildren(...sections.map((section) => el("label", {},
    el("input", { type: "checkbox", value: section, checked: sectionTicks.has(section),
      onchange: (event) => { if (event.target.checked) sectionTicks.add(section); else sectionTicks.delete(section); } }),
    document.createTextNode(section))));
  pickBox("topics").dataset.none = sections.length ? "" : "1";
  showPick("topics");
}

const sectionsDecided = () => $("new-topics-decide").checked;

function topicsValue() {
  if (sectionsDecided()) return "";
  const shown = new Set([...$("new-section-choices").querySelectorAll("input")].map((input) => input.value));
  const ticked = [...sectionTicks].filter((section) => shown.has(section));
  return [...ticked, pickIsNew("topics") ? $("new-topics").value.trim() : ""].filter(Boolean).join(", ");
}

function chosenTypes() {
  return [...document.querySelectorAll('#new-form input[name="new-type"]:checked')]
    .filter((input) => !input.closest("label").hidden).map((input) => input.value);
}

document.addEventListener("change", (event) => {
  if (event.target.name === "new-type") showGradingPick();
});

// A ticked extra shows its fields; an unticked one hides them and isn't sent.
function syncReveals() {
  for (const toggle of document.querySelectorAll("#new-form [data-reveals]")) $(toggle.dataset.reveals).hidden = !toggle.checked;
}

async function fillLibraryClasses() {
  try {
    const { files } = await api("/api/files");
    for (const file of files) {
      if (!newUpload.classes[file.class]) newUpload.classes[file.class] = { class_name: file.class_name, class_number: file.class_number, subject: file.subject };
    }
    const classes = [...new Set(files.map((file) => file.class))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    $("new-library-class").replaceChildren(...classes.map((name) => el("option", { value: name, text: name })));
    $("new-library-on").closest("div").hidden = !classes.length;
    const match = classes.find((name) => topicKey(name) === topicKey(topicValue()));
    if (match) $("new-library-class").value = match;
  } catch { /* The form still works without it. */ }
}

function showKindFields() {
  const kind = $("new-kind").value;
  for (const node of document.querySelectorAll(".only-worksheet")) node.hidden = kind !== "worksheet";
  for (const node of document.querySelectorAll(".only-set")) node.hidden = kind !== "worksheet" && kind !== "quiz";
  for (const node of document.querySelectorAll(".only-guide")) node.hidden = kind !== "study_guide";
  for (const node of document.querySelectorAll(".only-course")) node.hidden = kind !== "course";
  for (const node of document.querySelectorAll(".not-course")) node.hidden = kind === "course";
  showGradingPick();
  showAreaPick();
}

// Only a set with written answers has anything to be strict about.
function showGradingPick() {
  const kind = $("new-kind").value;
  $("new-grading-label").hidden = !(kind === "worksheet" || kind === "quiz") || !chosenTypes().some((type) => type === "concept" || type === "short_answer");
}

async function submitNewForm(event) {
  event.preventDefault();
  $("new-submit").disabled = true;
  $("new-error").hidden = true;
  try {
    const kind = $("new-kind").value;
    if ((kind === "worksheet" || kind === "quiz") && !chosenTypes().length) throw new Error("Choose at least one kind of question.");
    const files = kind === "course" ? [] : await uploadNewFiles();
    const book = bookValue();
    const form = {
      files, kind, subject: topicValue(), area: areaValue(), topic_decide: topicDecided(),
      library_class: $("new-library-on").checked ? $("new-library-class").value : "",
      examples: $("new-examples").checked, figures: $("new-figures").checked,
      book: book.name, edition: book.edition, topics: topicsValue(), topics_decide: sectionsDecided(),
      count: $("new-count").value, difficulty: $("new-difficulty").value,
      ...(kind === "worksheet" || kind === "quiz" ? { types: chosenTypes(), grading: $("new-grading-label").hidden ? "" : $("new-grading").value } : {}),
      focus: $("new-focus-on").checked ? $("new-focus").value : "", typed: $("new-typed-on").checked ? $("new-typed").value : "",
      goal: $("new-goal").value,
    };
    if ($("new-course-more").hidden === false) {
      Object.assign(form, { background: $("new-background").value, time_per_week: $("new-time").value, intention: $("new-intention").value,
        intention_details: $("new-intention-details").value, end_goal: $("new-end-goal").value, materials: $("new-materials").value });
    }
    const library = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "request_set", form }) });
    $("new-dialog").close();
    await afterRequest(library);
  } catch (error) {
    $("new-error").textContent = error.message;
    $("new-error").hidden = false;
  } finally {
    $("new-submit").disabled = false;
  }
}

function setupHome() {
  setupTheme();
  // The course pages share this setup, and they show the link back home.
  $("home-link").href = homeAddress();
  $("new-kind").addEventListener("change", showKindFields);
  for (const name of ["topic", "area", "book", "topics"]) {
    pickBox(name).querySelector(".pick-toggle input").addEventListener("change", () => { showPick(name); if (name === "topic") fillSections(); });
  }
  for (const id of ["new-topic-pick", "new-subject", "new-book-pick", "new-book"]) $(id).addEventListener("change", fillSections);
  $("new-topics-decide").addEventListener("change", () => showPick("topics"));
  for (const toggle of document.querySelectorAll("#new-form [data-reveals]")) {
    toggle.addEventListener("change", () => { syncReveals(); if (toggle.id === "new-book-on") fillSections(); });
  }
  setupFilePicker("new-drop", "new-files", () => newUpload.chosen, showNewFiles);
  $("new-set").addEventListener("click", () => openNewForm());
  $("new-cancel").addEventListener("click", () => $("new-dialog").close());
  $("new-form").addEventListener("submit", submitNewForm);
}

// --- Courses (experimental) ------------------------------------------------------

const PHASE_NAMES = { intake: "Starting", research: "Researching", planning: "Planning", syllabus: "Writing the syllabus",
  active: "In progress", complete: "Complete" };
const PHASE_NOTES = {
  research: "Claude is researching the topic. It will propose a syllabus in your terminal.",
  planning: "Claude is agreeing the style, checks and mastery bar with you in your terminal.",
  syllabus: "Claude is writing the syllabus you agreed on.",
};
const STATUS_NAMES = { locked: "Locked", available: "Available", generating: "Being made", in_progress: "In progress",
  mastered: "Mastered", tested_out: "Tested out" };
const INTENTION_NAMES = { class: "a class or exam", project: "a project", work: "work or a job", curiosity: "curiosity", other: "something else" };
const EXAMPLE_NAMES = { worked_first: "worked examples first", after_theory: "examples after the theory", none: "no worked examples" };
const courses = { waiting: new Set(), pollTimer: null };
const coursesAddress = () => `?${new URLSearchParams({ token: TOKEN, courses: "1" })}`;
const courseAddress = (id) => `?${new URLSearchParams({ token: TOKEN, course: id })}`;
const docAddress = (id) => `?${new URLSearchParams({ token: TOKEN, doc: id })}`;
const percent = (ratio) => `${Math.round(ratio * 100)}%`;

function noteReady(requests) {
  const waiting = new Set(requests.filter((r) => r.state === "waiting").map((r) => r.id));
  if ([...courses.waiting].some((id) => !waiting.has(id))) toast("It's ready.");
  courses.waiting = waiting;
  return waiting.size > 0;
}

function pollCourses(busy, load) {
  clearTimeout(courses.pollTimer);
  if (busy) courses.pollTimer = setTimeout(() => load().catch((error) => toast(error.message)), POLL_MS);
}

function courseRow(course) {
  const progress = course.sections ? `${course.done} of ${course.sections} sections mastered` : PHASE_NAMES[course.phase];
  return el("a", { class: "set-row", href: courseAddress(course.id), "data-course": course.id },
    el("div", { class: "info" },
      el("span", { class: "name", text: course.title }),
      el("span", { class: "chip experimental", text: "Experimental" }),
      el("span", { class: "chip", text: PHASE_NAMES[course.phase] }),
      el("div", { class: "muted", text: `Started ${shortDate(course.created_at)}` })),
    el("div", { class: "status" }, el("div", { text: progress })));
}

function renderCourses(view) {
  $("home-title").textContent = "Courses";
  const started = view.requests.filter((r) => r.form.kind === "course");
  const rows = [...started.map(requestRow), ...view.courses.map(courseRow)];
  $("main").replaceChildren(
    el("p", { class: "note-box course-intro", html: "Courses are <b>experimental</b>. A course teaches a topic you're new to, "
      + "one section at a time, and a section opens once you've mastered the ones it builds on." }),
    ...(rows.length ? rows : [el("p", { class: "muted", text: "No courses yet. Press New to start one." })]));
  const busy = noteReady(view.requests) || view.courses.some((c) => ["intake", "research", "planning", "syllabus"].includes(c.phase));
  pollCourses(busy, loadCourses);
}

async function loadCourses() {
  renderCourses(await api("/api/courses"));
}

async function courseAct(body, button) {
  if (button) button.disabled = true;
  try {
    const reply = await api("/api/action", { method: "POST", body: JSON.stringify(body) });
    if (reply.course) renderCourse(reply);
    return reply;
  } catch (error) {
    toast(error.message);
    if (button) button.disabled = false;
    return null;
  }
}

function coursePlan(course) {
  const { plan } = course;
  if (!plan) return null;
  const { presentation, assessment, mastery } = plan;
  const rows = [
    ["Style", presentation.style || "Not set"],
    ["Examples", `${EXAMPLE_NAMES[presentation.examples]}, ${presentation.figures ? "with" : "without"} plots and diagrams`],
    ["Checks", assessment.default_kinds.map((kind) => kind.replace("_", " ")).join(", ")],
    ["Mastery", `${percent(mastery.threshold)} right, with hints on at most ${percent(mastery.max_hints_ratio)} of the items`],
    ...(plan.pacing ? [["Pacing", plan.pacing]] : []),
  ];
  const change = el("button", { type: "button", text: "Change plan", "data-course-action": "change_plan" });
  change.addEventListener("click", () => courseAct({ action: "course_request", kind: "change_plan", course: course.id }, change));
  return el("section", { class: "course-plan" }, el("h2", { text: "Plan" }),
    el("dl", {}, ...rows.flatMap(([term, value]) => [el("dt", { text: term }), el("dd", { text: value })])),
    el("div", { class: "actions" }, change));
}

// Where a section's lesson and check come from, and what each page is good for.
function sectionSources(section) {
  const list = section.sources || [];
  if (!list.length) return null;
  const box = el("details", { class: "section-sources", "data-section-sources": section.id },
    el("summary", { text: `Sources (${list.length})` }),
    el("ul", {}, ...list.map((source) => el("li", {},
      source.gone ? el("span", { text: `${sourceLabel(source)} (no longer in your library)` }) : sourceLink(source),
      el("span", { class: "muted", text: ` ${source.uses.join(", ")}` }),
      source.good_for && el("div", { class: "muted", html: richText(source.good_for) })))));
  if (section.gaps.length) {
    box.append(el("div", { class: "muted", "data-gaps": "true" }, "No source yet for:",
      el("ul", {}, ...section.gaps.map((objective) => el("li", { html: richText(objective) })))));
  }
  return box;
}

function sectionCard(course, section, titles, linked) {
  const lastTry = section.attempts[section.attempts.length - 1];
  const card = el("article", { class: "course-section", "data-section": section.id, "data-status": section.status },
    el("div", { class: "course-section-head" },
      el("span", { class: "name", text: section.title }),
      el("span", { class: `chip status-${section.status}`, text: STATUS_NAMES[section.status] }),
      section.mastery && el("span", { class: "muted", text: `Best: ${percent(section.mastery.score)}` })));
  card.append(el("ul", { class: "objectives" }, ...section.objectives.map((objective) => el("li", { html: richText(objective) }))));
  if (section.prereqs.length) {
    card.append(el("div", { class: "muted", text: `Needs: ${section.prereqs.map((id) => titles[id] || id).join(", ")}` }));
  }
  const links = [];
  if (section.lesson_doc) links.push(el("a", { href: docAddress(section.lesson_doc), "data-lesson": section.id, text: "Lesson" }));
  if (section.check_set) {
    const set = linked[section.check_set] || {};
    links.push(el("a", { href: setAddress(section.check_set), "data-check": section.id,
      text: set.total ? `Check (${set.done} of ${set.total} done)` : "Check" }));
  }
  for (const setId of section.practice_sets) links.push(el("a", { href: setAddress(setId), text: (linked[setId] || {}).title || "Practice" }));
  if (links.length) card.append(el("div", { class: "course-links" }, ...links));
  const cited = sectionSources(section);
  if (cited) card.append(cited);
  if (lastTry && !lastTry.passed) {
    card.append(el("div", { class: "muted", text: `Last check: ${lastTry.correct} of ${lastTry.total}. Not mastered yet.` }));
  }
  const review = (section.reviews || [])[(section.reviews || []).length - 1];
  if (review) card.append(el("div", { class: "muted", "data-reviewed": section.id, text: `Last review: ${review.correct} of ${review.total} remembered.` }));
  const actions = [];
  if (section.status === "available" && !section.lesson_doc) {
    const make = el("button", { type: "button", class: "primary", text: "Generate", "data-generate": section.id });
    make.addEventListener("click", () => courseAct({ action: "course_request", kind: "next_section", course: course.id, section: section.id }, make));
    actions.push(make);
  }
  if (section.status === "in_progress" && section.check_set && lastTry && !lastTry.passed) {
    const retry = el("button", { type: "button", text: "Retry check", "data-retry": section.id });
    retry.addEventListener("click", () => courseAct({ action: "course_request", kind: "retry_check", course: course.id, section: section.id }, retry));
    actions.push(retry);
  }
  if (actions.length) card.append(el("div", { class: "actions" }, ...actions));
  return card;
}

function courseSyllabus(course, linked) {
  if (!course.chapters.length) return null;
  const sections = course.chapters.flatMap((chapter) => chapter.sections);
  const titles = Object.fromEntries(sections.map((section) => [section.id, section.title]));
  const edit = el("button", { type: "button", text: "Edit syllabus", "data-course-action": "edit_syllabus" });
  edit.addEventListener("click", () => courseAct({ action: "course_request", kind: "edit_syllabus", course: course.id }, edit));
  return el("section", { class: "course-syllabus" },
    el("div", { class: "course-syllabus-head" }, el("h2", { text: "Syllabus" }), edit),
    ...course.chapters.map((chapter) => el("div", { class: "course-chapter" }, el("h3", { text: chapter.title }),
      ...chapter.sections.map((section) => sectionCard(course, section, titles, linked)))));
}

function coursePlacement(course) {
  const placement = course.placement;
  if (!placement || !placement.set) return null;
  return el("p", { class: "note-box" }, el("a", { href: setAddress(placement.set), text: "Placement quiz" }),
    document.createTextNode(placement.result ? " Done. Sections you passed are marked tested out."
      : " Take it in Exam mode. Each section you pass is marked tested out."));
}

function courseHistory(course) {
  if (!course.history.length) return null;
  return el("details", { class: "course-history" }, el("summary", { text: "History" }),
    el("ul", {}, ...[...course.history].reverse().map((entry) => el("li", {},
      el("span", { class: "muted", text: `${shortDate(entry.at)} ` }), document.createTextNode(entry.change)))));
}

function courseAims(intake) {
  const why = [INTENTION_NAMES[intake.intention], intake.intention_details].filter(Boolean).join(": ");
  const rows = [why && `For ${why}`, intake.end_goal && `By the end: ${intake.end_goal}`].filter(Boolean);
  return rows.length ? el("div", { class: "course-aims muted", "data-aims": "true" }, ...rows.map((text) => el("div", { text }))) : null;
}

function renderCourse(view) {
  const { course } = view;
  document.title = `${course.title} (course)`;
  $("home-title").textContent = course.title;
  const remove = el("button", { type: "button", class: "danger", text: "Delete course", "data-course-action": "delete" });
  remove.addEventListener("click", async () => {
    if (!confirm("Delete this course? Its lessons and checks stay in your list.")) return;
    const done = await courseAct({ action: "course_delete", id: course.id }, remove);
    if (done) location.href = coursesAddress();
  });
  $("main").replaceChildren(...[
    el("a", { class: "back-link", href: homeAddress(), text: "Back to the dashboard" }),
    outdatedNotice("course", course.id, view.outdated),
    el("div", { class: "course-head" },
      el("span", { class: "chip experimental", text: "Experimental" }),
      el("span", { class: "chip", "data-phase": course.phase, text: PHASE_NAMES[course.phase] }),
      el("span", { class: "muted", text: course.intake.goal })),
    courseAims(course.intake),
    PHASE_NOTES[course.phase] && el("p", { class: "note-box", text: PHASE_NOTES[course.phase] }),
    ...view.requests.map(requestRow),
    coursePlacement(course),
    courseSyllabus(course, view.linked),
    coursePlan(course),
    courseHistory(course),
    el("div", { class: "actions course-danger" }, remove),
  ].filter(Boolean));
  const generating = course.chapters.some((chapter) => chapter.sections.some((section) => section.status === "generating"));
  pollCourses(noteReady(view.requests) || generating || Boolean(PHASE_NOTES[course.phase]), loadCourse);
}

async function loadCourse() {
  renderCourse(await api(`/api/course?${new URLSearchParams({ id: COURSE_ID })}`));
}

// --- Study guides and equation sheets ------------------------------------------

const SOURCE_STATUS = {
  confirmed: "The quote was found here when this was saved.",
  unchecked: "Not auto-checked",
};

function sourceAddress(source) {
  if (source.kind === "file" || source.kind === "library") {
    const query = new URLSearchParams({ token: TOKEN });
    const route = source.kind === "library" ? "file" : "source";
    // A text file has no pages to jump to, so the link looks for the quote, as it does on a web page.
    if (/\.(md|txt)$/i.test(source.name || "")) return `/${route}/${source.file_id}?${query}#:~:text=${encodeURIComponent(source.quote).replaceAll("-", "%2D")}`;
    return `/${route}/${source.file_id}?${query}${source.page ? `#page=${source.page}${pdfQuote(source.quote)}` : ""}`;
  }
  // A text fragment asks the browser to scroll to the quote. Where it doesn't, the page just opens at the top.
  const quote = encodeURIComponent(source.quote).replaceAll("-", "%2D");
  return `${source.url}${source.url.includes("#") ? "" : "#"}:~:text=${quote}`;
}

function sourceLabel(source) {
  if (!source.page) return source.title;
  if (source.last_page) return `${source.title}, ${source.unit && source.unit !== "page" ? `${source.unit}s` : "pp."} ${source.page} to ${source.last_page}`;
  return source.unit && source.unit !== "page" ? `${source.title}, ${source.unit} ${source.page}` : `${source.title}, p. ${source.page}`;
}

function sourceTip(source) {
  const status = source.status === "confirmed" ? SOURCE_STATUS.confirmed : `${SOURCE_STATUS.unchecked}: ${source.note}.`;
  return `\u201c${source.quote}\u201d\n${status}`;
}

// Library files whose original PDF is kept beside the text copy, filled once when a page opens.
const withOriginal = new Set();
const originalAddress = (id, page) => `/original/${id}?${new URLSearchParams({ token: TOKEN })}${page ? `#page=${page}` : ""}`;

async function loadOriginals() {
  try {
    (await api("/api/files/originals")).files.forEach((id) => withOriginal.add(id));
  } catch { /* the links to the text copies still work */ }
}

// Firefox's PDF viewer, and browsers built on it, finds and highlights a phrase named in the link.
// Others ignore this part and stop at the page. A quote with a gap is found by its longest piece.
function pdfQuote(quote) {
  const pieces = String(quote || "").replace(/[*`"]/g, "").split(/\.{3}|\u2026/).map((piece) => piece.replace(/\s+/g, " ").trim());
  const phrase = pieces.sort((a, b) => b.length - a.length)[0];
  return phrase ? `&search=${encodeURIComponent(phrase)}&phrase=true` : "";
}

// A text copy's page numbers are its PDF's, so the PDF opens where the quote is. Parts aren't pages.
function originalLink(id, page, unit, quote = "") {
  const at = (unit || "page") === "page" ? page : 0;
  return el("a", { class: "original-link", href: `${originalAddress(id, at)}${at ? pdfQuote(quote) : ""}`, target: "_blank", rel: "noopener noreferrer",
    title: at ? `Open the original PDF at page ${at}` : "Open the original PDF", text: "PDF" });
}

function sourceLink(source, number) {
  const link = sourceTextLink(source, number);
  if (source.kind !== "library" || !withOriginal.has(source.file_id)) return link;
  return el("span", { class: "source-pair" }, link, " ", originalLink(source.file_id, source.page, source.unit, source.quote));
}

function sourceTextLink(source, number) {
  const unchecked = source.status !== "confirmed";
  const link = el("a", { class: `source-link${unchecked ? " unchecked" : ""}`, href: sourceAddress(source), target: "_blank",
    rel: "noopener noreferrer", title: sourceTip(source), "data-source-status": source.status });
  link.textContent = `${number ? `[${number}] ` : ""}${sourceLabel(source)}${unchecked ? " (not auto-checked)" : ""}`;
  return link;
}

// The list of a block's sources, or the honest label for a block with none of its own.
function sourceRow(item, numberOf = () => null) {
  const list = item.sources || [];
  if (!list.length && !item.own_words) return null;
  const row = el("div", { class: "sources-row", "data-sources": "true" }, el("span", { class: "muted", text: list.length ? "Source:" : "" }));
  row.append(...list.map((source) => sourceLink(source, numberOf(source))));
  if (item.own_words) row.append(el("span", { class: "chip own-words", text: "Claude's own explanation, no source" }));
  return row;
}

function docBlock(block) {
  if (block.type === "heading") return el("h2", { html: richText(block.text) });
  if (block.type === "text") return el("p", { html: richText(block.text) });
  if (block.type === "list") return el("ul", {}, ...block.items.map((item) => el("li", { html: richText(item) })));
  if (block.type === "equation") {
    return el("div", { class: "doc-equation" },
      block.name && el("div", { class: "name", html: richText(block.name) }),
      el("div", { class: "math", html: renderTex(block.latex, true) }),
      block.note && el("div", { class: "muted", html: richText(block.note) }));
  }
  if (block.type === "table") {
    // Cells of long prose would each wrap in half a sheet, so an equation sheet runs that table full width.
    const cells = [block.headers, ...block.rows].flat();
    const wide = cells.join(" ").replace(/\$[^$]*\$/g, "x").length / cells.length > 25;
    // A short table stays in one piece; only a long one may continue in the next column.
    const long = block.rows.length > 12;
    return el("div", { class: `table-scroll${wide ? " wide" : ""}${long ? " long" : ""}` }, el("table", { class: "doc-table" },
      el("tr", {}, ...block.headers.map((cell) => el("th", { html: richText(cell) }))),
      ...block.rows.map((row) => el("tr", {}, ...row.map((cell) => el("td", { html: richText(cell) }))))));
  }
  if (block.type === "definition") {
    return el("dl", { class: "doc-definition" }, el("dt", { html: richText(block.term) }), el("dd", { html: richText(block.meaning) }));
  }
  if (block.type === "nomenclature") {
    const units = block.rows.some((row) => row.unit);
    return el("div", { class: "table-scroll" }, el("table", { class: "doc-table" },
      el("tr", {}, el("th", { text: "Symbol" }), el("th", { text: "Meaning" }), units && el("th", { text: "Unit" })),
      ...block.rows.map((row) => el("tr", {}, el("td", { html: richText(row.symbol) }), el("td", { html: richText(row.meaning) }),
        units && el("td", { html: richText(row.unit) })))));
  }
  if (block.type === "note") {
    return el("div", { class: "note-box" }, block.title && el("h4", { html: richText(block.title) }), el("p", { html: richText(block.text) }));
  }
  if (block.type === "plot" || block.type === "drawing" || block.type === "picture") return renderFigure(block.figure);
  if (block.type === "diagram") {
    // As an image, so the drawing can't run anything or load anything.
    return el("figure", { class: "figure diagram" },
      el("img", { src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(block.svg)}`, alt: block.alt }),
      block.caption && el("p", { class: "fig-caption", html: richText(block.caption) }));
  }
  if (block.type === "example") return docExample(block);
  return null;
}

function docExample(block) {
  const statement = block.statement
    ? el("div", { class: "statement", html: renderTex(block.statement + (block.ic.length ? `,\\quad ${block.ic.join(",\\quad ")}` : ""), true) })
    : el("p", { html: richText(block.problem) });
  const steps = block.steps.map((step) => {
    const row = el("div", { class: "doc-step" }, el("h4", { html: richText(step.label) }));
    if (step.text) row.append(el("p", { html: richText(step.text) }));
    else {
      row.append(renderAnswer(step.answer, step.answer_format), ...step.figures.map(renderFigure));
      if (step.note) row.append(el("p", { class: "muted", html: richText(step.note) }));
    }
    return row;
  });
  const label = block.verified ? "Answer verified by SymPy" : "Written by Claude, not checked by SymPy";
  return el("section", { class: "doc-example", "data-example": block.verified ? "verified" : "written", "data-walkthrough": block.walkthrough },
    el("h3", { html: richText(block.title || "Example") }),
    statement,
    el("div", { class: "meta" }, el("span", { class: `chip${block.verified ? "" : " warn"}`, text: label })),
    // A walkthrough demonstrates the method's steps, so it's open; other examples are left to try first.
    el("details", { class: "doc-solution", open: block.walkthrough },
      el("summary", { text: block.walkthrough ? "Worked step by step" : "Show worked solution" }), ...steps));
}

function docSourceList(cited) {
  return el("section", { class: "doc-sources" }, el("h2", { text: "Sources" }),
    el("ol", {}, ...cited.map((source, index) => el("li", {},
      sourceLink(source),
      el("div", { class: "muted", text: `\u201c${source.quote}\u201d` }),
      el("div", { class: `muted${source.status === "confirmed" ? "" : " warn-text"}`, text: source.status === "confirmed" ? SOURCE_STATUS.confirmed : `${SOURCE_STATUS.unchecked}: ${source.note}.` }),
      source.url && el("div", { class: "muted source-url", text: source.url })))));
}

function docSourceNote(doc, hasSources) {
  if (hasSources) {
    return `Written by Claude. Each link opens the source, and the quote listed with it shows what to look for: use ${MOD}+F if the page doesn't jump there. A confirmed quote shows the source contains that passage, not that Claude's explanation of it is right. SymPy checks only what's labeled as verified.`;
  }
  const book = bookName(doc.textbook);
  const from = doc.source === "pdf" ? "the pages you provided" : `general knowledge${book ? ` of ${book}` : ""}, not the book's pages`;
  return `Written by Claude from ${from}. SymPy checks only what's labeled as verified, so check formulas against your book.`;
}

// --- The quick reference panel ----------------------------------------------

const REF_ORDER = ["Definitions", "Equations", "Nomenclature"];
const AUTO_TAB = { definition: "Definitions", equation: "Equations", nomenclature: "Nomenclature" };
const remember = (key, value) => { try { localStorage.setItem(key, value); } catch { /* It just won't be remembered. */ } };
const recall = (key) => { try { return localStorage.getItem(key); } catch { return null; } };

// A block's tabs, on top of where it already sits in the guide.
function referenceTabs(doc) {
  const tabs = new Map();
  let section = "";
  const add = (name, block) => { if (!tabs.has(name)) tabs.set(name, []); tabs.get(name).push({ block, section }); };
  for (const block of doc.blocks) {
    if (block.type === "heading") section = block.text;
    if (AUTO_TAB[block.type]) add(AUTO_TAB[block.type], block);
    if (block.tab && block.tab !== AUTO_TAB[block.type]) add(block.tab, block);
  }
  const rank = (name) => (REF_ORDER.includes(name) ? REF_ORDER.indexOf(name) : REF_ORDER.length);
  return new Map([...tabs].sort((a, b) => rank(a[0]) - rank(b[0])));
}

function setupReference(doc, numberOf) {
  const tabs = referenceTabs(doc);
  if (!tabs.size) return;
  const root = document.documentElement;
  const panel = $("ref-panel");
  let active = tabs.has(recall("worksheet-ref-tab")) ? recall("worksheet-ref-tab") : tabs.keys().next().value;

  const drawn = new Map();
  const drawTab = (name) => {
    if (!drawn.has(name)) {
      let lastSection = null;
      drawn.set(name, tabs.get(name).flatMap(({ block, section }) => {
        const item = el("div", { class: "doc-item" }, docBlock(block), sourceRow(block, numberOf));
        if (section === lastSection || !section) return [item];
        lastSection = section;
        return [el("h3", { class: "ref-section", html: richText(section) }), item];
      }));
    }
    $("ref-body").replaceChildren(...drawn.get(name));
    $("ref-body").scrollTop = 0;
    for (const button of $("ref-tabs").children) button.setAttribute("aria-selected", String(button.textContent === name));
  };
  $("ref-tabs").replaceChildren(...[...tabs.keys()].map((name) => el("button", { type: "button", role: "tab", text: name, onclick: () => {
    active = name;
    remember("worksheet-ref-tab", name);
    drawTab(name);
  } })));

  const setExpanded = (expanded) => {
    panel.classList.toggle("expanded", expanded);
    $("ref-backdrop").hidden = !expanded;
    $("ref-expand").textContent = expanded ? "Back to side panel" : "Expand";
    $("ref-expand").setAttribute("aria-expanded", String(expanded));
  };
  // Opening the panel narrows the text, which would move what you're reading.
  const keepingPlace = (change) => {
    const top = $("top").getBoundingClientRect().bottom;
    const anchor = [...document.querySelectorAll(".doc-body > *")].find((node) => node.getBoundingClientRect().bottom > top);
    const before = anchor ? anchor.getBoundingClientRect().top : 0;
    change();
    if (anchor) window.scrollBy(0, anchor.getBoundingClientRect().top - before);
  };
  const setOpen = (open) => {
    panel.hidden = !open;
    keepingPlace(() => root.classList.toggle("ref-open", open));
    $("ref-toggle").setAttribute("aria-expanded", String(open));
    remember("worksheet-ref-open", open ? "yes" : "no");
    if (open) drawTab(active);
    else setExpanded(false);
  };
  $("ref-toggle").hidden = false;
  $("ref-toggle").addEventListener("click", () => setOpen(panel.hidden));
  $("ref-close").addEventListener("click", () => {
    setOpen(false);
    $("ref-toggle").focus();
  });
  $("ref-expand").addEventListener("click", () => setExpanded(!panel.classList.contains("expanded")));
  $("ref-backdrop").addEventListener("click", () => setExpanded(false));
  // Escape steps back one level: from the pop-up to the side panel, which stays open.
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && panel.classList.contains("expanded")) setExpanded(false);
  });
  setOpen(recall("worksheet-ref-open") === "yes");
}

// --- The class library -------------------------------------------------------

const LIBRARY_SORTS = {
  recent: (a, b) => b.added_at - a.added_at,
  name: (a, b) => a.name.localeCompare(b.name),
  class: (a, b) => a.class.localeCompare(b.class, undefined, { numeric: true }) || a.name.localeCompare(b.name),
  subject: (a, b) => a.subject.localeCompare(b.subject) || a.name.localeCompare(b.name),
  type: (a, b) => a.doc_type.localeCompare(b.doc_type) || a.name.localeCompare(b.name),
  pages: (a, b) => b.pages - a.pages,
};
const LIBRARY_FILTERS = [
  ["class", "Topic", (file) => file.class], ["subject", "Area", (file) => file.subject],
  ["doc_type", "Type", (file) => file.doc_type], ["status", "Status", (file) => libraryStatus(file).word],
];
const shelf = { files: [], shown: [], query: "", hits: null, pollTimer: null, searchTimer: null, editing: null, chosen: [] };
const fileAddress = (file, page) => `/file/${file.id}?${new URLSearchParams({ token: TOKEN })}${page ? `#page=${page}` : ""}`;

function libraryStatus(file) {
  if (file.index_stopped) return { word: "Stopped", text: `Indexing stopped: ${file.index_stopped}`, stopped: true };
  if (file.indexing) return { word: "Indexing", text: "Searchable now. Claude is indexing it." };
  if (!file.indexed) return { word: "Not indexed", text: "Searchable, but Claude hasn't indexed it." };
  if (file.pictures_unread) return { word: "Needs reading", text: `Indexed, but Claude hasn't read ${file.pictures_unread} picture ${file.unit}${file.pictures_unread === 1 ? "" : "s"} yet.` };
  return { word: "Ready", text: "Ready to use." };
}

function libraryChoice(key, fallback) {
  return recall(`worksheet-library-${key}`) || fallback;
}

function renderLibrary() {
  const box = $("main").querySelector(".library-filters") || buildLibraryFilters();
  for (const [key, , read] of LIBRARY_FILTERS) {
    const select = box.querySelector(`[data-filter="${key}"]`);
    const current = select.value;
    const values = [...new Set(shelf.files.map(read).filter(Boolean))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    select.replaceChildren(el("option", { value: "", text: "All" }), ...values.map((value) => el("option", { value, text: value })));
    // A topic's Library files link on the home page opens on that topic.
    const arrived = key === "class" && !select.dataset.seen && params.get("topic");
    const wanted = arrived ? values.find((value) => topicKey(value) === topicKey(arrived)) || current : current;
    select.dataset.seen = "1";
    select.value = values.includes(wanted) ? wanted : "";
  }
  const hitsByFile = new Map();
  for (const hit of shelf.hits || []) {
    if (!hitsByFile.has(hit.file)) hitsByFile.set(hit.file, []);
    hitsByFile.get(hit.file).push(hit);
  }
  const query = shelf.query.toLowerCase();
  const shown = shelf.files.filter((file) => LIBRARY_FILTERS.every(([key, , read]) => {
    const wanted = box.querySelector(`[data-filter="${key}"]`).value;
    return !wanted || read(file) === wanted;
  }) && (!query || hitsByFile.has(file.id) || `${file.name} ${file.class} ${file.subject} ${file.doc_type}`.toLowerCase().includes(query)));
  shown.sort(LIBRARY_SORTS[box.querySelector("[data-sort]").value] || LIBRARY_SORTS.recent);
  shelf.shown = shown;

  const list = $("main").querySelector(".library-list");
  const count = $("main").querySelector(".library-count");
  count.textContent = shelf.files.length ? `Showing ${shown.length} of ${shelf.files.length} files` : "";
  list.replaceChildren(...(shown.length ? shown.map((file) => libraryRow(file, hitsByFile.get(file.id) || []))
    : [el("p", { class: "muted", text: shelf.files.length ? "Nothing matches these filters." : "Nothing here yet. Press Add files to start with something you're learning." })]));

  const waiting = shown.filter(needsIndex);
  $("library-index-all").hidden = !waiting.length;
  $("library-index-all").textContent = `Index all (${waiting.length})`;

  clearTimeout(shelf.pollTimer);
  if (shelf.files.some((file) => file.indexing)) shelf.pollTimer = setTimeout(() => loadLibrary().catch((error) => toast(error.message)), POLL_MS);
}

const needsIndex = (file) => !file.indexing && (!file.indexed || file.pictures_unread > 0);

// Everything the filters leave, so one topic at a time works too.
async function indexAll() {
  const files = shelf.shown.filter(needsIndex);
  const pictures = files.reduce((sum, file) => sum + file.pictures_unread, 0);
  if (!files.length || !confirm(`Ask Claude to index ${countOf(files.length, "file")}?`
    + (pictures ? ` They have ${countOf(pictures, "page")} that are scans or pictures, which Claude has to look at and which use the most.` : "")
    + " This uses your Claude usage. Each file is saved as it's done, so you can stop and go on later.")) return;
  await libraryAct({ action: "library_index", files: files.map((file) => file.id), everything: true });
}

function libraryRow(file, hits) {
  const status = libraryStatus(file);
  const details = [`${file.pages} ${file.unit}${file.pages === 1 ? "" : "s"}`, `Added ${shortDate(file.added_at)}`].join(" \u00b7 ");
  const actions = [
    el("button", { type: "button", text: "Edit details", "data-action": "library-edit", onclick: () => openLibraryDialog(file) }),
    el("button", { type: "button", text: "Delete", "data-action": "library-delete", onclick: () => deleteLibraryFile(file) }),
  ];
  if (/^\.(md|txt)$/.test(file.ext)) {
    actions.push(el("button", { type: "button", text: file.original ? "Remove original PDF" : "Add original PDF", "data-action": "library-original",
      onclick: () => (file.original ? libraryAct({ action: "library_remove_original", id: file.id }) : chooseOriginal(file)) }));
  }
  if (needsIndex(file)) {
    actions.unshift(el("button", { type: "button", text: file.indexed ? "Finish indexing" : "Ask Claude to index", "data-action": "library-index",
      onclick: () => libraryAct({ action: "library_index", files: [file.id] }) }));
  }
  return el("article", { class: "library-row", "data-library-file": file.id },
    el("div", { class: "top" },
      el("div", {},
        el("a", { class: "name", href: fileAddress(file), target: "_blank", rel: "noopener noreferrer", text: file.name }),
        file.original && originalLink(file.id, 0),
        el("div", {}, ...[file.class, file.subject, file.doc_type].filter(Boolean).map((text) => el("span", { class: "chip", text })))),
      el("div", { class: "muted", text: details })),
    el("div", { class: `state${status.stopped ? " stopped" : ""}`, text: status.text }),
    file.replaced.length > 0 && el("details", { class: "muted", "data-replaced": file.id },
      el("summary", { text: file.original && file.replaced.every((name) => /\.pdf$/i.test(name)) ? "Its PDF was a separate file"
        : `Replaced ${countOf(file.replaced.length, "older file")}` }),
      el("ul", {}, ...file.replaced.map((name) => el("li", { text: name }))),
      el("button", { type: "button", text: "Bring back", "data-action": "library-undo", onclick: () => libraryAct({ action: "library_undo", id: file.id }) })),
    ...hits.slice(0, 5).map((hit) => el("div", { class: "library-hit" },
      el("a", { href: fileAddress(file, hit.page), target: "_blank", rel: "noopener noreferrer", text: `${hit.unit} ${hit.page}` }),
      file.original && " ", file.original && originalLink(file.id, hit.page, hit.unit),
      document.createTextNode(`: ${hit.snippet}`))),
    hits.length > 5 && el("div", { class: "library-hit", text: `and ${hits.length - 5} more` }),
    el("div", { class: "actions" }, ...actions));
}

function buildLibraryFilters() {
  const search = el("input", { type: "search", "data-search": "true", placeholder: "File names and contents", "aria-label": "Search your library" });
  search.addEventListener("input", () => {
    clearTimeout(shelf.searchTimer);
    shelf.searchTimer = setTimeout(() => runLibrarySearch(search.value.trim()), 250);
  });
  const selects = LIBRARY_FILTERS.map(([key, name]) => {
    const select = el("select", { "data-filter": key, onchange: renderLibrary });
    return el("label", {}, document.createTextNode(name), select);
  });
  const sort = el("select", { "data-sort": "true", onchange: () => {
    remember("worksheet-library-sort", sort.value);
    renderLibrary();
  } }, el("option", { value: "recent", text: "Recently added" }), el("option", { value: "name", text: "File name" }),
  el("option", { value: "class", text: "Topic" }), el("option", { value: "subject", text: "Area" }),
  el("option", { value: "type", text: "Type" }), el("option", { value: "pages", text: "Longest first" }));
  sort.value = libraryChoice("sort", "recent");
  const box = el("div", { class: "library-filters" }, el("label", { class: "grow" }, document.createTextNode("Search"), search), ...selects,
    el("label", {}, document.createTextNode("Sort by"), sort));
  $("main").replaceChildren(box, el("p", { class: "library-count" }), el("div", { class: "library-list" }));
  return box;
}

async function runLibrarySearch(query) {
  shelf.query = query;
  shelf.hits = null;
  if (query && /[\p{L}\p{N}\p{Sm}\p{So}]/u.test(query)) {
    const asked = query;
    try {
      const { hits } = await api(`/api/files/search?${new URLSearchParams({ q: query })}`);
      if (shelf.query !== asked) return;
      shelf.hits = hits;
    } catch (error) {
      toast(error.message);
    }
  }
  renderLibrary();
}

async function libraryAct(body) {
  try {
    shelf.files = (await api("/api/action", { method: "POST", body: JSON.stringify(body) })).files;
    renderLibrary();
  } catch (error) {
    toast(error.message);
  }
}

// The PDF a text copy was made from. Claude keeps reading the text, so this costs nothing.
function chooseOriginal(file) {
  const input = el("input", { type: "file", accept: ".pdf,application/pdf" });
  input.addEventListener("change", async () => {
    const [pdf] = input.files;
    if (!pdf) return;
    toast(`Adding ${pdf.name}...`);
    try {
      const reply = await sendFile(`/api/files/upload?${new URLSearchParams({ name: pdf.name, original_of: file.id })}`, pdf);
      await loadLibrary();
      toast(reply.pages_differ ? `Added, but it has ${countOf(reply.original_pages, "page")} and the text copy has ${reply.pages}, so links may open on the wrong page.`
        : `Added. ${file.name} now has a PDF link.`);
    } catch (error) {
      toast(error.message);
    }
  });
  input.click();
}

async function deleteLibraryFile(file) {
  if (confirm(`Delete ${file.name} from your library? Source links to it will stop working. The file you added it from isn't touched.`)) {
    await libraryAct({ action: "library_delete", id: file.id });
  }
}

async function loadLibrary() {
  shelf.files = (await api("/api/files")).files;
  renderLibrary();
}

function fillLibrarySuggestions() {
  const options = (id, read) => $(id).replaceChildren(...[...new Set(shelf.files.map(read).filter(Boolean))].map((value) => el("option", { value })));
  options("library-class-names", (file) => file.class_name);
  options("library-class-numbers", (file) => file.class_number);
  options("library-subjects", (file) => file.subject);
}

// Without a file, this adds new ones. With one, it edits that file's details.
function openLibraryDialog(file = null) {
  shelf.editing = file;
  shelf.chosen = [];
  $("library-form").reset();
  $("library-error").hidden = true;
  $("library-progress").hidden = true;
  $("library-progress").replaceChildren();
  $("library-drop").hidden = Boolean(file);
  $("library-folder-box").hidden = Boolean(file);
  $("library-dialog-title").textContent = file ? `Edit ${file.name}` : "Add files to your library";
  $("library-submit").textContent = file ? "Save" : "Add to library";
  $("library-submit").disabled = false;
  showChosenFiles();
  fillLibrarySuggestions();
  // Adding starts empty; editing shows what the file has.
  $("library-decide-box").hidden = Boolean(file);
  if (file) {
    $("library-class-name").value = file.class_name;
    $("library-code-on").checked = Boolean(file.class_number);
    $("library-class-number").value = file.class_number;
    $("library-subject").value = file.subject;
    if (file.doc_type) $("library-doc-type").value = file.doc_type;
  }
  showLibraryDetails();
  $("library-dialog").showModal();
}

function showChosenFiles() {
  $("library-drop-text").textContent = shelf.chosen.length ? MORE_FILES_TEXT
    : "Drop files, folders or zips here, or click to choose files. PDF, Word, PowerPoint, images and text files are all fine. A folder or zip can hold many documents, each added on its own.";
  drawChosenFiles("library-chosen", shelf.chosen, showChosenFiles);
}

// Files Claude sorts wait under Unsorted, as Other, until it reads them and files them.
const UNSORTED_DETAILS = { class_name: "Unsorted", class_number: "", subject: "", doc_type: "Other" };
const libraryDecided = () => !shelf.editing && $("library-decide").checked;

function libraryDetails() {
  if (libraryDecided()) return { ...UNSORTED_DETAILS };
  return {
    class_name: $("library-class-name").value.trim(),
    class_number: $("library-code-on").checked ? $("library-class-number").value.trim() : "",
    subject: $("library-subject").value.trim(), doc_type: $("library-doc-type").value,
  };
}

function showLibraryDetails() {
  $("library-details").hidden = libraryDecided();
  $("library-code-box").hidden = !$("library-code-on").checked;
}

function libraryError(message) {
  $("library-error").textContent = message;
  $("library-error").hidden = false;
}

// --- Choosing files: each pick or drop adds to the list, and each file can be removed ---

// The same file picked twice (same name, size and date) is kept once.
function addFiles(list, files) {
  const key = (file) => `${file.name}|${file.size}|${file.lastModified}`;
  const seen = new Set(list.map(key));
  for (const file of files) {
    if (!seen.has(key(file))) list.push(file);
    seen.add(key(file));
  }
}

// A chosen folder sits in the list like a file: one row, holding everything inside it.
function folderOf(name, files) {
  const kept = files.filter(({ path }) => !path.split("/").some((part) => part.startsWith(".")));
  return { folder: true, name, files: kept, size: kept.reduce((sum, { file }) => sum + file.size, 0), lastModified: kept.length };
}

async function readFolder(entry) {
  const files = [];
  const walk = async (place, path) => {
    if (place.isFile) {
      files.push({ path, file: await new Promise((done, failed) => place.file(done, failed)) });
      return;
    }
    const reader = place.createReader();
    // A browser hands over a big folder in pieces, and an empty piece means that was all.
    for (;;) {
      const piece = await new Promise((done, failed) => reader.readEntries(done, failed));
      if (!piece.length) return;
      for (const inside of piece) await walk(inside, `${path}/${inside.name}`);
    }
  };
  await walk(entry, entry.name);
  return folderOf(entry.name, files);
}

// What was dropped has to be taken before the first wait, since the browser empties it after the event.
async function addDropped(list, data, folders) {
  const entries = [...data.items].map((item) => (item.webkitGetAsEntry ? item.webkitGetAsEntry() : null)).filter(Boolean);
  const directories = entries.filter((entry) => entry.isDirectory);
  const names = new Set(directories.map((entry) => entry.name));
  addFiles(list, [...data.files].filter((file) => !names.has(file.name)));
  if (!directories.length) return;
  if (!folders) return toast("Add a folder on the Library page. Here, choose the files themselves.");
  for (const directory of directories) {
    try {
      const folder = await readFolder(directory);
      if (folder.files.length) addFiles(list, [folder]);
      else toast(`${folder.name} is empty.`);
    } catch {
      toast(`${directory.name} couldn't be read. Zip it and add the zip instead.`);
    }
  }
}

// files() returns the list to add to, since each form swaps in a new one when it opens; show() redraws.
function setupFilePicker(zoneId, inputId, files, show, folders = false) {
  const zone = $(zoneId);
  const input = $(inputId);
  input.addEventListener("change", () => {
    addFiles(files(), input.files);
    // Cleared, so choosing the same file again after removing it still counts as a change.
    input.value = "";
    show();
  });
  for (const name of ["dragenter", "dragover"]) {
    zone.addEventListener(name, (event) => {
      event.preventDefault();
      zone.classList.add("dragging");
    });
  }
  zone.addEventListener("dragleave", () => zone.classList.remove("dragging"));
  zone.addEventListener("drop", (event) => {
    event.preventDefault();
    zone.classList.remove("dragging");
    addDropped(files(), event.dataTransfer, folders).then(show);
  });
}

// The chosen files under a drop zone, each with Remove. Kept outside the zone's label, so Remove doesn't open the chooser.
function drawChosenFiles(listId, files, show) {
  const list = $(listId);
  list.hidden = !files.length;
  list.replaceChildren(...files.map((file, index) => el("li", {},
    el("span", { text: file.folder ? `${file.name} (folder, ${file.files.length} file${file.files.length === 1 ? "" : "s"})` : file.name }),
    el("button", { type: "button", class: "chosen-remove", text: "Remove", "aria-label": `Remove ${file.name}`,
      onclick: () => { files.splice(index, 1); show(); } }))));
}

const MORE_FILES_TEXT = "Drop more files here, or click to add more.";

async function sendFile(address, content) {
  const headers = { "X-Worksheet-Token": TOKEN, "Content-Type": "application/octet-stream" };
  let response;
  try {
    response = await fetch(address, { method: "POST", body: content, headers });
  } catch {
    // The same error comes from a server that's gone and a file the browser can't read, so ask the server.
    const running = await fetch("/api/system", { headers: { "X-Worksheet-Token": TOKEN } }).then(() => true, () => false);
    throw new Error(running ? "your browser couldn't read it. It may have moved or changed, so choose it again."
      : "The worksheet server isn't running. Start it from Claude Code with /worksheet.");
  }
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "That file couldn't be added.");
  return body;
}

const uploadOne = (file, details) => sendFile(`/api/files/upload?${new URLSearchParams({ name: file.name, ...details })}`, file);

// A zip goes as it is. A folder goes as one piece: a line listing its files, then the files themselves.
function uploadPack(pack, details) {
  const query = new URLSearchParams({ ...details, ...(pack.folder ? { folder: "1" } : {}) });
  const content = !pack.folder ? pack
    : new Blob([`${JSON.stringify(pack.files.map(({ path, file }) => [path, file.size]))}\n`, ...pack.files.map(({ file }) => file)]);
  return sendFile(`/api/files/import?${query}`, content);
}

const countOf = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;

// What came of a zip or folder, in a line, and the files that couldn't be used under it.
function packResult(pack, reply) {
  if (!reply.bundle) {
    const parts = [`Imported ${countOf(reply.added.length, "file")}`];
    if (reply.skipped.length) parts.push(`${reply.skipped.length} already here`);
    if (reply.failed.length) parts.push(`${reply.failed.length} couldn't be read`);
    return { text: `${parts.join(", ")}.`, problems: [] };
  }
  const figures = reply.added.reduce((sum, file) => sum + file.figures, 0);
  const parts = [`added ${countOf(reply.added.length, "document")}${figures ? ` with ${countOf(figures, "figure")}` : ""}`];
  if (reply.replaced.length) parts.push(`replaced ${countOf(reply.replaced.length, "older file")}`);
  if (reply.originals.length) parts.push(`kept ${countOf(reply.originals.length, "PDF")} as the original of a text copy`);
  if (reply.duplicates.length) parts.push(`${reply.duplicates.length} already in your library`);
  if (reply.pictures_not_used) parts.push(`left out ${countOf(reply.pictures_not_used, "picture")} no document shows`);
  return { text: `${pack.name}: ${parts.join(", ")}.`, problems: reply.skipped.map((file) => `${file.name}: ${file.why}`) };
}

async function submitLibraryForm(event) {
  event.preventDefault();
  const details = libraryDetails();
  $("library-error").hidden = true;
  const isZip = (file) => !file.folder && file.name.toLowerCase().endsWith(".zip");
  const packs = shelf.editing ? [] : shelf.chosen.filter((file) => file.folder || isZip(file));
  // A library export brings its own details, so only zips can go without a topic. The server asks if one needs it.
  const onlyZips = shelf.chosen.length > 0 && !shelf.editing && shelf.chosen.every(isZip);
  if (!details.class_name && !details.class_number && !onlyZips) return libraryError("Give the topic a name.");
  if (shelf.editing) {
    try {
      shelf.files = (await api("/api/action", { method: "POST", body: JSON.stringify({ action: "library_update", id: shelf.editing.id, details }) })).files;
      $("library-dialog").close();
      renderLibrary();
    } catch (error) {
      libraryError(error.message);
    }
    return undefined;
  }
  if (!shelf.chosen.length) return libraryError("Choose at least one file.");
  $("library-submit").disabled = true;
  const progress = $("library-progress");
  progress.hidden = false;
  progress.replaceChildren();
  const added = [];
  let failures = 0;
  let imported = "";
  let replaced = 0;
  let attached = 0;
  for (const pack of packs) {
    const row = el("li", { text: `${pack.name}: unpacking and reading. A big one can take a few minutes...` });
    progress.append(row);
    row.scrollIntoView({ block: "nearest" });
    try {
      const reply = await uploadPack(pack, details);
      const { text, problems } = packResult(pack, reply);
      row.textContent = text;
      if (problems.length) {
        failures += 1;
        row.append(el("details", {}, el("summary", { text: `${countOf(problems.length, "file")} not added` }),
          el("ul", {}, ...problems.map((problem) => el("li", { class: "failed", text: problem })))));
      }
      replaced += (reply.replaced || []).length;
      if (reply.bundle) added.push(...reply.added.map((file) => file.id));
      else imported = text;
    } catch (error) {
      failures += 1;
      row.textContent = `${pack.name}: ${error.message}`;
      row.className = "failed";
    }
  }
  // Text first, so a PDF chosen together with its text copy finds it in the library.
  const isText = (file) => /\.(md|txt)$/i.test(file.name);
  const singles = shelf.chosen.filter((chosen) => !packs.includes(chosen)).sort((a, b) => isText(b) - isText(a));
  for (const file of singles) {
    const row = el("li", { text: `${file.name}: saving and reading...` });
    progress.append(row);
    row.scrollIntoView({ block: "nearest" });
    try {
      const entry = await uploadOne(file, details);
      if (entry.duplicate) {
        row.textContent = `${file.name}: already in your library, so skipped.`;
      } else if (entry.attached) {
        attached += 1;
        row.textContent = `${file.name}: kept as the original PDF of ${entry.name}.`;
      } else {
        added.push(entry.id);
        row.textContent = `${file.name}: added, ${entry.pages} ${entry.unit}${entry.pages === 1 ? "" : "s"}.${entry.replaced ? ` It replaced ${entry.replaced[0]}.` : ""}`;
        replaced += (entry.replaced || []).length;
      }
    } catch (error) {
      failures += 1;
      row.textContent = `${file.name}: ${error.message}`;
      row.className = "failed";
    }
  }
  $("library-submit").disabled = false;
  if (added.length) await libraryAct({ action: "library_index", files: added, sort: libraryDecided() });
  else await loadLibrary();
  shelf.chosen = [];
  showChosenFiles();
  if (!failures) $("library-dialog").close();
  const swapped = replaced ? ` ${countOf(replaced, "older file")} replaced.` : "";
  if (added.length) toast((libraryDecided() ? "Added under Unsorted. Claude will read them and file each one, and they're searchable already."
    : "Added. Claude will index them now, and they're searchable already.") + swapped);
  else if (imported) toast(imported);
  else if (attached) toast(`${countOf(attached, "original PDF")} added to the text ${attached === 1 ? "copy" : "copies"} you have.`);
  return undefined;
}

async function exportLibrary() {
  const count = shelf.shown.length;
  if (!count) return toast("There's nothing to export. Check your filters.");
  const noun = `${count} file${count === 1 ? "" : "s"}`;
  if (!confirm(`Export the ${noun} you're showing as one zip? It holds your actual files, so only share it with people who should have them.`)) return undefined;
  $("library-export").disabled = true;
  toast(`Packing ${noun}...`);
  try {
    const { export: name } = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "library_export", files: shelf.shown.map((file) => file.id) }) });
    const link = el("a", { href: `/export/${name}?${new URLSearchParams({ token: TOKEN })}`, download: "library-export.zip" });
    document.body.append(link);
    link.click();
    link.remove();
    toast(`Exported ${noun}.`);
  } catch (error) {
    toast(error.message);
  } finally {
    $("library-export").disabled = false;
  }
  return undefined;
}

async function startLibrary() {
  setupTheme();
  $("library-export").addEventListener("click", exportLibrary);
  $("library-index-all").addEventListener("click", indexAll);
  $("home-link").href = homeAddress();
  document.title = "Library";
  $("home-title").textContent = "Library";
  $("library-add").addEventListener("click", () => openLibraryDialog());
  $("library-cancel").addEventListener("click", () => $("library-dialog").close());
  $("library-form").addEventListener("submit", submitLibraryForm);
  $("library-decide").addEventListener("change", showLibraryDetails);
  $("library-code-on").addEventListener("change", showLibraryDetails);
  setupFilePicker("library-drop", "library-files", () => shelf.chosen, showChosenFiles, true);
  $("library-folder-pick").addEventListener("click", () => $("library-folder").click());
  $("library-folder").addEventListener("change", () => {
    const files = [...$("library-folder").files].map((file) => ({ path: file.webkitRelativePath || file.name, file }));
    $("library-folder").value = "";
    if (!files.length) return;
    addFiles(shelf.chosen, [folderOf(files[0].path.split("/")[0], files)]);
    showChosenFiles();
  });
  await loadLibrary();
  if (params.get("q")) {
    const search = $("main").querySelector("[data-search]");
    search.value = params.get("q");
    await runLibrarySearch(search.value.trim());
  }
}

async function startDoc() {
  setupTheme();
  $("home-link").href = homeAddress();
  $("doc-print").addEventListener("click", () => window.print());
  // A printout has no way to open these.
  window.addEventListener("beforeprint", () => {
    for (const solution of document.querySelectorAll(".doc-solution")) solution.open = true;
  });
  const doc = await api(`/api/doc?${new URLSearchParams({ id: DOC_ID })}`);
  setupReviseForm(doc);
  document.title = doc.title;
  $("home-title").textContent = doc.title;
  const facts = [KIND_NAMES[doc.kind], doc.subject, bookName(doc.textbook)].filter(Boolean);
  const cited = [];
  const keyOf = (source) => JSON.stringify([source.url || source.file_id, source.page, source.quote]);
  for (const block of doc.blocks) {
    for (const source of block.sources || []) {
      if (!cited.some((seen) => keyOf(seen) === keyOf(source))) cited.push(source);
    }
  }
  const numberOf = (source) => cited.findIndex((seen) => keyOf(seen) === keyOf(source)) + 1;
  const guide = doc.kind === "study_guide";
  const sheet = doc.kind === "equation_sheet";
  const nodes = doc.blocks.flatMap((block, index) => {
    // A sheet sets its math at text size, so integrals and fractions don't take two lines each.
    const node = docBlock(sheet && block.type === "equation" ? { ...block, latex: `\\textstyle ${block.latex}` } : block);
    const row = sourceRow(block, numberOf);
    // Every part of a guide can be asked about, so each gets its own wrapper.
    if (guide) return [el("div", { class: "doc-item asked", "data-block": index }, askButton(index), node, row, questionBox(index))];
    if (!row) return [node];
    // A heading stays a direct child, so it can span an equation sheet's columns.
    return block.type === "heading" ? [node, row] : [el("div", { class: "doc-item" }, node, row)];
  });
  if (guide) setupReference(doc, numberOf);
  $("main").replaceChildren(el("article", { class: `doc doc-${doc.kind}` },
    el("h1", { class: "doc-print-title", text: doc.title }),
    el("div", { class: "doc-meta" }, ...facts.map((fact) => el("span", { class: "chip", text: fact })),
      guide && el("button", { id: "doc-ask-jump", type: "button", text: "Ask a question", onclick: () => openQuestionBox(null) }),
      sheet && cited.length && sourcesToggle()),
    reviseBanner(doc.revising),
    !(doc.revising && doc.revising.state === "waiting") && outdatedNotice("doc", doc.id, doc.outdated),
    el("div", { class: "doc-body" }, ...nodes),
    guide && el("section", { class: "doc-ask-all" }, el("h2", { text: "Questions" }),
      el("p", { class: "muted", text: "Ask about anything in this guide, or press ? beside any part to ask about just that part." }),
      questionBox(null)),
    cited.length ? docSourceList(cited) : null,
    el("p", { class: "muted doc-source", text: docSourceNote(doc, cited.length > 0) })));
  if (sheet) setupSheetFit();
  if (guide) {
    docQuestions.list = (await api(`/api/doc_questions?${new URLSearchParams({ id: DOC_ID })}`)).questions;
    drawQuestions();
    const waiting = docQuestions.list.filter((entry) => entry.state === "pending");
    if (waiting.length) Promise.all(waiting.map((entry) => waitForAsk(entry.ask))).then(reloadQuestions);
  }
}

// An equation sheet is printed and used on paper, so its sources can be left off.
function sourcesToggle() {
  const box = el("input", { type: "checkbox", "data-show-sources": "true" });
  box.checked = recall("worksheet-sheet-sources") !== "no";
  const apply = () => {
    box.closest(".doc")?.classList.toggle("hide-sources", !box.checked);
    remember("worksheet-sheet-sources", box.checked ? "yes" : "no");
  };
  box.addEventListener("change", apply);
  queueMicrotask(apply);
  return el("label", { class: "sheet-sources-toggle" }, box, " Show sources");
}

// Nothing on an equation sheet scrolls: a wide equation or table is set smaller until it fits its column.
function fitSheet() {
  const nodes = [...document.querySelectorAll(".doc-equation_sheet :is(.doc-equation .math, .table-scroll)")];
  const lines = [...document.querySelectorAll(".doc-equation_sheet :is(.doc-body li, .doc-body > p, .doc-equation .name, .doc-equation .muted, .note-box)")];
  const over = (node) => node.scrollWidth > node.clientWidth + 1;
  for (const node of [...nodes, ...lines]) node.style.fontSize = "";
  for (const node of lines) fitLine(node);
  // Shrinking one part can rebalance the columns under another, so the whole sheet is checked again.
  for (let round = 0; round < 3 && nodes.some(over); round += 1) {
    for (const node of nodes) {
      // Wrapping text and KaTeX's fixed spacing don't shrink in proportion, so a few passes, each a little under, settle it.
      let scale = parseFloat(node.style.fontSize || "100") / 100;
      for (let pass = 0; pass < 8 && over(node); pass += 1) {
        scale *= 0.98 * node.clientWidth / node.scrollWidth;
        node.style.fontSize = `${Math.floor(scale * 1000) / 10}%`;
      }
    }
  }
}

// A line that would wrap by only a few words stays on one line, set smaller. Anything longer
// is a real paragraph and wraps as usual; its math still never breaks (style.css).
const SHORT_SPILL = 0.75;

function fitLine(node) {
  node.classList.add("one-line");
  const ratio = node.clientWidth / node.scrollWidth;
  if (ratio >= 1 || ratio < SHORT_SPILL) {
    node.classList.remove("one-line");
    return;
  }
  let scale = 1;
  for (let pass = 0; pass < 8 && node.scrollWidth > node.clientWidth + 1; pass += 1) {
    scale *= 0.98 * node.clientWidth / node.scrollWidth;
    node.style.fontSize = `${Math.floor(scale * 1000) / 10}%`;
  }
}

function setupSheetFit() {
  let queued = false;
  window.addEventListener("resize", () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; fitSheet(); });
  });
  // A printout is laid out at paper width, which differs from the window, so it's fitted at that width first.
  window.addEventListener("beforeprint", () => { document.documentElement.classList.add("printing"); fitSheet(); });
  window.addEventListener("afterprint", () => { document.documentElement.classList.remove("printing"); fitSheet(); });
  // KaTeX's fonts load as the math is drawn, and they change its width.
  document.fonts.addEventListener("loadingdone", fitSheet);
  document.fonts.ready.then(fitSheet);
  fitSheet();
}

// --- Requesting changes to a study guide or equation sheet --------------------

// doc: the page's document; chosen: files dropped on the form; files: the library; picked: library file ids ticked.
const revise = { doc: null, chosen: [], files: [], picked: new Set(), timer: null };
const REVISE_DROP_TEXT = "New references (optional): drop them here, or click to choose. They're added to your library too.";

function setupReviseForm(doc) {
  revise.doc = doc;
  const waiting = Boolean(doc.revising && doc.revising.state === "waiting");
  $("doc-revise").disabled = waiting;
  $("doc-revise").title = waiting ? "Claude is already making changes to this" : "Describe what to change, and Claude makes a new version";
  watchRevision(doc);
  if (revise.ready) return;
  revise.ready = true;
  $("doc-revise").addEventListener("click", openReviseForm);
  $("revise-cancel").addEventListener("click", () => $("revise-dialog").close());
  $("revise-form").addEventListener("submit", submitReviseForm);
  $("revise-library-filter").addEventListener("input", drawReviseLibrary);
  setupFilePicker("revise-drop", "revise-files", () => revise.chosen, showReviseFiles);
}

function reviseBanner(revising) {
  if (!revising) return null;
  const stopped = revising.state === "failed";
  return el("div", { class: `note-box doc-revising${stopped ? " stopped" : ""}`, "data-revising": revising.state },
    el("span", { text: stopped ? `The changes you asked for didn't finish: ${revising.reason}`
      : "Claude is making the changes you asked for. If it has a question, it'll ask in your terminal. This page reloads by itself when the new version is ready." }),
    stopped && el("button", { type: "button", text: "Try again", onclick: () => changeRevision("retry_request", revising.id) }),
    stopped && el("button", { type: "button", text: "Dismiss", onclick: () => changeRevision("dismiss_request", revising.id) }));
}

async function changeRevision(action, id) {
  try {
    await api("/api/action", { method: "POST", body: JSON.stringify({ action, id }) });
    location.reload();
  } catch (error) {
    toast(error.message);
  }
}

// While Claude works, the page checks now and then, and reloads once the new version is saved or the request stops.
function watchRevision(doc) {
  clearTimeout(revise.timer);
  if (!doc.revising || doc.revising.state !== "waiting") return;
  revise.timer = setTimeout(async () => {
    try {
      const now = await api(`/api/doc?${new URLSearchParams({ id: DOC_ID })}`);
      if (!now.revising || now.revising.state !== "waiting") location.reload();
      else watchRevision(now);
    } catch {
      watchRevision(doc);
    }
  }, POLL_MS);
}

async function openReviseForm() {
  revise.chosen = [];
  revise.picked.clear();
  $("revise-form").reset();
  $("revise-error").hidden = true;
  $("revise-progress").hidden = true;
  showReviseFiles();
  $("revise-dialog").showModal();
  $("revise-changes").focus();
  try { revise.files = (await api("/api/files")).files; } catch { revise.files = []; }
  drawReviseLibrary();
}

function showReviseFiles() {
  $("revise-drop-text").textContent = revise.chosen.length ? MORE_FILES_TEXT : REVISE_DROP_TEXT;
  drawChosenFiles("revise-chosen", revise.chosen, showReviseFiles);
}

// The library as a checklist, this page's own topic first.
function drawReviseLibrary() {
  const words = $("revise-library-filter").value.toLowerCase().split(/\s+/).filter(Boolean);
  const topic = topicKey(revise.doc.topic || revise.doc.subject || "");
  const own = (file) => (topicKey(file.class) === topic ? 1 : 0);
  const files = revise.files.filter((file) => words.every((word) => `${file.name} ${file.class}`.toLowerCase().includes(word)))
    .sort((a, b) => own(b) - own(a) || a.name.localeCompare(b.name, undefined, { numeric: true }));
  $("revise-library-box").hidden = !revise.files.length;
  $("revise-library-list").replaceChildren(...(files.length ? files.map((file) => el("label", {},
    el("input", { type: "checkbox", value: file.id, checked: revise.picked.has(file.id), "data-library-pick": file.id,
      onchange: (event) => { if (event.target.checked) revise.picked.add(file.id); else revise.picked.delete(file.id); } }),
    el("span", { text: file.name }), el("span", { class: "muted", text: file.class })))
    : [el("p", { class: "muted", text: "No files match." })]));
}

// New references go into the library under this page's topic, and their ids go with the request.
async function uploadReviseFiles() {
  if (!revise.chosen.length) return [];
  const doc = revise.doc;
  const details = { class_name: doc.topic || doc.subject || UNSORTED_TOPIC, subject: doc.area || "", doc_type: "Reference" };
  const progress = $("revise-progress");
  progress.hidden = false;
  progress.replaceChildren();
  const ids = [];
  for (const file of revise.chosen) {
    const row = el("li", { text: `${file.name}: saving and reading...` });
    progress.append(row);
    try {
      const entry = await uploadOne(file, details);
      ids.push(entry.id);
      row.textContent = `${file.name}: ${entry.duplicate ? "already in your library" : "added to your library"}.`;
    } catch (error) {
      row.textContent = `${file.name}: ${error.message}`;
      row.className = "failed";
      throw new Error(`${file.name} couldn't be added, so nothing was sent. ${error.message}`);
    }
  }
  return ids;
}

async function submitReviseForm(event) {
  event.preventDefault();
  $("revise-submit").disabled = true;
  $("revise-error").hidden = true;
  try {
    const changes = $("revise-changes").value.trim();
    if (!changes) throw new Error("Say what you'd like changed.");
    const files = await uploadReviseFiles();
    const doc = await api("/api/action", { method: "POST", body: JSON.stringify({
      action: "revise_doc", doc: DOC_ID, changes, files, library_files: [...revise.picked] }) });
    $("revise-dialog").close();
    $("main").querySelector(".doc-revising")?.remove();
    $("main").querySelector(".doc-meta").after(reviseBanner(doc.revising));
    setupReviseForm(doc);
    toast("Sent to Claude. This page reloads by itself when the new version is ready.");
  } catch (error) {
    $("revise-error").textContent = error.message;
    $("revise-error").hidden = false;
  } finally {
    $("revise-submit").disabled = false;
  }
}

// --- Questions on a study guide ----------------------------------------------

const docQuestions = { list: [], boxes: new Map() };

function askButton(block) {
  return el("button", {
    type: "button", class: "doc-ask-button", text: "?", title: "Ask a question about this part",
    "aria-label": "Ask a question about this part", onclick: () => openQuestionBox(block),
  });
}

// block is the index of a part of the guide, or null for the whole guide.
function questionBox(block) {
  const field = el("textarea", {
    rows: 2, placeholder: block === null ? "What would you like to ask about this guide?" : "What's unclear about this part?",
    "aria-label": "Your question",
  });
  const send = el("button", { type: "button", class: "primary", text: "Ask Claude" });
  send.addEventListener("click", () => askDoc(block, field, send));
  field.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) send.click();
  });
  const form = el("div", { class: "doc-q-form" }, field, el("div", { class: "doc-q-actions" }, send,
    block === null ? null : el("button", { type: "button", text: "Close", onclick: () => { box.hidden = true; } }),
    el("span", { class: "muted", text: `${MOD}+Enter sends` })));
  const box = el("div", { class: "doc-questions", hidden: block !== null }, el("div", { class: "doc-q-list" }), form);
  docQuestions.boxes.set(block, box);
  return box;
}

function openQuestionBox(block) {
  const box = docQuestions.boxes.get(block);
  box.hidden = false;
  box.scrollIntoView({ block: "nearest", behavior: "smooth" });
  box.querySelector("textarea").focus({ preventScroll: true });
}

function questionEntry(entry) {
  const answer = entry.state === "pending"
    ? el("p", { class: "muted doc-q-wait", text: "Claude is answering…" })
    : entry.state === "failed"
      ? el("p", { class: "feedback restate", text: entry.error })
      : el("div", { class: "doc-q-answer" },
        ...entry.answer.split(/\n\s*\n/).map((paragraph) => el("p", { html: richText(paragraph) })),
        el("span", { class: "chip warn", text: "Claude's answer, not checked against your sources" }));
  const remove = el("button", { type: "button", class: "doc-q-remove", text: "Remove" });
  remove.addEventListener("click", async () => {
    try {
      const reply = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "doc_question_delete", doc: DOC_ID, id: entry.id }) });
      docQuestions.list = reply.questions;
      drawQuestions();
    } catch (error) {
      toast(error.message);
    }
  });
  return el("div", { class: "doc-q", "data-state": entry.state },
    el("p", { class: "doc-q-asked" }, el("b", { text: "You asked: " }), el("span", { html: richText(entry.question) })),
    answer, entry.state === "pending" ? null : remove);
}

function drawQuestions() {
  for (const [block, box] of docQuestions.boxes) {
    const mine = docQuestions.list.filter((entry) => entry.block === block);
    box.querySelector(".doc-q-list").replaceChildren(...mine.map(questionEntry));
    if (mine.some((entry) => entry.state === "pending")) box.hidden = false;
    if (block === null) continue;
    const button = box.parentElement.querySelector(".doc-ask-button");
    button.textContent = mine.length ? `? ${mine.length}` : "?";
    button.classList.toggle("has-questions", mine.length > 0);
  }
}

async function reloadQuestions() {
  try {
    docQuestions.list = (await api(`/api/doc_questions?${new URLSearchParams({ id: DOC_ID })}`)).questions;
    drawQuestions();
  } catch (error) {
    toast(error.message);
  }
}

async function askDoc(block, field, button) {
  const question = field.value.trim();
  if (!question) {
    toast("Type your question first.");
    return;
  }
  button.disabled = true;
  try {
    const reply = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "doc_ask", doc: DOC_ID, block, question }) });
    field.value = "";
    docQuestions.list = reply.questions;
    drawQuestions();
    button.disabled = false;
    await waitForAsk(reply.ask);
    await reloadQuestions();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

// --- The help page -----------------------------------------------------------

// Help text is ours, so it may hold <code>. [[Label]] names something on screen.
function helpText(text) {
  return String(text).split(/(\$[^$]+\$)/g).map((piece) => {
    if (piece.length > 2 && piece.startsWith("$") && piece.endsWith("$")) return renderTex(piece.slice(1, -1));
    return piece.replace(/\[\[(.+?)\]\]/g, "<b>$1</b>");
  }).join("");
}

function helpSection(section) {
  return el("section", { class: "help-section", id: section.id, "data-help": section.id },
    el("h3", { html: helpText(section.title) }),
    el("p", { html: helpText(section.what) }),
    el("div", { class: "help-label", text: "Example" }),
    el("div", { class: "help-example", html: helpText(section.example) }),
    el("div", { class: "help-label", text: "How to use it well" }),
    el("ul", {}, ...section.how.map((tip) => el("li", { html: helpText(tip) }))));
}

function startHelp() {
  setupTheme();
  $("home-link").href = homeAddress();
  document.title = "Help";
  $("home-title").textContent = "Help";
  const jump = (id) => (event) => {
    event.preventDefault();
    document.getElementById(id).scrollIntoView();
  };
  $("main").replaceChildren(
    el("nav", { class: "help-contents", "aria-label": "Contents" }, el("h2", { text: "Contents" }),
      ...HELP_GROUPS.flatMap((group) => [el("h3", { text: group.title }),
        el("ul", {}, ...group.sections.map((section) => el("li", {},
          el("a", { href: `#${section.id}`, text: section.title, onclick: jump(section.id) }))))])),
    ...HELP_GROUPS.flatMap((group) => [el("h2", { class: "help-group", text: group.title }), ...group.sections.map(helpSection)]));
}

// Says once which optional programs this computer is missing, with the command that installs them here.
async function showSystemNotice() {
  let check;
  try { check = await api("/api/system"); } catch { return; }
  const missing = check.tools.filter((tool) => !tool.found);
  const key = `worksheet-system-${missing.map((tool) => tool.id).join(",")}`;
  if ((!missing.length && !check.notes.length) || recall(key) === "dismissed") return;
  const box = $("system-notice");
  box.replaceChildren(
    el("p", {}, el("strong", { text: `On ${check.system}: ` }),
      document.createTextNode(missing.length ? "a few optional programs are missing. Everything else works without them." : "")),
    ...missing.map((tool) => el("p", {}, document.createTextNode(`${tool.name}, for ${tool.for.toLowerCase()}: `),
      tool.install ? el("code", { text: tool.install }) : el("a", { href: tool.download, target: "_blank", rel: "noopener noreferrer", text: "download it" }))),
    ...check.notes.map((note) => el("p", { text: note })),
    el("p", {}, document.createTextNode("After installing, run /worksheet again."),
      el("button", { type: "button", text: "Hide", onclick: () => { remember(key, "dismissed"); box.hidden = true; } })));
  box.hidden = false;
}

// Installs a newer version if there is one. The running page stays on this version until Claude Code restarts.
async function updatePlugin() {
  const button = $("update-plugin");
  button.disabled = true;
  button.textContent = "Checking...";
  try {
    const result = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "update_plugin" }) });
    if (result.status === "latest") {
      toast(`You're on the latest version (${result.current}).`);
      return;
    }
    const box = $("system-notice");
    const lines = result.status === "updated"
      ? [el("p", {}, el("strong", { text: `Updated from ${result.current} to ${result.latest}. ` }),
        document.createTextNode("Restart Claude Code, then run /worksheet, to see what's new."))]
      : [el("p", { text: result.message }), el("p", { text: "In a terminal, run:" }), ...result.commands.map((command) => el("p", {}, el("code", { text: command })))];
    box.replaceChildren(...lines, el("p", {}, el("button", { type: "button", text: "Hide", onclick: () => { box.hidden = true; } })));
    box.hidden = false;
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Update";
  }
}

// The test space has a key of its own, so every link and request made with it stays there.
async function showSpace() {
  const space = await api("/api/space");
  const other = `?${new URLSearchParams({ token: space.token })}`;
  $("open-test").hidden = space.test || !space.token;
  $("open-test").href = other;
  $("test-banner").hidden = !space.test;
  if (!space.test) return;
  $("leave-test").href = other;
  $("test-topic").replaceChildren(el("option", { value: "", text: "Copy a topic from my library" }),
    ...space.topics.map((topic) => el("option", { value: topic.name, text: `${topic.name} (${countOf(topic.files, "file")})` })));
  $("test-topic").addEventListener("change", async (event) => {
    const topic = event.target.value;
    if (!topic) return;
    event.target.disabled = true;
    try {
      const { copied } = await act({ action: "test_copy", topic });
      toast(copied ? `Copied ${countOf(copied, "file")} on ${topic} here. The originals didn't change.` : `Everything on ${topic} is here already.`);
      if (copied && LIBRARY_PAGE) await loadLibrary();
    } catch (error) {
      toast(error.message);
    }
    event.target.value = "";
    event.target.disabled = false;
  });
  $("test-empty").addEventListener("click", async () => {
    if (!confirm("Delete everything in the test space? Your real library, worksheets and statistics aren't touched.")) return;
    try {
      await act({ action: "test_empty" });
      location.assign(homeAddress());
    } catch (error) {
      toast(error.message);
    }
  });
}

async function start() {
  sayUpdated();
  showSpace().catch((error) => toast(error.message));
  $("update-plugin").addEventListener("click", updatePlugin);
  if (!HELP_PAGE && !DOC_ID && !state.setId) showSystemNotice();
  try {
    if (DOC_ID || COURSE_ID || state.setId) await loadOriginals();
    if (HELP_PAGE) {
      startHelp();
      return;
    }
    if (STATISTICS_PAGE) {
      await startStatistics();
      return;
    }
    if (LIBRARY_PAGE) {
      await startLibrary();
      return;
    }
    if (COURSE_ID || COURSES_PAGE) {
      setupHome();
      await (COURSE_ID ? loadCourse() : loadCourses());
      return;
    }
    if (DOC_ID) {
      await startDoc();
      return;
    }
    if (!state.setId) {
      setupHome();
      await loadHome();
      showDue().catch((error) => toast(error.message));
      return;
    }
    setupControls();
    const { sets } = await api("/api/sets");
    if (!sets.some((s) => s.id === state.setId)) {
      location.replace(homeAddress());
      return;
    }
    // A question missed on the statistics page opens at its problem.
    await refresh(params.get("problem"));
    pollExamPending();
    fillRepertoire();
  } catch (error) {
    $("main").replaceChildren(el("div", { class: "feedback restate", text: error.message }));
    window.reportClientError(`${error.message} | ${error.stack || ""}`);
  }
}

start();
