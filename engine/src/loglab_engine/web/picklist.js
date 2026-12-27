// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// A pick list: a text box that offers only the values the rules allow, and
// narrows them as you type. Typing a code, or any part of its meaning, shows
// the matches; arrow keys or the mouse pick one. A value that isn't one of
// the possibilities can't be saved: the box says so, and the form won't
// submit. The Engine checks the value again when it is saved.
"use strict";

(() => {
  const SHOWN = 12;
  let next = 0;

  // `possible(text)` gives the values that fit what is typed so far, best
  // first, each {code, name}. `valid(value)` says whether a whole value is one
  // of the possibilities.
  function attach(input, { possible, valid }) {
    const id = `picklist-${++next}`;
    const list = document.createElement("ul");
    list.id = id;
    list.className = "picklist";
    list.setAttribute("role", "listbox");
    list.hidden = true;
    input.after(list);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-controls", id);
    input.setAttribute("aria-expanded", "false");
    input.autocomplete = "off";

    let shown = [];
    let active = -1;

    const check = () => {
      const value = input.value.trim().toUpperCase();
      input.setCustomValidity(value && !valid(value) ? "Pick one from the list." : "");
    };

    const close = () => {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
      active = -1;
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

    const choose = (index) => {
      input.value = shown[index].code;
      close();
      check();
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };

    const open = async () => {
      const text = input.value.trim().toUpperCase();
      const found = await possible(text);
      if (input.value.trim().toUpperCase() !== text) return; // typed on since
      shown = found.slice(0, SHOWN);
      list.replaceChildren();
      shown.forEach((item, i) => {
        const li = document.createElement("li");
        li.id = `${id}-${i}`;
        li.setAttribute("role", "option");
        const code = document.createElement("b");
        code.textContent = item.code;
        li.append(code, ` ${item.name}`);
        // mousedown, not click, so the box keeps focus and doesn't close first.
        li.addEventListener("mousedown", (event) => {
          event.preventDefault();
          choose(i);
        });
        list.append(li);
      });
      if (!shown.length) {
        const li = document.createElement("li");
        li.className = "picklist-none";
        li.textContent = "Nothing matches.";
        list.append(li);
      } else if (found.length > shown.length) {
        const li = document.createElement("li");
        li.className = "picklist-none";
        li.textContent = `${found.length - shown.length} more; keep typing to narrow.`;
        list.append(li);
      }
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      list.scrollIntoView({ block: "nearest" });
      // An exact match comes first; start on it so Enter keeps it.
      highlight(shown.length && shown[0].code === text ? 0 : -1);
    };

    input.addEventListener("input", (event) => {
      check();
      if (event.isTrusted) open();
    });
    input.addEventListener("focus", open);
    input.addEventListener("blur", () => {
      close();
      check();
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (list.hidden) {
          open();
          return;
        }
        if (!shown.length) return;
        const step = event.key === "ArrowDown" ? 1 : -1;
        highlight((active + step + shown.length) % shown.length);
      } else if (event.key === "Enter" && !list.hidden && active >= 0) {
        event.preventDefault(); // pick, don't submit the form
        choose(active);
      } else if (event.key === "Escape" && !list.hidden) {
        event.preventDefault(); // close the list, not the dialog
        event.stopPropagation();
        close();
      }
    });
    check();
  }

  // Order matches: the code itself, then codes that start with the text,
  // then meanings with a word that starts with it, then meanings that hold it.
  function rank(items, text) {
    if (!text) return items;
    const scored = [];
    for (const item of items) {
      const name = item.name.toUpperCase();
      let score;
      if (item.code === text) score = 0;
      else if (item.code.startsWith(text)) score = 1;
      else if (name.split(/[^A-Z0-9]+/).some((w) => w.startsWith(text))) score = 2;
      else if (name.includes(text)) score = 3;
      else continue;
      scored.push([score, item]);
    }
    return scored.sort((a, b) => a[0] - b[0]).map(([, item]) => item);
  }

  // Values that are a count from 1 to 99 followed by one of `choices`, like
  // Winter Field Day's 2O. Typing the count shows that count with each
  // choice; typing a letter or a word after it narrows the choices.
  function counted(choices) {
    const codes = new Set(choices.map((c) => c.code));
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
        return Boolean(parts) && codes.has(parts[2]);
      },
    };
  }

  // A fixed list of values, each {code, name}.
  function fixed(items) {
    const codes = new Set(items.map((i) => i.code));
    return { possible: (text) => rank(items, text), valid: (value) => codes.has(value) };
  }

  window.LabLogPicklist = { attach, counted, fixed, rank };
})();
