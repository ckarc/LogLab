// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The serial number to send, in a contest that numbers its QSOs. The
// Engine's serial number engine hands out every number (brian's rules,
// 2026-12-27): this position holds one for the QSO it is about to make and
// shows it as "Send 42" before the contact starts. Store logs the QSO with
// that number; then the next one is fetched. Once a call has been typed the
// number may have gone out on the air, so Esc retires it for good and a new
// one is fetched. Esc on an empty form keeps it. The attempt that holds the
// number travels with the QSO in the browser's journal, so a QSO sent again
// after a dropped link keeps its one number (Principle XV).
//
// When the Engine can't be reached, the number already held still goes with
// the QSO being made; after that the box says there is no number until the
// Engine answers again. Only a contest whose template allows blocks holds
// spare numbers ahead for that.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const form = $("#entry");
  const RETRY_MS = 5000;
  const BAND_SCOPES = ["band", "mode", "band_mode"];

  const box = document.createElement("p");
  box.id = "serial-send";
  box.className = "serial-send";
  box.setAttribute("aria-live", "polite");
  box.hidden = true;
  form.prepend(box);

  let op = null; // the operation, when it numbers its QSOs
  let serial = null; // its overlay's serial settings
  let held = null; // { attempt, number, scope, transmitted }
  let spares = []; // more held numbers, only where blocks are allowed
  let retry = null;
  let asking = false;

  const holds = (when, sent) => !when || Object.entries(when).every(([key, values]) => values.includes(String(sent?.[key] || "").toUpperCase()));
  const key = () => `loglab.serial.${op.id}`;

  function save() {
    try {
      localStorage.setItem(key(), JSON.stringify({ held, spares }));
    } catch {
      // A browser that can't keep it asks the Engine again: same attempt or a new one.
    }
  }

  function restore() {
    try {
      const kept = JSON.parse(localStorage.getItem(key()) || "null");
      held = kept?.held || null;
      spares = kept?.spares || [];
    } catch {
      held = null;
      spares = [];
    }
  }

  function render(problem = "") {
    box.hidden = !op;
    if (!op) return;
    box.replaceChildren();
    box.classList.toggle("warn", !held);
    if (held) {
      const number = document.createElement("strong");
      number.textContent = String(held.number);
      box.append("Send ", number);
      box.title = `Serial number ${held.number} (${held.scope}), handed out by the Engine to this QSO.`;
    } else {
      box.append(problem || "Getting a serial number...");
      box.title = "";
    }
  }

  // A random (version 4) UUID; crypto.randomUUID needs https, which a
  // station on its own network may not have.
  function uuid() {
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    const hex = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }
  const onAir = () => ({
    band: form.BAND.value ? form.BAND.value.toLowerCase() : undefined,
    mode: form.MODE.value || undefined,
  });

  async function ask(count) {
    const attempts = Array.from({ length: count }, uuid);
    const got = await LabLog.api("POST", `/operations/${op.id}/serials`, { attempts, ...onAir() });
    return got.map((r) => ({ attempt: r.attempt, number: r.number, scope: r.scope, transmitted: r.state === "transmitted" }));
  }

  // Make sure this position holds a number, and its spares where allowed.
  async function fill() {
    if (!op || asking) return;
    clearTimeout(retry);
    asking = true;
    const forOp = op.id;
    try {
      if (held) {
        // Still open? A number used or retired elsewhere (another window) is let go.
        const now = await LabLog.api("GET", `/operations/${op.id}/serials/${held.attempt}`).catch((e) => {
          if (e.status === 404) return null;
          throw e;
        });
        if (forOp !== op?.id) return;
        if (!now || now.state === "committed" || now.state === "abandoned") held = null;
      }
      if (!held && spares.length) held = spares.shift();
      if (!held) [held] = await ask(1);
      const want = serial.blocks || 0;
      if (spares.length < want) spares.push(...await ask(want - spares.length));
      if (forOp !== op?.id) return;
      save();
      render();
    } catch (e) {
      if (forOp !== op?.id) return;
      const unreachable = e.status === 0 || e.status >= 500;
      // A number already held still goes with this QSO while the Engine is away.
      if (held) render();
      else render(unreachable ? "No serial: Engine unreachable" : `No serial: ${e.message}`);
      if (unreachable) retry = setTimeout(fill, RETRY_MS);
    } finally {
      asking = false;
    }
  }

  // Retire a held number for good: it may have been sent.
  function retire(entry, reason) {
    if (!entry) return;
    LabLog.api("POST", `/operations/${op.id}/serials/${entry.attempt}/abandon`, { reason }).catch(() => {
      // Unreachable: it stays reserved and unused, a gap either way; it is never handed out again.
    });
  }

  function markSent() {
    if (!held || held.transmitted || !form.CALL.value.trim()) return;
    if (window.LabLogKeyed?.maybe(form.CALL.value)) return; // maybe a frequency, band or mode, not a call (keyed.js)
    held.transmitted = true;
    save();
    LabLog.api("POST", `/operations/${op.id}/serials/${held.attempt}/transmitted`).catch(() => {});
  }

  document.addEventListener("loglab:overlay-shown", (event) => {
    const { overlay, operation } = event.detail;
    const numbered = operation && overlay?.exchange?.serial && holds(overlay.exchange.serial.when, operation.sent);
    clearTimeout(retry);
    op = numbered ? operation : null;
    serial = numbered ? overlay.exchange.serial : null;
    held = null;
    spares = [];
    if (op) {
      restore();
      render();
      fill();
    } else {
      render();
    }
  });

  form.CALL.addEventListener("input", markSent);

  // A number belongs to its band or mode when the contest numbers each apart:
  // a new band or mode needs a number from that sequence.
  for (const name of ["BAND", "MODE"]) {
    form[name].addEventListener("change", () => {
      if (!op || !BAND_SCOPES.includes(serial.scope)) return;
      retire(held, "band or mode changed");
      for (const spare of spares) retire(spare, "band or mode changed");
      held = null;
      spares = [];
      save();
      render();
      fill();
    });
  }

  document.addEventListener("loglab:entry-reset", (event) => {
    if (!op) return;
    if (event.detail?.cleared) {
      // Esc or Clear: once a call was typed the number may have been sent.
      if (held?.transmitted) {
        retire(held, "QSO abandoned");
        held = null;
      }
    } else {
      held = null; // stored (or journaled) with this QSO
    }
    save();
    render();
    fill();
  });

  // The attempt whose number goes with the QSO being stored (app.js).
  window.LabLogSerial = Object.freeze({
    attempt: () => (op && held ? held.attempt : null),
  });
})();
