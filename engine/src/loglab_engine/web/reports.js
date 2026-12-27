// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Space fills in the usual signal reports on New QSO (brian, 2026-12-27): 599
// on CW, RTTY and PSK, 59 on phone. Space in the Call box fills both reports
// left empty and moves on: in a contest to the first exchange box, otherwise
// to RST sent, picked out so another report can be typed over it. Space in a
// report box fills it if it is empty, and goes to the next box. A mode with no
// usual report, like FT8's in dB, is never filled. Nothing is filled until the
// operator presses Space, and a report they typed is never replaced.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const form = $("#entry");
  const REPORTS = ["RST_SENT", "RST_RCVD"];
  const USUAL = { CW: "599", RTTY: "599", PSK: "599", SSB: "59", FM: "59", AM: "59", DIGITALVOICE: "59" };
  let received = []; // the exchange the overlay asks for (overlay.js)

  document.addEventListener("loglab:overlay-shown", (event) => { received = event.detail.overlay?.exchange?.received || []; });

  const shown = (input) => Boolean(input) && !input.closest("label").hidden;
  const usual = () => USUAL[form.MODE.value] || "";

  function fill(names) {
    for (const name of names) {
      const input = form[name];
      if (!shown(input) || input.value.trim() || !usual()) continue;
      input.value = usual();
      input.dataset.usual = input.value;
    }
  }

  function goTo(input) {
    if (!input) return;
    input.focus();
    if (input.tagName === "INPUT") input.select();
  }

  form.addEventListener("keydown", (event) => {
    if (event.key !== " " || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey || event.isComposing) return;
    const from = event.target;
    if (from.name !== "CALL" && !REPORTS.includes(from.name)) return; // a space is typed as usual
    event.preventDefault(); // calls and reports hold no spaces
    if (from.name === "CALL") {
      if (!from.value.trim()) return;
      fill(REPORTS);
      const exchange = received.map((p) => form[p.box || p.field]).find((input) => shown(input) && !REPORTS.includes(input.name));
      goTo(exchange || REPORTS.map((name) => form[name]).find(shown));
      return;
    }
    fill([from.name]);
    const boxes = [...form.querySelectorAll(".grid > label:not([hidden])")]
      .map((label) => $("input[name], select[name]", label)).filter(Boolean);
    goTo(boxes[boxes.indexOf(from) + 1]);
  });

  // The mode changed after the reports were filled in (the radio moved, say):
  // one still as filled follows it.
  form.MODE.addEventListener("change", () => {
    for (const name of REPORTS) {
      const input = form[name];
      if (!input.dataset.usual || input.value !== input.dataset.usual) continue;
      input.value = usual();
      input.dataset.usual = input.value;
    }
  });
  document.addEventListener("loglab:entry-reset", () => { for (const name of REPORTS) delete form[name].dataset.usual; });
})();
