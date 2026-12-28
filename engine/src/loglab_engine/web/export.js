// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Export: an operation, your own QSOs, or the whole log as an ADIF file or
// as PDF reports of the stats and the log, and a contest operation as the Cabrillo file its sponsor takes.
// The Engine writes them all (Principle I); this asks for what the log doesn't hold, saves
// the file on this computer, and lists the QSOs to look at first. Nothing is
// sent to anyone.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const dialog = $("#export-dialog");
  const form = $("#export-form");
  const cabrillo = $("#export-cabrillo");
  const result = $("#export-result");
  const list = $("#export-problems");
  const notes = $("#export-notes");
  const MOST_LISTED = 50;

  let asks = null; // what the chosen contest's file needs to be told, or null
  let asked = 0;

  const problem = (text) => { $(".error", form).textContent = text; };
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  const element = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  const operationId = () => (/^(mine|all)$/.test(form.what.value) ? null : form.what.value);
  const format = () => form.format.value;

  function clearResult() {
    problem("");
    result.hidden = true;
    result.textContent = "";
    list.replaceChildren();
    notes.replaceChildren();
  }

  function save(blob, name) {
    const url = URL.createObjectURL(blob);
    const link = element("a", { href: url, download: name });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  // -- What to export ----------------------------------------------------------

  async function open(chosen) {
    $("#menu-dialog").close();
    clearResult();
    const before = chosen || form.what.value || LabLog.layout()?.operation?.id;
    let operations = [];
    try {
      operations = await LabLog.api("GET", "/operations?include_ended=true");
    } catch (e) {
      problem(e.message);
    }
    const options = operations.map((op) => new Option(`${op.name} (${op.station_call}${op.ended ? ", ended" : ""})`, op.id));
    options.push(new Option("My own QSOs, from every operation", "mine"), new Option("The whole log", "all"));
    form.what.replaceChildren(...options);
    form.what.value = before;
    if (form.what.selectedIndex < 0) form.what.value = LabLog.layout()?.operation?.id || "mine";
    if (form.what.selectedIndex < 0) form.what.value = "mine";
    if (!dialog.open) dialog.showModal();
    await choose();
  }

  // A contest can be written as Cabrillo too; the Engine says what to ask.
  async function choose() {
    clearResult();
    const turn = ++asked;
    const id = operationId();
    let found = null;
    if (id) {
      try {
        found = await LabLog.api("GET", `/operations/${id}/cabrillo`);
      } catch (e) {
        if (e.status !== 409) problem(e.message); // 409: not a contest
      }
    }
    if (turn !== asked) return;
    const same = asks && found && asks.operation === found.operation;
    const contestBefore = Boolean(asks);
    asks = found;
    $("#export-contest-row").hidden = !asks;
    // A contest starts on its entry file; nothing else has one.
    if (asks && !contestBefore && format() === "adif") form.format.value = "cabrillo";
    if (!asks && format() === "cabrillo") form.format.value = "adif";
    $("#export-mine-row").hidden = !id;
    if (asks && !same) draw();
    else if (asks) form.claimed_score.value ||= asks.claimed_score ?? "";
    showFormat();
  }

  function showFormat() {
    const contest = format() === "cabrillo";
    cabrillo.hidden = !contest;
    // Hidden boxes must not hold up the form.
    for (const input of cabrillo.querySelectorAll("input, select, textarea")) input.disabled = !contest;
    $("#export-plain").hidden = contest;
    for (const kind of ["adif", "stats", "log"]) $(`#export-${kind}-about`).hidden = format() !== kind;
    $("#export-check").hidden = !contest;
    if (contest) showWhen();
  }

  // -- The contest's questions -----------------------------------------------

  function draw() {
    form.gota.value = "";
    $("#export-gota-row").hidden = !asks.gota_call;
    form.gota.options[0].textContent = asks.station_call;
    form.gota.options[1].textContent = `${asks.gota_call || ""} (GOTA)`;
    form.location.value = asks.location || "";
    form.location.readOnly = Boolean(asks.location);
    form.claimed_score.value = asks.claimed_score ?? "";
    $("#export-fill-row").hidden = !asks.sends_report;
    form.fill_reports.checked = false;
    $("#export-categories").replaceChildren(...asks.categories.filter((c) => c.choices.length > 1 || c.optional).map((c) => {
      const select = element("select", { required: !c.optional });
      select.dataset.category = c.key;
      select.append(new Option(c.optional ? "None" : "Choose…", ""));
      for (const choice of c.choices) select.append(new Option(choice.name, choice.value));
      const label = element("label", { textContent: `${c.label} ` });
      label.append(select);
      return label;
    }));
    $("#export-about").replaceChildren(...asks.notes.map((text) => element("p", { className: "hint", textContent: text })));
    const submit = $("#export-submit");
    submit.hidden = !asks.submit;
    if (asks.submit) submit.href = asks.submit;
  }

  const picks = () => [...$("#export-categories").querySelectorAll("select")];

  // Some questions only follow from another's answer, like how many transmitters.
  function showWhen() {
    const picked = {};
    for (const select of picks()) {
      const category = asks.categories.find((c) => c.key === select.dataset.category);
      const applies = Object.entries(category.when || {}).every(([key, values]) => values.includes(picked[key]));
      select.closest("label").hidden = !applies;
      select.disabled = !applies;
      if (applies) picked[category.key] = select.value;
    }
    return Object.fromEntries(Object.entries(picked).filter(([, value]) => value));
  }

  function entry() {
    const score = form.claimed_score.value.trim();
    return {
      gota: form.gota.value === "gota",
      location: form.location.value.trim() || null,
      categories: showWhen(),
      claimed_score: score === "" ? null : Number(score),
      club: form.club.value.trim(),
      name: form.entrant.value.trim(),
      email: form.email.value.trim(),
      address: form.address.value.split("\n").map((line) => line.trim()).filter(Boolean),
      comments: form.comments.value.trim(),
      fill_reports: form.fill_reports.checked,
    };
  }

  // -- The files ---------------------------------------------------------------

  async function whole(kind) {
    const query = new URLSearchParams();
    const id = operationId();
    if (id) query.set("operation", id);
    if (form.what.value === "mine" || (id && form.mine.checked)) query.set("mine", "true");
    if (kind !== "adif") query.set("report", kind);
    const file = await LabLog.file(`/exports/${kind === "adif" ? "adif" : "pdf"}?${query}`);
    const count = Number(file.headers.get("X-LabLog-QSOs"));
    const name = /filename="([^"]+)"/.exec(file.headers.get("Content-Disposition") || "")?.[1] || (kind === "adif" ? "log.adi" : `${kind}.pdf`);
    save(await file.blob(), name);
    result.textContent = `Saved ${plural(count, "QSO", "QSOs")} as ${name}.`;
    result.hidden = false;
  }

  function when(p) {
    return p.qso_start ? `${p.qso_start.slice(0, 16).replace("T", " ")} UTC` : "no time";
  }

  // A score LabLog worked out follows the log, until the operator types another.
  async function freshScore() {
    if (asks.claimed_score === null || form.claimed_score.value !== String(asks.claimed_score)) return;
    const now = await LabLog.api("GET", `/operations/${asks.operation}/cabrillo`);
    asks.claimed_score = now.claimed_score;
    form.claimed_score.value = now.claimed_score ?? "";
  }

  async function contest(download) {
    await freshScore();
    const out = await LabLog.api("POST", `/operations/${asks.operation}/cabrillo`, entry());
    if (download) save(new Blob([out.text], { type: "text/plain" }), out.file_name);
    const parts = [`${download ? `Saved ${out.file_name} with` : "The file would have"} ${plural(out.qsos, "QSO", "QSOs")}.`];
    if (out.left_out) {
      parts.push(`${plural(out.left_out, "QSO doesn't", "QSOs don't")} count as logged, so the file marks ${out.left_out === 1 ? "it" : "them"} for the contest to skip.`);
    }
    if (out.problems.length) parts.push("Click a call to put it right, then export again.");
    else parts.push("Every QSO is complete.");
    result.textContent = parts.join(" ");
    result.hidden = false;
    list.replaceChildren(...out.problems.slice(0, MOST_LISTED).map((p) => {
      const item = element("li");
      const call = element("button", { type: "button", className: "link", textContent: p.call || "No call" });
      call.addEventListener("click", () => LabLog.openQso(p.qso_id, p.fields));
      item.append(call, ` ${when(p)}: ${p.message}`);
      return item;
    }));
    if (out.problems.length > MOST_LISTED) {
      list.append(element("li", { textContent: `and ${out.problems.length - MOST_LISTED} more` }));
    }
    // Those already shown above the questions aren't said twice.
    notes.replaceChildren(...out.notes.filter((n) => !asks.notes.includes(n)).map((text) => element("li", { textContent: text })));
  }

  async function run(event) {
    event.preventDefault();
    clearResult();
    const buttons = [...form.querySelectorAll(".actions button")];
    for (const b of buttons) b.disabled = true;
    try {
      if (format() === "cabrillo") await contest(event.submitter !== $("#export-check"));
      else await whole(format());
    } catch (e) {
      problem(e.message);
    } finally {
      for (const b of buttons) b.disabled = false;
    }
  }

  form.addEventListener("submit", run);
  form.what.addEventListener("change", choose);
  $("#export-formats").addEventListener("change", () => { clearResult(); showFormat(); });
  $("#export-categories").addEventListener("change", showWhen);
  $("#export-open").addEventListener("click", () => open(LabLog.layout()?.operation?.id));
  $("#export-close").addEventListener("click", () => dialog.close());
  // From the Menu's list of ended operations (overlay.js).
  document.addEventListener("loglab:export", (event) => open(event.detail));
})();
