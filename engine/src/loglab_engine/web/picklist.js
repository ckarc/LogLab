// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// A pick list: a text box that offers only the values the rules allow, and
// narrows them as you type. Typing a code, or any part of its meaning
// ("new br" for NB), shows the matches as "NB - New Brunswick"; arrow keys
// or the mouse pick one. Once the box holds a value, its meaning is shown
// under it, so the operator can confirm it. The box always holds the code:
// the QSO stores and exports only that.
//
// Two ways to use it:
// - Strict (setting up an operation): a value that isn't one of the
//   possibilities can't be saved; the form won't submit.
// - Entry (New QSO): fast typing comes first. Typing KS and pressing Tab or
//   Enter goes on exactly as without the list. A typed meaning that fits
//   exactly one value becomes its code before the QSO goes on; one that
//   fits several stops Tab and Enter there, with the list open, so a
//   half-typed name is never stored as the section. Anything that fits
//   nothing is left as typed, and the Engine says what's wrong with it, as
//   it always has (a bad exchange is a warning, never a refusal).
// The Engine checks the value again when it is saved either way.
"use strict";

(() => {
  const SHOWN = 12;
  let next = 0;

  // `source` gives the possibilities: `possible(text)` the values that fit
  // what is typed so far, best first, each {code, name}; `valid(value)`
  // whether a whole value is one; `name(value)` its meaning. It can be
  // changed later with `set` (New QSO changes it with the overlay), or set
  // to null to make the box a plain box again.
  function attach(input, source, { entry = false } = {}) {
    const id = `picklist-${++next}`;
    const list = document.createElement("ul");
    list.id = id;
    list.className = "picklist";
    list.setAttribute("role", "listbox");
    list.hidden = true;
    const meaning = document.createElement("span");
    meaning.className = "picklist-name hint";
    meaning.setAttribute("aria-live", "polite");
    input.after(meaning, list);
    input.autocomplete = "off";

    let shown = [];
    let found = [];
    let active = -1;
    let moved = false; // the operator moved through the list with the arrow keys

    const text = () => input.value.trim().toUpperCase();

    const describe = () => {
      const value = text();
      meaning.textContent = source && value && source.valid(value) ? `${value} - ${source.name(value)}` : "";
      meaning.title = meaning.textContent; // the whole of it, where New QSO cuts it short
    };

    const check = () => {
      describe();
      if (entry) return;
      const value = text();
      input.setCustomValidity(source && value && !source.valid(value) ? "Pick one from the list." : "");
    };

    const close = () => {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
      active = -1;
      moved = false;
    };

    const highlight = (index) => {
      active = index;
      [...list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
      if (index >= 0) {
        input.setAttribute("aria-activedescendant", `${id}-${index}`);
        list.children[index].scrollIntoView({ block: "nearest" });
      } else {
        input.removeAttribute("aria-activedescendant");
      }
    };

    const put = (code) => {
      input.value = code;
      close();
      check();
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };

    const render = () => {
      list.replaceChildren();
      shown.forEach((item, i) => {
        const li = document.createElement("li");
        li.id = `${id}-${i}`;
        li.setAttribute("role", "option");
        const code = document.createElement("b");
        code.textContent = item.code;
        li.append(code, ` - ${item.name}`);
        // mousedown, not click, so the box keeps focus and doesn't close first.
        li.addEventListener("mousedown", (event) => {
          event.preventDefault();
          put(shown[i].code);
        });
        list.append(li);
      });
      const more = (words) => {
        const li = document.createElement("li");
        li.className = "picklist-none";
        li.textContent = words;
        list.append(li);
      };
      if (!shown.length) more(entry ? "Nothing matches; it will be logged as typed." : "Nothing matches.");
      else if (found.length > shown.length) more(`${found.length - shown.length} more; keep typing to narrow.`);
    };

    const open = () => {
      if (!source) return;
      const typed = text();
      found = source.possible(typed);
      shown = found.slice(0, SHOWN);
      render();
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      list.scrollIntoView({ block: "nearest" });
      moved = false;
      // An exact match comes first: show it picked, so Enter keeps it.
      highlight(shown.length && shown[0].code === typed ? 0 : -1);
    };

    // What Tab or Enter should leave in the box first, in entry: the
    // highlighted value the operator moved to, or the one value a typed
    // meaning fits. `null` means leave the box as it is; `false` means the
    // typing fits several values, so don't go on.
    const settle = () => {
      if (!source) return null;
      if (!list.hidden && moved && active >= 0) return shown[active].code;
      const value = text();
      if (!value || source.valid(value)) return null;
      const fits = source.possible(value);
      if (fits.length === 1) return fits[0].code;
      if (!fits.length) return null;
      // A whole name wins over names that only hold it: KANSAS is KS, not
      // ARKANSAS; VIRGINIA is VA, not WEST VIRGINIA. So does the one name or
      // code that starts with what was typed (KANS is KS).
      const name = (f) => f.name.toUpperCase();
      const whole = fits.filter((f) => name(f) === value);
      if (whole.length === 1) return whole[0].code;
      const starts = fits.filter((f) => f.code.startsWith(value) || name(f).startsWith(value));
      if (starts.length === 1) return starts[0].code;
      return false;
    };

    // New QSO empties its boxes after each QSO without an input event.
    document.addEventListener("loglab:entry-reset", () => { close(); check(); });
    input.form?.addEventListener("reset", () => setTimeout(check, 0));
    if (entry) list.classList.add("floating");

    input.addEventListener("input", (event) => {
      check();
      if (event.isTrusted) open();
    });
    input.addEventListener("focus", () => { if (!entry) open(); });
    input.addEventListener("blur", () => {
      close();
      if (entry) {
        const code = settle();
        if (code) put(code);
      }
      check();
    });
    input.addEventListener("keydown", (event) => {
      if (!source) return;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (list.hidden) {
          open();
          return;
        }
        if (!shown.length) return;
        const step = event.key === "ArrowDown" ? 1 : -1;
        highlight((active + step + shown.length) % shown.length);
        moved = true;
      } else if (event.key === "Escape" && !list.hidden) {
        event.preventDefault(); // close the list, not the dialog
        event.stopPropagation();
        close();
      } else if (entry && (event.key === "Tab" || event.key === "Enter") && !event.shiftKey) {
        const code = settle();
        if (code === false) {
          // Several values fit: stay here with the list open; nothing is stored.
          event.preventDefault();
          event.stopPropagation();
          open();
          return;
        }
        if (code) put(code); // then Tab or Enter goes on as usual, with the code
        close();
      } else if (!entry && event.key === "Enter" && !list.hidden && active >= 0) {
        event.preventDefault(); // pick, don't submit the form
        put(shown[active].code);
      }
    });

    const control = {
      set(next) {
        source = next;
        input.setAttribute("role", source ? "combobox" : "textbox");
        if (source) {
          input.setAttribute("aria-autocomplete", "list");
          input.setAttribute("aria-controls", id);
          input.setAttribute("aria-expanded", "false");
        } else {
          for (const a of ["aria-autocomplete", "aria-controls", "aria-expanded"]) input.removeAttribute(a);
          input.setCustomValidity("");
        }
        close();
        check();
      },
      // Fill the box from elsewhere (a click on the map), as if picked.
      put,
    };
    control.set(source);
    return control;
  }

  // Order matches: the code itself, then codes that start with the text,
  // then meanings that start with it, then meanings with a word that starts
  // with it, then meanings that hold it anywhere.
  function rank(items, text) {
    if (!text) return items;
    const scored = [];
    for (const item of items) {
      const name = item.name.toUpperCase();
      let score;
      if (item.code === text) score = 0;
      else if (item.code.startsWith(text)) score = 1;
      else if (name.startsWith(text)) score = 2;
      else if (name.includes(` ${text}`)) score = 3;
      else if (name.includes(text)) score = 4;
      else continue;
      scored.push([score, item]);
    }
    return scored.sort((a, b) => a[0] - b[0]).map(([, item]) => item);
  }

  // Values that are a count from 1 to 99 followed by one of `choices`, like
  // Winter Field Day's 2O. Typing the count shows that count with each
  // choice; typing a letter or a word after it narrows the choices.
  function counted(choices) {
    const byCode = new Map(choices.map((c) => [c.code, c]));
    const parse = (value) => /^([1-9][0-9]?)([A-Z0-9]+)$/.exec(value);
    return {
      possible(text) {
        const typed = /^([0-9]*)\s*(.*)$/.exec(text);
        const count = typed[1] || "1";
        if (!/^[1-9][0-9]?$/.test(count)) return [];
        return rank(choices, typed[2]).map((c) => ({ code: `${count}${c.code}`, name: c.name }));
      },
      valid(value) {
        const parts = parse(value);
        return Boolean(parts) && byCode.has(parts[2]);
      },
      name(value) {
        const parts = parse(value);
        return parts && byCode.has(parts[2]) ? byCode.get(parts[2]).name : "";
      },
    };
  }

  // A fixed list of values, each {code, name}.
  function fixed(items) {
    const byCode = new Map(items.map((i) => [i.code, i]));
    return {
      possible: (text) => rank(items, text),
      valid: (value) => byCode.has(value),
      name: (value) => byCode.get(value)?.name || "",
    };
  }

  // The ARRL and RAC sections from the Engine's own list, loaded once, with
  // what a part also takes (MX, DX) named by its choices.
  let sections = null;
  function sectionsFor(part) {
    sections ||= window.LabLog.api("GET", "/sections")
      .then((r) => r.sections.map((s) => ({ code: s.code, name: s.name })))
      .catch((error) => { sections = null; throw error; });
    const named = new Map((part.choices || []).map((c) => [c.code, c.name]));
    const also = (part.also || []).map((code) => ({ code, name: named.get(code) || "Also taken in this contest" }));
    return sections.then((list) => fixed([...list, ...also]));
  }

  // The pick list an exchange part calls for, or null for none. A promise,
  // since the sections come from the Engine.
  async function forPart(part) {
    if (part.sections) return sectionsFor(part);
    if (part.choices?.length) return part.counted ? counted(part.choices) : fixed(part.choices);
    return null;
  }

  window.LabLogPicklist = { attach, counted, fixed, rank, forPart };
})();
