// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Where a call is, worked out from the call: its country, CQ zone and ITU
// zone, shown under New QSO's Call box as it is typed (brian, 2026-12-27).
// The Engine works them out, with no internet (Principles I and V), and adds
// them to the QSO itself when it is stored, marked as worked out from the call.
//
// In a contest where the zone is what the other station sends (CQ WW, IARU),
// the Engine never adds it. There the zone is only offered for its box, as not
// heard yet, until the operator confirms it (carried.js, Principle XX).
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const form = $("#entry");
  const line = $("#call-place");
  const CALL = /^[A-Z0-9]+(\/[A-Z0-9]+)*$/;
  const PAUSE_MS = 200;
  const BASIS = {
    prefix: "from the call's prefix and number",
    listed: "from the Country Files' entry for this call",
    state: "from the call and the state logged",
    license: "from the call and the state on its license",
  };
  let received = new Set(); // the zone fields the contest's exchange receives
  let asked = ""; // the call and state last asked about
  let timer = null;

  // The state is only known where New QSO shows its box.
  const state = () => (form.STATE.closest("label").hidden ? "" : form.STATE.value.trim().toUpperCase());

  function offer(found) {
    const boxes = {};
    if (found?.cq_zone && received.has("CQZ")) boxes.CQZ = String(found.cq_zone);
    if (found?.itu_zone && received.has("ITUZ")) boxes.ITUZ = String(found.itu_zone);
    window.LabLogUnheard?.offer("call", Object.keys(boxes).length ? boxes : null, "the call");
  }

  function show(found) {
    const parts = !found?.country ? [] : [
      found.country,
      found.cq_zone ? `CQ ${found.cq_zone}` : "",
      found.itu_zone ? `ITU ${found.itu_zone}` : "",
    ].filter(Boolean);
    line.textContent = parts.length ? `${parts.join(" · ")} · from the call` : "";
    line.title = parts.length ? `Worked out ${BASIS[found.basis]}, not heard. ${found.source}, ${found.released}.` : "";
    offer(found);
  }

  async function find() {
    clearTimeout(timer);
    const call = form.CALL.value.trim().toUpperCase();
    // A band, mode or frequency typed in the Call box is no call (keyed.js).
    const isCall = call.length > 2 && CALL.test(call) && /[A-Z]/.test(call) && !window.LabLogKeyed?.maybe(call);
    const now = isCall ? `${call} ${state()}` : "";
    if (now === asked) return;
    asked = now;
    if (!now) { show(null); return; }
    let found = null;
    try {
      const params = new URLSearchParams({ call });
      if (state()) params.set("state", state());
      found = await LabLog.api("GET", `/place?${params}`);
    } catch { /* the Engine is out of reach: it fills them in when the QSO gets there */ }
    if (asked === now) show(found);
  }

  function soon() {
    clearTimeout(timer);
    // What was offered was for the call as it was.
    if (`${form.CALL.value.trim().toUpperCase()} ${state()}` !== asked) offer(null);
    timer = setTimeout(find, PAUSE_MS);
  }

  form.CALL.addEventListener("input", soon);
  form.CALL.addEventListener("change", find);
  form.STATE.addEventListener("change", find);
  document.addEventListener("loglab:entry-reset", () => { clearTimeout(timer); asked = ""; show(null); });
  document.addEventListener("loglab:overlay-shown", (event) => {
    const parts = event.detail.overlay?.exchange?.received || [];
    received = new Set(parts.map((p) => p.field).filter((f) => f === "CQZ" || f === "ITUZ"));
    asked = "";
    find();
  });
})();
