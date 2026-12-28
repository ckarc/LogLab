// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// What the Engine says as it happens: this station's radio (radio.js) and that
// someone, at any station, changed the log (app.js). Each window keeps one
// connection open for all of it, since a browser allows only a few to one
// server and every popped-out box is a window too. Each line the Engine sends
// becomes a "loglab:live" event; losing it, or signing out, "loglab:live-lost".
"use strict";

(() => {
  const LabLog = window.LabLog;
  const RETRY_MS = [1000, 2000, 5000, 10000];
  const QUIET_MS = 20000; // the Engine says something at least every 10 s
  let failures = 0;

  const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
  const tell = (name, detail) => document.dispatchEvent(new CustomEvent(name, { detail }));

  function heard(text) {
    let line;
    try { line = JSON.parse(text); } catch { return; } // cut short: the next one says it all
    tell("loglab:live", line);
  }

  async function listen(token) {
    const response = await fetch("/api/v1/events", {
      headers: { Authorization: `Bearer ${token}`, Accept: "application/x-ndjson" },
      cache: "no-store",
    });
    if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
    failures = 0;
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffered = "";
    let quiet = null;
    const wake = () => {
      clearTimeout(quiet);
      quiet = setTimeout(() => reader.cancel(), QUIET_MS); // the connection went silent
    };
    wake();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done || LabLog.session()?.token !== token) break;
        wake();
        buffered += decoder.decode(value, { stream: true });
        let newline;
        while ((newline = buffered.indexOf("\n")) >= 0) {
          const text = buffered.slice(0, newline);
          buffered = buffered.slice(newline + 1);
          if (text.length <= 4096) heard(text);
        }
        if (buffered.length > 8192) buffered = "";
      }
    } finally {
      clearTimeout(quiet);
      reader.cancel().catch(() => {});
    }
  }

  // Keep one stream open while someone is signed in, and open it again
  // whenever it ends: the Engine ends each one after a while on purpose.
  async function keepListening() {
    let signedIn = false;
    for (;;) {
      const session = LabLog.session();
      if (!session?.token || !session.permissions?.includes("view")) {
        if (signedIn) tell("loglab:live-lost", { signedOut: true });
        signedIn = false;
        await wait(1000);
        continue;
      }
      signedIn = true;
      try {
        await listen(session.token);
      } catch {
        failures += 1;
        tell("loglab:live-lost", { signedOut: false });
      }
      await wait(failures ? RETRY_MS[Math.min(failures, RETRY_MS.length) - 1] : 200);
    }
  }

  keepListening();
})();
