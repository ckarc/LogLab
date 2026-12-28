// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Operation overlays. An overlay (a contest template the Engine serves,
// Principle III) says which boxes New QSO asks for, how the page starts out,
// and, for a contest, what counts as a dupe. An operation is one use of an
// overlay, such as Field Day under the club call: every operator signs in as
// themselves (Principle XXI), picks the operation from the Menu, and the
// Engine logs each QSO as the operation's station call, noting the operator.
// Everyday logging is no operation at all: the operator's own call, and no
// dupe check. The dupe check is the Engine's (Principles I and II), so every
// position gets the same answer from the same log. A dupe is a warning,
// never a refusal.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const EVERYDAY = "everyday";
  const CHECK_AFTER_MS = 250;
  const form = $("#entry");
  const note = $("#dupe-note");

  let overlays = []; // every overlay, Everyday first
  let operations = []; // the operations open to log in
  let everyOperation = []; // ended ones too, for the Menu's list of them
  let overlay = null; // the overlay in use
  let operation = null; // the operation in use, or null for everyday logging
  let timeTyped = false;
  let checkTimer = null;
  let asked = 0;

  const byId = (list, id) => list.find((x) => x.id === id) || null;
  const everyday = () => byId(overlays, EVERYDAY);
  const isAdmin = () => (LabLog.session()?.permissions || []).includes("admin");
  // Who may change an operation, ended or not, until it is archived.
  const mayChange = (op) => !op.archived_at && (isAdmin() || (op.station_call === LabLog.session()?.operator && !op.gota_call));

  // -- Loading -------------------------------------------------------------

  // Resolves to whether they could be loaded.
  async function load() {
    try {
      [overlays, operations, everyOperation] = await Promise.all([
        LabLog.api("GET", "/overlays"),
        LabLog.api("GET", "/operations"),
        LabLog.api("GET", "/operations?include_ended=true"),
      ]);
    } catch (e) {
      $("#op-error").textContent = `Operations could not be loaded: ${e.message}`;
      return false;
    }
    $("#op-error").textContent = "";
    const chosen = LabLog.layout().operation;
    operation = chosen ? byId(operations, chosen.id) : null;
    const next = (operation && byId(overlays, operation.overlay)) || everyday();
    const from = arrangedFor(chosen) || next.id;
    if (chosen && !operation) {
      // Ended or gone: back to everyday logging, and say so in the menu. The
      // page goes back to its everyday arrangement too, and the operation's is
      // kept for the next one in the same overlay.
      $("#op-error").textContent = "The operation you were logging in has ended. You are logging under your own call.";
      LabLog.useLayout({ operation: null, ...rearranged(from, next) });
    } else if (from !== next.id) {
      LabLog.useLayout(rearranged(from, next)); // its operation was given another overlay since
    }
    overlay = next;
    show();
    return true;
  }

  // The overlay the page is arranged for. A layout saved before it was noted
  // there is arranged for the operation it was saved in; null when that
  // operation is gone, so nobody can say.
  function arrangedFor(chosen) {
    const noted = LabLog.layout().overlay;
    if (noted) return noted;
    return chosen ? byId(everyOperation, chosen.id)?.overlay || null : EVERYDAY;
  }

  // Moving to another overlay keeps how the page was arranged in this one,
  // and brings back how the operator last had it in the other. In one they
  // have not used yet the page stays as it is, their most recent arrangement,
  // with that overlay's own Log columns, so its exchange shows. An overlay's
  // starting layout is for an operator who has never arranged the page.
  function rearranged(from, next) {
    const change = { overlay: next.id };
    if (next.id === from) return change;
    const now = LabLog.layout();
    const kept = { ...now.by_overlay };
    if (!now.starting) kept[from] = { modules: now.modules, tables: now.tables };
    const back = kept[next.id];
    delete kept[next.id];
    change.by_overlay = kept;
    if (back) {
      Object.assign(change, { modules: back.modules, tables: { ...now.tables, ...back.tables }, starting: false });
    } else if (now.starting) {
      const start = next.layout ? arrangement(next) : { modules: [], tables: {} }; // none: the page's own
      Object.assign(change, start, { starting: true });
    } else if (next.layout) {
      change.tables = { ...now.tables, ...arrangement(next).tables };
    }
    return change;
  }

  // -- The page in this overlay ---------------------------------------------

  // The page has boxes for the usual fields. A field the overlay asks for
  // that has none (Sweepstakes' serial, precedence and check, a CQ or ITU
  // zone), or an either-kind box (the 10 Meter contest's state or serial), is
  // drawn here from the overlay's received exchange, and taken away again when
  // another overlay is shown. Their values are sent with the QSO (fields()).
  const ADIF_LABELS = new Map((window.LOGLAB_ADIF_FIELDS || []).map(([name, label]) => [name, label]));
  let drawn = []; // { input, part }

  function drawBoxes(fields, grid) {
    for (const { input } of drawn) input.closest("label").remove();
    drawn = [];
    const parts = new Map();
    for (const part of overlay.exchange?.received || []) parts.set(part.box || part.field, part);
    for (const name of fields) {
      if (form[name]) continue;
      const part = parts.get(name) || null;
      const label = document.createElement("label");
      label.dataset.drawn = "";
      const input = document.createElement("input");
      input.name = name;
      input.maxLength = 20;
      input.spellcheck = false;
      input.autocapitalize = "characters";
      label.append(`${part?.label || ADIF_LABELS.get(name) || name} `, input);
      grid.append(label);
      drawn.push({ input, part });
      for (const type of ["input", "change"]) input.addEventListener(type, check);
    }
  }

  // The field an either-kind box's value goes in: that of the first kind it
  // fits. One that fits none goes in the first, and the Engine says what's wrong.
  function fieldFor(part, value) {
    const kind = part.either.find((k) => k.pattern && new RegExp(`^(?:${k.pattern})$`).test(value)) ||
      part.either.find((k) => k.also?.includes(value));
    return (kind || part.either[0]).field;
  }

  // The drawn boxes' values as ADIF fields, for the QSO (app.js).
  function drawnFields() {
    const out = [];
    for (const { input, part } of drawn) {
      if (input.closest("label").hidden) continue;
      const value = input.value.trim().toUpperCase();
      if (!value) continue;
      out.push({ name: part?.either?.length ? fieldFor(part, value) : input.name, value, type: null });
    }
    return out;
  }
  window.LabLogDrawnBoxes = Object.freeze({ fields: drawnFields, fieldFor });

  function show() {
    if (!overlay) return;
    // The boxes are put in the overlay's order on the page itself, not only
    // drawn in it, so Tab moves through them in that order too.
    const fields = overlay.entry.fields;
    const grid = $(".grid", form);
    drawBoxes(fields, grid);
    const place = (label) => {
      const input = label.querySelector("input[name], select[name]");
      const at = input ? fields.indexOf(input.name) : -1;
      return at < 0 ? fields.length : at;
    };
    const labels = [...grid.children].filter((el) => el.tagName === "LABEL");
    labels.sort((a, b) => place(a) - place(b)); // stable: hidden boxes keep their order
    for (const label of labels) {
      label.hidden = place(label) === fields.length;
      grid.append(label);
    }
    storeAfter = overlay.entry.store_after && fields.includes(overlay.entry.store_after) ? overlay.entry.store_after : null;
    for (const part of overlay.exchange?.received || []) {
      const input = form[part.box || part.field];
      if (input) {
        input.placeholder = part.hint.replace(/^Like /, "e.g. ");
        input.title = `${part.label}: ${part.hint}`;
      }
    }
    showPicklists();
    LabLog.setDefaultLayout(overlay.layout ? arrangement(overlay) : null);
    // New QSO offers only the bands and modes the operation takes.
    LabLog.entryChoices(operation?.bands || null, operation?.modes || null);
    // The Map box opens on the map this overlay calls for (maps.js); serial.js
    // shows the number to send when the operation numbers its QSOs.
    document.dispatchEvent(new CustomEvent("loglab:overlay-shown", { detail: { overlay, operation } }));
    showLoggingAs();
    renderMenu();
    clearNote();
    check();
  }

  // New QSO's exchange boxes with a fixed set of values (a section, Winter
  // Field Day's class) are pick lists in entry mode: typing the code and Tab
  // goes on as fast as ever, and typing a name finds the code (picklist.js).
  // A box keeps its pick list across overlays; only what it offers changes.
  const entryPicks = new Map(); // input -> pick list control
  let shownFor = 0;
  function showPicklists() {
    const Picklist = window.LabLogPicklist;
    const ask = ++shownFor;
    const wanted = new Map();
    for (const part of overlay.exchange?.received || []) {
      const input = form[part.box || part.field];
      if (input && input.tagName === "INPUT" && (part.sections || part.choices?.length)) wanted.set(input, part);
    }
    for (const [input, control] of entryPicks) if (!wanted.has(input)) control.set(null);
    for (const [input, part] of wanted) {
      Picklist.forPart(part).then((source) => {
        if (ask !== shownFor || !input.isConnected) return; // another overlay since
        const control = entryPicks.get(input);
        if (control) control.set(source);
        else {
          // A name typed to search is longer than a code; the code is what's stored.
          input.maxLength = Math.max(input.maxLength, 30);
          entryPicks.set(input, Picklist.attach(input, source, { entry: true }));
        }
      }, () => {});
    }
  }
  // The Map box fills a box this way when one of its areas is clicked.
  window.LabLogEntryPick = Object.freeze({
    put(input, code) {
      const control = entryPicks.get(input);
      if (control) control.put(code);
      else {
        input.value = code;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
    },
  });

  // Tab moves through New QSO's boxes in the overlay's order. When the
  // overlay names the box the exchange ends in (store_after), Tab out of that
  // box stores the QSO, and New QSO empties for the next one, as Enter does.
  // Shift+Tab never stores. The Store QSO button stays where it is drawn;
  // from it Tab goes on to the box after that one.
  let storeAfter = null;
  form.addEventListener("keydown", (event) => {
    if (event.key !== "Tab" || !storeAfter || event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return;
    const store = form.querySelector("button[type=submit]");
    const boxes = [...form.querySelectorAll(".grid > label:not([hidden])")]
      .map((label) => label.querySelector("input[name], select[name]"))
      .filter(Boolean);
    const at = boxes.findIndex((input) => input.name === storeAfter);
    if (at < 0) return;
    if (!event.shiftKey && event.target === boxes[at]) {
      event.preventDefault();
      if (!store.disabled) form.requestSubmit(store);
      return;
    }
    if (at === boxes.length - 1) return; // already last: the page's own order
    const order = [...boxes.slice(0, at + 1), store, ...boxes.slice(at + 1)];
    const here = order.indexOf(event.target);
    if (here < 0) return;
    // Past the last box Tab goes round to the first, not back to Store QSO.
    const next = order[here + (event.shiftKey ? -1 : 1)] || (event.shiftKey ? null : order[0]);
    if (!next) return; // back out of the first box: the page's own order
    event.preventDefault();
    next.focus();
  });

  // The overlay's starting layout, as the page's layout keeps one.
  function arrangement(o) {
    const modules = o.layout.modules.map((m) => ({ id: m.id, width: m.width, side: m.side, hidden: m.hidden }));
    return { modules, tables: { log: { columns: [...o.layout.log_columns], sort: "entered", descending: true } } };
  }

  // The operation and the call QSOs are made as, in the middle of the top
  // bar; with none picked, plainly "Everyday logging" as the operator's call.
  function showLoggingAs() {
    const name = $("#overlay-name");
    const gota = Boolean(LabLog.layout().operation?.gota && operation?.gota_call);
    $("#bar-op").hidden = !LabLog.session();
    name.classList.toggle("everyday", !operation);
    if (operation) {
      const when = shortHours(operation);
      name.textContent = `${operation.name}${operation.practice ? " (practice)" : ""} · ${gota ? `GOTA ${callText(operation.gota_call)}` : callText(operation.station_call)}${when ? ` · ${when}` : ""}`;
    } else {
      name.textContent = `Everyday logging as ${callText(LabLog.session()?.operator || "yourself")}`;
    }
    tick();
  }

  // Operations whose hours are on right now. Logging everyday while one is
  // on is most likely a missed pick, so the top bar offers it (never forces
  // it: everyday logging during an event is allowed). Practice operations
  // and ones with no start time are left out, so they never nag.
  function onNow() {
    const now = Date.now();
    return operations.filter((op) => !op.practice && op.starts_at && Date.parse(op.starts_at) <= now &&
      (!op.ends_at || now <= Date.parse(op.ends_at)));
  }

  const onNowButton = $("#op-on-now");
  function offerOnNow() {
    const on = operation ? [] : onNow();
    onNowButton.hidden = on.length === 0;
    const text = on.length === 1 ? `${on[0].name} is on now: log in it` : `${on.length} operations are on now: pick one`;
    if (on.length && onNowButton.textContent !== text) onNowButton.textContent = text;
  }
  onNowButton.addEventListener("click", () => {
    const on = onNow();
    if (on.length === 1) useOperation(on[0], false);
    else openPicker();
  });

  // -- Change: pick what to log as, from the top bar ---------------------------

  const picker = $("#op-picker");
  const changeButton = $("#op-change");

  function choices() {
    const list = [{ op: null, gota: false, text: `Everyday logging as ${callText(LabLog.session()?.operator || "yourself")}` }];
    for (const op of operations) {
      const label = `${op.name}${op.practice ? " (practice)" : ""}`;
      list.push({ op, gota: false, text: `${label} as ${callText(op.station_call)}` });
      if (op.gota_call) list.push({ op, gota: true, text: `${label}, GOTA station, as ${callText(op.gota_call)}` });
    }
    return list;
  }

  async function openPicker() {
    await load(); // another position may have set up or ended one since
    const gotaNow = Boolean(LabLog.layout().operation?.gota && operation?.gota_call);
    picker.replaceChildren();
    for (const choice of choices()) {
      const current = choice.op?.id === operation?.id && choice.gota === gotaNow;
      const item = Object.assign(document.createElement("button"), {
        type: "button", className: `op-pick${current ? " current" : ""}`, textContent: choice.text,
      });
      item.setAttribute("role", "menuitemradio");
      item.setAttribute("aria-checked", String(current));
      item.addEventListener("click", () => {
        closePicker();
        if (!current) useOperation(choice.op, choice.gota);
      });
      picker.append(item);
    }
    picker.hidden = false;
    changeButton.setAttribute("aria-expanded", "true");
    (picker.querySelector(".current") || picker.firstElementChild)?.focus();
  }

  function closePicker() {
    picker.hidden = true;
    changeButton.setAttribute("aria-expanded", "false");
  }

  changeButton.addEventListener("click", () => (picker.hidden ? openPicker() : closePicker()));
  document.addEventListener("click", (event) => {
    if (!picker.hidden && !event.target.closest("#bar-op")) closePicker();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || picker.hidden) return;
    closePicker();
    changeButton.focus();
  });
  picker.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const items = [...picker.children];
    const at = items.indexOf(document.activeElement);
    items[(at + (event.key === "ArrowDown" ? 1 : items.length - 1)) % items.length]?.focus();
  });

  // A countdown beside the label: to the start until the operation begins,
  // then to its end. The last hour shows in red.
  const countdown = $("#op-countdown");
  function tick() {
    const now = Date.now();
    const start = operation?.starts_at ? Date.parse(operation.starts_at) : null;
    const end = operation?.ends_at ? Date.parse(operation.ends_at) : null;
    let text = "";
    let left = null;
    if (start !== null && now < start) {
      left = start - now;
      text = `starts in ${span(left)}`;
    } else if (end !== null && now <= end) {
      left = end - now;
      text = `ends in ${span(left)}`;
    } else if (end !== null) {
      text = "ended";
    }
    countdown.hidden = !text;
    countdown.textContent = text;
    countdown.classList.toggle("soon", left !== null && left < 3600e3 && text.startsWith("ends"));
    offerOnNow();
  }
  setInterval(tick, 1000);

  // "2d 04:10:33", or "04:10:33" under a day.
  function span(ms) {
    const s = Math.floor(ms / 1000);
    const two = (n) => String(n).padStart(2, "0");
    const clock = `${two(Math.floor(s / 3600) % 24)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`;
    const days = Math.floor(s / 86400);
    return days ? `${days}d ${clock}` : clock;
  }

  // An operation's hours, short enough for the label: "Jan 30 1600 – Jan 31 2159",
  // with the year when it isn't this year: "Jan 23 2027 1600 – Jan 24 2027 2159".
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function shortHours(op) {
    const thisYear = new Date().getUTCFullYear();
    const at = (iso) => {
      const d = new Date(iso);
      const hhmm = `${String(d.getUTCHours()).padStart(2, "0")}${String(d.getUTCMinutes()).padStart(2, "0")}`;
      const year = d.getUTCFullYear() === thisYear ? "" : ` ${d.getUTCFullYear()}`;
      return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}${year} ${hhmm}`;
    };
    if (op.starts_at && op.ends_at) return `${at(op.starts_at)} – ${at(op.ends_at)}`;
    if (op.starts_at) return `from ${at(op.starts_at)}`;
    if (op.ends_at) return `until ${at(op.ends_at)}`;
    return "";
  }

  // Zeros in callsigns are written slashed, as everywhere else on the page.
  const callText = (text) => text.replaceAll("0", "Ø");

  function useOperation(next, gota) {
    const nextOverlay = (next && byId(overlays, next.overlay)) || everyday();
    LabLog.useLayout({
      operation: next ? { id: next.id, gota: Boolean(gota && next.gota_call) } : null,
      ...rearranged(overlay ? overlay.id : EVERYDAY, nextOverlay),
    });
    operation = next;
    overlay = nextOverlay;
    show();
    document.dispatchEvent(new CustomEvent("loglab:log-changed")); // the map counts this operation's QSOs
  }

  // -- The Menu ------------------------------------------------------------

  function renderMenu() {
    const select = $("#op-choice");
    select.replaceChildren();
    const own = document.createElement("option");
    own.value = "";
    own.textContent = `Everyday logging as ${LabLog.session()?.operator || "yourself"}`;
    select.append(own);
    for (const op of operations) {
      const option = document.createElement("option");
      option.value = op.id;
      option.textContent = `${op.name} (${op.overlay_name}, as ${op.station_call})`;
      select.append(option);
    }
    select.value = operation ? operation.id : "";
    const gotaRow = $("#op-gota-row");
    gotaRow.hidden = !operation?.gota_call;
    $("#op-gota").checked = Boolean(LabLog.layout().operation?.gota);
    $("#op-gota-call").textContent = operation?.gota_call ? `(logs as ${operation.gota_call})` : "";
    $("#op-current").textContent = operation ? describe(operation) : "Everyday logging: QSOs are made as your own call, with no dupe check.";
    $("#op-edit").hidden = !operation || !mayChange(operation);
    renderEnded();
  }

  function describe(op) {
    const sent = Object.values(op.sent).join(" ");
    return `${op.overlay_name}: QSOs are made as ${op.station_call}${op.gota_call ? ` (GOTA ${op.gota_call})` : ""}` +
      `${sent ? `, sending ${sent}` : ""}, with you noted as the operator on each one.${hours(op) ? ` ${hours(op)}` : ""}${limits(op)}`;
  }

  // The bands and modes it takes, as a sentence; a long list is cut short.
  function limits(op) {
    const list = (names) => (names.length > 12 ? `${names.slice(0, 12).join(", ")} and ${names.length - 12} more` : names.join(", "));
    return `${op.bands ? ` Bands: ${list(op.bands)}.` : ""}${op.modes ? ` Modes: ${list(op.modes)}.` : ""}`;
  }

  // An operation's hours, in UTC, as a sentence.
  const utc = (iso) => iso.slice(0, 16).replace("T", " ");
  function hours(op) {
    if (op.starts_at && op.ends_at) return `Runs ${utc(op.starts_at)} to ${utc(op.ends_at)} UTC.`;
    if (op.starts_at) return `Starts ${utc(op.starts_at)} UTC.`;
    if (op.ends_at) return `Ends ${utc(op.ends_at)} UTC.`;
    return "";
  }

  // Ended operations, to export, change or archive one. The Log follows the operation
  // logged in, so they are reached from here.
  function renderEnded() {
    const ended = everyOperation.filter((op) => op.ended);
    $("#op-ended").hidden = ended.length === 0;
    $("#op-ended-list").replaceChildren(...ended.map((op) => {
      const item = document.createElement("li");
      const exporting = Object.assign(document.createElement("button"), {
        type: "button", className: "link", textContent: "Export",
      });
      exporting.setAttribute("aria-label", `Export ${op.name}`);
      exporting.addEventListener("click", () => document.dispatchEvent(new CustomEvent("loglab:export", { detail: op.id })));
      item.append(op.name, " ", exporting, " ");
      if (op.archived_at) {
        item.append(Object.assign(document.createElement("span"), {
          className: "hint", textContent: `Archived ${utc(op.archived_at)} UTC: it and its QSOs can't be changed.`,
        }));
      } else if (mayChange(op)) {
        const change = Object.assign(document.createElement("button"), {
          type: "button", className: "link", textContent: "Change or archive",
        });
        change.setAttribute("aria-label", `Change or archive ${op.name}`);
        change.addEventListener("click", () => openSetup(op));
        item.append(change);
      }
      return item;
    }));
  }

  // -- The Log: QSOs that won't count ------------------------------------------

  // The Log shows the QSOs of the operation logged in, like the map (app.js).
  // A line over it speaks up only when some of them don't count; the totals
  // are in the Stats box.
  async function showTally() {
    const box = $("#op-tally");
    const id = operation?.id;
    let summary = null;
    if (id) {
      try {
        summary = await LabLog.api("GET", `/operations/${id}/summary`);
      } catch { /* no line, then */ }
    }
    if (operation?.id !== id) return; // changed while asking
    const parts = [];
    if (summary?.outside) parts.push(`${summary.outside} outside its hours`);
    if (summary?.not_counted) parts.push(`${summary.not_counted} on a band or mode that doesn't count`);
    box.textContent = parts.length ? `QSOs in ${summary.name} that don't count: ${parts.join(", ")}.` : "";
    box.hidden = parts.length === 0;
  }

  // -- Setting up an operation ----------------------------------------------

  const dialog = $("#op-dialog");
  const setup = $("#op-form");
  let editing = null;
  let onSaved = null; // told the new operation once it is saved (quickstart.js)

  function openSetup(op, saved = null) {
    editing = op;
    onSaved = saved;
    $("#op-title").textContent = op ? `Change ${op.name}${op.ended ? " (ended)" : ""}` : "Set up an operation";
    setup.querySelector(".error").textContent = "";
    const select = setup.overlay;
    select.replaceChildren();
    for (const o of overlays) {
      const option = document.createElement("option");
      option.value = o.id;
      option.textContent = o.name;
      select.append(option);
    }
    select.value = op ? op.overlay : (byId(overlays, "arrl-fd") ? "arrl-fd" : EVERYDAY);
    setup.name.value = op ? op.name : "";
    setup.station_call.value = op ? op.station_call : (isAdmin() ? "" : LabLog.session()?.operator || "");
    setup.gota_call.value = op?.gota_call || "";
    setup.practice.checked = Boolean(op?.practice);
    setup.practice.disabled = Boolean(op); // set when the operation is made
    $("#op-end").hidden = !op || op.ended;
    $("#op-archive").hidden = !op?.ended;
    for (const end of ["starts", "ends"]) {
      const at = op?.[`${end}_at`] || "";
      setup[`${end}_day`].value = at.slice(0, 10);
      setup[`${end}_time`].value = at.slice(11, 16).replace(":", "");
    }
    startDay = setup.starts_day.value;
    renderSent(op ? op.sent : {});
    renderLimits(op);
    dialog.showModal();
  }

  function renderSent(values) {
    const chosen = byId(overlays, setup.overlay.value);
    $("#op-summary").textContent = chosen ? chosen.summary : "";
    $("#op-period").textContent = chosen?.rules ? `When it runs: ${chosen.rules.period}` : "";
    $("#op-gota-field").hidden = !chosen?.gota;
    // A program like POTA runs any time, so its operation needs no hours. They
    // stay shown only on an operation that already has some, so they can be cleared.
    const hours = $("#op-hours");
    hours.hidden = Boolean(chosen?.program) && !(editing?.starts_at || editing?.ends_at);
    if (hours.hidden) {
      for (const end of ["starts", "ends"]) setup[`${end}_day`].value = setup[`${end}_time`].value = "";
    } else if (!editing && !hoursTyped()) {
      defaultHours();
    }
    showWhen();
    const box = $("#op-sent");
    box.replaceChildren();
    for (const part of chosen?.exchange?.sent || []) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.name = `sent.${part.key}`;
      input.required = !part.optional;
      input.dataset.optional = String(Boolean(part.optional));
      input.maxLength = 40;
      input.spellcheck = false;
      input.autocapitalize = "characters";
      input.placeholder = part.hint;
      input.value = values[part.key] || "";
      label.append(`${part.label} `, input);
      pickFrom(part, input);
      // A park reference shows the park's name from LabLog's own park list.
      if (chosen.program && part.key === "park") {
        const name = document.createElement("span");
        name.className = "park-name hint";
        name.setAttribute("aria-live", "polite");
        label.append(name);
        input.addEventListener("input", () => window.LabLogParks.nameInto(input.value, name));
        window.LabLogParks.nameInto(input.value, name);
      }
      if (part.when) label.dataset.when = JSON.stringify(part.when);
      box.append(label);
      input.addEventListener("input", showWhenParts);
      input.addEventListener("change", showWhenParts);
    }
    showWhenParts();
  }

  // A sent part with a "when" (a 10 Meter contest station's state, sent only
  // from the US, Canada or Mexico) is asked for only when it applies.
  function sentValues() {
    const values = {};
    for (const input of $("#op-sent").querySelectorAll("input")) values[input.name.slice(5)] = input.value.trim().toUpperCase();
    return values;
  }
  const applies = (when, values) => !when || Object.entries(when).every(([k, codes]) => codes.includes(values[k] || ""));
  function showWhenParts() {
    const values = sentValues();
    for (const label of $("#op-sent").querySelectorAll("label[data-when]")) {
      const on = applies(JSON.parse(label.dataset.when), values);
      label.hidden = !on;
      const input = label.querySelector("input");
      input.required = on && input.dataset.optional !== "true";
    }
  }

  // The bands and modes the operation takes. Only those the overlay's rules
  // count are offered (Winter Field Day offers no 60, 30, 17 or 12 m and no
  // WSJT modes). A contest starts with the usual ones ticked, and the rest
  // under "More"; everyday logging starts with all of them, which takes any.
  // Untick what the club won't use. The Engine refuses a QSO in the operation
  // on any other band or mode.
  function renderLimits(op) {
    const chosen = byId(overlays, setup.overlay.value);
    const box = $("#op-limits");
    box.replaceChildren();
    if (!chosen) return;
    box.append(
      limitPicker("bands", "Bands it takes", chosen.offered_bands, LabLog.usualBands, op ? op.bands : (chosen.bands ? LabLog.usualBands : null)),
      limitPicker("modes", "Modes it takes", chosen.offered_modes, LabLog.usualModes, op ? op.modes : (chosen.modes ? LabLog.usualModes : null)),
    );
  }

  function limitPicker(kind, title, offered, usual, picked) {
    const set = document.createElement("fieldset");
    set.className = "op-limit";
    set.dataset.kind = kind;
    const legend = document.createElement("legend");
    legend.textContent = title;
    set.append(legend);
    const tick = (name) => {
      const label = document.createElement("label");
      label.className = "inline";
      const input = Object.assign(document.createElement("input"), { type: "checkbox", value: name });
      input.checked = !picked || picked.includes(name);
      label.append(input, ` ${name}`);
      return label;
    };
    const common = offered.filter((name) => usual.includes(name));
    const others = offered.filter((name) => !usual.includes(name));
    const grid = document.createElement("div");
    grid.className = "op-limit-grid";
    grid.append(...common.map(tick));
    set.append(grid);
    if (others.length) {
      const more = document.createElement("details");
      // Open when an unusual one is ticked, so it can be seen.
      more.open = Boolean(picked) && others.some((name) => picked.includes(name));
      const summary = document.createElement("summary");
      summary.textContent = `More ${kind} (${others.length})`;
      const rest = document.createElement("div");
      rest.className = "op-limit-grid";
      rest.append(...others.map(tick));
      more.append(summary, rest);
      set.append(more);
    }
    const buttons = document.createElement("div");
    buttons.className = "op-limit-buttons";
    for (const [text, on] of [["All", true], ["None", false]]) {
      const button = Object.assign(document.createElement("button"), { type: "button", className: "secondary", textContent: text });
      button.addEventListener("click", () => { for (const input of set.querySelectorAll("input")) input.checked = on; });
      buttons.append(button);
    }
    set.append(buttons);
    return set;
  }

  // The ticked bands or modes. Everyday logging with every one ticked takes
  // any (null), like an operation set up before these could be picked.
  function pickedLimits(kind, chosen) {
    const set = $(`#op-limits [data-kind=${kind}]`);
    if (!set) return null;
    const boxes = [...set.querySelectorAll("input")];
    const ticked = boxes.filter((input) => input.checked).map((input) => input.value);
    if (!ticked.length) throw new Error(`Tick at least one of the ${kind} the operation takes.`);
    const rules = kind === "bands" ? chosen?.bands : chosen?.modes;
    return ticked.length === boxes.length && !rules ? null : ticked;
  }

  // A part with a fixed set of values (sections, or the overlay's own
  // choices) is a pick list that offers only those values. If the list
  // can't be loaded, the box stays plain, and the Engine checks the value.
  function pickFrom(part, input) {
    const Picklist = window.LabLogPicklist;
    Picklist.forPart(part).then((source) => {
      if (source && input.isConnected) Picklist.attach(input, source);
    }, () => {});
  }

  async function saveSetup(event, ended = false) {
    event?.preventDefault();
    const error = setup.querySelector(".error");
    error.textContent = "";
    const chosen = byId(overlays, setup.overlay.value);
    const sent = {};
    for (const part of chosen?.exchange?.sent || []) {
      if (!applies(part.when, sent)) continue; // not sent from where this station is
      sent[part.key] = setup[`sent.${part.key}`].value.trim().toUpperCase();
    }
    let starts_at, ends_at, bands, modes;
    try {
      starts_at = moment("starts", "start");
      ends_at = moment("ends", "end");
      bands = pickedLimits("bands", chosen);
      modes = pickedLimits("modes", chosen);
    } catch (e) {
      error.textContent = e.message;
      return;
    }
    const body = {
      overlay: setup.overlay.value,
      name: setup.name.value.trim(),
      station_call: setup.station_call.value.trim().toUpperCase(),
      gota_call: chosen?.gota && setup.gota_call.value.trim() ? setup.gota_call.value.trim().toUpperCase() : null,
      sent,
      ended: ended || Boolean(editing?.ended),
      starts_at,
      ends_at,
      practice: editing ? Boolean(editing.practice) : setup.practice.checked,
      bands,
      modes,
    };
    try {
      const saved = editing ? await LabLog.api("PUT", `/operations/${editing.id}`, body) : await LabLog.api("POST", "/operations", body);
      dialog.close();
      [operations, everyOperation] = await Promise.all([
        LabLog.api("GET", "/operations"),
        LabLog.api("GET", "/operations?include_ended=true"),
      ]);
      const current = !editing || editing.id === operation?.id;
      if (!current) renderMenu(); // an ended one: whatever you log as stays
      else if (saved.ended) useOperation(null, false);
      else useOperation(byId(operations, saved.id), LabLog.layout().operation?.gota);
      onSaved?.(saved);
    } catch (e) {
      error.textContent = e.message;
    }
  }

  // Archiving locks an ended operation and its QSOs for good, so they always
  // match the log that was sent in.
  async function archive() {
    const error = setup.querySelector(".error");
    error.textContent = "";
    if (!editing || !confirm(`Archive ${editing.name}? Its settings and QSOs are locked for good and can't be changed or unlocked. Do this once its log has been submitted, and after any LoTW or QRZ upload.`)) return;
    try {
      await LabLog.api("POST", `/operations/${editing.id}/archive`);
      dialog.close();
      everyOperation = await LabLog.api("GET", "/operations?include_ended=true");
      renderMenu();
    } catch (e) {
      error.textContent = e.message;
    }
  }

  // A new operation starts out running today, all day in UTC (Principle VIII),
  // so it takes QSOs the moment it is saved.
  function defaultHours() {
    const today = new Date().toISOString().slice(0, 10);
    setup.starts_day.value = setup.ends_day.value = startDay = today;
    setup.starts_time.value = "0000";
    setup.ends_time.value = "2359";
  }

  function hoursTyped() {
    return ["starts_day", "starts_time", "ends_day", "ends_time"].some((name) => setup[name].value.trim());
  }

  // The end day follows the start day until it's set to a later day of its own.
  let startDay = "";
  function followStart() {
    const start = setup.starts_day.value;
    const end = setup.ends_day.value;
    if (start && (!end || end === startDay || end < start)) setup.ends_day.value = start;
    startDay = start;
    showWhen();
  }

  // Under the hours, in words with the weekday and year, when the operation
  // takes QSOs, and a warning when it won't take one made now.
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const spelled = (iso) => {
    const d = new Date(iso);
    return `${DAYS[d.getUTCDay()]} ${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()} ${d.getUTCFullYear()} ` +
      `${iso.slice(11, 13)}${iso.slice(14, 16)} UTC`;
  };
  function showWhen() {
    const line = $("#op-when");
    line.classList.remove("warn");
    if ($("#op-hours").hidden) {
      line.textContent = "";
      return;
    }
    let starts, ends;
    try {
      starts = moment("starts", "start");
      ends = moment("ends", "end");
    } catch {
      line.textContent = "";
      return;
    }
    const now = Date.now();
    if (!starts && !ends) {
      line.textContent = "No hours: QSOs can be logged in it any time.";
    } else if (starts && ends && Date.parse(ends) <= Date.parse(starts)) {
      line.textContent = "The end must come after the start.";
      line.classList.add("warn");
    } else if (starts && now < Date.parse(starts)) {
      line.textContent = `Not open yet: it takes QSOs from ${spelled(starts)}${ends ? ` to ${spelled(ends)}` : ""}. ` +
        "A QSO logged in it before then is refused.";
      line.classList.add("warn");
    } else if (ends && now > Date.parse(ends)) {
      line.textContent = `Over: it took QSOs ${starts ? `from ${spelled(starts)} ` : ""}until ${spelled(ends)}. ` +
        "A QSO made now is refused.";
      line.classList.add("warn");
    } else {
      line.textContent = `Open now: it takes QSOs ${starts ? `from ${spelled(starts)} ` : ""}` +
        `${ends ? `until ${spelled(ends)}` : "with no end"}.`;
    }
  }

  // A start or end typed as a UTC date and HHMM time (Principle VIII), or null
  // when both are left empty: no limit.
  function moment(end, word) {
    const day = setup[`${end}_day`].value;
    const time = setup[`${end}_time`].value.trim().replace(":", "");
    if (!day && !time) return null;
    if (!day || !/^([01][0-9]|2[0-3])[0-5][0-9]$/.test(time)) {
      throw new Error(`Give the ${word} as a date and a 24-hour UTC time, like 1800.`);
    }
    return `${day}T${time.slice(0, 2)}:${time.slice(2)}:00Z`;
  }

  // What is wrong with the hours or the ticked bands and modes, or "" when
  // nothing is. Quickstart asks before it goes on to its next step.
  function setupProblem() {
    try {
      const starts = moment("starts", "start");
      const ends = moment("ends", "end");
      if (starts && ends && Date.parse(ends) <= Date.parse(starts)) return "The end must come after the start.";
      if (ends && Date.parse(ends) < Date.now()) return "That end has already passed. Give a later one.";
      const chosen = byId(overlays, setup.overlay.value);
      pickedLimits("bands", chosen);
      pickedLimits("modes", chosen);
    } catch (e) {
      return e.message;
    }
    return "";
  }

  // Quickstart (quickstart.js) walks an operator through these same lists and
  // this same set-up form, so there is one way to join or start an operation.
  window.LabLogOperations = Object.freeze({
    load,
    open: () => [...operations],
    overlays: () => [...overlays],
    current: () => operation,
    use: (op, gota) => useOperation(op, gota),
    setUp: (saved) => openSetup(null, saved),
    setupProblem,
    isAdmin,
    hours: shortHours,
    callText,
  });

  // -- The dupe check --------------------------------------------------------

  function clearNote() {
    note.hidden = true;
    note.classList.remove("warn");
    note.replaceChildren();
  }

  function say(text, { warn = false, problems = [] } = {}) {
    note.replaceChildren(text);
    for (const p of problems) {
      const line = document.createElement("span");
      line.className = "problem";
      line.textContent = p;
      note.append(line);
    }
    note.classList.toggle("warn", warn || problems.length > 0);
    note.hidden = !text && problems.length === 0;
  }

  function check() {
    clearTimeout(checkTimer);
    if (!overlay || !overlay.dupes) return clearNote();
    checkTimer = setTimeout(runCheck, CHECK_AFTER_MS);
  }

  async function runCheck() {
    const fields = LabLog.entryFields();
    if (!fields.some((f) => f.name === "CALL")) return clearNote();
    const ask = ++asked;
    const body = { fields };
    const chosen = LabLog.layout().operation;
    if (operation && chosen) body.operation = { id: operation.id, gota: Boolean(chosen.gota) };
    const Offline = window.LabLogOffline;
    let result;
    let copied = false; // checked in this browser's copy of the log, with no Engine to ask (Principle V)
    try {
      if (!Offline.out()) result = await LabLog.api("POST", `/overlays/${overlay.id}/check`, body);
    } catch (e) {
      if (e.status !== 0) return clearNote();
    }
    if (!result) {
      result = await Offline.check(overlay, operation, fields);
      copied = true;
    }
    if (ask !== asked) return; // the operator has typed more since
    // Only what needs attention is shown: a dupe, a QSO that won't count, a
    // bad exchange, and which bands and modes a station was already worked on.
    const problems = result.problems.filter((p) => !/is missing\.$/.test(p.message)).map((p) => p.message);
    const call = callText(fields.find((f) => f.name === "CALL").value);
    const where = copied ? " (From this browser's copy of the log: the Engine can't be reached.)" : "";
    if (result.status === "dupe") {
      const first = result.dupes[0];
      const when = first.qso_start ? ` at ${first.qso_start.slice(11, 16)} UTC` : "";
      say(`DUPE: ${call} was already worked on ${result.band} ${result.mode_group}${when}, by ${first.operator}. You can still store it.${where}`,
        { warn: true, problems });
    } else if (result.status === "not_counted") {
      say(result.message, { warn: true, problems });
    } else if (result.status === "new" && result.worked.length) {
      const before = [...new Set(result.worked.filter((w) => w.band && w.mode_group).map((w) => `${w.band} ${w.mode_group}`))];
      say(before.length ? `${call} was already worked on ${before.join(", ")}.${where}` : "", { problems });
    } else {
      say("", { problems });
    }
  }

  // -- Wiring ----------------------------------------------------------------

  document.addEventListener("loglab:layout-loaded", async (event) => {
    const loaded = await load();
    if (loaded && event.detail?.signedIn) document.dispatchEvent(new CustomEvent("loglab:signed-in"));
  });
  document.addEventListener("loglab:overlays-changed", load); // the overlay editor saved one
  document.addEventListener("loglab:log-loaded", () => {
    showTally();
    // Another station may just have worked the call typed here. Not while
    // this QSO is being stored: it would be called a dupe of itself.
    if (!$("#entry button[type=submit]").disabled) check();
  });
  document.addEventListener("loglab:entry-reset", () => {
    clearTimeout(checkTimer);
    asked += 1; // an answer still on its way is about the QSO that has gone
    timeTyped = false;
    for (const { input } of drawn) input.value = "";
    clearNote();
  });
  for (const name of ["CALL", "BAND", "MODE", "CLASS", "ARRL_SECT", "SIG_INFO"]) {
    for (const type of ["input", "change"]) form[name].addEventListener(type, check);
  }
  for (const name of ["QSO_DATE", "TIME_ON"]) form[name].addEventListener("input", () => { timeTyped = true; });
  // Every QSO is stamped with the moment it is stored, in every overlay,
  // unless the operator typed a date or time (logging a QSO made earlier).
  // Until then the boxes keep up with the clock, so what they show is what
  // will be stored.
  function stampNow() {
    if (timeTyped) return;
    const now = new Date().toISOString();
    const date = now.slice(0, 10);
    const time = now.slice(11, 16).replace(":", "");
    if (form.QSO_DATE.value !== date) form.QSO_DATE.value = date;
    if (form.TIME_ON.value !== time) form.TIME_ON.value = time;
  }
  form.addEventListener("submit", stampNow, { capture: true });
  setInterval(stampNow, 1000);
  // Now puts a typed time back to the clock, and the boxes follow it again.
  $("#now").addEventListener("click", () => { timeTyped = false; });

  // Another position may have set up or ended an operation since.
  $("#menu-open").addEventListener("click", () => { if (LabLog.session()) load(); });
  $("#op-choice").addEventListener("change", (event) => {
    useOperation(byId(operations, event.target.value), false);
  });
  $("#op-gota").addEventListener("change", (event) => useOperation(operation, event.target.checked));
  // Another part of the page (demo mode) asks this browser to log in an operation.
  document.addEventListener("loglab:use-operation", async (event) => {
    await load();
    const next = byId(operations, event.detail.id);
    if (next) useOperation(next, false);
  });
  $("#op-new").addEventListener("click", () => openSetup(null));
  $("#op-edit").addEventListener("click", () => openSetup(operation));
  setup.overlay.addEventListener("change", () => { renderSent({}); renderLimits(null); });
  setup.starts_day.addEventListener("input", followStart);
  for (const name of ["starts_time", "ends_day", "ends_time"]) setup[name].addEventListener("input", showWhen);
  setup.addEventListener("submit", (event) => saveSetup(event));
  $("#op-end").addEventListener("click", (event) => {
    if (editing && confirm(`End ${editing.name}? Its QSOs stay in the log; no new QSOs can be logged in it.`)) saveSetup(event, true);
  });
  $("#op-archive").addEventListener("click", archive);
  $("#op-cancel").addEventListener("click", () => dialog.close());
})();
