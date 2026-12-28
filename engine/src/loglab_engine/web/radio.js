// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The radio at this station, live, as its Station Agent reports it. The Agent
// owns the radio and tells the Engine every change; the Engine streams it to
// the browsers signed in at this station (live.js; Principles IX and I). This page
// only listens: nothing here can tune the radio or key it.
//
// New QSO follows the radio: its frequency, band, and mode fill in as the
// radio changes (Principle X). A data mode is left as it is, since the radio
// only says "data" and the operator says FT8 or PSK31. Typing in one of those
// boxes stops it following the radio until the QSO is stored. A small label
// on New QSO and a line in the On air box show the radio and whether it is
// transmitting.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const form = $("#entry");
  const label = $("#radio-label");
  const line = $("#onair-radio");
  const fromRadio = $("#freq-from-radio");
  let state = null; // the latest word about this station's radio
  let typed = new Set(); // boxes the operator changed by hand since the last QSO

  const mhz = (hz) => (hz / 1e6).toFixed(6).replace(/0+$/, "").replace(/\.$/, "");

  function ensureOption(select, value) {
    if (![...select.options].some((o) => o.value === value)) {
      select.append(Object.assign(document.createElement("option"), { value, textContent: value }));
    }
  }

  function set(name, value) {
    const input = form[name];
    if (!input || typed.has(name) || input.value === value) return;
    if (input.tagName === "SELECT") ensureOption(input, value);
    input.value = value;
    input.dispatchEvent(new Event("change")); // the dupe check and On air hear of it
  }

  function follow() {
    const radio = state?.radio;
    fromRadio.hidden = !radio || typed.has("FREQ");
    if (!radio) return;
    set("FREQ", mhz(radio.frequency_hz));
    if (radio.band) set("BAND", radio.band);
    if (radio.adif_mode) set("MODE", radio.adif_mode);
  }

  function describe(radio) {
    const parts = [`${radio.mhz.replace(/(\.\d{3})(\d{3})$/, "$1.$2")} MHz`];
    if (radio.mode) parts.push(radio.mode);
    return parts.join(" ");
  }

  function txBadge(radio) {
    const badge = document.createElement("span");
    badge.className = `radio-tx ${radio.transmitting ? "on" : ""}`;
    badge.textContent = radio.transmitting ? "TX" : "RX";
    badge.title = radio.transmitting ? "The radio says it is transmitting" : "The radio says it is receiving";
    return badge;
  }

  function show() {
    const radio = state?.radio;
    label.hidden = !state?.heard;
    if (radio) {
      label.replaceChildren(`${radio.model} · ${describe(radio)} `);
      if (radio.transmitting !== null) label.append(txBadge(radio));
      label.title = `${radio.maker} ${radio.model}, through ${radio.path === "pretend" ? "the pretend radio" : radio.path}`;
      label.classList.remove("problem");
    } else if (state?.heard) {
      label.textContent = "Radio not answering";
      label.title = state.problem || "";
      label.classList.add("problem");
    }

    line.classList.toggle("problem", Boolean(state?.heard && !radio));
    if (!state) {
      line.textContent = "";
    } else if (!state.heard) {
      line.textContent = `No Station Agent is reporting a radio at ${state.station}.`;
    } else if (!radio) {
      line.textContent = `The Station Agent at ${state.station} can't read its radio: ${state.problem || "no reason given"}.`;
    } else {
      line.replaceChildren(
        Object.assign(document.createElement("strong"), { textContent: `${radio.maker} ${radio.model}` }),
        ` at ${state.station}: ${describe(radio)}${radio.band ? `, ${radio.band}` : ", out of band"} `,
      );
      if (radio.transmitting !== null) line.append(txBadge(radio));
    }
  }

  function heard(next) {
    const before = state?.radio;
    state = next;
    show();
    follow();
    // The On air list shows the radio's band and mode once it changes.
    if (before?.band !== next.radio?.band || before?.mode !== next.radio?.mode) {
      document.dispatchEvent(new CustomEvent("loglab:radio-changed", { detail: next }));
    }
  }

  document.addEventListener("loglab:live", (event) => heard(event.detail.rig)); // live.js
  // The Engine is out of reach, or nobody is signed in: the radio is unknown.
  document.addEventListener("loglab:live-lost", (event) => {
    if (event.detail.signedOut) state = null;
    else if (state?.heard) state = { ...state, heard: false, radio: null };
    else return;
    show();
    fromRadio.hidden = true;
  });

  // The operator typing in a box means they want what they typed.
  for (const name of ["FREQ", "BAND", "MODE"]) {
    form[name].addEventListener("input", () => {
      typed.add(name);
      if (name === "FREQ") fromRadio.hidden = true;
    });
  }
  // A stored QSO starts the next one following the radio again.
  document.addEventListener("loglab:entry-reset", () => {
    typed = new Set();
    follow();
  });
})();
