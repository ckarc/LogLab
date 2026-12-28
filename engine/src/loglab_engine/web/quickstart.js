// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Quickstart: a short walk to logging in the right operation. Everyone can
// join one that is set up. An administrator can also start one for the club;
// an operator can start one only under their own call (the Engine enforces
// this, Principle XXI; here it only decides what is offered). It opens after
// signing in while no operation is picked, until the operator unticks "Show
// this when I sign in", and any time from Menu > Operation.
//
// Starting one steps through the ordinary set-up form (overlay.js) a part at
// a time, so the form, its checks and what is saved are the same either way.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const Ops = window.LabLogOperations;
  const dialog = $("#quickstart");
  const body = $("#qs-body");
  const me = () => LabLog.session()?.operator || "";
  const mayLog = () => (LabLog.session()?.permissions || []).includes("log");
  const overlayOf = (op) => Ops.overlays().find((o) => o.id === op.overlay) || null;

  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  }

  function page(title, lead, ...parts) {
    $("#qs-title").textContent = title;
    $("#qs-lead").textContent = lead;
    $("#qs-error").textContent = "";
    $("#qs-again").checked = LabLog.layout().quickstart;
    body.replaceChildren(...parts);
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
    $("#qs-title").focus();
  }

  function choice(name, lines, pick, on = false) {
    const button = el("button", { type: "button", className: `qs-choice${on ? " on" : ""}` }, el("strong", { textContent: name }));
    for (const [text, className] of lines) button.append(el("span", { textContent: text, className: className || "" }));
    button.addEventListener("click", pick);
    return button;
  }

  const heading = (text) => el("h3", { textContent: text });
  const list = (...items) => el("div", { className: "qs-list" }, ...items);

  function facts(target, rows) {
    target.replaceChildren(...rows.filter(([, value]) => value)
      .flatMap(([term, value]) => [el("dt", { textContent: term }), el("dd", { textContent: value })]));
    return target;
  }

  // -- Where to log ----------------------------------------------------------

  const notOpenYet = (op) => Boolean(op.starts_at) && Date.now() < Date.parse(op.starts_at);
  const hoursText = (op) => { const when = Ops.hours(op); return when ? `${when} UTC` : ""; };

  function whenText(op) {
    if (op.id === Ops.current()?.id) return "You are logging in this one";
    if (notOpenYet(op)) return "Not open yet";
    return op.starts_at ? "On now" : "Open";
  }

  // What is on now first, then what opens soonest.
  function inOrder(ops) {
    const at = (op) => (notOpenYet(op) ? Date.parse(op.starts_at) : 0);
    return [...ops].sort((a, b) => at(a) - at(b) || Number(a.practice) - Number(b.practice));
  }

  function home() {
    const admin = Ops.isAdmin();
    const open = inOrder(Ops.open());
    const parts = [heading("Join an operation")];
    if (open.length) {
      parts.push(list(...open.map((op) => choice(
        `${op.name}${op.practice ? " (practice)" : ""}`,
        [
          [`${op.overlay_name}, as ${Ops.callText(op.station_call)}`],
          [[whenText(op), hoursText(op)].filter(Boolean).join(" · "), "qs-when"],
        ],
        () => (op.gota_call ? whichStation(op) : join(op, false)),
        !notOpenYet(op),
      ))));
    } else {
      parts.push(el("p", {
        className: "qs-none",
        textContent: admin
          ? "None is set up right now. Start one below, and the other operators can join it here."
          : "None is set up right now. An administrator starts the club's operations; once one is started, it shows here.",
      }));
      const again = el("button", { type: "button", className: "secondary small", textContent: "Look again" });
      again.addEventListener("click", openHome);
      if (!admin) parts.push(again);
    }
    const others = [];
    if (mayLog() || admin) {
      others.push(admin
        ? choice("Start an operation", [["Field Day, a contest, a park, or practice. LabLog asks for one thing at a time."]], startOne)
        : choice("Start one under my own call", [[`A park, a contest or practice, as ${Ops.callText(me())}.`]], startOne));
    }
    others.push(choice("Everyday logging", [[`No operation: QSOs as ${Ops.callText(me())}, with no dupe check.`]], () => {
      if (Ops.current()) Ops.use(null, false);
      finish();
    }));
    parts.push(heading(admin ? "Or start one" : "Or log on your own"), list(...others));
    page("Quick start", `Signed in as ${Ops.callText(me())}. Where do you want to log?`, ...parts);
  }

  async function openHome() {
    const loaded = await Ops.load(); // another position may have started or ended one
    home();
    if (!loaded) $("#qs-error").textContent = "The operations could not be loaded, so this list may be out of date.";
  }

  function whichStation(op) {
    const back = el("button", { type: "button", className: "link", textContent: "Back" });
    back.addEventListener("click", home);
    page(op.name, "Which station are you sitting at?", list(
      choice("The main station", [[`QSOs are logged as ${Ops.callText(op.station_call)}`]], () => join(op, false)),
      choice("The GOTA station", [[`Get On The Air: QSOs are logged as ${Ops.callText(op.gota_call)}`]], () => join(op, true)),
    ), el("p", {}, back));
  }

  // -- Ready to log ------------------------------------------------------------

  function join(op, gota) {
    Ops.use(op, gota);
    ready(op, gota, false);
  }

  // What this operator logs as and sends, and how a QSO goes in.
  function ready(op, gota, started) {
    const overlay = overlayOf(op);
    const sends = (overlay?.exchange?.sent || []).filter((part) => op.sent[part.key])
      .map((part) => `${part.label.replace(/^Your /, "")}: ${op.sent[part.key]}`.replace(/^./, (c) => c.toUpperCase()));
    const receives = (overlay?.exchange?.received || []).map((part) => part.label);
    const table = facts(el("dl", { className: "qs-facts" }), [
      ["Station call", Ops.callText(gota ? op.gota_call : op.station_call)],
      ["Operator", `${Ops.callText(me())}, noted on each QSO you log`],
      ["What you send", sends.join(", ")],
      ["Hours", hoursText(op)],
    ]);
    const steps = [
      "Check that the band and mode in New QSO match your radio.",
      "Type the other station's call.",
      receives.length ? `Press Tab to move along, and fill in what they send: ${receives.join(", ")}.` : "Press Tab to move along, and fill in what you want to keep.",
      `Press Enter to store it.${overlay?.dupes ? " LabLog warns you if you have already worked them." : ""}`,
    ];
    const parts = [table];
    if (notOpenYet(op)) {
      parts.push(el("p", { className: "qs-warn", textContent: "It isn't open yet. A QSO logged in it before it starts is refused." }));
    }
    if (!mayLog()) {
      parts.push(el("p", { className: "qs-warn", textContent: "Your account can view the log but not add to it. An administrator can change that." }));
    }
    parts.push(heading("Logging a QSO"), el("ol", { className: "qs-how" }, ...steps.map((textContent) => el("li", { textContent }))));
    if (started && Ops.isAdmin()) {
      parts.push(heading("Bringing in the other operators"), el("p", {
        className: "qs-none",
        textContent: `Each one signs in with their own callsign at their own station, then picks ${op.name} in Quick start.`,
      }));
    }
    const go = el("button", { type: "button", textContent: "Start logging" });
    go.addEventListener("click", finish);
    parts.push(el("div", { className: "actions" }, go));
    page(started ? `${op.name} is set up` : `You're in ${op.name}`, "To change it later, press Change at the top of the page.", ...parts);
  }

  function finish() {
    dialog.close();
    $("#entry [name=CALL]").focus();
  }

  // -- Starting one: the set-up form, a part at a time --------------------------

  const setupDialog = $("#op-dialog");
  const form = $("#op-form");
  const events = $("#qs-events");
  const review = $("#qs-review");
  const save = $("#op-save");
  const field = (name) => form.elements[name].closest("label");
  const STEPS = [
    { title: "What are you operating in?", shows: () => [events, $("#op-summary"), $("#op-period")] },
    { title: "When does it run?", shows: () => [$("#op-hours"), $("#op-when"), $("#op-period")], skip: () => $("#op-hours").hidden },
    { title: "What is it called, and whose call is it under?", shows: () => [field("name"), field("station_call"), $("#op-gota-field"), $("#op-practice-field")] },
    { title: "What do you send, and on which bands?", shows: () => [$("#op-sent"), $("#op-limits")] },
    { title: "Check it over", shows: () => [review] },
  ];
  let at = -1; // the step shown, or -1 when the form is used on its own
  let suggested = "";

  const steps = () => STEPS.filter((step) => !step.skip?.());

  function startOne() {
    dialog.close();
    Ops.setUp((op) => ready(op, false, true));
    suggested = "";
    events.replaceChildren(...Ops.overlays().map((o) => {
      const radio = el("input", { type: "radio", name: "qs_event", value: o.id, checked: o.id === form.overlay.value });
      radio.addEventListener("change", () => {
        form.overlay.value = o.id;
        form.overlay.dispatchEvent(new Event("change", { bubbles: true }));
      });
      return el("label", {}, radio, o.name);
    }));
    // Only an administrator starts one under another call.
    form.station_call.readOnly = !Ops.isAdmin();
    // Each step checks its own boxes: the browser can't point at one on another step.
    form.noValidate = true;
    setupDialog.classList.add("qs-wizard");
    show(0);
  }

  function show(next) {
    const all = steps();
    at = next;
    const step = all[at];
    const last = at === all.length - 1;
    if (step.title === STEPS[2].title) suggestName();
    if (last) showReview();
    for (const part of [$("#op-intro"), $("#op-overlay-field"), ...STEPS.flatMap((s) => s.shows())]) part.classList.add("qs-off");
    for (const part of step.shows()) part.classList.remove("qs-off");
    events.hidden = false;
    review.hidden = false;
    $("#op-title").textContent = step.title;
    $("#qs-step").hidden = false;
    $("#qs-step").textContent = `Start an operation · step ${at + 1} of ${all.length}`;
    $("#qs-back").hidden = false;
    save.textContent = last ? "Start the operation" : "Next";
    form.querySelector(".error").textContent = "";
    setupDialog.scrollTop = 0;
    const first = at === 0 ? $("input:checked", events) : visible().find((box) => !box.readOnly);
    (first || save).focus();
  }

  const visible = () => [...form.querySelectorAll("input, select")].filter((box) => box.getClientRects().length > 0);

  // A name to start from, like "Winter Field Day 2027", until one is typed.
  function suggestName() {
    if (form.elements.name.value && form.elements.name.value !== suggested) return;
    const year = form.starts_day.value.slice(0, 4) || String(new Date().getUTCFullYear());
    suggested = `${form.overlay.selectedOptions[0].textContent} ${year}`.slice(0, 60);
    form.elements.name.value = suggested;
  }

  function showReview() {
    const upper = (name) => form.elements[name].value.trim().toUpperCase();
    const sent = [...$("#op-sent").querySelectorAll("label:not([hidden])")].map((label) => {
      const value = $("input", label).value.trim().toUpperCase();
      return value && `${label.firstChild.textContent.trim()}: ${value}`;
    }).filter(Boolean);
    const ticked = (kind) => {
      const boxes = [...form.querySelectorAll(`[data-kind=${kind}] input`)];
      const on = boxes.filter((box) => box.checked).map((box) => box.value);
      return on.length === boxes.length ? `All ${kind} its rules allow` : on.join(", ");
    };
    facts(review, [
      ["Event", form.overlay.selectedOptions[0].textContent],
      ["Name", form.elements.name.value.trim()],
      ["Station call", Ops.callText(upper("station_call"))],
      ["GOTA call", $("#op-gota-field").hidden ? "" : Ops.callText(upper("gota_call"))],
      ["Hours", $("#op-hours").hidden ? "Any time" : $("#op-when").textContent],
      ["You send", sent.join(", ")],
      ["Bands", ticked("bands")],
      ["Modes", ticked("modes")],
      ["Practice", form.practice.checked ? "Yes: nothing goes to LoTW or QRZ.com" : "No, these are real QSOs"],
    ]);
  }

  // Next, or Enter in a box: on to the next step when this one is right. The
  // last step lets the form save itself.
  form.addEventListener("submit", (event) => {
    if (at < 0 || at === steps().length - 1) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    for (const box of visible()) {
      box.setCustomValidity(box.required && !box.value.trim() ? "Fill this in." : "");
      if (!box.reportValidity()) return;
    }
    const asksLimits = steps()[at].shows().includes($("#op-limits"));
    const asksHours = steps()[at].shows().includes($("#op-hours"));
    const problem = asksLimits || asksHours ? Ops.setupProblem() : "";
    if (problem) form.querySelector(".error").textContent = problem;
    else show(at + 1);
  }, { capture: true });
  form.addEventListener("input", (event) => event.target.setCustomValidity?.(""));

  $("#qs-back").addEventListener("click", () => {
    if (at > 0) {
      show(at - 1);
      return;
    }
    setupDialog.close();
    home();
  });

  // Closed, the form goes back to how Menu > Operation > Set up an operation uses it.
  setupDialog.addEventListener("close", () => {
    if (at < 0) return;
    at = -1;
    setupDialog.classList.remove("qs-wizard");
    for (const part of setupDialog.querySelectorAll(".qs-off")) part.classList.remove("qs-off");
    for (const part of [events, review, $("#qs-step"), $("#qs-back")]) part.hidden = true;
    form.station_call.readOnly = false;
    form.noValidate = false;
    save.textContent = "Save";
  });

  // -- Wiring --------------------------------------------------------------------

  document.addEventListener("loglab:signed-in", () => {
    if (!LabLog.solo() && LabLog.layout().quickstart && !Ops.current()) home();
  });
  $("#quickstart-open").addEventListener("click", () => {
    $("#menu-dialog").close();
    openHome();
  });
  $("#qs-again").addEventListener("change", (event) => LabLog.useLayout({ quickstart: event.target.checked }));
  $("#qs-close").addEventListener("click", () => dialog.close());
})();
