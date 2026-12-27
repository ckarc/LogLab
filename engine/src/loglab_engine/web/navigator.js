// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The QSO navigator: from New QSO, step back through the operator's own
// latest QSOs and fix one where it would have been typed (brian, 2026-12-27).
// The arrows in the box's title, Page Up and Ctrl+Q go one QSO back; Page
// Down goes forward again, and past the newest is the blank New QSO.
//
// A QSO being changed has a form of its own, in New QSO's place with the same
// boxes in the same order. New QSO itself is only hidden, so a half-typed
// contact, its serial number, the clock and the radio carry on untouched
// behind it, and nothing that fills in New QSO (the radio, a callbook) can
// reach into a QSO already logged. Saving goes through the versioned, audited
// path (Principle VII), and changes only the fields the operator changed: every
// other field the QSO holds is sent back exactly as it was.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const box = $('.module[data-module="entry"]');
  const entry = $("#entry");
  const form = $("#revise");
  const grid = $(".grid", form);
  const older = $("#nav-older");
  const newer = $("#nav-newer");
  const note = $("#nav-note");
  const LATEST = 100; // how far back the arrows go; the Log's pencil opens any QSO
  // Boxes New QSO fills in by itself: they alone don't make a half-typed QSO.
  const FILLED_IN = new Set(["QSO_DATE", "TIME_ON", "BAND", "MODE", "SUBMODE", "FREQ"]);
  const REPORTS = new Set(["RST_SENT", "RST_RCVD"]);

  let overlay = null; // the overlay New QSO is showing (overlay.js)
  let latest = []; // the operator's own QSOs, newest first, as of stepping back
  let at = -1; // which of them is open; -1 is New QSO
  let qso = null; // the open QSO, as the Engine last gave it
  let boxes = []; // { input, names, part, was }: one for each box of the form
  let owner = null; // who opened it
  let cameFrom = null; // where the cursor was in New QSO
  let saving = false;

  const editing = () => qso !== null;
  const changed = () => boxes.filter((b) => b.input.value !== b.was);
  const mayLog = () => Boolean(LabLog.session()?.permissions?.includes("log"));

  function say(text) {
    note.textContent = text;
    note.hidden = !text;
  }

  function problem(text) {
    $(".error", form).textContent = text;
  }

  // -- The form ------------------------------------------------------------

  document.addEventListener("loglab:overlay-shown", (event) => { overlay = event.detail.overlay; });

  // The same boxes New QSO shows now, in the same order. `names` are the ADIF
  // fields a box can hold: one, or several for a box that takes either kind,
  // like the 10 Meter contest's state or serial.
  function build() {
    const parts = new Map((overlay?.exchange?.received || []).map((p) => [p.box || p.field, p]));
    boxes = [];
    grid.replaceChildren();
    for (const from of entry.querySelectorAll(".grid > label:not([hidden])")) {
      const model = $("input[name], select[name]", from);
      if (!model) continue;
      const part = parts.get(model.name) || null;
      const input = model.cloneNode(true);
      input.value = "";
      for (const a of ["role", "aria-autocomplete", "aria-controls", "aria-expanded", "aria-activedescendant"]) input.removeAttribute(a);
      const label = document.createElement("label");
      label.classList.toggle("wide", from.classList.contains("wide"));
      label.append(from.firstChild.textContent);
      if (model.name === "CALL") {
        const field = document.createElement("span");
        field.className = "zero-field";
        const mirror = Object.assign(document.createElement("span"), { className: "zero-mirror" });
        mirror.setAttribute("aria-hidden", "true");
        field.append(input, mirror);
        label.append(field);
        for (const type of ["input", "scroll", "keyup", "select"]) input.addEventListener(type, () => LabLog.showCallZeros(input));
      } else {
        label.append(input);
      }
      grid.append(label);
      boxes.push({ input, part, names: part?.either?.length ? part.either.map((k) => k.field) : [model.name], was: "" });
      if (input.tagName === "INPUT" && part && (part.sections || part.choices?.length)) {
        window.LabLogPicklist.forPart(part).then((source) => {
          if (!input.isConnected) return;
          input.maxLength = Math.max(input.maxLength, 30); // a name typed to search
          window.LabLogPicklist.attach(input, source, { entry: true });
        }, () => {}); // no list: the code can still be typed
      }
    }
  }

  const valueOf = (name) => qso.fields.find((f) => f.name.toUpperCase() === name)?.value || "";

  // What a box shows for the open QSO.
  function shownIn({ input, names }) {
    const name = names[0];
    if (name === "QSO_DATE") return valueOf(name).replace(/^(\d{4})(\d{2})(\d{2})$/, "$1-$2-$3");
    if (name === "TIME_ON") return valueOf(name).slice(0, 4);
    if (name === "BAND") return valueOf(name).toLowerCase();
    if (name === "MODE") {
      const submode = valueOf("SUBMODE").toUpperCase();
      return LabLog.submodeOf[submode] ? submode : valueOf(name).toUpperCase();
    }
    return names.map(valueOf).find(Boolean) || "";
  }

  function fill() {
    for (const b of boxes) {
      const value = shownIn(b);
      if (b.input.tagName === "SELECT" && ![...b.input.options].some((o) => o.value === value)) {
        // A band or mode the list doesn't offer is shown as it is, never swapped for one that is.
        b.input.append(Object.assign(document.createElement("option"), { value, textContent: value || "(none)" }));
      }
      b.input.value = value;
      b.was = b.input.value;
      if (b.names[0] === "CALL") LabLog.showCallZeros(b.input);
    }
    const time = valueOf("TIME_ON");
    const what = $("#revise-what");
    what.replaceChildren("Editing ", LabLog.callsign(valueOf("CALL") || "a QSO with no call"));
    if (time) what.append(`, ${time.slice(0, 2)}:${time.slice(2, 4)} UTC`);
    what.append(` · ${at === 0 ? "your last QSO" : `${at + 1} back`}`);
    if (valueOf("STX")) what.append(` · sent ${valueOf("STX")}`);
    problem("");
  }

  // Where fixes are most often made: the first exchange box in a contest
  // (not the signal report), else the call.
  function focusFirst() {
    const first = boxes.find((b) => b.part && !REPORTS.has(b.names[0])) || boxes.find((b) => b.names[0] === "CALL") || boxes[0];
    first.input.focus();
    if (first.input.tagName === "INPUT") first.input.select();
  }

  function show() {
    const on = editing();
    box.classList.toggle("revising", on);
    form.hidden = !on;
    newer.disabled = !on;
    older.disabled = !mayLog();
  }

  // -- Stepping --------------------------------------------------------------

  async function ownLatest() {
    const params = new URLSearchParams({ mine: "true", limit: String(LATEST), sort: "entered", newest_first: "true" });
    const operation = LabLog.layout().operation;
    if (operation) params.set("operation", operation.id);
    return LabLog.api("GET", `/qsos?${params}`);
  }

  function open(index) {
    at = index;
    qso = latest[index];
    fill();
    show();
    focusFirst();
  }

  function leave() {
    if (!editing()) return;
    qso = null;
    at = -1;
    latest = [];
    show();
    const back = cameFrom && cameFrom.isConnected && !cameFrom.closest("label")?.hidden ? cameFrom : entry.CALL;
    cameFrom = null;
    back.focus();
  }

  async function step(back) {
    if (saving || !mayLog() || box.classList.contains("off")) return;
    say("");
    if (editing()) {
      if (changed().length) {
        problem("Press Enter to save this change, or Esc to drop it, before moving on.");
        return;
      }
      const next = at + (back ? 1 : -1);
      if (next < 0) leave();
      else if (next < latest.length) open(next);
      else {
        say(latest.length === LATEST ? `That's as far back as this goes (${LATEST} QSOs). The pencil in the Log opens any QSO.`
          : "That's your first QSO here.");
      }
      return;
    }
    if (!back) return;
    cameFrom = entry.contains(document.activeElement) ? document.activeElement : null;
    // Keys typed while the Engine answers must not land in the contact being made.
    if (cameFrom) cameFrom.blur();
    const stay = (why) => {
      say(why);
      (cameFrom || entry.CALL).focus();
      cameFrom = null;
    };
    try {
      latest = await ownLatest();
    } catch (e) {
      stay(e.status === 0 ? "The Engine can't be reached, so earlier QSOs can't be opened right now." : e.message);
      return;
    }
    if (!latest.length) {
      stay("You have no QSOs here yet.");
      return;
    }
    owner = LabLog.session()?.operator;
    build();
    open(0);
  }

  // One step at a time, in the order the keys were pressed.
  let steps = Promise.resolve();
  function go(back) {
    steps = steps.then(() => step(back)).catch((e) => say(e.message));
  }

  // -- Saving ------------------------------------------------------------------

  // The QSO's fields with only the changed boxes' fields replaced. An emptied
  // box takes its field away; the rest stay as they are, in their order.
  function revised() {
    const fields = qso.fields.map(({ name, value, type }) => ({ name, value, type }));
    const put = (name, value) => {
      const i = fields.findIndex((f) => f.name.toUpperCase() === name);
      if (!value) {
        if (i >= 0) fields.splice(i, 1);
      } else if (i >= 0) {
        fields[i] = { ...fields[i], value };
      } else {
        fields.push({ name, value, type: null });
      }
    };
    for (const { input, names, part } of changed()) {
      const value = input.value.trim();
      if (names[0] === "QSO_DATE") put("QSO_DATE", value.replaceAll("-", ""));
      else if (names[0] === "TIME_ON") put("TIME_ON", value.replace(":", ""));
      else if (names[0] === "MODE") {
        const main = LabLog.submodeOf[value];
        put("MODE", main || value);
        put("SUBMODE", main ? value : "");
      } else if (part?.either?.length) {
        for (const name of names) put(name, "");
        if (value) put(window.LabLogDrawnBoxes.fieldFor(part, value), value);
      } else {
        put(names[0], value);
      }
    }
    return fields;
  }

  async function save(event) {
    event.preventDefault();
    if (saving || !editing()) return;
    if (!changed().length) {
      leave();
      return;
    }
    const freq = boxes.find((b) => b.names[0] === "FREQ")?.input.value.trim();
    if (freq && !/^\d+(\.\d+)?$/.test(freq)) {
      problem("Frequency is in MHz, like 14.205");
      return;
    }
    if (LabLog.session()?.operator !== owner) {
      problem(`This QSO was opened by ${owner}. Press Esc and open it again.`);
      return;
    }
    saving = true;
    problem("");
    const button = $("button[type=submit]", form);
    button.disabled = true;
    try {
      await LabLog.api("PUT", `/qsos/${qso.id}`, { base_version: qso.version, fields: revised(), note: null });
      leave();
      document.dispatchEvent(new CustomEvent("loglab:log-changed"));
    } catch (e) {
      if (e.status === 409) await showNow();
      else problem(e.status === 0 ? "The Engine can't be reached. Your change is still here: press Enter to try again." : e.message);
    } finally {
      saving = false;
      button.disabled = false;
    }
  }

  // Someone else changed the QSO meanwhile: show it as it now stands, never
  // writing over their change.
  async function showNow() {
    try {
      const now = await LabLog.api("GET", `/qsos/${qso.id}`);
      if (now.deleted) {
        leave();
        say("That QSO was deleted meanwhile. Show deleted in the Log lists it.");
        return;
      }
      qso = now;
      latest[at] = now;
      fill();
      problem("This QSO was changed somewhere else first. It is shown as it is now: make your change again.");
      focusFirst();
    } catch (e) {
      problem(e.message);
    }
  }

  // -- Keys ------------------------------------------------------------------------

  // Firefox on Linux quits on Ctrl+Q before a page hears of it, so there the
  // page teaches Page Up instead. With that quit key turned off in Firefox,
  // Ctrl+Q reaches the page and works like everywhere else.
  const ua = navigator.userAgent;
  const QUITS = /Firefox\//.test(ua) && /Linux/.test(ua) && !/Android/.test(ua);
  const QUIT_NOTE_KEY = "loglab.quit-note-hidden";

  document.addEventListener("keydown", (event) => {
    if (event.altKey || event.metaKey || event.shiftKey || event.isComposing) return;
    const quick = event.ctrlKey && event.key.toLowerCase() === "q";
    const page = !event.ctrlKey && (event.key === "PageUp" || event.key === "PageDown");
    if (!quick && !page) return;
    if (document.querySelector("dialog[open]") || $("#app").hidden || box.classList.contains("off")) return;
    // Page Up and Page Down scroll the page as usual, except from inside this box.
    if (page && !box.contains(document.activeElement)) return;
    event.preventDefault();
    event.stopPropagation(); // not for an open pick list or drop-down
    if (!event.repeat) go(quick || event.key === "PageUp");
  }, { capture: true });

  form.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented || event.isComposing || saving) return;
    event.preventDefault();
    leave();
  });

  older.title = QUITS ? "Your last QSO, to fix it (Page Up)" : "Your last QSO, to fix it (Ctrl+Q or Page Up)";
  newer.title = "Forward again, and back to New QSO (Page Down)";
  // The cursor stays in its box, so the arrows know where it was.
  for (const button of [older, newer]) button.addEventListener("pointerdown", (event) => event.preventDefault());
  older.addEventListener("click", () => go(true));
  newer.addEventListener("click", () => go(false));
  $("#revise-cancel").addEventListener("click", () => { if (!saving) leave(); });
  form.addEventListener("submit", save);
  form.addEventListener("input", () => problem(""));
  entry.addEventListener("input", () => say(""));
  LabLog.typeCapitals(form);
  document.addEventListener("loglab:layout-loaded", () => {
    // Signed in: another operator starts from a blank New QSO.
    if (editing() && LabLog.session()?.operator !== owner) leave();
    show();
  });
  show();

  function quitNoteHidden() {
    try {
      return localStorage.getItem(QUIT_NOTE_KEY) === "yes";
    } catch { return false; }
  }
  $("#quit-note").hidden = !QUITS || quitNoteHidden();
  $("#quit-note-hide").addEventListener("click", () => {
    $("#quit-note").hidden = true;
    try {
      localStorage.setItem(QUIT_NOTE_KEY, "yes");
    } catch { /* it shows again next time */ }
  });

  // -- Leaving the page -------------------------------------------------------------

  // Closing the page, or quitting the browser, with a contact half typed or a
  // change not saved asks first. The browser words the question itself.
  window.addEventListener("beforeunload", (event) => {
    if ($("#app").hidden) return;
    const halfTyped = LabLog.entryFields().some((f) => !FILLED_IN.has(f.name));
    if (halfTyped || (editing() && changed().length)) event.preventDefault();
  });
})();
