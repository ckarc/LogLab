// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The secure address. Browsers keep a page for when its server is out of
// reach only if it came from an https:// address the computer trusts. The
// Engine answers there at the same address and port (GET
// /api/v1/secure-address), with a certificate this computer has to be told
// once to trust. Once it does, opening the http:// address goes to the
// https:// one by itself.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const dialog = $("#secure-dialog");
  const TRY_MS = 5000;
  const secured = location.protocol === "https:";
  const secureUrl = () => location.href.replace(/^http:/, "https:");
  const problem = (text) => { $(".error", dialog).textContent = text; };

  // Whether this browser accepts the https:// address. It gives no reason when not.
  async function trusted() {
    try {
      await fetch(new URL("/api/v1/status", secureUrl()), {
        mode: "no-cors", cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(TRY_MS),
      });
      return true;
    } catch {
      return false;
    }
  }

  // What this browser keeps belongs to the address it was typed at, so QSOs
  // still waiting to be logged hold the page here until they are.
  function waiting() {
    try {
      return JSON.parse(localStorage.getItem("loglab.journal") || "[]").length;
    } catch {
      return 1; // unreadable: leave it where it can be seen to
    }
  }

  const typing = () => Boolean($("#entry [name=CALL]")?.value || $("#sign-in-form [name=secret]").value);

  function show() {
    problem("");
    $("#secure-steps").hidden = secured;
    $("#secure-try").hidden = secured;
    $("#secure-state").textContent = secured
      ? "This computer is set up. LabLog opens here even while the server is down. Bookmark this address."
      : "Set this computer up once, and LabLog can be opened or reloaded here even while the server is down. It needs no internet.";
    dialog.showModal();
  }

  async function start() {
    let state;
    try {
      state = await (await fetch("/api/v1/secure-address", { cache: "no-store" })).json();
    } catch {
      return; // the Engine is out of reach: nothing to set up now
    }
    if (!state.available) return;
    $("#secure-name").textContent = state.name;
    $("#secure-fingerprint").textContent = state.fingerprint;
    $("#secure-open").hidden = false;
    // At 127.0.0.1 a browser already does all this over http.
    if (window.isSecureContext || waiting()) return;
    if (await trusted() && !waiting() && !typing()) location.replace(secureUrl());
  }

  $("#secure-open").addEventListener("click", () => {
    $("#menu-dialog").close();
    show();
  });
  $("#secure-try").addEventListener("click", async () => {
    problem("");
    if (waiting()) {
      problem("QSOs are still waiting to be logged at this address. Try again once they are.");
    } else if (await trusted()) {
      location.assign(secureUrl());
    } else {
      problem("This browser doesn't trust the certificate yet. After installing it, close every browser window and try again.");
    }
  });
  $("#secure-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  start();
})();
