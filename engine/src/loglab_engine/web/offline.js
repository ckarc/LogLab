// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// This browser's own copy of the log, for when the Engine is out of reach.
// It holds the operation logged in, every operator's QSOs in it, and is kept
// current behind the scenes. With no operation it holds the latest QSOs, and
// every older one that is not in a QRZ.com logbook or LoTW yet. While
// the Engine is out of reach, the Log is shown and dupes are checked from it.
// The Engine stays the authority (Principle II): the copy is never sent
// anywhere, is only read when the Engine can't be, and says so when it is.
//
// A copied QSO is let go of only once the Engine has confirmed that its
// database holds that exact version. One it does not hold is set aside and
// kept. QSOs typed here and not logged yet are not in the copy: they wait in
// the journal (app.js, Principle XV).
//
// The copy is in IndexedDB, not localStorage, so that however large it grows
// it never takes the journal's room.
"use strict";

(() => {
  const NEWEST = 100; // how many QSOs the Log shows at most, and the latest ones kept
  const ASK_AT_ONCE = 500; // how many QSOs the Engine is asked about in one go
  const EVERYDAY = "everyday"; // the copy kept with no operation

  // -- The rules, the same as the Engine's ----------------------------------
  // contests/dupes.py decides whenever it can be asked. These follow it from
  // the same overlay data (Principle III), and a test holds the two together
  // (tests/store/test_log_copy_api.py).

  // A QSO's fields by name; the first of each name wins.
  function byName(fields) {
    const out = new Map();
    for (const f of fields) if (!out.has(f.name.toUpperCase())) out.set(f.name.toUpperCase(), f.value.trim());
    return out;
  }

  function bandKey(bands, fields) {
    if (!bands) return null;
    if (bands.satellite && (fields.get("PROP_MODE") || "").toUpperCase() === "SAT") return "SAT";
    const band = (fields.get("BAND") || "").toLowerCase();
    if (!band) return null;
    if (bands.allowed) return bands.allowed.includes(band) ? band : null;
    return (bands.excluded || []).includes(band) ? null : band;
  }

  function modeGroup(modes, fields) {
    const mode = (fields.get("MODE") || "").toUpperCase();
    const submode = (fields.get("SUBMODE") || "").toUpperCase();
    const excluded = modes?.excluded || [];
    if (!modes || !mode || excluded.includes(mode) || (submode && excluded.includes(submode))) return null;
    if (modes.cw.includes(mode)) return "CW";
    return modes.phone.includes(mode) ? "Phone" : "Digital";
  }

  // What the Engine adds to a QSO in an operation that the check looks at.
  function stamp(fields, { overlay, operation, gota, operator }) {
    const add = (name, value) => { if (value && !fields.has(name)) fields.set(name, value); };
    if (operation) add("STATION_CALLSIGN", gota ? operation.gota_call : operation.station_call);
    add("OPERATOR", operator);
    if (!operation) return;
    add("CONTEST_ID", overlay.contest_id);
    for (const [name, text] of Object.entries(overlay.exchange?.sent_fields || {})) {
      add(name, text.replace(/\{([a-z0-9_]+)\}/g, (_, key) => (operation.sent[key] || "").toUpperCase()).replace(/\s+/g, " ").trim());
    }
  }

  const upper = (fields, name) => (fields.get(name) || "").toUpperCase();
  const madeAs = (fields, operator) => upper(fields, "STATION_CALLSIGN") || upper(fields, "OPERATOR") || operator.toUpperCase();

  // When a QSO still in the journal was made, written like the Engine's qso_start.
  function startOf(fields) {
    const day = /^(\d{4})(\d\d)(\d\d)$/.exec(fields.get("QSO_DATE") || "");
    const time = /^(\d\d)(\d\d)/.exec((fields.get("TIME_ON") || "").replace(":", ""));
    return day && time ? `${day.slice(1).join("-")}T${time[1]}:${time[2]}:00Z` : null;
  }

  // Check a QSO against `rows` (copied QSOs) and `waiting` (the journal's).
  // The answer is shaped like the Engine's, without its look at the exchange.
  function check({ overlay, operation = null, gota = false, operator, fields: given, rows, waiting = [] }) {
    const answer = (status, more = {}) => ({ status, band: null, mode_group: null, dupes: [], worked: [], problems: [], message: "", ...more });
    if (!overlay.dupes || !(overlay.contest_id || overlay.program)) return answer("no_check");
    const at = { overlay, operation, gota, operator };
    const fields = byName(given);
    stamp(fields, at);
    const call = upper(fields, "CALL");
    const station = madeAs(fields, operator);
    const date = /^\d{8}$/.test(fields.get("QSO_DATE") || "") ? fields.get("QSO_DATE") : new Date().toISOString().slice(0, 10).replaceAll("-", "");
    const span = overlay.program ? `${date.slice(0, 4)}-${date.slice(4, 6)}-${date.slice(6, 8)}` : `${date.slice(0, 4)}-`;
    const per = overlay.dupes.per;
    const parks = (f) => `${per.includes("my_park") ? upper(f, "MY_SIG_INFO") : ""}/${per.includes("their_park") ? upper(f, "SIG_INFO") : ""}`;
    const earlier = [];
    const consider = (id, f, start, by) => {
      if (!call || upper(f, "CALL") !== call || !start?.startsWith(span) || madeAs(f, by) !== station) return;
      if (overlay.contest_id ? upper(f, "CONTEST_ID") !== overlay.contest_id.toUpperCase()
        : upper(f, "MY_SIG") !== overlay.program.sig.toUpperCase()) return;
      earlier.push({ id, band: bandKey(overlay.bands, f), mode_group: modeGroup(overlay.modes, f), qso_start: start, operator: by, parks: parks(f) });
    };
    for (const q of rows) consider(q.id, byName(q.fields), q.qso_start, q.operator);
    for (const entry of waiting) {
      if (entry.problem || (entry.operation?.id || null) !== (operation?.id || null)) continue;
      const f = byName(entry.fields);
      stamp(f, { overlay, operation, gota: Boolean(entry.operation?.gota), operator: entry.operator });
      consider(entry.id, f, startOf(f), entry.operator);
    }
    earlier.sort((a, b) => (a.qso_start < b.qso_start ? -1 : a.qso_start > b.qso_start ? 1 : 0));

    const band = bandKey(overlay.bands, fields);
    const group = modeGroup(overlay.modes, fields);
    const found = { band, mode_group: group, worked: earlier };
    if (!call || !fields.get("BAND") || !fields.get("MODE")) return answer("incomplete", found);
    const made = startOf(fields);
    if (operation && made && ((operation.starts_at && Date.parse(made) < Date.parse(operation.starts_at)) ||
        (operation.ends_at && Date.parse(made) > Date.parse(operation.ends_at)))) {
      return answer("not_counted", { ...found, message: `This time is outside ${operation.name}'s hours, so it can't be logged in it.` });
    }
    if (!band || !group) {
      const what = !band ? fields.get("BAND") : fields.get("SUBMODE") || fields.get("MODE");
      return answer("not_counted", { ...found, message: `${what} doesn't count in ${overlay.name}.` });
    }
    const here = parks(fields);
    const dupes = earlier.filter((w) => w.parks === here && w.band && w.mode_group &&
      (!per.includes("band") || w.band === band) && (!per.includes("mode") || w.mode_group === group));
    return answer(dupes.length ? "dupe" : "new", { ...found, dupes });
  }

  // Put rows in the order the Engine would (store/log.py): those with nothing
  // to sort by come last, and ties stay in the order they were entered.
  const metres = (band) => {
    const m = /^([0-9]+(?:\.[0-9]+)?)(mm|cm|m)$/.exec(band || "");
    return m ? -Number(m[1]) / { mm: 1000, cm: 100, m: 1 }[m[2]] : null;
  };
  function inOrder(rows, sort, descending) {
    const keys = (q) => {
      if (sort === "entered") return [];
      if (sort === "band") return [metres(q.band)];
      if (!sort.startsWith("field:")) return [q[sort] ?? null];
      const value = byName(q.fields).get(sort.slice(6).toUpperCase()) ?? null;
      return [value !== null && /^-?[0-9]+(\.[0-9]+)?$/.test(value) ? Number(value) : null, value === null ? null : value.toUpperCase()];
    };
    const way = descending ? -1 : 1;
    return rows.map((q) => ({ q, keys: [...keys(q), q.entry] })).sort((a, b) => {
      for (let i = 0; i < a.keys.length; i += 1) {
        const [x, y] = [a.keys[i], b.keys[i]];
        if (x === y) continue;
        if (x === null) return 1;
        if (y === null) return -1;
        return x < y ? -way : way;
      }
      return 0;
    }).map((r) => r.q);
  }

  // The rows the Log shows, as GET /qsos would choose them.
  function choose(rows, { sort, descending, call = "", mine = null }) {
    const wanted = call.trim().toUpperCase();
    const kept = rows.filter((q) => (!wanted || q.call === wanted) &&
      (!mine || (upper(byName(q.fields), "OPERATOR") || q.operator) === mine));
    return inOrder(kept, sort, descending).slice(0, NEWEST);
  }

  // -- Where it is kept -------------------------------------------------------

  const done = (request) => new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  const finished = (tx) => new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = tx.onabort = () => reject(tx.error);
  });

  let opening = null;
  function open() {
    opening ||= new Promise((resolve, reject) => {
      const request = indexedDB.open("loglab", 1);
      request.onupgradeneeded = () => {
        const db = request.result;
        db.createObjectStore("copies", { keyPath: "key" }); // one per operation: as_of
        db.createObjectStore("qsos", { keyPath: ["copy", "id"] }).createIndex("copy", "copy");
        db.createObjectStore("unheld", { keyPath: ["id", "version", "changed_at"] }); // QSOs the Engine turned out not to hold
        db.createObjectStore("answers", { keyPath: "key" }); // what the page needs to open
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    return opening;
  }

  // -- Is the Engine there? -----------------------------------------------------

  const PROBE_MS = 5000;
  let page = null; // what app.js gives: api, session, layout, journal
  let out = false;
  let probing = false;

  // What the page needs to open, kept from the last time the Engine gave it.
  const KEPT = /^\/(layout|overlays|operations|operations\?include_ended=true|sections)$/;

  // How long to wait for an answer before going on without the Engine, in ms;
  // 0 waits as long as the browser does. Only for requests that may be given
  // up safely: ones that change nothing, and storing a QSO, which is sent
  // again under the same ID.
  function patience(method, path) {
    if (path === "/status" || path === "/log-copy/not-held") return 5000;
    if (/^\/overlays\/[^/]+\/check$/.test(path)) return 3000;
    if (method === "POST" && path === "/qsos") return 10000;
    if (path.startsWith("/log-copy")) return 120000; // a long log, the first time
    if (method === "GET" && (KEPT.test(path) || path.startsWith("/qsos?") || path === "/sessions/current")) return 15000;
    return 0;
  }

  // While the Engine is known to be out of reach, what can be shown without
  // it is shown at once; probe() finds out when it is back.
  const skip = (method, path) => out && method === "GET" && (KEPT.test(path) || path.startsWith("/qsos?"));

  // Answers from something in front of the Engine, saying it is not there.
  const isGateway = (status) => (status >= 502 && status <= 504) || (status >= 520 && status <= 530);

  function unreachable(path) {
    // A slow dupe check alone doesn't mean the Engine is gone: ask it.
    if (/\/check$/.test(path)) probe();
    else out = true;
  }

  function reached() {
    if (!out) return;
    out = false;
    document.dispatchEvent(new CustomEvent("loglab:engine-back"));
  }

  async function probe() {
    if (probing || !page) return;
    probing = true;
    try { await page.api("GET", "/status"); } catch { /* unreachable() has noted it */ }
    probing = false;
  }

  const answerKey = (path) => `${page?.session()?.operator || ""} ${path}`;

  async function keepAnswer(method, path, data) {
    // Saving the layout answers with the layout, as asking for it does.
    if ((method !== "GET" && path !== "/layout") || !KEPT.test(path) || !page?.session()) return;
    try {
      const tx = (await open()).transaction("answers", "readwrite");
      tx.objectStore("answers").put({ key: answerKey(path), data });
      await finished(tx);
    } catch { /* no room, or a private window: the page works without */ }
  }

  async function keptAnswer(method, path) {
    if (method !== "GET" || !KEPT.test(path) || !page?.session()) return undefined;
    try {
      return (await done((await open()).transaction("answers").objectStore("answers").get(answerKey(path))))?.data;
    } catch { return undefined; }
  }

  // -- The copy -------------------------------------------------------------

  let copy = null; // the copy in use: { key, asOf, rows: Map(id -> QSO) }
  let mark = null; // where the Engine said the log stood when it was last brought up to date
  let unheld = 0; // QSOs kept here that the Engine's database does not hold

  const keyNow = () => page.layout().operation?.id || EVERYDAY;

  async function load(key) {
    if (copy?.key === key) return copy;
    const loaded = { key, asOf: null, rows: new Map() };
    try {
      const tx = (await open()).transaction(["copies", "qsos"]);
      const [about, rows] = await Promise.all([
        done(tx.objectStore("copies").get(key)),
        done(tx.objectStore("qsos").index("copy").getAll(key)),
      ]);
      loaded.asOf = about?.asOf || null;
      for (const q of rows) loaded.rows.set(q.id, q);
    } catch { /* a private window: the copy lasts as long as the page */ }
    if (copy?.key !== key) copy = loaded;
    return copy;
  }

  const same = (a, b) => a.version === b.version && a.changed_at === b.changed_at;
  const isPretend = (q) => upper(byName(q.fields), "APP_LOGLAB_PRETEND") === "Y";

  // Ask the Engine's database for each of `qsos`; the ones it does not hold,
  // to be kept. A pretend QSO is no contact, and an administrator may have
  // erased it (Principle VII), so the Engine's word is enough to drop it.
  // Throws if the Engine does not answer: then nothing may be let go of.
  async function notHeld(qsos) {
    const missing = new Set();
    for (let i = 0; i < qsos.length; i += ASK_AT_ONCE) {
      const held = qsos.slice(i, i + ASK_AT_ONCE).map(({ id, version, changed_at }) => ({ id, version, changed_at }));
      for (const id of (await page.api("POST", "/log-copy/not-held", { held })).missing) missing.add(id);
    }
    return qsos.filter((q) => missing.has(q.id) && !isPretend(q));
  }

  // With no operation, a QSO that is safe elsewhere (`settled`) stays only
  // while it is among the latest. So does one made before `madeSince`, which
  // the Engine gives when a huge pile was never uploaded.
  function stillWanted(rows, madeSince) {
    const latest = new Set([...rows.values()].sort((a, b) => b.entry - a.entry).slice(0, NEWEST).map((q) => q.id));
    return new Map([...rows].filter(([id, q]) => latest.has(id)
      || (!q.settled && !(madeSince && q.qso_start && Date.parse(q.qso_start) < Date.parse(madeSince)))));
  }

  async function update() {
    const key = keyNow();
    const was = await load(key);
    const ask = (since) => {
      const params = new URLSearchParams();
      if (key !== EVERYDAY) params.set("operation", key);
      if (since) params.set("changed_since", since);
      return page.api("GET", `/log-copy?${params}`);
    };
    let answer;
    let rows;
    for (const since of was.asOf ? [was.asOf, null] : [null]) {
      answer = await ask(since);
      rows = new Map(answer.full ? [] : was.rows);
      for (const q of answer.qsos) {
        if (q.deleted) rows.delete(q.id);
        else rows.set(q.id, { ...q, copy: key });
      }
      if (key === EVERYDAY) rows = stillWanted(rows, answer.made_since);
      if (rows.size === answer.count) break; // or something was missed: read it all
    }
    // Whatever this replaces or leaves out goes only once the database is known to have it.
    const leaving = [...was.rows.values()].filter((q) => !rows.has(q.id) || !same(q, rows.get(q.id)));
    const keep = await notHeld(leaving);
    if (keyNow() !== key || !page.session() || signingOut) return; // the operator moved on meanwhile
    const next = { key, asOf: answer.as_of, rows };
    copy = next;
    mark = answer.mark;
    try {
      const tx = (await open()).transaction(["copies", "qsos", "unheld"], "readwrite");
      const ended = finished(tx);
      const qsos = tx.objectStore("qsos");
      const about = await done(tx.objectStore("copies").get(key));
      // Another window may have let this copy go, or moved it on: then write it whole.
      const onTop = about && about.asOf === was.asOf;
      for (const q of rows.values()) if (!onTop || !was.rows.has(q.id) || !same(q, was.rows.get(q.id))) qsos.put(q);
      for (const q of leaving) if (!rows.has(q.id)) qsos.delete([key, q.id]);
      for (const q of keep) tx.objectStore("unheld").put(q);
      tx.objectStore("copies").put({ key, asOf: next.asOf });
      await ended;
    } catch { /* no room, or a private window: the copy lasts as long as the page */ }
    await letGo(key);
  }

  // Let go of every copy but `except`, each only once the Engine confirms its
  // database holds all of it. Then ask again after the QSOs it did not hold.
  async function letGo(except = null) {
    const db = await open().catch(() => null);
    if (!db) return;
    for (const { key } of await done(db.transaction("copies").objectStore("copies").getAll())) {
      if (key === except) continue;
      const rows = await done(db.transaction("qsos").objectStore("qsos").index("copy").getAll(key));
      const keep = await notHeld(rows);
      const tx = db.transaction(["copies", "qsos", "unheld"], "readwrite");
      for (const q of keep) tx.objectStore("unheld").put(q);
      for (const q of rows) tx.objectStore("qsos").delete([key, q.id]);
      tx.objectStore("copies").delete(key);
      await finished(tx);
    }
    const kept = await done(db.transaction("unheld").objectStore("unheld").getAll());
    const still = kept.length ? await notHeld(kept) : [];
    if (still.length < kept.length) {
      const tx = db.transaction("unheld", "readwrite");
      const stays = new Set(still);
      for (const q of kept) if (!stays.has(q)) tx.objectStore("unheld").delete([q.id, q.version, q.changed_at]);
      await finished(tx);
    }
    unheld = still.length;
  }

  let updating = false;
  let signingOut = false; // signing out: the copy is on its way out
  let timer = null;
  const AFTER_MS = 500; // a burst of changes is fetched once

  function updateSoon() {
    if (timer || updating) return;
    timer = setTimeout(async () => {
      timer = null;
      if (!page.session()?.permissions?.includes("view") || out || signingOut) return;
      updating = true;
      try { await update(); } catch { /* the next word from the Engine tries again */ }
      updating = false;
    }, AFTER_MS);
  }

  let heardAt = 0;
  document.addEventListener("loglab:live", (event) => {
    heardAt = Date.now();
    reached();
    if (event.detail.log !== mark || copy?.key !== keyNow()) updateSoon();
  });
  // Another operation was picked, or there is no live word to go by.
  document.addEventListener("loglab:log-loaded", () => {
    if (copy?.key !== keyNow() || Date.now() - heardAt > 20000) updateSoon();
  });

  window.LabLogOffline = Object.freeze({
    rules: Object.freeze({ check, choose, stillWanted }),
    patience,
    skip,
    isGateway,
    unreachable,
    reached,
    keepAnswer,
    keptAnswer,
    out: () => out,
    unheld: () => unheld,

    connect(given) {
      page = given;
      setInterval(() => { if (out) probe(); }, PROBE_MS);
      // Ask the browser not to clear the copy when the disk runs low. Chrome
      // and Edge decide by themselves; Firefox would interrupt with a question.
      if (navigator.userAgentData && navigator.storage?.persist) navigator.storage.persist().catch(() => {});
      // The page itself opens with no Engine (sw.js) where browsers allow it:
      // over HTTPS, or on the computer the Engine runs on.
      if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
    },

    // What the Log shows from the copy, and when the copy was last brought up
    // to date; null if there is none.
    async log(how) {
      const { asOf, rows } = await load(keyNow());
      return asOf ? { asOf, qsos: choose([...rows.values()], how) } : null;
    },

    // The dupe check, from the copy and what waits in the journal.
    async check(overlay, operation, fields) {
      const { rows } = await load(keyNow());
      return check({
        overlay, operation, fields,
        gota: Boolean(page.layout().operation?.gota),
        operator: page.session().operator,
        rows: [...rows.values()],
        waiting: page.journal(),
      });
    },

    // Signing out leaves nothing of the log on this computer, except what the
    // Engine's database can't be asked about or does not hold.
    async signOut() {
      signingOut = true;
      try {
        const tx = (await open()).transaction("answers", "readwrite");
        tx.objectStore("answers").clear();
        await finished(tx);
        if (!out) await letGo();
      } catch { /* kept: the next sign-in here asks again */ }
      copy = null;
      mark = null;
      signingOut = false;
    },
  });
})();
