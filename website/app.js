// The map of all spots. No libraries and no requests to other servers.
//
// spots.json holds what the map and the list need, spots/<lon>_<lat>.json the details of one degree
// each, loaded when a spot is opened. Both are written by `radluecken website`.

const KINDS = {
  untagged: "bicycle fehlt",
  access: "gesperrt ohne bicycle",
  barrier: "Barriere",
  connection: "kein Anschluss",
  sidepath: "Radweg-Pflicht ohne Radweg",
  closure: "alte Sperrung",
  missing_way: "Weg fehlt",
  oneway: "Einbahnstraße",
  farm_track: "gesperrter Feldweg",
  on_road: "Radweg daneben",
  no_cycleway: "Radweg nicht eingetragen",
  path_without_bicycle: "Weg daneben ohne bicycle",
  footway_closed_to_bicycles: "Gehweg daneben gesperrt",
};
const PRIORITIES = ["hoch", "mittel", "niedrig"];
const STATES = {
  open: "offen",
  fixed: "behoben",
  already_fixed: "schon behoben",
  not_an_issue: "kein Fehler",
  cant_complete: "zu schwierig",
};
// In the order of website.SHOWN: a spot names its campaign by the place here. `lead` and `beside` are for
// the sketch: what the red line is, and the blue one. Those about cycle routes share a colour on the map.
const CAMPAIGNS = [
  { id: "gaps", name: "Lücken", dot: "gap" },
  { id: "oneways", name: "Einbahnstraßen", dot: "oneway" },
  { id: "farm_tracks", name: "Feldwege", dot: "cycleroute", lead: "Radroute auf gesperrtem Weg" },
  { id: "sidepaths", name: "Route neben dem Radweg", dot: "cycleroute", lead: "hier liegt die Radroute", beside: "Radweg daneben" },
  { id: "missing_cycleways", name: "Radweg fehlt", dot: "cycleroute", lead: "Straße mit der Radroute", beside: "hier müsste der Radweg liegen" },
];
const MAPROULETTE = "https://maproulette.org/challenge/";
const DOTS = { gap: "#d0021b", oneway: "#f2b705", cycleroute: "#7a3fb0", done: "#2f9e6e" };

// Name, longitude, latitude, and 1 for the ones shown on small maps too.
const CITIES = [
  ["Berlin", 13.4, 52.52, 1], ["Hamburg", 10, 53.55, 1], ["München", 11.58, 48.14, 1], ["Köln", 6.96, 50.94, 1],
  ["Frankfurt", 8.68, 50.11, 1], ["Stuttgart", 9.18, 48.78, 1], ["Leipzig", 12.37, 51.34, 1], ["Dresden", 13.74, 51.05, 1],
  ["Hannover", 9.73, 52.37, 1], ["Nürnberg", 11.08, 49.45, 1], ["Bremen", 8.8, 53.08, 1], ["Dortmund", 7.47, 51.51, 1],
  ["Düsseldorf", 6.78, 51.23, 2], ["Essen", 7.01, 51.46, 2], ["Münster", 7.63, 51.96, 2], ["Bielefeld", 8.53, 52.02, 2],
  ["Karlsruhe", 8.4, 49.01, 2], ["Mannheim", 8.47, 49.49, 2], ["Freiburg", 7.85, 48, 2], ["Kiel", 10.14, 54.32, 2],
  ["Rostock", 12.1, 54.09, 2], ["Magdeburg", 11.63, 52.13, 2], ["Erfurt", 11.03, 50.98, 2], ["Kassel", 9.5, 51.31, 2],
  ["Saarbrücken", 6.99, 49.24, 2], ["Regensburg", 12.1, 49.02, 2], ["Würzburg", 9.93, 49.79, 2], ["Augsburg", 10.9, 48.37, 2],
  ["Ulm", 9.99, 48.4, 2], ["Göttingen", 9.92, 51.54, 2], ["Osnabrück", 8.05, 52.28, 2], ["Oldenburg", 8.21, 53.14, 2],
  ["Lübeck", 10.69, 53.87, 2], ["Cottbus", 14.33, 51.76, 2], ["Trier", 6.64, 49.76, 2], ["Bonn", 7.1, 50.74, 2],
  ["Aachen", 6.08, 50.78, 2], ["Konstanz", 9.18, 47.66, 2],
];

const $ = (id) => document.getElementById(id);
const number = (n) => n.toLocaleString("de");
const day = (iso) => iso.split("-").reverse().join(".");
const isDone = (spot) => spot.state !== "open";
const isPreview = (spot) => !about.challenges[spot.campaign].public; // not public on MapRoulette yet
const dot = (spot) => (isDone(spot) ? "done" : CAMPAIGNS[spot.campaign].dot);
const onRoute = (spot) => spot.route || CAMPAIGNS[spot.campaign].dot === "cycleroute";
const distance = (m) => (m < 995 ? `${Math.max(10, Math.round(m / 10) * 10)} m` : `${number(Math.round(m / 100) / 10)} km`);
const label = (spot) => (spot.place || "ohne Ortsnamen") + (spot.name ? ` · ${spot.name}` : "");

function element(tag, text, properties = {}) {
  const e = Object.assign(document.createElement(tag), properties);
  if (text !== undefined) e.textContent = text;
  return e;
}

// A canvas knows no light-dark(), so the browser has to say what a colour of the page is right now.
const probe = element("i", undefined, { hidden: true });
document.body.append(probe);
function colour(name) {
  probe.style.color = `var(${name})`;
  return getComputedStyle(probe).color;
}

let spots = [];
let shown = [];
let germany = [];
let about = {};
let current = null;
let rowsShown = 60;
const details = {}; // per degree, as promises

// --- Map of Germany ----------------------------------------------------------

const map = $("germany");
const pen = map.getContext("2d");
const mercator = (lat) => (Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * 180) / Math.PI;
let view = { x: 10.45, y: mercator(51.2), scale: 60 };
let width = 0;
let height = 0;
let density = 1;
const onMap = (lon, y) => [(lon - view.x) * view.scale + width / 2, (view.y - y) * view.scale + height / 2];

function fit() {
  const south = mercator(47.2);
  const north = mercator(55.1);
  view = { x: 10.45, y: (south + north) / 2, scale: Math.min(width / 10, height / ((north - south) * 1.06)) };
  draw();
}

let queued = false;
function draw() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    paint();
  });
}

function paint() {
  pen.setTransform(density, 0, 0, density, 0, 0);
  pen.clearRect(0, 0, width, height);
  pen.beginPath();
  for (const ring of germany) {
    ring.forEach(([lon, y], i) => (i ? pen.lineTo(...onMap(lon, y)) : pen.moveTo(...onMap(lon, y))));
    pen.closePath();
  }
  pen.fillStyle = colour("--land");
  pen.fill();

  const radius = Math.max(2.4, Math.min(6, view.scale / 45));
  pen.globalAlpha = 0.82;
  for (const spot of shown) {
    const [x, y] = onMap(spot.lon, spot.y);
    if (x < -9 || y < -9 || x > width + 9 || y > height + 9) continue;
    pen.beginPath();
    pen.arc(x, y, radius, 0, 7);
    pen.fillStyle = DOTS[dot(spot)];
    pen.fill();
  }
  pen.globalAlpha = 1;

  pen.font = "500 13px Barlow, sans-serif";
  pen.textBaseline = "middle";
  pen.lineWidth = 3.5;
  pen.strokeStyle = colour("--land");
  pen.fillStyle = "#12202b";
  for (const [name, lon, lat, rank] of CITIES) {
    if (rank > 1 && view.scale <= 150 && width < 760) continue;
    const [x, y] = onMap(lon, mercator(lat));
    if (x < 0 || y < 0 || x > width || y > height) continue;
    pen.strokeText(name, x + 9, y - 9);
    pen.fillText(name, x + 9, y - 9);
  }

  if (current) {
    const [x, y] = onMap(current.lon, current.y);
    pen.beginPath();
    pen.arc(x, y, radius + 7, 0, 7);
    pen.lineWidth = 4;
    pen.strokeStyle = "#12202b";
    pen.stroke();
    pen.lineWidth = 2;
    pen.strokeStyle = "#fff";
    pen.stroke();
  }
}

function zoom(factor, x = width / 2, y = height / 2) {
  const scale = Math.max(25, Math.min(60000, view.scale * factor));
  const change = 1 / view.scale - 1 / scale;
  view.x += (x - width / 2) * change;
  view.y -= (y - height / 2) * change;
  view.scale = scale;
  draw();
}
$("in").onclick = () => zoom(1.8);
$("out").onclick = () => zoom(1 / 1.8);
$("all").onclick = fit;

const inMap = (x, y) => {
  const box = map.getBoundingClientRect();
  return [x - box.left, y - box.top];
};
map.addEventListener(
  "wheel",
  (e) => {
    e.preventDefault();
    zoom(Math.exp(-e.deltaY * 0.0016), ...inMap(e.clientX, e.clientY));
  },
  { passive: false },
);

const fingers = new Map();
let moved = 0;
let apart = 0; // two fingers, before they moved
map.addEventListener("pointerdown", (e) => {
  map.setPointerCapture(e.pointerId);
  fingers.set(e.pointerId, [e.clientX, e.clientY]);
  moved = apart = 0;
});
map.addEventListener("pointermove", (e) => {
  const before = fingers.get(e.pointerId);
  if (!before) return;
  const dx = e.clientX - before[0];
  const dy = e.clientY - before[1];
  fingers.set(e.pointerId, [e.clientX, e.clientY]);
  if (fingers.size === 2) {
    const [a, b] = [...fingers.values()];
    const distance = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (apart) zoom(distance / apart, ...inMap((a[0] + b[0]) / 2, (a[1] + b[1]) / 2));
    apart = distance;
    moved = 99;
    return;
  }
  moved += Math.abs(dx) + Math.abs(dy);
  if (moved > 4) {
    view.x -= dx / view.scale;
    view.y += dy / view.scale;
    draw();
  }
});
function release(e) {
  if (!fingers.delete(e.pointerId) || moved > 4 || e.type !== "pointerup") return;
  const [x, y] = inMap(e.clientX, e.clientY);
  let nearest = null;
  let distance = 20;
  for (const spot of shown) {
    const [a, b] = onMap(spot.lon, spot.y);
    const d = Math.hypot(a - x, b - y);
    if (d < distance) [nearest, distance] = [spot, d];
  }
  if (nearest) choose(nearest);
}
map.addEventListener("pointerup", release);
map.addEventListener("pointercancel", release);

new ResizeObserver(() => {
  const first = !width;
  density = devicePixelRatio || 1;
  width = map.clientWidth;
  height = map.clientHeight;
  map.width = width * density;
  map.height = height * density;
  first ? fit() : draw();
}).observe(map);

// --- List and filters --------------------------------------------------------

function fillList() {
  const list = $("list");
  list.textContent = "";
  for (const spot of shown.slice(0, rowsShown)) {
    const text = element("span", label(spot));
    const facts = [KINDS[spot.kind], spot.image ? null : "kein Bild", spot.route];
    text.append(element("small", facts.filter(Boolean).join(" · ")));
    const row = element("button");
    row.append(
      spot.rides
        ? element("b", spot.rides, { title: "Radfahrten" })
        : element("b", distance(spot.length), { title: "Länge", className: "length" }),
      text,
      element("span", isDone(spot) ? STATES[spot.state] : isPreview(spot) ? "Vorschau" : PRIORITIES[spot.priority]),
    );
    row.setAttribute("aria-current", spot === current);
    row.onclick = () => choose(spot);
    spot.row = row;
    const item = element("li");
    item.append(row);
    list.append(item);
  }
  if (shown.length > rowsShown) {
    const more = element("button", `${number(shown.length - rowsShown)} weitere zeigen`, { className: "more" });
    more.onclick = () => {
      rowsShown += 200;
      fillList();
    };
    const item = element("li");
    item.append(more);
    list.append(item);
  }
  if (!shown.length) {
    const item = element("li");
    item.append(element("p", "Keine Stelle passt zu diesen Filtern."));
    list.append(item);
  }
}

function filter() {
  const [campaign, kind, priority, state] = ["campaign", "kind", "priority", "state"].map((id) => $(id).value);
  const words = $("query").value.trim().toLowerCase();
  shown = spots.filter(
    (s) =>
      (campaign === "" || s.campaign === Number(campaign)) &&
      (!kind || s.kind === kind) &&
      (priority === "" || s.priority === Number(priority)) &&
      (!state || (state === "done") === isDone(s)) &&
      (!$("route").checked || onRoute(s)) &&
      (!$("image").checked || s.image) &&
      (!words || `${label(s)} ${s.route || ""} ${s.id}`.toLowerCase().includes(words)),
  );
  rowsShown = 60;
  $("hits").textContent = shown.length === 1 ? "1 Stelle" : `${number(shown.length)} Stellen`;
  const dots = new Set(shown.map(dot));
  for (const entry of $("legend").children) entry.hidden = !dots.has(entry.className);
  fillList();
  draw();
  if (shown.length && !shown.includes(current)) open(shown[0]);
}
for (const id of ["campaign", "kind", "priority", "state", "route", "image"]) $(id).onchange = filter;
$("query").oninput = filter;
$("filters").onsubmit = (e) => e.preventDefault();
$("toggle").onclick = () => $("toggle").setAttribute("aria-expanded", $("filters").classList.toggle("open"));

// --- One spot ----------------------------------------------------------------

/** Open a spot someone picked: also put it into the address, and on a phone scroll to it. */
function choose(spot) {
  history.replaceState(null, "", `#${spot.id}`);
  open(spot);
  if (matchMedia("(max-width: 820px)").matches) {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    $("detail").scrollIntoView({ behavior: calm ? "auto" : "smooth" });
  }
}

function step(by) {
  const at = shown.indexOf(current) + by;
  if (!shown[at]) return;
  if (at >= rowsShown) {
    rowsShown = at + 60;
    fillList();
  }
  history.replaceState(null, "", `#${shown[at].id}`);
  open(shown[at]);
}
$("previous").onclick = () => step(-1);
$("next").onclick = () => step(1);
addEventListener("keydown", (e) => {
  if (e.target.matches?.("select, [type=search]")) return;
  if (e.key === "ArrowRight") step(1);
  if (e.key === "ArrowLeft") step(-1);
});

async function open(spot) {
  current?.row?.setAttribute("aria-current", false);
  current = spot;
  if (spot.row?.isConnected) {
    spot.row.setAttribute("aria-current", true);
    const list = $("list");
    const row = spot.row.getBoundingClientRect();
    const box = list.getBoundingClientRect();
    if (row.top < box.top || row.bottom > box.bottom) list.scrollTop += row.top - box.top - 60;
  }
  $("where").textContent = label(spot);
  const challenge = about.challenges[spot.campaign].id;
  $("action").hidden = !challenge;
  $("open").href = `${MAPROULETTE}${challenge}${spot.task ? `/task/${spot.task}` : ""}`;
  $("open").textContent = spot.task ? `Auf MapRoulette ${isPreview(spot) ? "ansehen" : "öffnen"}` : "Zur Challenge auf MapRoulette";
  $("stand").textContent = about.asked ? `Stand vom ${day(about.asked)}: ${STATES[spot.state]}` : "";
  $("stand").hidden = isPreview(spot);
  $("preview").hidden = !isPreview(spot);
  draw();

  const degree = `${Math.floor(spot.lon)}_${Math.floor(spot.lat)}`;
  details[degree] ??= fetch(`spots/${degree}.json`)
    .then((r) => r.json())
    .then((list) => new Map(list.map((d) => [d.id, d])));
  const detail = (await details[degree]).get(spot.id);
  if (current !== spot) return; // another one was opened meanwhile
  spot.detail = detail;
  $("task").innerHTML = markdown(detail.text);
  sketch();
}

/** Open the spot named in the address, even if the filters hide it. */
function openFromAddress() {
  const spot = spots.find((s) => s.id === decodeURIComponent(location.hash.slice(1)));
  if (!spot) return false;
  if (!shown.includes(spot)) {
    for (const id of ["campaign", "kind", "priority", "state", "query"]) $(id).value = "";
    for (const id of ["route", "image"]) $(id).checked = false;
    filter();
  }
  open(spot);
  return true;
}
addEventListener("hashchange", openFromAddress);

// The part of Markdown that the task texts use. Everything is escaped first, and what stands in
// backticks is left alone: the asterisks of `vehicle=*` are no emphasis.
const escaped = (s) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const styled = (s) =>
  s
    .replace(
      /\[((?:[^[\]]|\[[^\]]*\])+)\]\((https:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener">$1</a>',
    )
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*])\*([^*]+)\*/g, "$1<i>$2</i>");
const inline = (s) =>
  escaped(s)
    .split(/`([^`]+)`/)
    .map((part, i) => (i % 2 ? `<code>${part}</code>` : styled(part)))
    .join("");

function markdown(text) {
  return text
    .trim()
    .split(/\n\n+/)
    .map((block) => {
      const lines = block.split("\n").map((l) => l.trimEnd());
      if (lines[0] === "---") return "<hr>";
      if (lines[0].startsWith("### ")) return `<h3>${inline(lines[0].slice(4))}</h3>`;
      if (!lines[0].startsWith("- ")) return `<p>${lines.map(inline).join("<br>")}</p>`;
      const items = [];
      for (const line of lines) {
        if (line.startsWith("- ")) items.push(inline(line.slice(2)));
        else items.push(`${items.pop()}<br>${inline(line)}`);
      }
      return `<ul>${items.map((item) => `<li>${item}</li>`).join("")}</ul>`;
    })
    .join("");
}

// --- The ways around it ------------------------------------------------------

const paper = $("sketch");
const ink = paper.getContext("2d");

function sketch() {
  const spot = current;
  if (!spot?.detail) return;
  const w = paper.clientWidth;
  const h = paper.clientHeight;
  const dense = devicePixelRatio || 1;
  paper.width = w * dense;
  paper.height = h * dense;
  ink.setTransform(dense, 0, 0, dense, 0, 0);
  ink.lineCap = ink.lineJoin = "round";

  // Metres from its middle, east and north, to pixels.
  const { at: middle = [spot.lon, spot.lat], half, ways } = spot.detail.around;
  const scale = Math.min(w, h) / 2 / half;
  const at = (x, y) => [w / 2 + x * scale, h / 2 - y * scale];
  const east = Math.cos((middle[1] * Math.PI) / 180) * 111320;
  const metres = ([lon, lat]) => [(lon - middle[0]) * east, (lat - middle[1]) * 111320];
  const line = (points) => {
    ink.beginPath();
    points.forEach((p, i) => (i ? ink.lineTo(...at(...p)) : ink.moveTo(...at(...p))));
    ink.stroke();
  };

  // First what is closed to routers, then the open ways on top.
  for (const open of [0, 1]) {
    ink.strokeStyle = colour(open ? "--street" : "--closed");
    ink.setLineDash(open ? [] : [5, 6]);
    for (const [size, isOpen, ...flat] of ways) {
      if (isOpen !== open) continue;
      ink.lineWidth = [2.5, 5.5, 9][size] * (open ? 1 : 0.8);
      line(flat.flatMap((x, i) => (i % 2 ? [] : [[x, flat[i + 1]]])));
    }
  }
  ink.setLineDash([]);

  // What the task is about.
  const { geometry, route, entrances, beside } = spot.detail;
  const linesOf = ({ type, coordinates }) =>
    type === "Point" ? [] : (type === "LineString" ? [coordinates] : coordinates).map((l) => l.map(metres));
  const lines = linesOf(geometry);
  ink.strokeStyle = ink.fillStyle = colour("--red");
  ink.lineWidth = 6;
  lines.forEach(line);
  if (spot.kind === "oneway") {
    for (const l of lines) arrow(at, l[Math.floor((l.length - 1) / 2)], l[Math.floor((l.length - 1) / 2) + 1]);
  } else if (!beside) {
    ink.lineWidth = 3;
    for (const place of entrances || [[spot.lon, spot.lat]]) {
      ink.beginPath();
      ink.arc(...at(...metres(place)), geometry.type === "Point" ? 9 : 15, 0, 7);
      geometry.type === "Point" ? ink.fill() : ink.stroke();
    }
  }

  // The cycleway that is there, or the one that should be.
  ink.strokeStyle = colour("--link");
  ink.lineWidth = 4;
  if (spot.kind !== "on_road") ink.setLineDash([9, 8]);
  for (const way of beside || []) linesOf(way).forEach(line);
  ink.setLineDash([]);

  // Between these two points the router was asked.
  ink.lineWidth = 3;
  ink.fillStyle = colour("--bg");
  for (const end of route ? [route.start, route.end] : []) {
    const [x, y] = at(...metres(end));
    if (x < 0 || y < 0 || x > w || y > h) continue;
    ink.beginPath();
    ink.arc(x, y, 6, 0, 7);
    ink.fill();
    ink.stroke();
  }

  const bar = half > 200 ? 100 : 50;
  ink.strokeStyle = ink.fillStyle = colour("--ink");
  ink.lineWidth = 2;
  ink.beginPath();
  ink.moveTo(16, h - 16);
  ink.lineTo(16 + bar * scale, h - 16);
  ink.stroke();
  ink.font = "500 14px Barlow, sans-serif";
  ink.fillText(`${bar} m`, 16, h - 23);
  $("scale").textContent = `Breite des Ausschnitts: ${Math.round(w / scale / 10) * 10} m`;

  const campaign = CAMPAIGNS[spot.campaign];
  $("lead").textContent = campaign.lead || "darum geht es";
  $("beside").textContent = campaign.beside || "";
  const key = $("key");
  key.querySelector(".beside").className = `beside${spot.kind === "on_road" ? "" : " supposed"}`;
  for (const [name, used] of Object.entries({ beside, ends: route, entrance: entrances })) {
    key.querySelector(`.${name}`).parentElement.hidden = !used;
  }
}

function arrow(at, from, to) {
  const [x0, y0] = at(...from);
  const [x1, y1] = at(...to);
  ink.save();
  ink.translate((x0 + x1) / 2, (y0 + y1) / 2);
  ink.rotate(Math.atan2(y1 - y0, x1 - x0));
  ink.beginPath();
  ink.moveTo(13, 0);
  ink.lineTo(-8, -10);
  ink.lineTo(-8, 10);
  ink.closePath();
  ink.fill();
  ink.restore();
}

new ResizeObserver(sketch).observe(paper);

// --- Start -------------------------------------------------------------------

function repaint() {
  draw();
  sketch();
}
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", repaint);
new MutationObserver(repaint).observe(document.documentElement, { attributeFilter: ["data-theme"] });
document.fonts.ready.then(repaint);

try {
  const [land, all] = await Promise.all(["germany.json", "spots.json"].map((f) => fetch(f).then((r) => r.json())));
  germany = land.map((ring) => ring.map(([lon, lat]) => [lon, mercator(lat)]));
  spots = all.spots.map((s) => ({ ...s, y: mercator(s.lat) }));
  about = all;
  $("osm").textContent = day(all.osm);

  const count = (test) => number(spots.filter(test).length);
  const here = CAMPAIGNS.map((campaign, c) => ({ ...campaign, c, challenge: all.challenges[c] })).filter((c) => c.challenge?.id);
  for (const [name, value] of [
    ...here.map(({ name, c }) => [name, count((s) => s.campaign === c)]),
    ...(all.asked ? [["erledigt", count(isDone)]] : []),
  ]) {
    const pair = element("div");
    pair.append(element("dt", name), element("dd", value));
    $("sums").append(pair);
  }
  here.forEach(({ id, name, c, challenge }, i) => {
    const preview = challenge.public ? "" : " (Vorschau)";
    $("campaign").append(element("option", name + preview, { value: c }));
    if (i) $("challenges").append(i < here.length - 1 ? ", " : " und ");
    const link = element("a", name, { href: MAPROULETTE + challenge.id, target: "_blank", rel: "noopener" });
    $("challenges").append(link, preview);
    for (const passage of document.querySelectorAll(`[data-about~="${id}"]`)) passage.hidden = false;
  });
  const kinds = Object.keys(KINDS).map((kind) => [kind, spots.filter((s) => s.kind === kind).length]);
  for (const [kind, n] of kinds.sort((a, b) => b[1] - a[1])) {
    if (n) $("kind").append(element("option", `${KINDS[kind]} (${number(n)})`, { value: kind }));
  }
  filter();
  openFromAddress();
} catch (error) {
  $("hits").textContent = "Die Daten konnten nicht geladen werden.";
  throw error;
}
