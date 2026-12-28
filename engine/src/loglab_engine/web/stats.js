// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The Operation stats box: how the whole group is doing in an operation like
// Field Day. The Engine works out every number from the log (Principle I),
// so every workstation shows the same ones (Principle II); this page only
// draws them. Which stats show is set by the operation's overlay. With no
// operation picked (everyday logging) it shows the signed-in operator's own
// stats instead: today, this week and year, bands and modes, states and
// countries, the last two as the log names them, never guessed. Other
// workstations' QSOs arrive by asking the Engine again every so often, over
// the local network, while the box is on screen (Principle V). In an
// operation a slide picks Team (everyone's QSOs) or Me (only the signed-in
// operator's); the pick is kept with the operator's layout. With Me, the
// team's QSOs still decide what is a dupe, as the contest scores one log.
"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const LabLog = window.LabLog;
  const box = $("#stats");
  const body = $("#stats-body");
  const EVERY_MS = 20000;
  const GROUPS = ["CW", "Digital", "Phone"];
  let asking = null;
  let again = false;

  // The hourly chart and the tables fold away under the tiles, behind a bar
  // that opens them over the page (app.js, expander). The same elements are
  // kept across refreshes, so a refresh never opens or closes them.
  const inside = el("div", { className: "stat-more-body" });
  let moreLabel = "Each hour, bands and modes, operators";
  const more = LabLog.expander({ id: "stats", box, part: inside, over: true, label: () => moreLabel });

  const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  const hhmm = (iso) => `${iso.slice(11, 13)}${iso.slice(14, 16)}Z`;
  const shown = () => !box.classList.contains("off") && !$("#app").hidden && document.visibilityState === "visible";

  function el(name, props = {}, ...children) {
    const node = Object.assign(document.createElement(name), props);
    node.append(...children);
    return node;
  }

  // One number with a small label under it.
  function tile(label, value, hint = "") {
    const t = el("div", { className: "stat-tile" }, el("span", { className: "stat-value", textContent: String(value) }), el("span", { className: "stat-label", textContent: label }));
    if (hint) t.title = hint;
    return t;
  }

  // Hours and minutes from now to the next 0000 UTC, when POTA's count starts over.
  function untilMidnight(nowIso) {
    const now = new Date(nowIso);
    const next = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1);
    const minutes = Math.max(0, Math.floor((next - now.getTime()) / 60000));
    return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
  }

  // Each park's QSOs today toward an activation, one tile for each station
  // callsign and park; a club call worked by several operators is one tile.
  function activationTiles(s, row) {
    const today = s.now.slice(0, 10);
    const now = s.activations.filter((a) => a.day === today);
    for (const a of now) {
      const t = tile(`${a.park} · ${a.station_call}${a.done ? " · activated ✓" : ""}`, `${a.qsos}/${a.goal}`,
        `QSOs from ${a.park} as ${a.station_call} today (UTC), dupes left out${a.p2p ? `; ${plural(a.p2p, "park to park")}` : ""}`);
      if (a.done) t.classList.add("done");
      row.append(t);
    }
    if (!now.length && s.goal) row.append(tile("Toward an activation", `0/${s.goal}`, "No QSOs from a park yet today (UTC)"));
    row.append(tile("Till 0000 UTC", untilMidnight(s.now), "When the UTC day ends, the count starts over"));
  }

  function tiles(s) {
    const row = el("div", { className: "stat-tiles" });
    for (const id of s.show) {
      if (id === "activation") {
        activationTiles(s, row);
      } else if (id === "p2p") {
        row.append(tile("Park to park", s.p2p, "QSOs with a station in another park"));
      } else if (id === "rate") {
        row.append(
          tile("QSOs", s.qsos, `${s.counted} counting`),
          tile("Last hour", s.last_hour, "QSOs made in the last 60 minutes"),
          tile("Rate /hr", s.rate, `At the pace of the last 10 minutes (${plural(s.last_10, "QSO")})`),
        );
        if (s.best_hour) row.append(tile("Best hour", s.best_hour.qsos, `The hour starting ${hhmm(s.best_hour.start)}`));
      } else if (id === "score" && s.score !== null) {
        const points = Object.entries(s.points).map(([g, n]) => `${g} ${n}`).join(", ");
        row.append(tile("Score", s.score, `QSO points (${points}), before the power multiplier and bonus points`));
      } else if (id === "dupes") {
        row.append(tile("Dupes", s.dupes, s.mine
          ? "Your contacts that repeat an earlier one by anyone on the team, on the same band and mode; they score nothing"
          : "Repeat contacts on the same band and mode; they score nothing"));
      } else if (id === "sections") {
        row.append(tile("Sections", `${s.sections_worked}/${s.sections_total}`, "ARRL and RAC sections worked"));
      }
    }
    return row.children.length ? row : null;
  }

  // QSOs in each UTC hour, as bars; the hour now is drawn stronger.
  function hourly(s) {
    if (!s.hourly.length) return el("p", { className: "hint", textContent: "No hours yet: the chart starts when the operation does." });
    const top = Math.max(1, ...s.hourly.map((x) => x.qsos));
    const every = Math.ceil(s.hourly.length / 24); // hour labels, at most 24 of them
    const nowHour = s.now.slice(0, 13);
    const chart = el("div", { className: "stat-hours", role: "img", ariaLabel: "QSOs in each hour" });
    s.hourly.forEach((x, i) => {
      const column = el("div", { className: `stat-hour${x.start.slice(0, 13) === nowHour ? " now" : ""}`, title: `${hhmm(x.start)}: ${plural(x.qsos, "QSO")}` });
      const bar = el("span", { className: "bar" });
      bar.style.height = `${(x.qsos / top) * 100}%`;
      column.append(
        el("span", { className: "count", textContent: x.qsos && s.hourly.length <= 36 ? String(x.qsos) : "" }),
        el("span", { className: "track" }, bar),
        el("span", { className: "hour", textContent: i % every === 0 ? x.start.slice(11, 13) : "" }),
      );
      chart.append(column);
    });
    return el("div", { className: "stat-wide" }, el("h3", { textContent: "QSOs each hour (UTC)" }), chart);
  }

  // Bands from the longest wavelength down (160m before 20m before 2m before
  // 70cm); anything else, like SAT, after them.
  const UNIT = { m: 1, cm: 0.01, mm: 0.001 };
  function metres(band) {
    const m = /^(\d+(?:\.\d+)?)(mm|cm|m)$/i.exec(band);
    return m ? Number(m[1]) * UNIT[m[2].toLowerCase()] : -1;
  }
  const byBand = (a, b) => metres(b) - metres(a) || a.localeCompare(b);

  // Bands down, mode groups across: what the Field Day summary sheet asks for.
  function bandMode(s) {
    if (!s.by_band_mode.length) return null;
    const modes = [...new Set(s.by_band_mode.map((b) => b.mode))].sort((a, b) => (GROUPS.indexOf(a) + 1 || 99) - (GROUPS.indexOf(b) + 1 || 99) || a.localeCompare(b));
    const bands = [...new Set(s.by_band_mode.map((b) => b.band))].sort(byBand);
    const cell = new Map(s.by_band_mode.map((b) => [`${b.band} ${b.mode}`, b.qsos]));
    const table = el("table", { className: "stat-table" });
    table.append(el("thead", {}, el("tr", {}, el("th", { textContent: "Band" }), ...modes.map((m) => el("th", { textContent: m })), el("th", { textContent: "Total" }))));
    const rows = bands.map((band) => {
      const counts = modes.map((m) => cell.get(`${band} ${m}`) || 0);
      return el("tr", {}, el("td", { textContent: band }), ...counts.map((n) => el("td", { textContent: n ? String(n) : "·" })), el("td", { textContent: String(counts.reduce((a, b) => a + b, 0)) }));
    });
    const totals = modes.map((m) => s.by_mode[m] || 0);
    rows.push(el("tr", { className: "total" }, el("td", { textContent: "Total" }), ...totals.map((n) => el("td", { textContent: String(n) })), el("td", { textContent: String(totals.reduce((a, b) => a + b, 0)) })));
    table.append(el("tbody", {}, ...rows));
    return el("div", {}, el("h3", { textContent: "By band and mode" }), el("div", { className: "table-wrap" }, table));
  }

  function operators(s) {
    if (!s.operators.length) return null;
    const scored = s.score !== null;
    const table = el("table", { className: "stat-table" });
    table.append(el("thead", {}, el("tr", {},
      el("th", { textContent: "Operator" }), el("th", { textContent: "QSOs" }), el("th", { textContent: "Last hour" }),
      ...(scored ? [el("th", { textContent: "Points" })] : []))));
    table.append(el("tbody", {}, ...s.operators.map((o) => el("tr", {},
      el("td", {}, LabLog.callsign(o.operator)), el("td", { textContent: String(o.qsos) }), el("td", { textContent: String(o.last_hour) }),
      ...(scored ? [el("td", { textContent: String(o.points) })] : [])))));
    return el("div", {}, el("h3", { textContent: "By operator" }), el("div", { className: "table-wrap" }, table));
  }

  function render(s) {
    moreLabel = s.mine ? "Each hour, bands and modes" : "Each hour, bands and modes, operators";
    $("#stats-scope").textContent = `${s.name}${s.mine ? ` · ${s.operator} only` : ""} · updated ${hhmm(s.now)}`;
    const parts = [tiles(s)];
    const panels = el("div", { className: "stat-panels" });
    for (const id of s.show) {
      // With Me, the operators table would be one line: the tiles already say it.
      const part = id === "hourly" ? hourly(s) : id === "band_mode" ? bandMode(s) : id === "operators" && !s.mine ? operators(s) : null;
      if (part) panels.append(part);
    }
    if (panels.children.length) {
      inside.replaceChildren(panels);
      parts.push(more.outer);
    }
    const notes = [];
    if (s.outside) notes.push(`${plural(s.outside, "QSO")} outside the operation's hours`);
    if (s.not_counted) notes.push(`${plural(s.not_counted, "QSO")} on a band or mode that doesn't count`);
    if (notes.length) parts.push(el("p", { className: "hint", textContent: `Not counted: ${notes.join(", ")}.` }));
    const earlier = s.show.includes("activation") ? s.activations.filter((a) => a.day !== s.now.slice(0, 10)) : [];
    if (earlier.length) {
      const said = earlier.map((a) => `${a.day} ${a.park} as ${a.station_call}: ${a.qsos}${a.done ? " ✓" : `/${a.goal}`}`);
      parts.push(el("p", { className: "hint", textContent: `Earlier UTC days: ${said.join("; ")}.` }));
    }
    body.replaceChildren(...parts.filter(Boolean));
  }

  // -- Everyday: the operator's own stats ---------------------------------

  // A list of short names, like state codes, as small chips.
  function chips(names, className = "") {
    return el("div", { className: `stat-chips ${className}`.trim() }, ...names.map((n) => el("span", { className: "stat-chip", textContent: n })));
  }

  function states(p) {
    const needed = p.states_needed;
    const part = el("div", {}, el("h3", { textContent: `States worked: ${p.states.length} of ${p.states_total}` }));
    if (p.states.length) part.append(chips(p.states));
    if (p.states.length && needed.length && needed.length <= 25) part.append(el("p", { className: "hint", textContent: `Still needed: ${needed.join(" ")}` }));
    if (!p.states.length) part.append(el("p", { className: "hint", textContent: "None yet: a QSO counts here once its State box names a US state." }));
    return part;
  }

  function countries(p) {
    const part = el("div", {}, el("h3", { textContent: `Countries worked: ${p.countries.length}` }));
    if (p.countries.length) {
      const table = el("table", { className: "stat-table" });
      table.append(el("thead", {}, el("tr", {}, el("th", { textContent: "Country" }), el("th", { textContent: "QSOs" }))));
      table.append(el("tbody", {}, ...p.countries.map((c) => el("tr", { title: `${c.dxcc === null ? "Not on the DXCC list: counted as the log names it" : `DXCC entity ${c.dxcc}`}${c.worked_out ? `; ${c.worked_out} of ${c.qsos} worked out from the call` : ""}` },
        el("td", { textContent: c.name }), el("td", { textContent: String(c.qsos) })))));
      part.append(el("div", { className: "table-wrap stat-scroll" }, table));
    }
    if (p.no_country) {
      part.append(el("p", { className: "hint", textContent: `${plural(p.no_country, "QSO")} name no country, so they are not counted here.` }));
    }
    const derived = p.countries.reduce((n, c) => n + c.worked_out, 0);
    if (derived) {
      part.append(el("p", { className: "hint", textContent: `For ${plural(derived, "QSO")}, LabLog worked the country out from the call.` }));
    }
    return part;
  }

  function renderPersonal(p) {
    moreLabel = "Bands and modes, states, countries";
    $("#stats-scope").textContent = `Everyday · ${p.operator} · updated ${hhmm(p.now)}`;
    const row = el("div", { className: "stat-tiles" },
      tile("Today", p.today, "Your QSOs since 0000Z today"),
      tile("This week", p.week, "Your QSOs since 0000Z Monday"),
      tile("This year", p.year, "Your QSOs since 0000Z on 1 January"),
      tile("All time", p.total, p.last_qso ? `Every QSO you made; the latest at ${p.last_qso.slice(0, 10)} ${hhmm(p.last_qso)}` : "Every QSO you made"),
      tile("States", `${p.states.length}/${p.states_total}`, "US states worked, from each QSO's State as logged"),
      tile("Countries", p.countries.length, "Countries worked, from each QSO's DXCC entity or Country, as logged or worked out from the call"),
    );
    const parts = [row];
    if (!p.total) parts.push(el("p", { className: "hint", textContent: "Your stats start with your first QSO." }));
    const panels = el("div", { className: "stat-panels" });
    const table = bandMode({ by_band_mode: p.by_band_mode, by_mode: p.by_band_mode.reduce((m, b) => ({ ...m, [b.mode]: (m[b.mode] || 0) + b.qsos }), {}) });
    if (table) panels.append(table);
    if (p.total) panels.append(states(p), countries(p));
    if (panels.children.length) {
      inside.replaceChildren(panels);
      parts.push(more.outer);
    }
    body.replaceChildren(...parts);
  }

  // The Team / Me slide, shown only in an operation.
  const meSlide = $("#stats-me");
  function showWhose(op) {
    const mine = Boolean(LabLog.layout().stats_mine);
    $("#stats-whose").hidden = !op;
    meSlide.setAttribute("aria-checked", String(mine));
    for (const side of document.querySelectorAll("#stats-whose [data-whose]")) {
      side.classList.toggle("on", (side.dataset.whose === "me") === mine);
    }
  }
  function pickMine(mine) {
    if (mine === Boolean(LabLog.layout().stats_mine)) return;
    LabLog.useLayout({ stats_mine: mine });
    refresh();
  }
  meSlide.addEventListener("click", () => pickMine(!LabLog.layout().stats_mine));
  for (const side of document.querySelectorAll("#stats-whose [data-whose]")) {
    side.addEventListener("click", () => pickMine(side.dataset.whose === "me"));
  }

  async function refresh() {
    const signedIn = Boolean(LabLog.session());
    const op = signedIn && LabLog.layout().operation;
    showWhose(op);
    $("#stats-none").hidden = signedIn;
    body.hidden = !signedIn;
    if (!signedIn) {
      $("#stats-scope").textContent = "";
      $("#stats-error").textContent = "";
      return;
    }
    if (!shown()) return;
    if (asking) {
      again = true; // the slide moved, or the operation changed: ask once more when this answer is in
      return;
    }
    const mine = Boolean(op && LabLog.layout().stats_mine);
    asking = LabLog.api("GET", op ? `/operations/${op.id}/stats${mine ? "?mine=true" : ""}` : "/stats/personal");
    try {
      const s = await asking;
      if ((LabLog.layout().operation?.id || null) !== (op ? op.id : null)) return; // moved to another operation while asking
      if (op && mine !== Boolean(LabLog.layout().stats_mine)) return; // the slide moved while asking
      if (op) render(s);
      else renderPersonal(s);
      $("#stats-error").textContent = "";
    } catch (e) {
      $("#stats-error").textContent = `The stats could not be updated: ${e.message}`;
    } finally {
      asking = null;
      if (again) {
        again = false;
        refresh();
      }
    }
  }

  document.addEventListener("loglab:layout-loaded", refresh);
  document.addEventListener("loglab:log-loaded", refresh); // a QSO was stored here, or the operation changed
  document.addEventListener("visibilitychange", refresh);
  box.addEventListener("loglab:refresh", refresh);
  // A box shown again from its "Show" button catches up at once.
  let wasOff = box.classList.contains("off");
  new MutationObserver(() => {
    const off = box.classList.contains("off");
    if (wasOff && !off) refresh();
    wasOff = off;
  }).observe(box, { attributes: true, attributeFilter: ["class"] });
  setInterval(refresh, EVERY_MS);
})();
