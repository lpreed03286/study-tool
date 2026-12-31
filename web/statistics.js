"use strict";

// The Statistics page: every class, then one class, then one topic in it. The numbers come from
// server/stats.py. This loads before app.js and uses its helpers once the page starts.

const statsAt = new URLSearchParams(location.search);
const LEVEL_WORDS = { strong: "Strong", steady: "Getting there", weak: "Needs work", few: "Not enough yet" };
const STEPS_SHOWN = 6;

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
  $("practice-title").innerHTML = `Practice: ${richText(plan.title)}`;
  $("practice-about").replaceChildren(
    el("p", { text: "It goes over:" }), el("ul", {}, ...plan.targets.map((row) => el("li", { html: `${richText(row.name)} <span class="muted">${row.right} of ${row.total} right</span>` }))),
    !quiz && !place.step && el("p", { class: "muted", text: `Steps you slip on: ${plan.steps.join(", ")}` }) || "");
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
    statsTile("Last studied", summary.last ? shortDate(summary.last) : "No date yet", summary.last ? "Your latest answer here" : "Dates start with your next answer"));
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
    body.push(statsTiles(view), statsWeeks(view), el("h2", { text: "Classes and topics" }), ...view.groups.map((row) => classCard(row, view.kind)));
  } else {
    const inside = view.level === "class" ? "Topics" : "Kinds of problem";
    body.push(statsTiles(view),
      el("div", { class: "stats-pair" },
        el("div", { id: "stats-next" }, statsCard("Study next", ...list(view.next, `Nothing stands out. A weak spot shows here after ${view.enough} answers.`))),
        el("div", { id: "stats-strengths" }, statsCard("Strengths", ...list(view.strengths, `Nothing yet. A strength shows here after ${view.enough} answers.`)))),
      statsWeeks(view),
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
  $("practice-cancel").addEventListener("click", () => $("practice-dialog").close());
  await loadStatistics();
}
