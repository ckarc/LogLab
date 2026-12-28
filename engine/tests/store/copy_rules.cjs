// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Runs the page's own dupe check and Log order (web/offline.js) for
// test_log_copy_api.py: a JSON list of questions in, a list of answers out.
"use strict";

const fs = require("node:fs");
const vm = require("node:vm");

const window = {};
const document = { addEventListener() {} };
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), { window, document });
const { check, choose, stillWanted } = window.LabLogOffline.rules;
const questions = JSON.parse(fs.readFileSync(0, "utf8"));
const answers = questions.map((q) => {
  if (q.check) return check(q.check);
  if (q.merge) return [...stillWanted(new Map([...q.rows, ...q.merge].map((r) => [r.id, r])), q.madeSince).keys()];
  return choose(q.rows, q.choose).map((r) => r.id);
});
process.stdout.write(JSON.stringify(answers));
