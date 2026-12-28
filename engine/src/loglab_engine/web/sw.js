// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Lets the page open while the Engine is out of reach. The Engine is always
// asked first, so a new version shows at once; only when it does not answer is
// the page this browser last had from it used. Nothing under /api is kept
// here: the log's copy is offline.js's.
"use strict";

const CACHE = "loglab-page";
const WAIT_MS = 5000; // how long the Engine has to answer
const GONE_MS = 10000; // after it has not, how long the rest of the page comes straight from here
let goneAt = 0;

// The page, and every file it names.
async function keepPage() {
  const cache = await caches.open(CACHE);
  const page = await fetch("/", { cache: "no-store" });
  if (!isPage(page)) throw new Error("The page could not be read.");
  const text = await page.clone().text();
  const files = [...text.matchAll(/(?:src|href)="(\/static\/[^"]+)"/g)].map((m) => m[1]);
  await cache.addAll(files);
  await cache.put("/", page);
}

// Not a sign-in page put in front of the Engine, nor an error.
const isPage = (response) => response.ok && !response.redirected && response.type === "basic";

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(keepPage());
});
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

async function answer(request, key) {
  const cache = await caches.open(CACHE);
  const kept = await cache.match(key);
  if (kept && Date.now() - goneAt < GONE_MS) return kept;
  try {
    const response = await fetch(request, kept ? { signal: AbortSignal.timeout(WAIT_MS) } : {});
    if (isPage(response)) await cache.put(key, response.clone());
    else if (kept && response.status >= 500) return kept;
    return response;
  } catch (error) {
    if (!kept) throw error;
    goneAt = Date.now();
    return kept;
  }
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  // A popped-out box (/?module=map) is the same page.
  if (event.request.mode === "navigate" && url.pathname === "/") event.respondWith(answer(event.request, "/"));
  else if (url.pathname.startsWith("/static/")) event.respondWith(answer(event.request, url.pathname));
});
