import { exampleFor, readState, saveState, score, storageKey, testFor } from "./assessment.mjs";
import { mountProfile } from "./profile.mjs";

const descriptions = {
  openness: "Openness describes how you respond to unfamiliar ideas, art and experiences. You might enjoy experimenting, prefer familiar routines, or move between the two depending on the situation.",
  conscientiousness: "Conscientiousness describes how you plan, organize and follow through. Some people like a clear plan before they start. Others prefer to adapt as they go.",
  extraversion: "Extraversion describes how much you seek out social activity and stimulation. A busy gathering can be energizing for some people, while others recharge in quieter settings.",
  agreeableness: "Agreeableness describes how you respond to other people’s needs and perspectives. You might look for common ground quickly or feel more comfortable challenging an idea.",
  neuroticism: "Neuroticism describes how easily you experience feelings like worry or frustration. Some people react strongly to setbacks, while others stay relatively calm under stress."
};

const dialog = document.querySelector("dialog");
const panel = document.querySelector("#panel");
const navigation = document.querySelector("#navigation");
const toggle = document.querySelector("#toggle");
const icon = id => `<svg aria-hidden="true" class="icon"><use href="#${id}"/></svg>`;
const art = id => `<span class="art ${id}"></span>`;
const date = time => new Date(time).toLocaleString("en", { dateStyle: "medium", timeStyle: "medium" });

let catalog;
let state;
let answering = false;
let selectedResult;
let pendingAnswer;

function markSection() {
  const section = location.hash || "#top";
  for (const link of navigation.querySelectorAll("a")) {
    if (link.hash === section) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}

window.addEventListener("hashchange", markSection);
markSection();

function menu(open) {
  navigation.classList.toggle("open", open);
  toggle.setAttribute("aria-expanded", String(open));
  toggle.querySelector("use").setAttribute("href", open ? "#close" : "#menu");
  if (open) navigation.querySelector("a").focus();
}

function updateStart() {
  const current = state.active && testFor(catalog.tests, state.active);
  document.querySelector('[data-action="social"] span').textContent =
    current?.profile === "interpersonal" ? "Resume style test" : "Take the style test";
  for (const label of document.querySelectorAll('[data-action="start"] span')) {
    label.textContent = state.active ? "Resume test" : "Start the test";
  }
}

function startButton() {
  return `<button class="primary pill" data-action="start"><span>${state.active ? "Resume test" : "Start the test"}</span>${icon("arrow")}</button>`;
}

function render(title, body, kind = "", before = "") {
  answering = kind === "question";
  panel.className = kind;
  panel.innerHTML = `${before}<h2 id="panel-title" tabindex="-1">${title}</h2>${body}`;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  panel.querySelector("h2").focus({ preventScroll: true });
}

function traitInfo(id) {
  const { name, prompt } = catalog.traits.find(trait => trait.id === id);
  render(name, `
    <p>${descriptions[id]}</p>
    <div class="reflection"><h3>For reflection</h3>${prompt}</div>
    ${startButton()}`, "trait-info", art(id));
}

function privacy() {
  render("Your privacy", `
    <p>This page calculates your scores on this device. It sends no answers, results or analytics to the server or to Telegram.</p>
    <p>After you agree, your answers and results are saved in this browser. Anyone using the same browser profile can see them. Private browsing or clearing site data can erase them.</p>
    <p>After 30 days without activity, an unfinished test is removed on your next visit. Completed results remain until you delete them or clear site data. Downloaded files stay on your device.</p>
    <p>The Telegram bot has separate storage and privacy settings. Use /privacy in your chat to review them.</p>
    <button class="outline pill" data-action="history">${icon("history")} My results</button>`);
}

function chooseTest(profile = "big-five") {
  if (state.active) {
    const current = testFor(catalog.tests, state.active);
    if (!current) return unavailable(state.active);
    if (profile === "interpersonal" && current.profile !== profile) return historyView(true);
    return question();
  }

  render("Choose your test", `
    ${state.expired ? '<p class="notice">Your previous test expired after 30 days of inactivity.</p>' : ""}
    <form>
      <div class="profile-switch" role="group" aria-label="What would you like to explore?">
        <button type="button" data-profile="big-five">Big Five</button>
        <button type="button" data-profile="interpersonal">Social style</button>
      </div>
      <div class="options"></div>
      <label class="consent">
        <input type="checkbox" required>
        <span>I’m 13 or older and agree to save my answers and results in this browser.</span>
      </label>
      <p class="note">${icon("lock")} ${state.temporary ? "Storage is unavailable. Your work will only last until you leave this page." : "Anyone using this browser profile can see your results."}</p>
      <button type="submit" class="pill primary">Begin test ${icon("arrow")}</button>
    </form>`, "chooser");

  const form = panel.querySelector("form");
  const choices = form.querySelector(".options");
  const switches = form.querySelectorAll("[data-profile]");
  let selectedBigFive = "ipip-50";

  function switchProfile(next) {
    const current = form.querySelector("input[name=test]:checked");
    if (current) selectedBigFive = current.value;
    profile = next;
    switches.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.profile === profile)));
    const tests = catalog.tests.filter(test => test.profile === profile);
    if (profile === "interpersonal") {
      const [style] = tests;
      choices.innerHTML = `
        <div class="style-intro">
          <h3>${style.title}</h3>
          <p class="length">${style.items.length} questions · ${style.duration.replace("-", "–")}</p>
          <p>${style.description}</p>
          <p>Rate how accurately each statement describes you. You’ll get a circular profile with an example for each score.</p>
        </div>`;
      return;
    }
    choices.innerHTML = `<fieldset aria-label="Big Five test length">${tests.map(test => `
      <label class="option">
        <input type="radio" name="test" value="${test.id}" ${test.id === selectedBigFive ? "checked" : ""}>
        <span>
          <strong>${test.name}${test.id === "ipip-50" ? ' <small>Recommended</small>' : ""}</strong>
          <span class="length">${test.items.length} questions · ${test.duration.replace("-", "–")}</span>
          <span class="description">${test.description}</span>
        </span>
      </label>`).join("")}</fieldset>`;
  }

  switches.forEach(button => button.addEventListener("click", () => switchProfile(button.dataset.profile)));
  switchProfile(profile);
  form.addEventListener("submit", event => {
    event.preventDefault();
    const { id, version } = catalog.tests.find(test =>
      test.profile === profile && (profile === "interpersonal" || test.id === form.elements.test.value));
    state.active = { id, version, index: 0, answers: [], updated: Date.now() };
    state.expired = false;
    saveState(state);
    updateStart();
    question();
  });
}

function question() {
  const { index, answers } = state.active;
  const test = testFor(catalog.tests, state.active);
  const step = `Question ${index + 1} of ${test.items.length}`;
  const choices = test.scale.map((label, i) => `
    <button data-answer="${i + 1}" aria-pressed="${answers[index] === i + 1}">
      <span>${i + 1}</span>${label}
    </button>`).join("");

  render(`<span class="sr-only">${step}. </span>${test.items[index].text}`, `
    <p>${test.prompt}</p>
    <div class="ratings" role="group" aria-labelledby="panel-title">${choices}</div>
    <div class="question-nav">
      <button class="text-button back" data-action="back" ${index === 0 ? "disabled" : ""}>${icon("arrow")} Back</button>
      <button class="text-button" data-action="pause">${state.temporary ? "Pause" : "Save & exit"}</button>
    </div>
    ${state.temporary ? '<p class="notice">Storage is unavailable. Keep this page open to continue later.</p>' : ""}`,
    "question", `<div class="step"><span>${test.name}</span>${step}</div>
    <progress aria-label="Questions answered" value="${answers.length}" max="${test.items.length}"></progress>`);
}

function rate(value) {
  if (pendingAnswer || !answering) return;
  const record = state.active;
  panel.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
  panel.querySelector(`[data-answer="${value}"]`).setAttribute("aria-pressed", "true");
  record.answers[record.index++] = value;
  record.updated = Date.now();
  const done = record.index === testFor(catalog.tests, record).items.length;
  if (done) {
    state.results.unshift(record);
    state.active = null;
    updateStart();
  }
  saveState(state);
  // Give each choice visible feedback and ignore a second tap during the transition.
  pendingAnswer = setTimeout(() => {
    pendingAnswer = null;
    if (done) showResult(record);
    else question();
  }, 180);
}

function historyView(switching = false) {
  const { active, results } = state;
  const summary = record => testFor(catalog.tests, record)?.title ?? "Unavailable test version";
  const unfinished = active ? `
    <div class="unfinished">
      <strong>${summary(active)} · ${active.answers.length} answered</strong>
      ${switching ? "<p>Finish or discard this test before starting Interpersonal Style.</p>" : ""}
      <div class="actions">${startButton()}<button class="text-button danger" data-action="discard">Discard</button></div>
    </div>` : "";
  const rows = results.map((record, index) => `
    <button class="saved" data-result="${index}">
      <span><strong>${summary(record)}</strong><br>${date(record.updated)}</span>
      ${icon("arrow")}
    </button>`).join("");
  render("My results", `
    ${unfinished}
    ${rows || '<p>Finish a test to see your profile here.</p>'}
    <p class="note">${icon("lock")} ${state.temporary ? "Storage unavailable. Changes are temporary." : "Saved in this browser, separate from Telegram."}</p>
    ${active ? "" : startButton()}`, "history");
}

function unavailable(record) {
  selectedResult = record;
  const active = record === state.active;
  render("Test version unavailable", `
    <p>Saved ${date(record.updated)} · ${record.answers.length} answers</p>
    <p>The original questionnaire is missing from this version of OCEAN. Your answers are still here. You can download them in their original order.</p>
    <div class="result-actions">
      <button class="pill outline" data-action="history">${icon("history")} My results</button>
      <button class="text-button" data-action="export">${icon("download")} Download JSON</button>
      <button class="text-button danger" data-action="${active ? "discard" : "delete"}">${active ? "Discard" : "Delete"}</button>
    </div>`);
}

function traitResults(test, scores, facets) {
  const rows = catalog.traits.map(guide => {
    const { id, name, prompt } = guide;
    const names = new Set(test.items.filter(item => item.trait === id && item.facet)
      .map(item => item.facet));
    const breakdown = Array.from(names, facet => `
      <div class="facet"><strong>${facet}</strong><b>${facets[facet].toFixed(2)}</b>
        <small>${catalog.facetDescriptions[facet]}</small>
      </div>`).join("");

    return `<details name="scores" class="${id}">
      <summary>
        ${art(id)}
        <span class="measure">
          <span>${name}<b>${scores[id].toFixed(2)} <small>/ 5</small></b></span>
          <meter aria-hidden="true" min="1" max="5" value="${scores[id]}"></meter>
        </span>
      </summary>
      <p>${exampleFor(guide, scores[id], catalog.midpointRange)}</p>
      ${breakdown ? `<h3>Facets</h3><p>Each facet is an average of four answers.</p>${breakdown}` : ""}
      <div class="reflection"><strong>For reflection</strong>${prompt}</div>
    </details>`;
  }).join("");
  return `<div class="scores">${rows}</div>`;
}

function showResult(record) {
  selectedResult = record;
  const test = record ? testFor(catalog.tests, record) : catalog.tests.find(t => t.id === "mini-ipip-20");
  if (!test) return unavailable(record);
  const { scores, facets } = score(test, record?.answers ?? [
    3, 5, 4, 2, 5, 3, 2, 3, 4, 1, 3, 4, 4, 3, 2, 4, 3, 3, 4, 1,
  ]);
  const social = test.profile === "interpersonal";
  const heading = social ? "Your social style" : "Your Big Five";
  render(record ? heading : "Sample results", `
    <p class="caption">${record ? `${test.title} · ${date(record.updated)}` : "An example from the 20-question test"}</p>
    <p>${social
      ? "Each ring marks a step from 1 to 5. Select any of the eight scores for an everyday example."
      : "Each score is an average from 1 to 5. Open a trait to see how it might show up in daily life."}</p>
    ${social ? '<div class="style-profile"></div>' : traitResults(test, scores, facets)}
    ${record && state.temporary ? '<p class="notice">This result is temporary. Download a copy before leaving the page.</p>' : ""}
    <p class="note">A higher score suggests more of a tendency. There’s no ideal score. Use these examples for reflection. This test can’t diagnose a condition.</p>
    ${record ? `
      <div class="result-actions">
        <button class="pill outline" data-action="history">${icon("history")} My results</button>
        <button class="text-button" data-action="export">${icon("download")} Download JSON</button>
        <button class="text-button danger" data-action="delete">Delete</button>
      </div>` : startButton()}`, "report");
  if (social) mountProfile(panel.querySelector(".style-profile"), catalog, scores);
}

function download() {
  const test = testFor(catalog.tests, selectedResult);
  const { answers, updated } = selectedResult;
  const data = test ? {
    questionnaire: test.id,
    version: test.version,
    completed: new Date(updated).toISOString(),
    answers: Object.fromEntries(test.items.map((item, i) => [item.id, answers[i]])),
    ...score(test, answers),
  } : selectedResult;
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.download = `ocean-${test?.id ?? "archived"}-${new Date(updated).toISOString().slice(0, 10)}.json`;
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function confirmRemoval(active) {
  const record = active ? state.active : selectedResult;
  const test = testFor(catalog.tests, record);
  render(active ? "Discard this test?" : "Delete this result?", `
    <p><strong>${test?.title ?? "Unavailable test version"}</strong> · ${active ? `${record.answers.length} answered` : date(record.updated)}</p>
    <p>${active ? "Your unfinished answers" : "This result and its answers"} will be permanently removed from this browser. ${active ? "" : "Downloaded copies will stay on your device."}</p>
    <div class="actions">
      <button class="pill outline" data-action="${active ? "history" : "keep"}">Keep</button>
      <button class="pill remove" data-action="${active ? "discard-now" : "delete-now"}">
        ${active ? "Discard test" : "Delete result"}
      </button>
    </div>`);
}

function remove(active) {
  const next = {
    ...state,
    active: active ? null : state.active,
    results: active ? state.results : state.results.filter(result => result !== selectedResult),
  };
  if (!saveState(next)) {
    return render("Couldn’t confirm deletion", `
      <p>The browser blocked changes to storage. A copy may still exist. Check your site settings and try again.</p>
      <button class="pill outline" data-action="history">My results</button>`);
  }
  state = next;
  selectedResult = null;
  updateStart();
  historyView();
}

function pause() {
  if (state.temporary) return dialog.close();
  const count = state.active.answers.length;
  render("Progress saved", `
    <p>You’ve answered ${count} ${count === 1 ? "question" : "questions"}. Come back to this browser within 30 days to continue.</p>
    <div class="actions">
      <button class="pill primary" data-action="close">Done</button>
      <button class="text-button" data-action="start">Keep answering</button>
    </div>`);
}

const actions = {
  start: chooseTest,
  social: () => chooseTest("interpersonal"),
  sample: () => showResult(null),
  privacy,
  history: historyView,
  back: () => {
    if (state.active.index > 0) {
      state.active.index--;
      saveState(state);
      question();
    }
  },
  pause,
  export: download,
  discard: () => confirmRemoval(true),
  delete: () => confirmRemoval(false),
  "discard-now": () => remove(true),
  "delete-now": () => remove(false),
  keep: () => showResult(selectedResult),
};

function refresh() {
  state = readState(catalog.tests);
  updateStart();
}

document.addEventListener("focusin", event => {
  if (navigation.classList.contains("open") && !navigation.contains(event.target) && event.target !== toggle) {
    menu(false);
  }
});

function renderSample() {
  const style = catalog.tests.find(test => test.profile === "interpersonal");
  if (!style) return;
  const { scores } = score(style, [
    4, 3, 3, 5, 4, 2, 1, 2, 4, 3, 2, 4, 5, 3, 2, 2,
    5, 3, 4, 5, 3, 2, 2, 2, 4, 2, 4, 5, 4, 4, 1, 3,
  ]);
  mountProfile(document.querySelector("#sample-profile"), catalog, scores, true);
  document.querySelector(".social-demo").hidden = false;
}

const ready = fetch("/questionnaires.json")
  .then(response => {
    if (!response.ok) throw new Error();
    return response.json();
  })
  .then(data => {
    catalog = data;
    refresh();
    renderSample();
  })
  .catch(() => { catalog = null; });

panel.addEventListener("toggle", event => {
  if (event.target.open) event.target.scrollIntoView({ block: "nearest" });
}, true);

document.addEventListener("click", async event => {
  if (toggle.contains(event.target)) return menu(!navigation.classList.contains("open"));
  if (navigation.classList.contains("open")) menu(false);
  const button = event.target.closest("button");
  if (!button || pendingAnswer) return;
  const { action, trait, answer, result } = button.dataset;
  if (action === "close") return dialog.close();
  if (!action && !trait && !answer && result === undefined) return;
  await ready;
  if (!catalog) {
    return render("The tests couldn’t load", '<p>Check your connection and <a href="/">reload the page</a> to try again.</p>');
  }
  if (trait) traitInfo(trait);
  else if (answer) rate(Number(answer));
  else if (result !== undefined) showResult(state.results[Number(result)]);
  else if (action) actions[action]();
});

document.addEventListener("keydown", event => {
  if (event.key === "Escape" && navigation.classList.contains("open")) {
    menu(false);
    toggle.focus();
  }
  if (dialog.open && answering && !event.repeat && /^[1-5]$/.test(event.key) &&
      !event.altKey && !event.metaKey && !event.ctrlKey) {
    event.preventDefault();
    rate(Number(event.key));
  }
});

dialog.addEventListener("close", () => {
  if (dialog.open) return;
  clearTimeout(pendingAnswer);
  pendingAnswer = null;
  selectedResult = null;
  answering = false;
  panel.replaceChildren();
});

// A page restored from the back/forward cache may predate a deletion.
window.addEventListener("pageshow", event => {
  if (event.persisted && catalog && !state.temporary) {
    dialog.close();
    refresh();
  }
});

// Don't keep showing (or editing) a test another tab has removed or completed.
window.addEventListener("storage", event => {
  if (catalog && (event.key === storageKey || event.key === null)) {
    dialog.close();
    refresh();
  }
});
