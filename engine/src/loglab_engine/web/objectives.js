// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The Objectives box: the score of a contest that multiplies QSO points by
// objectives, like Winter Field Day: QSO points x (objective multipliers + 1).
// The Engine works out everything (Principle I), so every workstation shows
// the same score (Principle II); which objectives there are comes from the
// contest's template (Principle III). Objectives about bands and modes come
// from the log, so nobody ticks them. The rest are claims the whole team
// shares, kept on the Engine with who changed them and when.
//
// The claims start locked, so nothing changes by accident. Only an
// administrator, or the operator whose own call the operation is under, can
// unlock them (the Engine checks every change too). Unlocking opens them on
// this screen only, and they lock again by themselves after two minutes.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const box = $("#objectives");
  const body = $("#objectives-body");
  const EVERY_MS = 20000;
  const UNLOCK_MS = 2 * 60 * 1000;
  let asking = null;
  let last = null; // the Engine's latest answer
  let unlockedUntil = 0; // when this screen's unlock ends; 0 when locked
  let unlockedFor = null; // the operation it was unlocked in
  let ticking = null;

  const shown = () => !box.classList.contains("off") && !$("#app").hidden && document.visibilityState === "visible";
  const hhmm = (iso) => `${iso.slice(11, 13)}${iso.slice(14, 16)}Z`;
  const whenOf = (iso) => `${iso.slice(0, 10)} ${hhmm(iso)}`;
  const number = (n) => n.toLocaleString("en-US");
  const unlocked = () => Boolean(last && last.may_change && unlockedFor === last.operation && Date.now() < unlockedUntil);

  function el(name, props = {}, ...children) {
    const node = Object.assign(document.createElement(name), props);
    node.append(...children);
    return node;
  }

  function tile(label, value, hint = "") {
    const t = el("div", { className: "stat-tile" }, el("span", { className: "stat-value", textContent: String(value) }), el("span", { className: "stat-label", textContent: label }));
    if (hint) t.title = hint;
    return t;
  }

  function lock() {
    unlockedUntil = 0;
    unlockedFor = null;
    clearInterval(ticking);
    ticking = null;
    if (last) render(last);
  }

  function unlock() {
    unlockedUntil = Date.now() + UNLOCK_MS;
    unlockedFor = last.operation;
    clearInterval(ticking);
    ticking = setInterval(() => {
      if (!unlocked()) lock();
      else drawLock();
    }, 1000);
    render(last);
  }

  // The lock bar: who may change the claims, and for how long they are open.
  function drawLock() {
    const bar = $("#objectives-lock");
    if (!bar || !last) return;
    if (last.archived) {
      bar.replaceChildren(el("span", { className: "hint", textContent: "🔒 The operation is archived, so its objectives stay as they were sent in." }));
    } else if (!last.may_change) {
      bar.replaceChildren(el("span", { className: "hint", textContent: "🔒 Locked. An administrator, or the operator whose call this operation is under, can change the claims." }));
    } else if (unlocked()) {
      const left = Math.max(0, Math.ceil((unlockedUntil - Date.now()) / 1000));
      bar.replaceChildren(
        el("span", { className: "objectives-open", textContent: `🔓 Unlocked on this screen. Locks again in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}.` }),
        el("button", { type: "button", className: "small secondary", textContent: "Lock now", onclick: lock }),
      );
    } else {
      bar.replaceChildren(
        el("span", { className: "hint", textContent: "🔒 Locked, so nothing changes by accident." }),
        el("button", { type: "button", className: "small secondary", textContent: "Unlock to change", onclick: unlock }),
      );
    }
  }

  // What a log objective has so far, in a few words.
  function progress(o) {
    if (o.kind === "bands") {
      const done = o.bands_done.length;
      const short = Object.entries(o.bands_short).map(([b, n]) => `${b} (${n})`);
      const parts = [`${Math.min(done, o.bands)} of ${o.bands} bands with ${o.qsos} QSOs`];
      if (done) parts.push(o.bands_done.join(" "));
      if (short.length) parts.push(`short: ${short.join(" ")}`);
      return parts.join(" · ");
    }
    if (o.kind === "modes") return o.groups.length ? `Worked: ${o.groups.join(", ")}` : "No QSOs yet";
    return "";
  }

  async function claim(key, claimed) {
    if (!unlocked()) return;
    try {
      const out = await LabLog.api("PUT", `/operations/${last.operation}/objectives/${key}`, { claimed });
      last = out;
      render(out);
      $("#objectives-error").textContent = "";
    } catch (e) {
      $("#objectives-error").textContent = `That change was not saved: ${e.message}`;
      if (last) render(last);
    }
  }

  function row(o, names) {
    const open = unlocked() && o.kind === "claim";
    const item = el("li", { className: `objective${o.earned ? " earned" : ""}`, title: o.rule });
    let mark;
    if (o.kind === "claim") {
      // Earned by another claim, like station equipment by 100% alternative power: ticked, and changed only through that claim.
      const through = o.how === "earned_by";
      mark = el("input", { type: "checkbox", checked: o.claimed || through, disabled: !open || through, ariaLabel: o.name });
      mark.addEventListener("change", () => claim(o.key, mark.checked));
    } else {
      mark = el("span", { className: "objective-auto", textContent: o.earned ? "✓" : "·", title: "Worked out from the log" });
    }
    const name = el("span", { className: "objective-name", textContent: o.name });
    const om = el("span", { className: "objective-om", textContent: `OM ${o.multiplier}` });
    const notes = [];
    if (o.kind !== "claim") notes.push(`From the log: ${progress(o)}`);
    if (o.how === "earned_by") notes.push(`Earned by ${names.get(o.by) || o.by}`);
    if (o.kind === "claim" && o.changed_by) notes.push(`${o.claimed ? "Claimed" : "Unticked"} by ${o.changed_by} at ${whenOf(o.changed_at)}`);
    const text = el("div", { className: "objective-text" }, name, el("span", { className: "hint objective-rule", textContent: o.rule }));
    if (notes.length) text.append(el("span", { className: "hint objective-note", textContent: notes.join(" · ") }));
    item.append(el("label", { className: "objective-mark" }, mark), text, om);
    return item;
  }

  // Every change, the newest first; the newest change of each objective can be undone.
  function history(s) {
    if (!s.history.length) return null;
    const latest = new Set();
    const items = s.history.map((h) => {
      const first = !latest.has(h.objective);
      latest.add(h.objective);
      const li = el("li", {}, el("span", { textContent: `${whenOf(h.at)} ${h.operator} ${h.claimed ? "claimed" : "unticked"} ${h.name}` }));
      if (first && unlocked()) {
        li.append(" ", el("button", {
          type: "button", className: "small secondary", textContent: "Undo",
          title: `Put ${h.name} back to ${h.claimed ? "not claimed" : "claimed"}`,
          onclick: () => claim(h.objective, !h.claimed),
        }));
      }
      return li;
    });
    return el("details", { className: "objectives-history" }, el("summary", { textContent: `Changes (${s.history.length})` }), el("ul", {}, ...items));
  }

  function render(s) {
    $("#objectives-scope").textContent = `${s.name} · updated ${hhmm(s.now)}`;
    if (!s.objectives.length) {
      body.replaceChildren(el("p", { className: "hint", textContent: `${s.overlay_name} has no objectives here. Its score is the QSO points in Operation stats.` }));
      return;
    }
    const names = new Map(s.objectives.map((o) => [o.key, o.name]));
    const tiles = el("div", { className: "stat-tiles" },
      tile("Score", number(s.score), "QSO points × (objective multiplier + 1)"),
      tile("QSO points", number(s.points), "Phone 1, CW and Digital 2; dupes earn nothing"),
      tile("Objective multiplier", s.om, "The multipliers of every objective earned, added up"),
      tile("Objectives", `${s.earned}/${s.objectives.length}`, "Objectives earned"),
    );
    const formula = el("p", { className: "objectives-formula", textContent: `${number(s.points)} QSO points × (OM ${s.om} + 1) = ${number(s.score)}` });
    const list = el("ul", { className: "objectives-list" }, ...s.objectives.map((o) => row(o, names)));
    const parts = [tiles, formula, el("div", { id: "objectives-lock", className: "objectives-lock" }), list];
    const changes = history(s);
    if (changes) {
      const before = body.querySelector(".objectives-history");
      if (before && before.open) changes.open = true;
      parts.push(changes);
    }
    if (s.rules_url) {
      parts.push(el("p", { className: "hint" }, "From the contest's rules: ", el("a", { href: s.rules_url, target: "_blank", rel: "noopener", textContent: "read them" }), "."));
    }
    body.replaceChildren(...parts);
    drawLock();
  }

  async function refresh() {
    const signedIn = Boolean(LabLog.session());
    const op = signedIn && LabLog.layout().operation;
    $("#objectives-none").hidden = Boolean(op);
    body.hidden = !op;
    if (!op) {
      last = null;
      lock();
      $("#objectives-scope").textContent = "";
      $("#objectives-error").textContent = "";
      return;
    }
    if (unlockedFor && unlockedFor !== op.id) lock(); // another operation: start locked
    if (!shown() || asking) return;
    asking = LabLog.api("GET", `/operations/${op.id}/objectives`);
    try {
      const s = await asking;
      if (LabLog.layout().operation?.id !== op.id) return; // moved to another operation while asking
      last = s;
      if (!s.may_change && unlockedFor) lock();
      render(s);
      $("#objectives-error").textContent = "";
    } catch (e) {
      $("#objectives-error").textContent = `The objectives could not be updated: ${e.message}`;
    } finally {
      asking = null;
    }
  }

  document.addEventListener("loglab:layout-loaded", refresh);
  document.addEventListener("loglab:log-loaded", refresh); // a QSO was stored here, or the operation changed
  document.addEventListener("visibilitychange", refresh);
  box.addEventListener("loglab:refresh", refresh);
  let wasOff = box.classList.contains("off");
  new MutationObserver(() => {
    const off = box.classList.contains("off");
    if (wasOff && !off) refresh();
    if (off) lock(); // a hidden box never stays unlocked
    wasOff = off;
  }).observe(box, { attributes: true, attributeFilter: ["class"] });
  setInterval(refresh, EVERY_MS);
})();
