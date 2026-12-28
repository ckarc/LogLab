// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// About LabLog: opened from the foot of the Menu, or from the page's foot.
// It shows the version and build the Engine says it runs (GET /api/v1/about,
// no sign-in needed), the license and source (AGPL-3.0, Licensing), and where
// each kind of data in LabLog comes from (Principle VI). With the server out
// of reach, it says so rather than show an old answer as the current one.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const dialog = $("#about-dialog");

  function when(iso) {
    return new Date(iso).toLocaleString(undefined, {
      year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
      hourCycle: "h23", timeZone: "UTC",
    }) + " UTC";
  }

  function credit(c) {
    const item = document.createElement("li");
    const what = document.createElement("strong");
    what.textContent = c.used_for;
    const from = document.createElement("span");
    from.textContent = `: ${c.source}`;
    item.append(what, from);
    if (c.license) {
      const license = document.createElement("span");
      license.className = "about-license";
      license.textContent = c.license;
      item.append(" ", license);
    }
    return item;
  }

  function who() {
    const session = window.LabLog?.session?.();
    return session ? `${session.operator} at ${session.station}` : "Not signed in";
  }

  async function show() {
    $("#about-server").textContent = location.host;
    $("#about-who").textContent = who();
    const problem = $("#about-problem");
    problem.hidden = true;
    dialog.showModal();
    let about;
    try {
      const response = await fetch("/api/v1/about", { cache: "no-store", signal: AbortSignal.timeout(5000) });
      if (!response.ok) throw new Error(String(response.status));
      about = await response.json();
    } catch {
      $("#about-version").textContent = "Not known";
      $("#about-build").textContent = "Not known";
      problem.textContent = "The server can't be reached right now, so the version it runs isn't shown.";
      problem.hidden = false;
      return;
    }
    $("#about-version").textContent = about.version;
    $("#about-build").textContent = about.commit
      ? `${about.commit.slice(0, 7)}${about.built ? `, made ${when(about.built)}` : ""}`
      : "Not recorded on this server";
    $("#about-source").href = about.source;
    $("#about-credits").replaceChildren(...about.credits.map(credit));
  }

  function open() {
    $("#menu-dialog").close();
    show();
  }

  $("#about-open").addEventListener("click", open);
  $("#about-foot").addEventListener("click", open);
  $("#about-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); }); // the backdrop
})();
