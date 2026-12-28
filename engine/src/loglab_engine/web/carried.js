// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The exchange a station sent before, offered when it is worked again (brian,
// 2026-12-28): its class and section from its 20 m QSO, say, on 40 m. The
// Engine finds the values (contests/carried.py) once the operator leaves the
// Call box, and only empty boxes are filled.
//
// They are what was logged earlier, not what was received now, and the two are
// never mixed up (brian's rule): a box filled this way looks different and a
// line says where it came from, until the operator confirms it by going on
// from the box with Tab or Enter, or types over it. A QSO is not stored while
// any is unconfirmed.
//
// Anything else that can work out part of an exchange uses the same marking
// through LabLogUnheard.offer, so New QSO has one way of showing it.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const form = $("#entry");
  const note = $("#carried-note");
  let overlay = null;
  let operation = null;
  const RANK = { call: 1, earlier: 2 }; // what the station sent before beats a guess from its call
  let asked = ""; // the call the Engine was last asked about
  let forCall = ""; // the call the boxes were filled for
  let filled = new Map(); // input -> {source, label, from}, while unconfirmed
  let settled = new Set(); // boxes the operator has had a say in for this call, even to empty them
  let filling = false;
  let warned = false; // Store was pressed once with some unconfirmed

  document.addEventListener("loglab:overlay-shown", (event) => {
    ({ overlay, operation } = event.detail);
    clear();
  });

  const shown = (input) => Boolean(input) && input.isConnected && !input.closest("label").hidden;
  const waiting = () => [...filled.keys()].filter(shown);

  // The box as if typed in, so its pick list and the dupe check follow.
  function put(input, value) {
    filling = true;
    input.value = value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    filling = false;
  }

  function origin(c) {
    const when = c.qso_start || "";
    if (c.source === "operation") return `the ${c.band ? `${c.band} ` : ""}QSO${when ? ` at ${when.slice(11, 16)} UTC` : ""}`;
    return `${c.contest_id}${when ? ` ${when.slice(0, 4)}` : ""}`;
  }

  function tell() {
    const boxes = waiting();
    note.hidden = !boxes.length;
    note.classList.toggle("warn", warned && boxes.length > 0);
    if (!boxes.length) return;
    const by = new Map(); // where from -> labels
    for (const input of boxes) {
      const { from, label } = filled.get(input);
      by.set(from, [...(by.get(from) || []), label]);
    }
    const what = [...by].map(([from, labels]) => `${labels.join(" and ")} from ${from}`).join("; ");
    note.textContent = `Not heard yet: ${what}. ${warned ? "Press Enter in the box, or Store QSO again, if that's what you heard." : "Tab or Enter confirms."}`;
  }

  function confirmed(input) {
    settled.add(input);
    if (!filled.delete(input)) return;
    input.classList.remove("unheard");
    tell();
  }

  function clear() {
    for (const input of filled.keys()) input.classList.remove("unheard");
    filled = new Map();
    settled = new Set();
    asked = "";
    forCall = "";
    warned = false;
    tell();
  }

  // Another call: what was filled in for the last one goes, unless confirmed.
  function takeBack() {
    const boxes = [...filled.keys()];
    clear();
    for (const input of boxes) put(input, "");
  }

  // Fill boxes with values nobody has heard yet. `values` is {box name: value},
  // `from` says where they are from ("the call"), or is {box name: words}.
  // Null takes back what this source filled in. Only empty boxes are filled,
  // or ones a lower-ranked source filled; never one the operator has had a say in.
  function offer(source, values, from) {
    for (const [input, was] of [...filled]) {
      if (was.source !== source || values?.[input.name]) continue;
      filled.delete(input);
      input.classList.remove("unheard");
      put(input, "");
    }
    for (const [box, value] of Object.entries(values || {})) {
      const input = form.elements[box];
      if (!value || !shown(input) || settled.has(input)) continue;
      const was = filled.get(input);
      if (was ? RANK[was.source] > RANK[source] : input.value.trim()) continue;
      const label = input.closest("label").firstChild.textContent.trim();
      forCall = form.CALL.value.trim().toUpperCase();
      filled.set(input, { source, label, from: typeof from === "string" ? from : from[box] });
      input.classList.add("unheard");
      put(input, value);
      if (document.activeElement === input) input.select(); // typing replaces it
    }
    tell();
  }
  window.LabLogUnheard = { offer };

  async function ask() {
    const call = form.CALL.value.trim().toUpperCase();
    if (call === asked) return;
    offer("earlier", null);
    asked = "";
    if (!overlay?.contest_id || !/^[A-Z0-9/]*[0-9][A-Z0-9/]*[A-Z][A-Z0-9/]*$/.test(call)) return;
    asked = call;
    const params = new URLSearchParams({ call });
    if (operation) params.set("operation", operation.id);
    let found;
    try {
      found = await LabLog.api("GET", `/overlays/${overlay.id}/carried?${params}`);
    } catch {
      return; // no Engine, nothing to offer: logging works the same (Principle V)
    }
    if (asked !== call || form.CALL.value.trim().toUpperCase() !== call) return; // the operator moved on
    offer(
      "earlier",
      Object.fromEntries(found.map((c) => [c.box, c.value])),
      Object.fromEntries(found.map((c) => [c.box, origin(c)])),
    );
  }

  form.CALL.addEventListener("change", ask);
  form.CALL.addEventListener("input", () => {
    if ((forCall || asked) && form.CALL.value.trim().toUpperCase() !== (forCall || asked)) takeBack();
  });
  // Typed over, or picked from a list or the map: that is the operator's word.
  form.addEventListener("input", (event) => { if (!filling) confirmed(event.target); });

  form.addEventListener("keydown", (event) => {
    if (event.shiftKey || event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    if (event.key === "Tab" || event.key === "Enter") confirmed(event.target);
  }, { capture: true });
  // A second press of Store QSO with the mouse or a finger confirms the rest
  // (a key press on the button counts none, so it has detail 0).
  $("button[type=submit]", form).addEventListener("click", (event) => {
    if (warned && event.detail > 0) for (const input of waiting()) confirmed(input);
  });

  form.addEventListener("submit", (event) => {
    const [first] = waiting();
    if (!first) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    warned = true;
    tell();
    first.focus();
    first.select();
  }, { capture: true });

  document.addEventListener("loglab:entry-reset", clear);
})();
