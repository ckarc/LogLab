// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Changing frequency, band or mode from the Call box, for a station with no
// radio connected (brian, 2026-12-27). Typed there, then Enter, Space or Tab:
//   14250 or 14.250   the frequency, in kHz or MHz, and its band
//   40m, 40 or 70cm   the band
//   CW, SSB, FT8      the mode (USB and LSB are SSB)
// The Call box empties for the call; nothing is stored. No callsign looks
// like any of these. It only fills in New QSO's own boxes, as picking from
// their lists does: nothing here can tune a radio (Principle IX).
//
// With no radio connected, the next QSO starts from this computer's last one:
// its frequency, band and mode (brian, 2026-12-28), kept in this browser so a
// reload changes nothing. A frequency carried over is marked "last QSO", since
// nobody has said it still holds. Once a radio reports, New QSO follows the
// radio instead (radio.js, Principle X).
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const form = $("#entry");
  const error = $(".error", form);
  // Band edges in kHz, for the bands New QSO can offer: the Engine's own
  // (rig.py), which a test holds this list to.
  const EDGES = {
    "2190m": [135.7, 137.8], "630m": [472, 479], "560m": [501, 504],
    "160m": [1800, 2000], "80m": [3500, 4000], "60m": [5060, 5450],
    "40m": [7000, 7300], "30m": [10100, 10150], "20m": [14000, 14350],
    "17m": [18068, 18168], "15m": [21000, 21450], "12m": [24890, 24990],
    "10m": [28000, 29700], "8m": [40000, 45000], "6m": [50000, 54000],
    "5m": [54000.001, 69900], "4m": [70000, 71000], "2m": [144000, 148000],
    "1.25m": [222000, 225000], "70cm": [420000, 450000], "33cm": [902000, 928000],
    "23cm": [1240000, 1300000], "13cm": [2300000, 2450000], "9cm": [3300000, 3500000],
    "6cm": [5650000, 5925000], "3cm": [10000000, 10500000], "1.25cm": [24000000, 24250000],
  };
  const SIDEBANDS = new Set(["USB", "LSB"]);
  const LAST_KEY = "loglab.last-qso-on"; // the last QSO's band, mode and frequency, in this browser
  const fromLast = $("#freq-from-last");
  let kept = null; // the frequency to keep: the operator's own, or the last QSO's
  let storing = null; // what the QSO being stored is on

  const offered = (select) => [...select.options].map((o) => o.value);
  const bandAt = (khz) => Object.keys(EDGES).find((b) => EDGES[b][0] <= khz && khz <= EDGES[b][1]) || null;
  const inMhz = (khz) => (khz / 1000).toFixed(6).replace(/0+$/, "").replace(/\.$/, "");

  // What the text asks for: { band, freq?, mode? }, { wrong } when it is a
  // number that is no band or frequency here, or null when it isn't one of these.
  function read(text) {
    const bands = offered(form.BAND);
    const modes = offered(form.MODE);
    const typed = text.trim().toUpperCase();
    const mode = SIDEBANDS.has(typed) ? "SSB" : typed;
    if (modes.includes(mode)) return { mode };
    if (SIDEBANDS.has(typed) || window.LabLog.usualModes.includes(typed)) return { wrong: `This operation doesn't take ${typed}.` };
    const named = /^\d+(\.\d+)?(M|CM)?$/.exec(typed);
    if (!named) return null;
    const band = (named[2] ? typed : `${typed}M`).toLowerCase();
    if (bands.includes(band)) return { band };
    if (named[2]) return { wrong: EDGES[band] ? `This operation doesn't take ${band}.` : `${typed} isn't a band.` };
    // From 1000 up it is read as kHz first (7074), below that as MHz first (14.074).
    const n = Number(typed);
    const ways = n >= 1000 ? [n, n * 1000] : [n * 1000, n];
    const found = ways.map((khz) => ({ band: bandAt(khz), freq: inMhz(khz) })).filter((w) => w.band);
    const good = found.find((w) => bands.includes(w.band));
    if (good) return good;
    if (found.length) return { wrong: `${found[0].freq} MHz is ${found[0].band}, which this operation doesn't take.` };
    return { wrong: `${typed} isn't a frequency in an amateur band. Type it in kHz, like 14250, or MHz, like 14.250.` };
  }

  // As if the operator had picked it: the radio, the dupe check, the serial
  // number and On air all hear of it.
  function set(input, value) {
    if (input.value === value) return;
    input.value = value;
    for (const type of ["input", "change"]) input.dispatchEvent(new Event(type, { bubbles: true }));
  }

  // True when the Call box held one of these, right or wrong, and not a call.
  function use() {
    const asked = read(form.CALL.value);
    if (!asked) return false;
    if (asked.wrong) {
      error.textContent = asked.wrong;
      form.CALL.select();
      return true;
    }
    error.textContent = "";
    if (asked.band) set(form.BAND, asked.band); // first: a new band drops the old band's frequency
    if (asked.freq) {
      set(form.FREQ, asked.freq);
      kept = asked.freq;
    }
    if (asked.mode) set(form.MODE, asked.mode);
    form.CALL.value = "";
    form.CALL.dispatchEvent(new Event("input", { bubbles: true }));
    form.CALL.focus();
    return true;
  }

  form.CALL.addEventListener("keydown", (event) => {
    if (![" ", "Tab", "Enter"].includes(event.key)) return;
    if (event.shiftKey || event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    if (!use()) return;
    event.preventDefault();
    event.stopPropagation(); // not Space's reports, nor Tab's next box
  });
  // Store QSO clicked with one of these in the Call box: it is not a QSO.
  form.addEventListener("submit", (event) => {
    if (!use()) return;
    event.preventDefault();
    event.stopImmediatePropagation();
  }, { capture: true });

  // A frequency belongs to its band: another band, however it was picked,
  // drops one that isn't in it.
  form.BAND.addEventListener("change", () => {
    const edges = EDGES[form.BAND.value];
    const outside = (mhz) => mhz && edges && !(edges[0] <= Number(mhz) * 1000 && Number(mhz) * 1000 <= edges[1]);
    if (outside(kept)) kept = null;
    if (outside(form.FREQ.value.trim())) {
      form.FREQ.value = "";
      fromLast.hidden = true;
    }
  });
  form.FREQ.addEventListener("input", (event) => {
    fromLast.hidden = true;
    if (event.isTrusted) kept = form.FREQ.value.trim() || null;
  });
  form.FREQ.addEventListener("change", (event) => {
    if (event.isTrusted) return;
    kept = null; // the radio filled it in
    fromLast.hidden = true;
  });

  // -- From one QSO to the next, with no radio -------------------------------

  form.addEventListener("submit", () => {
    storing = { band: form.BAND.value, mode: form.MODE.value, freq: form.FREQ.value.trim() };
  }, { capture: true });

  document.addEventListener("loglab:entry-reset", (event) => {
    if (!event.detail?.cleared && storing) {
      kept = storing.freq || null;
      try {
        localStorage.setItem(LAST_KEY, JSON.stringify(storing));
      } catch { /* a reload then starts from the usual band and mode */ }
    }
    storing = null;
    // radio.js has already filled the box in if a radio is reporting.
    if (!kept || form.FREQ.value) return;
    form.FREQ.value = kept;
    fromLast.hidden = false;
  });

  // After a reload: the last QSO's band and mode, if they are offered here,
  // and its frequency. Set without an "input" event, which would mean the
  // operator chose them: a radio that reports then still has its say.
  let restored = false;
  document.addEventListener("loglab:overlay-shown", () => {
    if (restored) return;
    restored = true;
    let last = null;
    try {
      last = JSON.parse(localStorage.getItem(LAST_KEY) || "null");
    } catch { /* nothing usable was kept */ }
    if (!last || !$("#freq-from-radio").hidden || form.FREQ.value) return; // a radio, or the operator, got there first
    const put = (select, value) => {
      if (select.value === value || !offered(select).includes(value)) return;
      select.value = value;
      select.dispatchEvent(new Event("change"));
    };
    put(form.BAND, last.band);
    put(form.MODE, last.mode);
    if (typeof last.freq === "string" && /^\d+(\.\d+)?$/.test(last.freq) && form.BAND.value === last.band) {
      kept = last.freq;
      form.FREQ.value = kept;
      fromLast.hidden = false;
    }
  });

  // Whether what is typed so far may still turn out to be one of these, so a
  // contest's serial number isn't counted as sent on its account (serial.js).
  window.LabLogKeyed = Object.freeze({
    maybe(text) {
      const typed = text.trim().toUpperCase();
      return /^[\d.]+(M|C|CM)?$/.test(typed) || [...SIDEBANDS, ...window.LabLog.usualModes, ...offered(form.MODE)].some((m) => m.startsWith(typed));
    },
  });
})();
