// SPDX-FileCopyrightText: 2026 LabLog contributors
// SPDX-License-Identifier: AGPL-3.0-only

// The Map box: one box, several maps, chosen by the tabs along its top.
//
//   World         paths from the station to the latest QSOs, along the great
//                 circle, coloured by band, with the night side shaded.
//   Beam heading  the same QSOs on a map centred on the station, where every
//                 path is a straight line at its beam heading.
//   Sections      every ARRL and RAC section, filled in once worked.
//   CQ zones      every CQ zone (CQ WW), filled in once worked.
//   ITU zones     every ITU zone (IARU HF), filled in once worked.
//   Grids         every 2 by 1 degree grid square worked (VHF contests).
//   Parks         every POTA park hunted or activated, from the park list.
//
// The operation picks the tab the box starts on, from what its exchange
// asks for (a section, a CQ zone, an ITU zone, a grid square; a POTA
// operation, the parks; otherwise the world). The
// operator may pick another; the choice is kept with their layout, one per
// kind of operation. The map's look, dark or light, is theirs too.
//
// The Engine says what is worked and where each end of a QSO was
// (Principle I); this page only draws it (Principle II). The shapes ship
// with LabLog, and the night side is worked out from the clock, so every
// map draws with no internet connection (Principle V).
"use strict";

(() => {
  const SVG = "http://www.w3.org/2000/svg";
  const $ = (selector, root = document) => root.querySelector(selector);
  const box = $("#map");
  const svg = $("#map-svg");
  const frame = $("#map-frame");
  const legend = $("#map-legend");
  const info = $("#map-info");
  const note = $("#map-note");
  const count = $("#map-count");
  const qsosBox = $("#world-qsos");
  const MAX_ZOOM = 8;
  const W = 1000; // every map is drawn 1000 units wide
  const STEPS = 64; // points along each great-circle path
  const LABELLED = 6; // the newest QSOs whose calls are written on the map
  const NIGHT_EVERY_MS = 5 * 60 * 1000;
  const MIN_LABEL_WIDTH = 560; // pixels: below this, labels shrink with the map

  const TABS = ["world", "beam", "sections", "cq", "itu", "grids", "parks"];
  const TAB_NAMES = {
    world: "World", beam: "Beam heading", sections: "Sections", cq: "CQ zones", itu: "ITU zones", grids: "Grids", parks: "Parks",
  };
  // One colour per band, so a glance tells which band each path was on.
  const BAND_COLOURS = {
    "2190m": "#8d6e63", "630m": "#8d6e63", "160m": "#a0785a", "80m": "#b07cff", "60m": "#7f8cff",
    "40m": "#4f8dff", "30m": "#2ec4d6", "20m": "#35d07f", "17m": "#b7e04a", "15m": "#ffc53d",
    "12m": "#ff9a3d", "10m": "#ff5d6c", "6m": "#ff7fd1", "4m": "#e38cff", "2m": "#c9a6ff",
    "1.25m": "#9fd3ff", "70cm": "#7de3c3",
  };
  const OTHER_BAND = "#c4cad6";

  const el = (name, attrs = {}, parent = null) => {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
    if (parent) parent.append(node);
    return node;
  };
  const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  const callText = (text) => (text || "").replaceAll("0", "Ø");
  const radians = (deg) => (deg * Math.PI) / 180;
  const degrees = (rad) => (rad * 180) / Math.PI;
  const wrap = (lon) => ((((lon + 180) % 360) + 360) % 360) - 180;
  const fixed = (n) => n.toFixed(1);

  // -- Where the box is ---------------------------------------------------

  let tab = "world";
  let startTab = "world"; // the one this operation calls for
  let overlayId = "everyday";
  let also = []; // what the overlay also takes as a section, like DX or MX
  let sectionTitle = "Sections";
  let full = { x: 0, y: 0, w: W, h: 500 };
  let view = { ...full };
  let picked = null;
  let latest = null; // the Engine's last answer for this tab
  let drawn = null; // what the drawn map needs to find things again
  let busy = null;

  // -- Shapes, loaded once ------------------------------------------------

  const files = {};
  const load = (name) => {
    files[name] = files[name] || fetch(`/static/maps/${name}.json`).then((r) => {
      if (!r.ok) throw new Error("the map's shapes could not be loaded");
      return r.json();
    });
    files[name].catch(() => { delete files[name]; });
    return files[name];
  };
  // "M x y L x y ... Z" in degrees (x the longitude, y the latitude negated)
  // as rings of [longitude, latitude].
  function rings(d) {
    return d.split("M").filter(Boolean).map((ring) => ring.replace(/Z/g, "").split("L").map((p) => {
      const [x, y] = p.trim().split(/\s+/).map(Number);
      return [x, -y];
    }));
  }
  let countries = null; // [{ name, rings }]
  async function loadCountries() {
    if (!countries) countries = (await load("world")).shapes.map((s) => ({ name: s.name, rings: rings(s.d) }));
    return countries;
  }

  // -- Great circles and the sun -----------------------------------------

  function greatCircle(a, b) {
    const xyz = (p) => [
      Math.cos(radians(p.lat)) * Math.cos(radians(p.lon)),
      Math.cos(radians(p.lat)) * Math.sin(radians(p.lon)),
      Math.sin(radians(p.lat)),
    ];
    const p = xyz(a);
    const q = xyz(b);
    const angle = Math.acos(Math.min(1, Math.max(-1, p[0] * q[0] + p[1] * q[1] + p[2] * q[2])));
    const points = [];
    let last = null;
    for (let i = 0; i <= STEPS; i += 1) {
      const t = i / STEPS;
      let v = p;
      if (angle > 1e-9) {
        const s = Math.sin(angle);
        const ka = Math.sin((1 - t) * angle) / s;
        const kb = Math.sin(t * angle) / s;
        v = [ka * p[0] + kb * q[0], ka * p[1] + kb * q[1], ka * p[2] + kb * q[2]];
      }
      let lon = degrees(Math.atan2(v[1], v[0]));
      const lat = degrees(Math.atan2(v[2], Math.hypot(v[0], v[1])));
      // Each longitude within half a turn of the one before, so the path
      // runs on across the map's edge instead of jumping back.
      if (last !== null) lon += 360 * Math.round((last - lon) / 360);
      last = lon;
      points.push([lon, lat]);
    }
    return points;
  }

  // The beam heading from `a` to `b`, in degrees from true north.
  function bearing(a, b) {
    const f1 = radians(a.lat);
    const f2 = radians(b.lat);
    const dl = radians(b.lon - a.lon);
    const y = Math.sin(dl) * Math.cos(f2);
    const x = Math.cos(f1) * Math.sin(f2) - Math.sin(f1) * Math.cos(f2) * Math.cos(dl);
    return Math.round((degrees(Math.atan2(y, x)) + 360) % 360);
  }

  // Where the sun is overhead at time `t` (ms), by the low-precision formulas
  // of the Astronomical Almanac: good to a fraction of a degree, plenty for
  // shading the night side of a map.
  function subsolar(t) {
    const n = t / 864e5 - 10957.5; // days since 2000-01-01 12:00 UTC
    const g = radians((357.529 + 0.98560028 * n) % 360);
    const q = radians((280.459 + 0.98564736 * n) % 360);
    const lambda = q + radians(1.915) * Math.sin(g) + radians(0.020) * Math.sin(2 * g);
    const eps = radians(23.439 - 0.00000036 * n);
    const dec = Math.asin(Math.sin(eps) * Math.sin(lambda));
    const ra = Math.atan2(Math.cos(eps) * Math.sin(lambda), Math.cos(lambda));
    const gmst = (280.46061837 + 360.98564736629 * n) % 360;
    return { dec, lon: wrap(degrees(ra) - gmst) };
  }
  // How high the sun stands, in degrees, at a place.
  const sunAltitude = (sun, lat, lon) => degrees(Math.asin(
    Math.sin(lat) * Math.sin(sun.dec) + Math.cos(lat) * Math.cos(sun.dec) * Math.cos(lon - radians(sun.lon)),
  ));

  // -- Projections --------------------------------------------------------

  // Equal Earth (Šavrič, Patterson and Jenny, 2018), centred on a longitude.
  const A1 = 1.340264;
  const A2 = -0.081106;
  const A3 = 0.000893;
  const A4 = 0.003796;
  const M = Math.sqrt(3) / 2;
  function equalEarthRaw(lambda, phi) {
    const th = Math.asin(M * Math.sin(phi));
    const t2 = th * th;
    const t6 = t2 * t2 * t2;
    return [
      (lambda * Math.cos(th)) / (M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2))),
      th * (A1 + A2 * t2 + t6 * (A3 + A4 * t2)),
    ];
  }
  function equalEarthInverse(x, y) {
    let th = y;
    for (let i = 0; i < 8; i += 1) {
      const t2 = th * th;
      const t6 = t2 * t2 * t2;
      const f = th * (A1 + A2 * t2 + t6 * (A3 + A4 * t2)) - y;
      const df = A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2);
      th -= f / df;
    }
    const t2 = th * th;
    const t6 = t2 * t2 * t2;
    const lambda = (x * M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2))) / Math.cos(th);
    return [lambda, Math.asin(Math.sin(th) / M)];
  }
  const EE_X = equalEarthRaw(Math.PI, 0)[0];
  const EE_Y = equalEarthRaw(0, Math.PI / 2)[1];

  // The world drawn in Equal Earth, `centre` in the middle.
  function equalEarth(centre) {
    const s = W / 2 / EE_X;
    const h = 2 * EE_Y * s;
    // Longitudes are taken as given, not wrapped: a path or shape that runs
    // past the map's edge is drawn past it, and the edge trims it.
    const project = (lon, lat) => {
      const [x, y] = equalEarthRaw(radians(lon - centre), radians(lat));
      return [W / 2 + x * s, h / 2 - y * s];
    };
    const outline = [];
    for (let lat = -90; lat <= 90; lat += 2) outline.push(project(centre + 180, lat));
    for (let lat = 90; lat >= -90; lat -= 2) outline.push(project(centre - 180, lat));
    // A ring in degrees as a path: unwrapped around the centre, then drawn
    // again a turn east and west, so whatever runs off one edge shows at the other.
    const ring = (points) => {
      let last = null;
      const unwrapped = points.map(([lon, lat]) => {
        let x = wrap(lon - centre);
        if (last !== null) x += 360 * Math.round((last - x) / 360);
        last = x;
        return [x, lat];
      });
      let d = "";
      for (const turn of [-360, 0, 360]) {
        const xs = unwrapped.map((p) => p[0] + turn);
        if (Math.max(...xs) < -180 || Math.min(...xs) > 180) continue;
        d += `M${unwrapped.map(([x, lat]) => project(centre + x + turn, lat).map(fixed).join(" ")).join("L")}Z`;
      }
      return d;
    };
    // The place on the map under (x, y), or null off the globe.
    const invert = (x, y) => {
      const [lambda, phi] = equalEarthInverse((x - W / 2) / s, (h / 2 - y) / s);
      return Math.abs(lambda) > Math.PI ? null : [degrees(lambda) + centre, degrees(phi)];
    };
    return { w: W, h, project, ring, invert, outline: `M${outline.map((p) => p.map(fixed).join(" ")).join("L")}Z` };
  }

  // The world drawn azimuthal equidistant on `home`: distance from the
  // middle is distance from the station, and the direction is the heading.
  function azimuthal(home) {
    const h = 760;
    const r = 340;
    const cx = W / 2;
    const cy = h / 2;
    const f0 = radians(home.lat);
    const l0 = radians(home.lon);
    const reach = (lon, lat) => Math.acos(Math.max(-1, Math.min(1,
      Math.sin(f0) * Math.sin(radians(lat)) + Math.cos(f0) * Math.cos(radians(lat)) * Math.cos(radians(lon) - l0))));
    const project = (lon, lat) => {
      const f = radians(lat);
      const dl = radians(lon) - l0;
      const c = reach(lon, lat);
      const k = c < 1e-9 ? 1 : c / Math.sin(c);
      const x = k * Math.cos(f) * Math.sin(dl);
      const y = k * (Math.cos(f0) * Math.sin(f) - Math.sin(f0) * Math.cos(f) * Math.cos(dl));
      return [cx + (x * r) / Math.PI, cy - (y * r) / Math.PI];
    };
    // A ring that goes all the way round the station's antipode would be
    // drawn inside out; such a ring is left off (it lies on the far edge).
    const ring = (points, holdsHome) => {
      if (!holdsHome) {
        let turn = 0;
        let last = null;
        for (const [lon, lat] of points) {
          const [x, y] = project(lon, lat);
          const a = Math.atan2(y - cy, x - cx);
          if (last !== null) turn += Math.atan2(Math.sin(a - last), Math.cos(a - last));
          last = a;
        }
        if (Math.abs(turn) > Math.PI) return "";
      }
      return `M${points.map(([lon, lat]) => project(lon, lat).map(fixed).join(" ")).join("L")}Z`;
    };
    const invert = (x, y) => {
      const px = ((x - cx) / r) * Math.PI;
      const py = (-(y - cy) / r) * Math.PI;
      const c = Math.hypot(px, py);
      if (c > Math.PI) return null;
      const f = Math.asin(Math.cos(c) * Math.sin(f0) + (c ? (py * Math.sin(c) * Math.cos(f0)) / c : 0));
      const l = l0 + Math.atan2(px * Math.sin(c), c * Math.cos(f0) * Math.cos(c) - py * Math.sin(f0) * Math.sin(c));
      return [degrees(l), degrees(f)];
    };
    return { w: W, h, r, cx, cy, project, ring, invert };
  }

  // A part of the world, flat (equirectangular, shrunk east to west by the
  // cosine of its middle latitude), big enough to hold `places` and the
  // station with room around them: the grid square and park maps.
  function regional(places, home) {
    const centre = home ? home.lon : places.length ? places[0].lon : 0;
    const xs = places.map((p) => wrap(p.lon - centre));
    const ys = places.map((p) => p.lat);
    if (home) { xs.push(0); ys.push(home.lat); }
    if (!xs.length) { xs.push(0); ys.push(0); }
    let west = Math.min(...xs) - 6;
    let east = Math.max(...xs) + 6;
    let south = Math.max(-84, Math.min(...ys) - 4);
    let north = Math.min(84, Math.max(...ys) + 4);
    const middle = (south + north) / 2;
    const k = Math.cos(radians(middle));
    // At least about 40 by 20 degrees, and twice as wide as high, like the
    // world map, so it fills the same box.
    const grow = (lo, hi, span) => (hi - lo >= span ? [lo, hi] : [(lo + hi) / 2 - span / 2, (lo + hi) / 2 + span / 2]);
    [west, east] = grow(west, east, 40);
    [south, north] = grow(south, north, 20);
    [west, east] = grow(west, east, ((north - south) * 2) / k);
    [south, north] = grow(south, north, ((east - west) * k) / 2);
    west = Math.max(-180, west);
    east = Math.min(180, east);
    south = Math.max(-85, south);
    north = Math.min(85, north);
    const s = W / ((east - west) * k);
    const h = (north - south) * s;
    const project = (lon, lat) => [(wrap(lon - centre) - west) * k * s, (north - lat) * s];
    const ring = (points) => {
      let last = null;
      const unwrapped = points.map(([lon, lat]) => {
        let x = wrap(lon - centre);
        if (last !== null) x += 360 * Math.round((last - x) / 360);
        last = x;
        return [x, lat];
      });
      const xsr = unwrapped.map((p) => p[0]);
      if (Math.max(...xsr) < west || Math.min(...xsr) > east) return "";
      return `M${unwrapped.map(([x, lat]) => [(x - west) * k * s, (north - lat) * s].map(fixed).join(" ")).join("L")}Z`;
    };
    return { w: W, h, project, ring, centre, west, east, south, north, k, s };
  }

  // Is the point inside the ring (in degrees)? For finding the station's own country.
  function inside([x, y], ring) {
    let hit = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
      const [xi, yi] = ring[i];
      const [xj, yj] = ring[j];
      if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit;
    }
    return hit;
  }

  // -- Drawing helpers ----------------------------------------------------

  // Things that keep their size on screen when the map is zoomed: labels,
  // ends of paths, the station. Each is drawn at (x, y) and scaled by showView.
  function pin(parent, x, y, attrs = {}) {
    const g = el("g", { class: "pin", ...attrs }, parent);
    g.dataset.x = String(x);
    g.dataset.y = String(y);
    return g;
  }

  // The night side, shaded deeper through twilight, as an image under the paths.
  function night(parent, map, w, h) {
    const sun = subsolar(Date.now());
    const cw = 400;
    const ch = Math.round((cw * h) / w);
    const canvas = document.createElement("canvas");
    canvas.width = cw;
    canvas.height = ch;
    const ctx = canvas.getContext("2d");
    const image = ctx.createImageData(cw, ch);
    for (let py = 0; py < ch; py += 1) {
      for (let px = 0; px < cw; px += 1) {
        const at = map.invert(((px + 0.5) * w) / cw, ((py + 0.5) * h) / ch);
        if (!at) continue;
        const alt = sunAltitude(sun, radians(at[1]), radians(at[0]));
        if (alt >= 0) continue;
        image.data[(py * cw + px) * 4 + 3] = Math.round(Math.min(1, -alt / 12) * 255);
      }
    }
    ctx.putImageData(image, 0, 0);
    el("image", { href: canvas.toDataURL(), x: 0, y: 0, width: w, height: h, class: "map-night", preserveAspectRatio: "none" }, parent);
    return new Date().toISOString().slice(11, 16).replace(":", "");
  }

  function drawLand(parent, map, home) {
    const land = el("g", { class: "map-land" }, parent);
    for (const country of countries) {
      const holdsHome = home ? country.rings.some((r) => inside([home.lon, home.lat], r)) : false;
      const d = country.rings.map((r) => map.ring(r, holdsHome)).join("");
      if (!d) continue;
      const path = el("path", { d }, land);
      el("title", {}, path).textContent = country.name;
    }
  }

  function drawGraticule(parent, map, centre) {
    const g = el("g", { class: "map-grat" }, parent);
    const line = (points) => el("path", { d: `M${points.map((p) => p.map(fixed).join(" ")).join("L")}` }, g);
    for (let lat = -60; lat <= 60; lat += 30) {
      const points = [];
      for (let x = -180; x <= 180; x += 3) points.push(map.project(centre + x, lat));
      line(points);
    }
    for (let lon = -180; lon < 180; lon += 30) {
      const x = wrap(lon - centre);
      const points = [];
      for (let lat = -90; lat <= 90; lat += 3) points.push(map.project(centre + x, lat));
      line(points);
    }
  }

  function station(parent, x, y, name) {
    const g = pin(parent, x, y, { class: "pin map-home" });
    el("circle", { r: 9, class: "ring" }, g);
    el("circle", { r: 4.5, class: "dot" }, g);
    if (name) el("text", { x: -12, y: -10, class: "name" }, g).textContent = callText(name);
  }

  function callLabel(parent, x, y, text, colour, right) {
    const g = pin(parent, x, y, { class: "pin map-call" });
    const w = text.length * 6.6 + 12;
    const bx = right ? 7 : -7 - w;
    el("rect", { x: bx, y: -9, width: w, height: 18, rx: 9, stroke: colour }, g);
    el("text", { x: bx + w / 2, y: 4 }, g).textContent = text;
  }

  function showLegend(items) {
    legend.replaceChildren(...items.map(({ colour, text, kind }) => {
      const chip = document.createElement("span");
      chip.className = `chip${kind ? ` ${kind}` : ""}`;
      const dot = document.createElement("i");
      if (colour) dot.style.setProperty("--chip", colour);
      chip.append(dot, document.createTextNode(text));
      return chip;
    }));
  }

  function distance(km) {
    const unit = window.LabLog.layout().distance_unit;
    return unit === "km" ? `${km.toLocaleString()} km` : `${Math.round(km / 1.609344).toLocaleString()} mi`;
  }

  // -- World and Beam heading --------------------------------------------

  function describePath(p, home) {
    const when = p.qso_start ? `${p.qso_start.slice(0, 10)} ${p.qso_start.slice(11, 16).replace(":", "")}Z` : "";
    const how = [p.band, p.mode].filter(Boolean).join(" ");
    const heading = `beam ${bearing(home || p.station, p.other)}°`;
    return [callText(p.call), how, when, distance(p.km), heading].filter(Boolean).join(" · ");
  }

  function drawPaths(result, beam) {
    const home = result.home;
    const centre = home ? home.lon : 0;
    const map = beam && home ? azimuthal(home) : equalEarth(centre);
    full = { x: 0, y: 0, w: map.w, h: map.h };
    const defs = el("defs");
    const clip = el("clipPath", { id: "map-clip" }, defs);
    if (map.outline) el("path", { d: map.outline }, clip);
    else el("circle", { cx: map.cx, cy: map.cy, r: map.r }, clip);
    const glow = el("filter", { id: "map-glow", x: "-20%", y: "-20%", width: "140%", height: "140%" }, defs);
    el("feGaussianBlur", { stdDeviation: 2, result: "b" }, glow);
    const merge = el("feMerge", {}, glow);
    el("feMergeNode", { in: "b" }, merge);
    el("feMergeNode", { in: "SourceGraphic" }, merge);
    const parts = [defs, el("rect", { class: "map-bg", x: -W, y: -map.h, width: 3 * W, height: 3 * map.h })];
    if (map.outline) parts.push(el("path", { class: "map-ocean", d: map.outline }));
    else parts.push(el("circle", { class: "map-ocean", cx: map.cx, cy: map.cy, r: map.r }));
    const globe = el("g", { "clip-path": "url(#map-clip)" });
    parts.push(globe);
    if (!beam || !home) drawGraticule(globe, map, centre);
    drawLand(globe, map, beam ? home : null);
    const nightAt = night(globe, map, map.w, map.h);
    if (beam && home) parts.push(rangeRings(map));
    const lines = el("g", { class: "map-paths" });
    const ends = el("g", { class: "map-ends" });
    const labels = el("g", { class: "map-labels" });
    parts.push(lines, ends, labels);
    svg.replaceChildren(...parts);

    const paths = result.paths;
    const n = paths.length;
    const placed = [];
    const homeAt = home ? map.project(home.lon, home.lat) : null;
    // Oldest first, so the newest are drawn on top; older ones fade.
    [...paths].reverse().forEach((p, index) => {
      const points = beam && home ? [[p.station.lon, p.station.lat], [p.other.lon, p.other.lat]] : greatCircle(p.station, p.other);
      const xy = points.map(([lon, lat]) => map.project(lon, lat));
      const d = `M${xy.map((q) => q.map(fixed).join(" ")).join("L")}`;
      const age = n > 1 ? index / (n - 1) : 1;
      const newest = index >= n - LABELLED;
      const colour = BAND_COLOURS[(p.band || "").toLowerCase()] || OTHER_BAND;
      const group = el("g", { class: `map-path${newest ? " newest" : ""}`, "data-id": p.id, tabindex: 0, role: "button", stroke: colour }, lines);
      group.style.setProperty("--age", (0.3 + 0.7 * age).toFixed(2)); // through the style object: the page allows no inline style attributes
      el("title", {}, group).textContent = describePath(p, home);
      el("path", { class: "hit", d }, group);
      el("path", { class: "line", d, filter: newest ? "url(#map-glow)" : "" }, group);
      const [x, y] = xy[xy.length - 1];
      const end = pin(ends, x, y, { class: `pin map-end${newest ? " newest" : ""}` });
      el("circle", { r: newest ? 4 : 2.6, fill: colour }, end);
      end.style.setProperty("--age", (0.45 + 0.55 * age).toFixed(2));
    });
    // The newest calls, written beside their ends where there is room.
    paths.slice(0, LABELLED).forEach((p) => {
      const points = beam && home ? [[p.other.lon, p.other.lat]] : greatCircle(p.station, p.other);
      const [lon, lat] = points[points.length - 1];
      const [x, y] = map.project(lon, lat);
      if (homeAt && Math.hypot(x - homeAt[0], y - homeAt[1]) < 30) return;
      if (placed.some(([px, py]) => Math.hypot(px - x, py - y) < 20)) return;
      placed.push([x, y]);
      const colour = BAND_COLOURS[(p.band || "").toLowerCase()] || OTHER_BAND;
      callLabel(labels, x, y, callText(p.call), colour, x < map.w - 110);
    });
    if (homeAt) station(labels, homeAt[0], homeAt[1], window.LabLog.layout().operation ? null : window.LabLog.session()?.operator);
    drawn = { paths: result.paths, home };

    const bands = new Map();
    for (const p of paths) bands.set((p.band || "").toLowerCase(), (bands.get((p.band || "").toLowerCase()) || 0) + 1);
    const order = Object.keys(BAND_COLOURS);
    showLegend([
      ...[...bands.entries()].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0])).map(([band, k]) => ({
        colour: BAND_COLOURS[band] || OTHER_BAND, text: `${band || "no band"} ${k}`,
      })),
      { kind: "night", text: `night now, ${nightAt}Z` },
    ]);
  }

  // Range rings and headings round the beam map.
  function rangeRings(map) {
    const g = el("g", { class: "map-rings" });
    const km = window.LabLog.layout().distance_unit === "km";
    const step = km ? 2500 : 2000; // km or miles between rings
    const perUnit = km ? 1 : 1.609344;
    const half = 20015; // km to the antipode
    for (let d = step; d * perUnit < half; d += step) {
      const r = ((d * perUnit) / half) * map.r;
      el("circle", { cx: map.cx, cy: map.cy, r, class: d % (2 * step) ? "minor" : "" }, g);
      if (d % (2 * step) === 0) {
        el("text", { x: map.cx + 4, y: map.cy - r - 3, class: "distance" }, g).textContent = `${d.toLocaleString()} ${km ? "km" : "mi"}`;
      }
    }
    for (let a = 0; a < 360; a += 30) {
      const x = map.cx + Math.sin(radians(a)) * map.r;
      const y = map.cy - Math.cos(radians(a)) * map.r;
      el("line", { x1: map.cx, y1: map.cy, x2: x, y2: y }, g);
      const t = el("text", {
        x: map.cx + Math.sin(radians(a)) * (map.r + 18),
        y: map.cy - Math.cos(radians(a)) * (map.r + 18) + 4,
        class: "heading",
      }, g);
      t.textContent = { 0: "N", 90: "E", 180: "S", 270: "W" }[a] || `${a}°`;
    }
    el("circle", { cx: map.cx, cy: map.cy, r: map.r, class: "edge" }, g);
    return g;
  }

  async function showPaths(beam) {
    const layout = window.LabLog.layout();
    if (document.activeElement !== qsosBox) qsosBox.value = String(layout.world_qsos);
    const params = new URLSearchParams({ limit: String(layout.world_qsos) });
    if (layout.operation) params.set("operation", layout.operation.id);
    const [result] = await Promise.all([window.LabLog.api("GET", `/paths?${params}`), loadCountries()]);
    if (tab !== (beam ? "beam" : "world")) return;
    latest = result;
    drawPaths(result, beam);
    const asked = result.paths.length + result.without_place + result.without_home;
    count.textContent = asked ? `${result.paths.length} of ${asked} drawn` : "No QSOs yet";
    note.hidden = Boolean(result.home) || result.without_home === 0;
    note.textContent = beam && !result.home
      ? "Your station's grid isn't known yet, so there is no middle for the beam map. Save your LoTW station location, or look up your own call."
      : "Your station's grid isn't known yet. Save your LoTW station location, or look up your own call, and paths will be drawn from there.";
    const newest = result.paths[0];
    info.textContent = newest ? `Newest: ${describePath(newest, result.home)}` : "QSOs with a grid square are drawn.";
    showMissing(null);
  }

  // -- Sections -----------------------------------------------------------

  async function showSections() {
    const op = window.LabLog.layout().operation;
    const [map, result] = await Promise.all([
      load("arrl-sections"),
      window.LabLog.api("GET", op ? `/sections?operation=${op.id}` : "/sections"),
    ]);
    if (tab !== "sections") return;
    latest = result;
    full = { x: 0, y: 0, w: map.width, h: map.height };
    const worked = new Map(result.sections.map((s) => [s.code, s]));
    const most = Math.max(1, ...result.sections.map((s) => s.qsos));
    const insets = el("g", { class: "map-insets" });
    for (const inset of map.insets) {
      el("rect", { x: inset.x, y: inset.y, width: inset.width, height: inset.height, rx: 8 }, insets);
      el("text", { x: inset.x + 8, y: inset.y + 15 }, insets).textContent = inset.title;
    }
    const defs = el("defs");
    const stripes = el("pattern", { id: "map-stripes", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
    el("rect", { width: 6, height: 6, class: "map-stripe-bg" }, stripes);
    el("rect", { width: 3, height: 6, class: "map-stripe" }, stripes);
    const areas = el("g", { class: "map-areas" });
    const labels = el("g", { class: "map-area-labels" });
    for (const shape of map.shapes) {
      const qsos = shape.sections.map((code) => (worked.get(code) || { qsos: 0 }).qsos);
      const done = qsos.filter((q) => q > 0).length;
      const path = el("path", { d: shape.d, "data-id": shape.id, tabindex: 0, role: "button" }, areas);
      path.classList.toggle("worked", done === shape.sections.length);
      path.classList.toggle("partly", done > 0 && done < shape.sections.length);
      path.style.setProperty("--q", (qsos.reduce((a, b) => a + b, 0) / shape.sections.length / most).toFixed(2));
      el("title", {}, path).textContent = describeSection(shape, worked);
      const xs = (shape.d.match(/-?\d+(\.\d+)?/g) || []).filter((_, i) => i % 2 === 0).map(Number);
      const wide = Math.max(...xs) - Math.min(...xs);
      const label = pin(labels, shape.label[0], shape.label[1], {
        class: `pin map-area-label ${wide > 60 ? "big" : wide > 30 ? "mid" : wide > 16 ? "small" : "tiny"}${done === shape.sections.length ? " worked" : ""}`,
      });
      el("text", {}, label).textContent = shape.sections.length > 1 ? `${shape.id} ${done}/${shape.sections.length}` : shape.id;
    }
    svg.replaceChildren(defs, el("rect", { class: "map-bg", x: -W, y: -W, width: 3 * W, height: 3 * W }), insets, areas, labels);
    drawn = { sections: map.shapes, worked };

    const others = also.map((code) => ({
      code,
      name: code === "DX" ? "Outside the ARRL and RAC sections" : code === "MX" ? "Mexico" : code,
      qsos: (result.unrecognized.find((u) => u.value === code) || { qsos: 0 }).qsos,
    }));
    const total = result.sections.length + others.length;
    const done = result.worked + others.filter((o) => o.qsos > 0).length;
    count.textContent = `${sectionTitle}: ${done} of ${total} worked`;
    showLegend([{ kind: "worked", text: "worked: brighter, more QSOs" }, { kind: "needed", text: "still needed" }]);
    info.textContent = "Tap a section for its name and QSO count.";
    note.hidden = true;
    showMissing([...result.sections, ...others].filter((s) => s.qsos === 0).map((s) => ({ text: s.code, title: s.name })), "section");
  }

  function describeSection(shape, worked) {
    return shape.sections.map((code) => {
      const s = worked.get(code);
      return s ? `${s.name} (${code}): ${s.qsos ? plural(s.qsos, "QSO") : "not worked"}` : code;
    }).join(" · ");
  }

  // -- CQ and ITU zones --------------------------------------------------

  async function showZones(kind) {
    const layout = window.LabLog.layout();
    const params = new URLSearchParams({ kind });
    if (layout.operation) params.set("operation", layout.operation.id);
    const [shapes, result, home] = await Promise.all([
      load(`${kind}-zones`),
      window.LabLog.api("GET", `/zones?${params}`),
      homePlace(),
      loadCountries(),
    ]);
    if (tab !== kind) return;
    latest = result;
    const centre = home ? home.lon : 0;
    const map = equalEarth(centre);
    full = { x: 0, y: 0, w: map.w, h: map.h };
    const worked = new Map(result.zones.map((z) => [z.zone, z.qsos]));
    const most = Math.max(1, ...result.zones.map((z) => z.qsos));
    const defs = el("defs");
    el("path", { d: map.outline }, el("clipPath", { id: "map-clip" }, defs));
    const globe = el("g", { "clip-path": "url(#map-clip)" });
    drawGraticule(globe, map, centre);
    drawLand(globe, map, null);
    const areas = el("g", { class: "map-zones" }, globe);
    const labels = el("g", { class: "map-labels" });
    const name = kind === "cq" ? "CQ zone" : "ITU zone";
    for (const shape of shapes.shapes) {
      const qsos = worked.get(shape.zone) || 0;
      const path = el("path", { d: rings(shape.d).map(map.ring).join(""), "data-zone": shape.zone, tabindex: 0, role: "button" }, areas);
      path.classList.toggle("worked", qsos > 0);
      path.style.setProperty("--q", (qsos / most).toFixed(2));
      el("title", {}, path).textContent = `${name} ${shape.zone} · ${shape.name} · ${qsos ? plural(qsos, "QSO") : "not worked"}`;
      // The number goes at the zone's label point, a turn east or west if that is nearer the middle.
      const lon = shape.label[0];
      const lat = -shape.label[1];
      const x0 = wrap(lon - centre);
      const [x, y] = map.project(centre + x0, Math.max(-84, Math.min(84, lat)));
      const badge = pin(labels, x, y, { class: `pin map-zone-label${qsos ? " worked" : ""}${kind === "itu" ? " small" : ""}`, "data-zone": shape.zone });
      el("circle", { r: kind === "cq" ? 11 : 9.5 }, badge);
      el("text", { y: 0.5 }, badge).textContent = shape.zone;
    }
    svg.replaceChildren(defs, el("rect", { class: "map-bg", x: -W, y: -map.h, width: 3 * W, height: 3 * map.h }),
      el("path", { class: "map-ocean", d: map.outline }), globe, labels);
    if (home) {
      const [hx, hy] = map.project(home.lon, home.lat);
      station(labels, hx, hy, null);
    }
    drawn = { zones: shapes.shapes, worked, name };

    count.textContent = `${result.worked} of ${result.zones.length} ${kind === "cq" ? "CQ" : "ITU"} zones worked`;
    showLegend([{ kind: "worked", text: "worked: brighter, more QSOs" }, { kind: "needed", text: "still needed" }]);
    info.textContent = "Tap a zone for its name and QSO count.";
    // Values that name no zone, like an IARU HQ station's society: logged, not on the map.
    // Zones LabLog worked out from the call are counted, and said to be (Principle XX).
    const derived = result.zones.reduce((n, z) => n + z.worked_out, 0);
    note.textContent = [
      derived ? `For ${plural(derived, "QSO")}, LabLog worked the zone out from the call.` : "",
      result.unrecognized.length ? `Also logged, not a zone: ${result.unrecognized.map((u) => `${u.value} (${u.qsos})`).join(", ")}` : "",
    ].filter(Boolean).join(" ");
    note.hidden = !note.textContent;
    const names = new Map(shapes.shapes.map((s) => [s.zone, s.name]));
    showMissing(result.zones.filter((z) => z.qsos === 0).map((z) => ({ text: String(z.zone), title: names.get(z.zone) || "" })), "zone");
  }

  // -- Grid squares -----------------------------------------------------

  const squareCentre = (grid) => ({
    lon: (grid.charCodeAt(0) - 65) * 20 - 180 + Number(grid[2]) * 2 + 1,
    lat: (grid.charCodeAt(1) - 65) * 10 - 90 + Number(grid[3]) + 0.5,
  });

  // A flat map with its land, the station, and a frame for what goes on top.
  function flatBase(map) {
    full = { x: 0, y: 0, w: map.w, h: map.h };
    const defs = el("defs");
    el("rect", { x: 0, y: 0, width: map.w, height: map.h }, el("clipPath", { id: "map-clip" }, defs));
    const inner = el("g", { "clip-path": "url(#map-clip)" });
    el("rect", { class: "map-ocean", x: 0, y: 0, width: map.w, height: map.h }, inner);
    drawLand(inner, map, null);
    svg.replaceChildren(defs, el("rect", { class: "map-bg", x: -W, y: -W, width: 3 * W, height: 3 * W }), inner);
    return inner;
  }

  async function showGrids() {
    const op = window.LabLog.layout().operation;
    const [result, home] = await Promise.all([
      window.LabLog.api("GET", op ? `/grids?operation=${op.id}` : "/grids"),
      homePlace(),
      loadCountries(),
    ]);
    if (tab !== "grids") return;
    latest = result;
    const map = regional(result.grids.map((g) => squareCentre(g.grid)), home);
    const inner = flatBase(map);
    const most = Math.max(1, ...result.grids.map((g) => g.qsos));
    const squares = el("g", { class: "map-squares" }, inner);
    const lines = el("g", { class: "map-grid-lines" }, inner);
    const fields = el("g", { class: "map-fields" }, inner);
    const labels = el("g", { class: "map-labels" });
    svg.append(labels);
    // Squares worked, then the lines of every square and field, then the field letters.
    for (const g of result.grids) {
      const c = squareCentre(g.grid);
      const [x0, y0] = map.project(c.lon - 1, c.lat + 0.5);
      const [x1, y1] = map.project(c.lon + 1, c.lat - 0.5);
      const rect = el("rect", { x: fixed(x0), y: fixed(y0), width: fixed(x1 - x0), height: fixed(y1 - y0), "data-grid": g.grid, tabindex: 0, role: "button" }, squares);
      rect.style.setProperty("--q", (g.qsos / most).toFixed(2));
      el("title", {}, rect).textContent = `${g.grid}: ${plural(g.qsos, "QSO")}`;
      const label = pin(labels, (x0 + x1) / 2, (y0 + y1) / 2, { class: `pin map-square-label${x1 - x0 < 34 ? " small" : ""}` });
      el("text", {}, label).textContent = g.grid;
    }
    // Every square's lines only where a square is wide enough to see;
    // across a whole continent or more, only the fields' lines.
    const squarePx = 2 * map.k * map.s;
    const lonStep = squarePx >= 6 ? 2 : 20;
    const latStep = squarePx >= 6 ? 1 : 10;
    const from = Math.floor((map.west + map.centre + 180) / lonStep) * lonStep - 180;
    for (let lon = from; lon <= map.east + map.centre + lonStep; lon += lonStep) {
      const [x] = map.project(lon, 0);
      el("line", { x1: fixed(x), x2: fixed(x), y1: 0, y2: fixed(map.h), class: (lon + 180) % 20 === 0 ? "field" : "" }, lines);
    }
    for (let lat = Math.floor(map.south / latStep) * latStep; lat <= map.north + latStep; lat += latStep) {
      const [, y] = map.project(map.centre, lat);
      el("line", { x1: 0, x2: map.w, y1: fixed(y), y2: fixed(y), class: (lat + 90) % 10 === 0 ? "field" : "" }, lines);
    }
    // Field letters, sized to the field: a field is 20 by 10 degrees.
    const fieldSize = Math.min(34, 10 * map.s * 0.45, 20 * map.k * map.s * 0.3);
    for (let lon = Math.floor((map.west + map.centre + 180) / 20) * 20 - 180; lon < map.east + map.centre; lon += 20) {
      for (let lat = Math.floor((map.south + 90) / 10) * 10 - 90; lat < map.north; lat += 10) {
        const lonField = ((((lon + 180) % 360) + 360) % 360) / 20;
        const name = String.fromCharCode(65 + lonField) + String.fromCharCode(65 + (lat + 90) / 10);
        const [x, y] = map.project(lon + 10, lat + 5);
        el("text", { x: fixed(x), y: fixed(y), "font-size": fixed(fieldSize) }, fields).textContent = name;
      }
    }
    if (home) station(labels, ...map.project(home.lon, home.lat), null);
    drawn = { grids: result.grids };
    count.textContent = `${plural(result.worked, "grid square")} worked`;
    showLegend([{ kind: "worked", text: "worked: brighter, more QSOs" }, { kind: "field", text: "big letters: fields" }]);
    info.textContent = "Grid squares from each QSO's grid, and every square a rover gave. Tap a square for its count.";
    note.hidden = !result.unrecognized.length;
    note.textContent = `Also logged, not a grid square: ${result.unrecognized.map((u) => `${u.value} (${u.qsos})`).join(", ")}`;
    showMissing(null);
  }

  // -- Parks -------------------------------------------------------------

  async function showParks() {
    const op = window.LabLog.layout().operation;
    const [result, home] = await Promise.all([
      window.LabLog.api("GET", op ? `/worked-parks?operation=${op.id}` : "/worked-parks"),
      homePlace(),
      loadCountries(),
    ]);
    if (tab !== "parks") return;
    latest = result;
    const placed = (list) => list.filter((p) => p.latitude !== null && p.longitude !== null);
    const all = [...placed(result.hunted), ...placed(result.activated)];
    const map = regional(all.map((p) => ({ lon: p.longitude, lat: p.latitude })), home);
    flatBase(map);
    const labels = el("g", { class: "map-labels" });
    svg.append(labels);
    if (home) station(labels, ...map.project(home.lon, home.lat), null);
    for (const [list, kind] of [[result.hunted, "hunted"], [result.activated, "activated"]]) {
      for (const p of placed(list)) {
        const [x, y] = map.project(p.longitude, p.latitude);
        const g = pin(labels, x, y, { class: `pin map-park ${kind}`, "data-park": p.reference, "data-kind": kind, tabindex: 0, role: "button" });
        if (kind === "activated") el("path", { d: "M0 -8L2.4 -2.5L8 -2.5L3.5 1L5.3 7L0 3.4L-5.3 7L-3.5 1L-8 -2.5L-2.4 -2.5Z" }, g);
        else el("circle", { r: 4 }, g);
        el("title", {}, g).textContent = describePark(p, kind);
      }
    }
    drawn = { parks: result };
    const hunted = result.hunted.length;
    const activated = result.activated.length;
    count.textContent = `${plural(hunted, "park")} hunted · ${activated} activated`;
    showLegend([{ kind: "hunted", text: "park hunted" }, { kind: "activated", text: "park activated" }]);
    info.textContent = hunted || activated ? "Tap a park for its name and QSO count." : "No POTA parks in the log yet.";
    const unplaced = [...result.hunted, ...result.activated].filter((p) => p.latitude === null || p.longitude === null);
    note.hidden = !unplaced.length && !result.unrecognized.length;
    note.textContent = [
      result.park_list === 0 && unplaced.length
        ? "LabLog's POTA park list hasn't been loaded yet, so parks can't be placed (Menu, Lookup lists, POTA park list)."
        : unplaced.length ? `Not in the park list, so not on the map: ${unplaced.map((p) => p.reference).join(", ")}.` : "",
      result.unrecognized.length ? `Also logged, not a park: ${result.unrecognized.map((u) => `${u.value} (${u.qsos})`).join(", ")}.` : "",
    ].filter(Boolean).join(" ");
    showMissing(null);
  }

  function describePark(p, kind) {
    return [p.reference, p.name, `${plural(p.qsos, "QSO")} ${kind === "activated" ? "from it" : "with it"}`].filter(Boolean).join(" · ");
  }

  // Where the station is, to centre the zone maps on it: the Engine's answer
  // for the world map, asked for one QSO.
  let home = undefined;
  async function homePlace() {
    if (home === undefined) {
      const op = window.LabLog.layout().operation;
      const params = new URLSearchParams({ limit: "1" });
      if (op) params.set("operation", op.id);
      try { home = (await window.LabLog.api("GET", `/paths?${params}`)).home; } catch { home = null; }
    }
    return home;
  }

  // -- Still to work -----------------------------------------------------

  function showMissing(items, what) {
    const panel = $('.panel[data-panel="map.to-work"]');
    panel.hidden = items === null;
    if (items === null) return;
    const list = $("#map-missing");
    list.replaceChildren(...items.map((item) => {
      const li = document.createElement("li");
      li.textContent = item.text;
      li.title = item.title;
      return li;
    }));
    $("#map-missing-head").textContent = items.length ? `Still to work (${items.length})` : `Every ${what} worked!`;
  }

  // -- Tabs ----------------------------------------------------------------

  const tabButtons = [...box.querySelectorAll(".map-tabs [data-tab]")];

  function showTabs() {
    for (const b of tabButtons) {
      const on = b.dataset.tab === tab;
      b.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1;
      b.classList.toggle("start", b.dataset.tab === startTab);
      b.title = b.dataset.tab === startTab ? `${TAB_NAMES[b.dataset.tab]}: the map this kind of logging uses` : TAB_NAMES[b.dataset.tab];
    }
    $("#world-qsos-label").hidden = tab !== "world" && tab !== "beam";
    box.dataset.tab = tab;
    // Several maps may be out at once: each window's title says which it is.
    if (window.LabLog.solo() === "map") document.title = `${TAB_NAMES[tab]} · Map · LabLog`;
  }

  function chooseTab(next) {
    if (!TABS.includes(next) || next === tab) return;
    tab = next;
    picked = null;
    view = null;
    if (window.LabLog.solo() === "map") {
      // A window of its own keeps its own map, in its address, so several may
      // show different maps and each still shows its own when loaded again.
      asked = next;
      history.replaceState(null, "", `/?module=map&tab=${next}`);
    } else {
      const tabs = { ...window.LabLog.layout().map_tabs };
      if (next === startTab) delete tabs[overlayId];
      else tabs[overlayId] = next;
      window.LabLog.useLayout({ map_tabs: tabs });
    }
    showTabs();
    refresh();
  }
  for (const b of tabButtons) b.addEventListener("click", () => chooseTab(b.dataset.tab));
  box.querySelector(".map-tabs").addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = TABS[(TABS.indexOf(tab) + step + TABS.length) % TABS.length];
    chooseTab(next);
    box.querySelector(`.map-tabs [data-tab="${next}"]`).focus();
  });

  // The map's look, dark or light, kept with the operator's layout.
  const lookButtons = [...box.querySelectorAll("[data-look]")];
  function showLook() {
    const look = window.LabLog.layout().map_look;
    frame.classList.toggle("light", look === "light");
    for (const b of lookButtons) b.setAttribute("aria-pressed", String(b.dataset.look === look));
  }
  for (const b of lookButtons) {
    b.addEventListener("click", () => {
      window.LabLog.useLayout({ map_look: b.dataset.look });
      showLook();
    });
  }

  // Which map an overlay calls for, from what its exchange asks for.
  function tabFor(overlay) {
    const received = overlay?.exchange?.received || [];
    if (overlay?.program?.sig === "POTA") return "parks";
    if (received.some((p) => p.sections)) return "sections";
    if (received.some((p) => p.field === "CQZ")) return "cq";
    if (received.some((p) => p.field === "ITUZ")) return "itu";
    if (received.some((p) => p.field === "GRIDSQUARE" || p.field === "VUCC_GRIDS")) return "grids";
    return "world";
  }

  // A box popped out to a window of its own may name its map: /?module=map&tab=cq.
  // The old addresses of the separate map boxes still open the same map.
  let asked = (() => {
    const params = new URLSearchParams(location.search);
    const old = { world: "world", cqzones: "cq", ituzones: "itu" }[params.get("module")];
    return old || (TABS.includes(params.get("tab")) ? params.get("tab") : null);
  })();

  document.addEventListener("loglab:overlay-shown", (event) => {
    const overlay = event.detail.overlay;
    overlayId = overlay?.id || "everyday";
    startTab = tabFor(overlay);
    const part = (overlay?.exchange?.received || []).find((p) => p.sections);
    also = part ? [...(part.also || [])] : [];
    sectionTitle = part && overlay?.name ? `${overlay.name} sections` : "Sections";
    const kept = (window.LabLog.layout().map_tabs || {})[overlayId];
    const next = asked || (TABS.includes(kept) ? kept : startTab);
    if (next !== tab) { view = null; picked = null; }
    tab = next;
    home = undefined;
    showTabs();
    showLook();
    setTimeout(refresh, 0);
  });

  // -- Refresh -------------------------------------------------------------

  async function refresh() {
    if (!window.LabLog || $("#app").hidden || box.classList.contains("off")) return;
    const wanted = tab;
    const kept = view && view.tab === wanted ? view : null;
    busy = (async () => {
      try {
        if (tab === "world" || tab === "beam") await showPaths(tab === "beam");
        else if (tab === "sections") await showSections();
        else if (tab === "grids") await showGrids();
        else if (tab === "parks") await showParks();
        else await showZones(tab);
        if (tab !== wanted) return;
        view = kept && kept.w <= full.w ? kept : { ...full, tab };
        view.tab = tab;
        clampView();
        showView();
        if (picked) pick(svg.querySelector(`[data-id="${picked}"], [data-zone="${picked}"], [data-grid="${picked}"], [data-park="${picked}"]`));
        $("#map-error").textContent = "";
      } catch (e) {
        $("#map-error").textContent = `The map could not be updated: ${e.message}`;
      }
    })();
    await busy;
  }

  // How many of the latest QSOs to draw: the operator's own choice, kept with
  // their layout so it follows them to any workstation.
  qsosBox.addEventListener("change", () => {
    const n = Number(qsosBox.value);
    if (!Number.isInteger(n) || n < 1 || n > Number(qsosBox.max)) {
      qsosBox.value = String(window.LabLog.layout().world_qsos);
      return;
    }
    window.LabLog.useLayout({ world_qsos: n });
    refresh();
  });

  // The night side moves; redraw it now and then while a map shows it.
  setInterval(() => { if ((tab === "world" || tab === "beam") && !document.hidden) refresh(); }, NIGHT_EVERY_MS);

  // -- Zoom and pan --------------------------------------------------------

  function showView() {
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
    const k = view.w / full.w;
    svg.classList.toggle("zoomed", k < 1 / 1.5);
    svg.classList.toggle("held", k < 1); // one finger moves the map every way
    // Labels, ends and the station keep their size on screen however far the
    // map is zoomed or however narrow its box, down to a phone's width,
    // where they shrink with the map rather than cover it.
    const width = svg.getBoundingClientRect().width || W;
    const s = (view.w / Math.max(width, MIN_LABEL_WIDTH)).toFixed(4);
    for (const g of svg.querySelectorAll(".pin")) {
      g.setAttribute("transform", `translate(${g.dataset.x} ${g.dataset.y}) scale(${s})`);
    }
    const whole = view.w >= full.w && view.x === full.x && view.y === full.y;
    $("#map-fit").disabled = whole;
    $("#map-hint").classList.toggle("gone", !whole);
  }

  // The map can be moved past its edges at any zoom, the whole map included,
  // but the middle of the frame stays on it, so it is never lost from sight.
  function clampView() {
    view.w = Math.min(full.w, Math.max(full.w / MAX_ZOOM, view.w));
    view.h = view.w * (full.h / full.w);
    view.x = Math.min(full.x + full.w, Math.max(full.x, view.x + view.w / 2)) - view.w / 2;
    view.y = Math.min(full.y + full.h, Math.max(full.y, view.y + view.h / 2)) - view.h / 2;
  }

  // Zooming shows no more past an edge than the operator had moved to.
  function clampZoom(before) {
    clampView();
    const right = Math.max(full.x + full.w, before.x + before.w);
    const foot = Math.max(full.y + full.h, before.y + before.h);
    view.x = Math.max(Math.min(full.x, before.x), Math.min(right - view.w, view.x));
    view.y = Math.max(Math.min(full.y, before.y), Math.min(foot - view.h, view.y));
  }

  // Zoom by `factor` (above 1 zooms in) keeping the map point at (px, py)
  // where it is on screen; with no point, about the middle, or the station.
  function zoom(factor, px, py) {
    if (!view) return;
    const before = view;
    const w = view.w / factor;
    const h = view.h / factor;
    let at = { x: view.x + view.w / 2, y: view.y + view.h / 2 };
    if (px !== undefined) at = { x: px, y: py };
    else if (factor > 1 && view.w >= full.w) {
      const spot = svg.querySelector(".map-home");
      if (spot) at = { x: Number(spot.dataset.x), y: Number(spot.dataset.y) };
      else if (tab === "sections") {
        const ks = drawn.sections.find((s) => s.id === "KS");
        if (ks) at = { x: ks.label[0], y: ks.label[1] };
      }
    }
    view = px === undefined
      ? { x: at.x - w / 2, y: at.y - h / 2, w, h, tab }
      : { x: at.x - (at.x - view.x) / factor, y: at.y - (at.y - view.y) / factor, w, h, tab };
    if (factor < 1 && view.w >= full.w) view = { ...full, tab }; // all the way out: the whole map, in place
    else clampZoom(before);
    showView();
  }

  // Where the map is drawn on screen. In a box wider than the map is allowed
  // to be tall for, it is drawn in the middle with room at both sides.
  function drawnRect() {
    const r = svg.getBoundingClientRect();
    const scale = Math.min(r.width / full.w, r.height / full.h);
    const width = full.w * scale;
    const height = full.h * scale;
    return { left: r.left + (r.width - width) / 2, top: r.top + (r.height - height) / 2, width, height };
  }

  function mapPoint(event) {
    const r = drawnRect();
    return {
      x: view.x + ((event.clientX - r.left) / r.width) * view.w,
      y: view.y + ((event.clientY - r.top) / r.height) * view.h,
    };
  }

  // A plain wheel or two-finger scroll over the map scrolls the page, so the
  // map never catches a scroll on its way past. A touchpad pinch, or the wheel
  // with Ctrl (or Cmd) held, zooms the map about the pointer; browsers report
  // a pinch as a wheel with Ctrl held. The page itself is never zoomed by it,
  // even once the map is zoomed all the way in or out.
  svg.addEventListener("wheel", (event) => {
    if (!(event.ctrlKey || event.metaKey)) return;
    event.preventDefault();
    if (!view || event.deltaY === 0) return;
    if (event.deltaY > 0 && view.w >= full.w) return;
    const pixels = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? event.deltaY * 40
      : event.deltaMode === WheelEvent.DOM_DELTA_PAGE ? event.deltaY * 400 : event.deltaY;
    // A pinch comes as many movements of a few pixels, a mouse notch as one
    // of about a hundred: each pixel of a pinch counts for more.
    const rate = Math.abs(pixels) < 40 ? 0.01 : 0.0022;
    const factor = Math.min(1.6, Math.max(1 / 1.6, Math.exp(-pixels * rate)));
    const p = mapPoint(event);
    zoom(factor, p.x, p.y);
  }, { passive: false });

  // Grab and move at any zoom, with a mouse, pen or one finger; two fingers
  // pinch to zoom and move together. Over the whole map, a finger moving up
  // or down scrolls the page and one moving sideways grabs the map. A grab that moves more than a
  // few pixels is a move, never a tap on what is under it.
  const pointers = new Map();
  let drag = null;
  let pinch = null;
  const startPinch = () => {
    const [a, b] = [...pointers.values()];
    const r = drawnRect();
    const mid = { clientX: (a.x + b.x) / 2, clientY: (a.y + b.y) / 2 };
    pinch = { distance: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)), at: mapPoint(mid), view: { ...view }, r };
    if (drag) drag.moved = true;
  };
  svg.addEventListener("pointerdown", (event) => {
    if (!view || (event.pointerType === "mouse" && event.button !== 0)) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pointers.size === 2) {
      for (const id of pointers.keys()) if (svg.hasPointerCapture && !svg.hasPointerCapture(id)) svg.setPointerCapture(id);
      startPinch();
      return;
    }
    if (pointers.size === 1) drag = { id: event.pointerId, x: event.clientX, y: event.clientY, view: { ...view }, moved: false };
  });
  svg.addEventListener("pointermove", (event) => {
    if (!pointers.has(event.pointerId)) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const factor = Math.hypot(a.x - b.x, a.y - b.y) / pinch.distance;
      const w = Math.min(full.w, Math.max(full.w / MAX_ZOOM, pinch.view.w / factor));
      const h = w * (full.h / full.w);
      // The map point first under the fingers' middle stays under it.
      const fx = ((a.x + b.x) / 2 - pinch.r.left) / pinch.r.width;
      const fy = ((a.y + b.y) / 2 - pinch.r.top) / pinch.r.height;
      view = { x: pinch.at.x - fx * w, y: pinch.at.y - fy * h, w, h, tab };
      clampView();
      showView();
      return;
    }
    if (!drag || drag.id !== event.pointerId) return;
    const r = drawnRect();
    const dx = event.clientX - drag.x;
    const dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    if (!drag.moved) svg.setPointerCapture(event.pointerId);
    drag.moved = true;
    view = { ...drag.view, x: drag.view.x - (dx / r.width) * view.w, y: drag.view.y - (dy / r.height) * view.h };
    clampView();
    showView();
  });
  const endDrag = (event) => {
    pointers.delete(event.pointerId);
    if (pointers.size < 2) pinch = null;
    // A finger left after a pinch moves on from where it is now.
    if (pointers.size === 1 && drag) {
      const [[id, at]] = [...pointers.entries()];
      drag = { id, x: at.x, y: at.y, view: { ...view }, moved: true };
      return;
    }
    if (pointers.size === 0) setTimeout(() => { if (pointers.size === 0) drag = null; }, 0);
  };
  svg.addEventListener("pointerup", endDrag);
  svg.addEventListener("pointercancel", (event) => {
    // The browser took this finger to scroll the page: the map goes back.
    if (drag && drag.id === event.pointerId && drag.moved && pointers.size === 1) {
      view = drag.view;
      showView();
    }
    endDrag(event);
  });
  svg.addEventListener("dblclick", (event) => {
    const p = mapPoint(event);
    zoom(2, p.x, p.y);
  });
  $("#map-in").addEventListener("click", () => zoom(1.6));
  $("#map-out").addEventListener("click", () => zoom(1 / 1.6));
  $("#map-fit").addEventListener("click", () => { if (view) { view = { ...full, tab }; showView(); } });

  // -- Picking -------------------------------------------------------------

  // Tap or click a path, section or zone to read about it under the map.
  // If the cursor was in New QSO's Section box (or a CQ or ITU zone box on
  // that zone map) when the map was clicked, the click also fills that box,
  // as if picked from its list, and the cursor goes back to it. Nothing is
  // stored: the QSO is stored as usual, by Tab, Enter or Store QSO.
  let aimed = null; // the New QSO box the cursor was in when the map was pressed
  const FILLS = { sections: "ARRL_SECT", cq: "CQZ", itu: "ITUZ" };
  svg.addEventListener("pointerdown", () => {
    const box = document.activeElement;
    aimed = box && box.form && box.form.id === "entry" && box.name === FILLS[tab] ? box : null;
  }, { capture: true });
  function fill(code) {
    const box = aimed;
    aimed = null;
    if (!box || !box.isConnected || box.closest("label")?.hidden) return;
    if (code !== null) {
      if (window.LabLogEntryPick) window.LabLogEntryPick.put(box, code);
      else {
        box.value = code;
        box.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
    box.focus();
  }

  function pick(target) {
    for (const g of svg.querySelectorAll(".picked")) g.classList.remove("picked");
    picked = null;
    if (!target || !drawn) return;
    const pathGroup = target.closest && target.closest(".map-path");
    if (pathGroup && drawn.paths) {
      const p = drawn.paths.find((x) => x.id === pathGroup.dataset.id);
      if (!p) return;
      pathGroup.classList.add("picked");
      pathGroup.parentNode.append(pathGroup); // on top
      picked = p.id;
      info.textContent = describePath(p, drawn.home);
      return;
    }
    const id = target.dataset && target.dataset.id;
    if (id && drawn.sections) {
      const shape = drawn.sections.find((s) => s.id === id);
      if (!shape) return;
      target.classList.add("picked");
      picked = id;
      info.textContent = describeSection(shape, drawn.worked);
      if (aimed && shape.sections.length > 1) {
        // Ontario is drawn as one area but is four sections.
        info.textContent += ` · Several sections here: type ${shape.sections.join(", ")} in the box.`;
      }
      fill(shape.sections.length === 1 ? shape.sections[0] : null);
      return;
    }
    const square = target.dataset && target.dataset.grid;
    if (square && drawn.grids) {
      const g = drawn.grids.find((x) => x.grid === square);
      if (!g) return;
      target.classList.add("picked");
      picked = square;
      info.textContent = `${g.grid}: ${plural(g.qsos, "QSO")}`;
      return;
    }
    const parkPin = target.closest && target.closest("[data-park]");
    if (parkPin && drawn.parks) {
      const kind = parkPin.dataset.kind;
      const p = drawn.parks[kind].find((x) => x.reference === parkPin.dataset.park);
      if (!p) return;
      parkPin.classList.add("picked");
      picked = p.reference;
      info.textContent = describePark(p, kind);
      return;
    }
    const zone = target.dataset && Number(target.dataset.zone);
    if (zone && drawn.zones) {
      const shape = drawn.zones.find((s) => s.zone === zone);
      if (!shape) return;
      for (const p of svg.querySelectorAll(`.map-zones path[data-zone="${zone}"]`)) p.classList.add("picked");
      picked = String(zone);
      const n = drawn.worked.get(zone) || 0;
      info.textContent = `${drawn.name} ${zone} · ${shape.name} · ${n ? plural(n, "QSO") : "not worked"}`;
      fill(String(zone));
      return;
    }
    aimed = null;
  }
  // A grab that moved the map picks nothing and fills nothing; the cursor
  // goes back to the New QSO box it was in.
  svg.addEventListener("click", (event) => {
    if (!(drag && drag.moved)) pick(event.target);
    else if (aimed) fill(null);
  });
  svg.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); pick(event.target); }
  });

  // -- When to draw --------------------------------------------------------

  // The log page says when the log has been loaded or changed; the map follows.
  document.addEventListener("loglab:log-loaded", () => { home = undefined; refresh(); });
  // Drawn again when the box comes back on the page.
  let wasOff = box.classList.contains("off");
  new MutationObserver(() => {
    const off = box.classList.contains("off");
    if (wasOff && !off) refresh();
    wasOff = off;
  }).observe(box, { attributes: true, attributeFilter: ["class"] });
  document.addEventListener("loglab:layout-loaded", () => { showLook(); showTabs(); });
  // The box is made wider or narrower: labels keep their size.
  let resizing = 0;
  new ResizeObserver(() => {
    if (!view || resizing) return;
    resizing = requestAnimationFrame(() => { resizing = 0; if (view) showView(); });
  }).observe(svg);
  showTabs();
})();
