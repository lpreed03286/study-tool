"use strict";

// The Statistics page: every class, then one class, then one topic in it. The numbers come from
// server/stats.py. This loads before app.js and uses its helpers once the page starts.

const statsAt = new URLSearchParams(location.search);
const LEVEL_WORDS = { strong: "Strong", steady: "Getting there", weak: "Needs work", few: "Not enough yet" };
const EXAM_WORDS = { ready: "Ready", refresh: "Strong, but needs a refresh", steady: "Getting there", weak: "Needs work", few: "Not enough yet", untried: "Not tried yet" };
const STEPS_SHOWN = 6;
const DUE_SHOWN = 5;

function statisticsAddress(place = {}) {
  const query = new URLSearchParams({ token: TOKEN, statistics: "1" });
  for (const key of ["class", "part", "kind"]) if (place[key]) query.set(key, place[key]);
  return `?${query}`;
}

const answersWord = (count) => `${count} answer${count === 1 ? "" : "s"}`;
const percentText = (score) => (score.total ? `${score.percent}%` : "None yet");

function statsMeter(score) {
  return el("div", { class: `stats-meter ${score.level}`, "aria-hidden": "true" }, el("span", { style: `width:${score.percent}%` }));
}

const statsPlace = () => ({ class: statsAt.get("class") || "", topic: statsAt.get("part") || "", kind: statsAt.get("kind") || "" });

function practiceButton(place, text = "Practice", what = "") {
  return el("button", { type: "button", class: "stats-practice", text, "aria-label": what && `Practice ${what}`,
    onclick: () => openPractice({ ...statsPlace(), ...place }).catch((error) => toast(error.message)) });
}

async function openPractice(place) {
  const plan = await api(`/api/practice?${new URLSearchParams(place)}`);
  const quiz = plan.kind === "quiz";
  $("practice-title").innerHTML = `${plan.mock ? "Practice exam" : plan.review ? "Review" : "Practice"}: ${richText(plan.title)}`;
  $("practice-why").textContent = plan.mock ? "Claude makes a set with every topic on this exam. Turn on Exam mode when you open it, for a time limit and no hints. It uses your Claude usage."
    : plan.exam ? "Claude makes new questions on the topics you aren't ready for. It uses your Claude usage."
    : plan.review ? "Claude makes a few new questions on what you studied before, so it sticks. It uses your Claude usage."
    : "Claude makes new questions aimed at what you missed. It uses your Claude usage.";
  $("practice-about").replaceChildren(
    el("p", { text: "It goes over:" }), el("ul", {}, ...plan.targets.map((row) => el("li", { html: `${richText(row.name)} <span class="muted">${row.tried ? `${row.right} of ${row.total} right` : "not tried yet"}</span>` }))),
    !quiz && !place.step && plan.steps.length && el("p", { class: "muted", text: `Steps you slip on: ${plan.steps.join(", ")}` }) || "");
  $("practice-count-name").textContent = quiz ? "How many questions" : "How many problems";
  $("practice-count").max = plan.most;
  $("practice-count").value = plan.count;
  $("practice-error").hidden = true;
  $("practice-form").onsubmit = async (event) => {
    event.preventDefault();
    $("practice-submit").disabled = true;
    try {
      await api("/api/action", { method: "POST", body: JSON.stringify({ action: "practice", ...place, count: $("practice-count").value }) });
      location.href = homeAddress();  // The dashboard shows it being made, then opens it.
    } catch (error) {
      $("practice-error").textContent = error.message;
      $("practice-error").hidden = false;
    } finally {
      $("practice-submit").disabled = false;
    }
  };
  $("practice-dialog").showModal();
}

// `by` names what a Practice button on the row picks, for rows that aren't links.
function statsRow(row, href, more = "", by = "") {
  const name = el("div", {}, el("div", { class: "name", html: richText(row.name) }),
    el("span", { class: `stats-level ${row.level}`, text: LEVEL_WORDS[row.level] }),
    more && el("span", { class: "stats-level", text: ` · ${more}` }));
  return el(href ? "a" : "div", { class: `stats-row${by ? " with-practice" : ""}`, href, "data-key": row.key }, name, statsMeter(row),
    el("div", { class: "count", text: `${row.right} of ${row.total} · ${row.percent}%` }),
    by && row.right < row.total && practiceButton({ [by]: row.key }, "Practice", row.name));
}

function statsCard(title, ...inside) {
  return el("section", { class: "stats-card" }, el("h3", { text: title }), ...inside);
}

function statsTile(title, value, note) {
  return el("section", { class: "stats-card" }, el("div", { class: "muted", text: title }), el("div", { class: "stats-value", text: value }),
    el("div", { class: "muted", text: note }));
}

const weekName = (start) => new Date(`${start}T12:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });

function statsWeeks(view) {
  if (!view.weeks.length) {
    return statsCard("Progress over time", el("p", { class: "muted", text: "This fills in as you answer questions. Dates are saved with each answer from now on, and weren't before." }));
  }
  const most = Math.max(...view.weeks.map((week) => week.total));
  const bar = (week) => {
    const tip = `Week of ${weekName(week.start)}: ${week.right} of ${week.total} right`;
    const part = (kind, count) => count && el("div", { class: kind, style: `height:${(100 * count) / most}%` });
    return el("div", { class: "stats-week", "data-tip": tip, "aria-label": tip, role: "img", tabindex: "0" },
      part("rest", week.total - week.right), part("right", week.right));
  };
  const rows = view.weeks.map((week) => el("tr", {}, el("td", { text: weekName(week.start) }), el("td", { text: week.right }), el("td", { text: week.total })));
  return statsCard("Progress over time",
    el("div", { class: "stats-legend" }, el("span", {}, el("i", { class: "right" }), document.createTextNode("Right on the first try")),
      el("span", {}, el("i", { class: "rest" }), document.createTextNode("Not on the first try"))),
    el("div", { class: "stats-weeks", "data-max": most }, ...view.weeks.map(bar)),
    el("div", { class: "stats-week-names" }, ...view.weeks.map((week) => el("span", { text: weekName(week.start) }))),
    el("details", {}, el("summary", { text: "Show as a table" }),
      el("table", {}, el("tr", {}, el("th", { text: "Week of" }), el("th", { text: "Right" }), el("th", { text: "Answers" })), ...rows)),
    view.undated && el("p", { class: "muted", text: `${answersWord(view.undated)} from before dates were saved ${view.undated === 1 ? "isn't" : "aren't"} in this chart.` }));
}

function statsTiles(view) {
  const { summary, recent } = view;
  return el("div", { class: "stats-tiles" },
    statsTile("Right on the first try", percentText(summary), summary.total ? `${summary.right} of ${answersWord(summary.total)}` : "No answers"),
    statsTile("Last 7 days", answersWord(recent.total), recent.total ? `${recent.percent}% right on the first try` : "Nothing dated this week"),
    statsTile("Last studied", summary.last ? shortDate(summary.last) : "No date yet", reviewNote(view)));
}

function reviewNote(view) {
  const due = view.reviews.filter((row) => row.due).length;
  if (view.level !== "topic") return due ? `${due} topic${due === 1 ? "" : "s"} due for review` : "Nothing due for review";
  const [row] = view.reviews;
  if (!row) return "";
  return row.off ? "Reviews are off" : row.due ? "Due for review" : `Next review ${weekName(row.on)}`;
}

const inDays = (days) => (days === 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`);

function examWhen(exam) {
  if (exam.days === null) return "No date set";
  if (exam.days < 0) return `Was ${weekName(exam.date)}`;
  return `${weekName(exam.date)}, ${inDays(exam.days)}`;
}

function examRow(row, exam) {
  const href = row.total ? statisticsAddress({ class: exam.class, part: row.key }) : null;
  const level = { ready: "strong", refresh: "strong", weak: "weak" }[row.state] || "";
  return el("div", { class: "stats-row with-practice", "data-key": row.key, "data-state": row.state },
    el("div", {}, el(href ? "a" : "span", { class: "name", href, html: richText(row.name) }), el("div", { class: `stats-level ${level}`, text: EXAM_WORDS[row.state] })),
    statsMeter(row), el("div", { class: "count", text: row.total ? `${row.right} of ${row.total} · ${row.percent}%` : "" }),
    row.state !== "ready" && practiceButton({ class: exam.class, topic: row.key, kind: "", exam: exam.id }, "Practice", row.name));
}

function examBlock(exam, view) {
  const later = exam.rows.slice(DUE_SHOWN);
  const ready = exam.rows.length && exam.ready === exam.rows.length;
  return el("div", { class: "exam-block", "data-exam": exam.id },
    el("div", { class: "exam-name" }, el("strong", { text: exam.name }), el("span", { class: "muted", text: `${examWhen(exam)} · ${exam.ready} of ${exam.rows.length} topics ready` })),
    ...exam.rows.slice(0, DUE_SHOWN).map((row) => examRow(row, exam)),
    later.length && el("details", {}, el("summary", { text: `${later.length} more` }), ...later.map((row) => examRow(row, exam))),
    el("div", { class: "stats-actions" },
      exam.rows.length && !ready && practiceButton({ topic: "", kind: "", exam: exam.id }, "Practice what's not ready"),
      exam.rows.length && practiceButton({ topic: "", kind: "", exam: exam.id, mock: "1" }, "Make a practice exam"),
      el("button", { type: "button", class: "stats-reviews", text: "Change exam", onclick: () => openExam(view, exam) })));
}

function readinessCard(view) {
  if (view.level === "all") {
    const ahead = view.exams.filter((exam) => exam.days === null || exam.days >= 0);
    return ahead.length ? el("div", { id: "stats-exams" }, statsCard("Exam readiness", ...ahead.map((exam) =>
      el("a", { class: "stats-miss", href: statisticsAddress({ class: exam.class }) }, el("div", { class: "name", text: exam.name }),
        el("div", { class: "muted", text: `${exam.class_name} · ${examWhen(exam)} · ${exam.ready} of ${exam.rows.length} topics ready` }))))) : null;
  }
  if (view.level !== "class") return null;
  return el("div", { id: "stats-exams" }, statsCard("Exam readiness",
    !view.exams.length && el("p", { class: "muted", text: "Add an exam to see which of its topics you're ready for, and practice the rest." }),
    view.exams.length && el("p", { class: "muted", text: "Ready means 75% or more of your latest 20 answers were right on the first try, and it isn't due for review." }),
    ...view.exams.map((exam) => examBlock(exam, view)),
    el("div", { class: "stats-actions" }, el("button", { type: "button", class: "stats-reviews", text: "Add an exam", onclick: () => openExam(view) }))));
}

function openExam(view, exam = null) {
  const act = (body) => api("/api/action", { method: "POST", body: JSON.stringify(body) });
  const done = async (work) => {
    try {
      await work();
      $("study-exam-dialog").close();
      await loadStatistics();
    } catch (error) {
      $("study-exam-error").textContent = error.message;
      $("study-exam-error").hidden = false;
    }
  };
  $("study-exam-title").textContent = exam ? "Change exam" : "Add an exam";
  $("study-exam-name").value = exam ? exam.name : "";
  $("study-exam-date").value = exam ? exam.date : "";
  $("study-exam-error").hidden = true;
  $("study-exam-delete").hidden = !exam;
  $("study-exam-topics").replaceChildren(...view.exam_topics.map((topic) => el("label", { class: "check" },
    el("input", { type: "checkbox", value: topic.key, checked: !exam || exam.topics.includes(topic.key) }), document.createTextNode(` ${topic.name}`))));
  $("study-exam-all").onclick = () => {
    const boxes = [...$("study-exam-topics").querySelectorAll("input")];
    const on = !boxes.every((box) => box.checked);
    for (const box of boxes) box.checked = on;
  };
  $("study-exam-delete").onclick = () => done(() => act({ action: "delete_exam", id: exam.id }));
  $("study-exam-form").onsubmit = (event) => {
    event.preventDefault();
    done(() => act({ action: "save_exam", class: statsPlace().class, id: exam ? exam.id : "", name: $("study-exam-name").value, date: $("study-exam-date").value,
      topics: [...$("study-exam-topics").querySelectorAll("input:checked")].map((box) => box.value) }));
  };
  $("study-exam-dialog").showModal();
}

async function setReviews(place, on) {
  await api("/api/action", { method: "POST", body: JSON.stringify({ action: "set_reviews", ...place, on }) });
  await loadStatistics();
}

function dueRow(row, view) {
  const when = row.on ? `was due ${weekName(row.on)}` : "studied before dates were saved";
  return el("div", { class: "stats-row with-practice", "data-key": row.key },
    el("div", {}, el("a", { class: "name", href: statisticsAddress({ class: row.class_key, part: row.key }), html: richText(row.name) }),
      el("div", { class: "stats-level", text: [view.level === "all" && row.class_name, when].filter(Boolean).join(" · ") })),
    statsMeter(row), el("div", { class: "count", text: `${row.right} of ${row.total} · ${row.percent}%` }),
    practiceButton({ class: row.class_key, topic: row.key, kind: "", review: "1" }, "Review", row.name));
}

// What's due, what's next, and a way to stop, on every level.
function reviewCard(view) {
  const due = view.reviews.filter((row) => row.due);
  const later = view.reviews.filter((row) => !row.due && !row.off);
  const place = statsPlace();
  const mine = { class: place.class, topic: place.topic };
  const act = (text, on) => el("button", { type: "button", class: "stats-reviews", text, onclick: () => setReviews(mine, on).catch((error) => toast(error.message)) });
  const card = (...inside) => el("div", { id: "stats-due" }, statsCard("Due for review", ...inside));
  if (!view.reviews.length) return null;
  if (view.level !== "all" && view.reviews.every((row) => row.off)) {
    const byClass = view.level === "topic" && view.reviews[0].off === "class";
    return card(el("p", { class: "muted", text: byClass ? `Reviews are off for all of ${view.class_name}. Turn them on from its page.` : "Reviews are off here, so nothing comes back." }),
      !byClass && act("Turn reviews on", true));
  }
  const next = later[0] && `Next: ${later[0].name} on ${weekName(later[0].on)}.`;
  const rest = due.slice(DUE_SHOWN);
  return card(
    el("p", { class: "muted", text: due.length ? "Going over something again after a few days, then weeks, makes it stick. Weakest first." : `Nothing is due. ${next || ""}` }),
    ...due.slice(0, DUE_SHOWN).map((row) => dueRow(row, view)),
    rest.length && el("details", {}, el("summary", { text: `${rest.length} more` }), ...rest.map((row) => dueRow(row, view))),
    view.level !== "all" && el("div", { class: "stats-actions" },
      view.level === "class" && due.length > 1 && practiceButton({ topic: "", kind: "", review: "1" }, "Review a mix"),
      act("Stop reviews here", false)));
}

function classCard(row, kind) {
  const names = (rows) => rows.map((r) => r.name).join(", ");
  return el("a", { class: "stats-card stats-class", href: statisticsAddress({ class: row.key, kind }), "data-key": row.key },
    statsRow(row, null, `${row.topics} topic${row.topics === 1 ? "" : "s"}${row.last ? `, last studied ${shortDate(row.last)}` : ""}`),
    row.next.length && el("div", { class: "muted", text: `Study next: ${names(row.next)}` }),
    row.strengths.length && el("div", { class: "muted", text: `Strengths: ${names(row.strengths)}` }));
}

function statsSteps(view) {
  const judged = view.steps.filter((row) => row.level !== "few");
  const rest = view.steps.filter((row) => !judged.slice(0, STEPS_SHOWN).includes(row));
  if (!view.steps.length) return null;
  return statsCard("Where you slip", el("p", { class: "muted", text: "Each step of a solution, or kind of question, weakest first." }),
    ...judged.slice(0, STEPS_SHOWN).map((row) => statsRow(row, null, "", "step")),
    rest.length && el("details", {}, el("summary", { text: judged.length ? `The other ${rest.length}` : `All ${rest.length}, with few answers each` }), ...rest.map((row) => statsRow(row, null, "", "step"))));
}

function statsMiss(miss) {
  const theirs = miss.theirs.math ? `You wrote ${renderTex(miss.theirs.math)}` : miss.theirs.text ? `You wrote: ${richText(miss.theirs.text)}` : "";
  const facts = [miss.set_title, miss.kind === "exam" && "exam", miss.at && shortDate(miss.at), miss.fixed && "right in the end"].filter(Boolean).join(" · ");
  const query = new URLSearchParams({ token: TOKEN, set: miss.set, problem: miss.problem });
  return el("a", { class: "stats-miss", href: `?${query}` }, el("div", { class: "name", html: richText(miss.label) }),
    !miss.statement.startsWith("\\text{") && el("div", { html: renderTex(miss.statement) }),
    theirs && el("div", { html: theirs }), el("div", { class: "muted", text: facts }));
}

function renderStatistics(view) {
  const place = { class: statsAt.get("class") || "", part: statsAt.get("part") || "", kind: view.kind };
  const title = view.topic_name || view.class_name || "All your topics";
  const crumbs = view.level !== "all" && el("nav", { class: "stats-crumbs", "aria-label": "Where you are" },
    el("a", { href: statisticsAddress({ kind: place.kind }), text: "All your topics" }),
    view.level === "topic" && document.createTextNode("›"),
    view.level === "topic" && el("a", { href: statisticsAddress({ class: place.class, kind: place.kind }), text: view.class_name || "Class" }));
  const pick = el("select", { id: "stats-kind" }, el("option", { value: "", text: "Everything" }),
    ...view.kinds.map((kind) => el("option", { value: kind.id, text: kind.name })));
  pick.value = view.kind;
  pick.addEventListener("change", () => {
    if (pick.value) statsAt.set("kind", pick.value); else statsAt.delete("kind");
    statsAt.delete("token");
    history.replaceState(null, "", `${location.pathname}?${statsAt}`);
    loadStatistics().catch((error) => toast(error.message));
  });
  const canPractice = view.level !== "all" && view.missed_total;
  const head = el("div", { class: "stats-head" }, el("div", {}, crumbs, el("h2", { html: richText(title) })),
    el("div", { class: "stats-actions" }, (view.kinds.length > 1 || view.kind) && el("label", {}, document.createTextNode("Show"), pick),
      canPractice && practiceButton({}, view.level === "class" ? "Practice weak spots" : "Practice this")));
  if (canPractice) head.querySelector(".stats-practice").classList.add("primary");

  const empty = !view.summary.total && el("p", { class: "muted", text: "No answers here yet. Answer a question in a worksheet, quiz or course and it shows up." });
  const list = (rows, none) => (rows.length ? rows.map((row) => statsRow(row, view.level === "class" && statisticsAddress({ ...place, part: row.key }), "", view.level === "topic" && row.level === "weak" && "sort")) : [el("p", { class: "muted", text: none })]);
  const body = [];
  if (empty) body.push(empty);
  else if (view.level === "all") {
    body.push(statsTiles(view), readinessCard(view), reviewCard(view), statsWeeks(view), el("h2", { text: "Classes and topics" }), ...view.groups.map((row) => classCard(row, view.kind)));
  } else {
    const inside = view.level === "class" ? "Topics" : "Kinds of problem";
    body.push(statsTiles(view),
      el("div", { class: "stats-pair" },
        el("div", { id: "stats-next" }, statsCard("Study next", ...list(view.next, `Nothing stands out. A weak spot shows here after ${view.enough} answers.`))),
        el("div", { id: "stats-strengths" }, statsCard("Strengths", ...list(view.strengths, `Nothing yet. A strength shows here after ${view.enough} answers.`)))),
      readinessCard(view), reviewCard(view), statsWeeks(view),
      el("div", { id: "stats-groups" }, statsCard(inside, ...view.groups.map((row) => statsRow(row, view.level === "class" && statisticsAddress({ ...place, part: row.key }),
        (row.sections || []).length ? `section ${row.sections.join(", ")}` : "", view.level === "topic" && "sort")))),
      statsSteps(view));
    if (view.missed.length) {
      body.push(statsCard("Missed on the first try",
        view.missed_total > view.missed.length && el("p", { class: "muted", text: `Showing ${view.missed.length} of ${view.missed_total}. Click one to open its problem.` }),
        ...view.missed.map(statsMiss)));
    }
  }
  $("main").replaceChildren(el("div", { class: "statistics" }, head, ...body.filter(Boolean)));
}

async function loadStatistics() {
  const query = new URLSearchParams();
  for (const [name, key] of [["class", "class"], ["topic", "part"], ["kind", "kind"]]) if (statsAt.get(key)) query.set(name, statsAt.get(key));
  renderStatistics(await api(`/api/statistics?${query}`));
}

async function startStatistics() {
  setupTheme();
  document.title = "Statistics";
  $("home-title").textContent = "Statistics";
  $("study-exam-cancel").addEventListener("click", () => $("study-exam-dialog").close());
  $("practice-cancel").addEventListener("click", () => $("practice-dialog").close());
  await loadStatistics();
}
