"use strict";
const $ = id => document.getElementById(id);
const TAG_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11.500V5.500A1.500 1.500 0 0 1 5.500 4h6l8 8a1.900 1.900 0 0 1 0 2.700l-4.800 4.800a1.900 1.900 0 0 1-2.700 0z"/><circle cx="8.500" cy="8.500" r="1.200"/></svg>';
const REFRESH_MS = 10 * 60 * 1000;
const onPc = ["localhost", "127.0.0.1"].includes(location.hostname);
const onIphone = /iPhone|iPad/.test(navigator.userAgent);
const reduced = matchMedia("(prefers-reduced-motion: reduce)");

const map = L.map("map", { zoomControl: false, zoomSnap: 0.5 }).setView([39.5, -98.35], 4);
map.attributionControl.setPrefix(false);
const streets = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
});
const trail = L.layerGroup().addTo(map), marks = L.layerGroup().addTo(map);

let tags = [], current = null, stops = [], focused = 0, checkedAt = 0, beepTimer, moved = false, dotsFor = null;

/* ---------- words ---------- */
const clock = t => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function day(t) {
  const start = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const d = new Date(t * 1000), ago = Math.round((start(new Date()) - start(d)) / 864e5);
  return ago === 0 ? "Today" : ago === 1 ? "Yesterday" : d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
}
function ago(t) {
  const m = Math.max(0, Math.round((Date.now() / 1000 - t) / 60));
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  return h < 24 ? `${h} hr ago` : `${Math.round(h / 24)} day${Math.round(h / 24) === 1 ? "" : "s"} ago`;
}
const span = s => day(s.from) === day(s.to)
  ? `${day(s.to)}, ${clock(s.from) === clock(s.to) ? clock(s.to) : `${clock(s.from)} to ${clock(s.to)}`}`
  : `${day(s.from)}, ${clock(s.from)} to ${day(s.to)}, ${clock(s.to)}`;

/* ---------- drawing ---------- */
function drawTags() {
  $("tags").replaceChildren(...tags.map(t => {
    const li = document.createElement("li"), b = document.createElement("button"), text = document.createElement("span");
    const name = document.createElement("b"), seen = document.createElement("small"), badge = document.createElement("span");
    badge.className = "badge"; badge.innerHTML = TAG_ICON;
    name.textContent = t.name;
    seen.textContent = t.sightings.length ? `Last seen ${ago(t.sightings.at(-1).time)}` : "Not seen in the past 7 days";
    text.append(name, seen);
    b.append(badge, text);
    b.setAttribute("aria-current", t === current);
    b.onclick = () => { choose(t); focusStop(0); };
    li.append(b);
    return li;
  }));
  const left = tags.filter(t => t.habits.alert);
  $("unusual").textContent = left.map(t => `${t.name}: somewhere unusual since ${day(t.stops[0].from)}, ${clock(t.stops[0].from)}. Did you leave it behind?`).join(" ");
  $("unusual").hidden = !left.length;
  $("checked").textContent = checkedAt ? `Checked at ${clock(checkedAt)}. Sightings come from passing iPhones, so they can be late.` : "";
}

function choose(t) {
  current = t;
  stops = t.stops;
  focused = 0;
  dotsFor = null;
  $("card").hidden = false;
  drawTags();
  drawHistory();
  drawMap();
  showBeep({ state: "idle" });
  stopNear();
}

function drawHistory() {
  const h = current.habits;
  $("learning").textContent = h.days < h.needed ? `Still learning your usual places: ${h.days} of ${h.needed} days so far.` : "";
  if (!stops.length) {
    const li = document.createElement("li"), p = document.createElement("p");
    p.textContent = "No sightings yet. Keep the tag powered and near a place where people with iPhones pass by.";
    li.append(p);
    $("history").replaceChildren(li);
    return;
  }
  $("history").replaceChildren(...stops.map((s, i) => {
    const li = document.createElement("li"), b = document.createElement("button");
    const when = document.createElement("span"), more = document.createElement("small");
    when.textContent = span(s);
    more.textContent = `${s.count === 1 ? "1 sighting" : `${s.count} sightings combined`}, within about ${Math.round(s.accuracy * 3.281 / 10) * 10} ft${s.usual ? ". Usual place" : ""}`;
    b.append(document.createElement("i"), when, more);
    b.setAttribute("aria-current", i === focused);
    if (s.count > 1) b.setAttribute("aria-expanded", s.from === dotsFor);
    b.onclick = () => { dotsFor = s.from === dotsFor && i === focused ? null : s.from; focusStop(i); };
    li.append(b);
    return li;
  }));
}

function drawMap() {
  trail.clearLayers();
  marks.clearLayers();
  const s = stops[focused];
  const link = $("directions");
  link.toggleAttribute("hidden", !s);
  if (!s) return;
  const spot = `${s.lat.toFixed(6)},${s.lon.toFixed(6)}`;
  link.href = onIphone ? `https://maps.apple.com/?daddr=${spot}` : `https://www.google.com/maps/dir/?api=1&destination=${spot}`;
  const blue = getComputedStyle($("refresh")).color;
  if (stops.length > 1) L.polyline(stops.map(p => [p.lat, p.lon]), { color: blue, weight: 3, opacity: 0.55, dashArray: "2 8", interactive: false }).addTo(trail);
  L.circle([s.lat, s.lon], { radius: s.accuracy, color: "#16a34a", weight: 1.5, opacity: 0.6, fillOpacity: 0.16, interactive: false }).addTo(trail);
  // Tapping a stop in the list shows the sightings that were combined. Tapping it again hides them.
  if (s.count > 1 && s.from === dotsFor) for (const p of current.sightings.slice(s.first, s.first + s.count))
    L.circleMarker([p.lat, p.lon], { radius: 3.5, color: "#fff", weight: 1, fillColor: blue, fillOpacity: 0.8, interactive: false }).addTo(trail);
  stops.forEach((p, i) => {
    if (i) L.circleMarker([p.lat, p.lon], { radius: i === focused ? 9 : 7, color: "#fff", weight: 3, fillColor: i === focused ? blue : "#5c616b", fillOpacity: 1 })
      .bindTooltip(span(p)).on("click", () => focusStop(i)).addTo(marks);
  });
  L.marker([stops[0].lat, stops[0].lon], {
    icon: L.divIcon({ className: "pin", iconSize: [56, 56], html: `<span class="wave"></span><span class="wave"></span><span class="face">${TAG_ICON}</span>` }),
    title: current.name, alt: `${current.name}, latest place`, zIndexOffset: 1000,
  }).on("click", () => focusStop(0)).addTo(marks);
}

/* The zoom where the circle, and the dots if they are showing, reach well past the pin. */
function closeUp(s) {
  const dots = s.from === dotsFor ? current.sightings.slice(s.first, s.first + s.count) : [];
  const reach = Math.max(s.accuracy, ...dots.map(p => map.distance([s.lat, s.lon], [p.lat, p.lon])));
  const zoom = Math.log2(156543 * Math.cos(s.lat * Math.PI / 180) * 110 / reach);
  return Math.max(13, Math.min(19, Math.floor(zoom * 2) / 2));
}

/* Centers a place in the part of the map the panel leaves free. */
function focusStop(i) {
  focused = i;
  drawHistory();
  drawMap();
  const s = stops[i];
  if (!s) return;
  const p = $("panel").getBoundingClientRect(), phone = innerWidth <= 760;
  const zoom = s.from === dotsFor ? closeUp(s) : Math.max(map.getZoom(), closeUp(s));
  const shift = phone ? L.point(0, p.height / 2) : L.point(-p.right / 2, 0);
  const center = map.unproject(map.project([s.lat, s.lon], zoom).add(shift), zoom);
  if (moved && !reduced.matches) map.flyTo(center, zoom, { duration: 0.8 }); else map.setView(center, zoom, { animate: false });
  moved = true;
}

/* ---------- talking to the tracker ---------- */
function show(data) {
  const first = !current, before = current?.sightings.at(-1)?.time, chosen = stops[focused]?.from;
  tags = data.tags;
  checkedAt = data.checked;
  const next = tags.find(t => t.id === current?.id) || tags[0];
  if (!next) throw new Error("No tag keys were found on this computer.");
  current = next;
  stops = next.stops;
  focused = Math.max(0, stops.findIndex(s => s.from === chosen));
  $("card").hidden = false;
  drawTags(); drawHistory(); drawMap();
  if (first) showBeep({ state: "idle" });
  if (first || (focused === 0 && next.sightings.at(-1)?.time !== before)) focusStop(0);
  streets.addTo(map); // after the first place is centered, so no streets are downloaded for nothing
}

async function ask(path, options) {
  let r;
  try { r = await fetch(path, options); }
  catch { throw new Error(onPc ? "The tracker page has stopped. Open it again from your Tracker folder." : "Can't reach your tracker. Check that Tailscale is on and the Pi is plugged in."); }
  const body = await r.json();
  if (!r.ok) throw new Error(body.error || "Something went wrong. Try again.");
  return body;
}

async function refresh() {
  if ($("refresh").classList.contains("busy")) return;
  $("refresh").classList.add("busy");
  try {
    let data = await ask("/api/locations");
    show(data);
    for (let i = 0; data.checking && i < 60; i++) {
      await new Promise(done => setTimeout(done, 1000));
      data = await ask("/api/locations");
      if (!data.checking) show(data);
    }
    $("notice").textContent = data.error || "";
    $("notice").hidden = !data.error;
  } catch (e) {
    streets.addTo(map);
    $("notice").textContent = e.message;
    $("notice").hidden = false;
  }
  $("refresh").classList.remove("busy");
}

const NOTES = {
  idle: () => "Within Bluetooth range",
  sending: c => c === "stop" ? "Stopping…" : "Calling the tag…",
  heard: c => c === "stop" ? "Stopped" : "Your tag is beeping",
  no_answer: c => c === "stop" ? "Stopped" : "No answer. Bring the tag closer to the Pi.",
};
function showBeep(s) {
  clearTimeout(beepTimer);
  const able = current?.canBeep, active = s.command === "ring" && (s.state === "sending" || s.state === "heard");
  $("sound").disabled = !able;
  $("sound").classList.toggle("on", active);
  $("soundTitle").textContent = active ? "Stop sound" : "Play sound";
  $("soundNote").textContent = !able ? "This tag has no buzzer" : s.state === "problem" ? s.detail : NOTES[s.state](s.command);
  document.body.classList.toggle("ringing", s.command === "ring" && s.state === "heard");
  if (s.state === "sending" || s.state === "heard") beepTimer = setTimeout(() => beep("/api/beep"), 800);
}
async function beep(path) {
  try { showBeep(await ask(path, path === "/api/beep" ? {} : { method: "POST", headers: { "X-Tracker": "1" } })); }
  catch (e) { showBeep({ state: "problem", detail: e.message }); }
}

/* ---------- how close ---------- */
const SPOTS = [3, 6, 12, 24], MEASURE_S = 30, LISTEN_MAX_MS = 5 * 60 * 1000;
let near = null; // the current listening session: { since, ready, points, measuring, timer }

const pause = ms => new Promise(done => setTimeout(done, ms));
const feet = f => f < 10 ? Math.max(1, Math.round(f)) : Math.round(f / 5) * 5;
function rangeWords([low, , high]) {
  if (feet(high) > 100) return feet(low) > 100 ? "More than 100 ft from your Pi" : `More than ${feet(low)} ft from your Pi`;
  return feet(low) === feet(high) ? `About ${feet(low)} ft from your Pi` : `About ${feet(low)} to ${feet(high)} ft from your Pi`;
}
const signal = seconds => ask(`/api/nearby?tag=${encodeURIComponent(current.id)}&seconds=${seconds}`);

function stopNear() {
  near = null;
  $("near").setAttribute("aria-expanded", false);
  $("nearTitle").textContent = "How close is it?";
  $("nearNote").textContent = "Listens for the tag from your Pi";
  $("setup").hidden = true;
}
async function startNear() {
  const me = near = { since: Date.now(), points: null, measuring: false };
  $("near").setAttribute("aria-expanded", true);
  $("nearTitle").textContent = "Listening…";
  $("nearNote").textContent = "This can take 20 seconds";
  while (near === me && Date.now() - me.since < LISTEN_MAX_MS) {
    if (!me.measuring) {
      try {
        const s = await signal(20);
        if (near !== me) return;
        if (!me.measuring) showNear(me, s);
      } catch (e) {
        if (near !== me) return;
        $("nearTitle").textContent = "How close is it?";
        $("nearNote").textContent = e.message;
      }
    }
    await pause(2000);
  }
  if (near === me) stopNear();
}
function showNear(me, s) {
  const early = Date.now() - me.since < 25000;
  if (s.strength === undefined) {
    $("nearTitle").textContent = early ? "Listening…" : "Can't hear it";
    $("nearNote").textContent = early ? "This can take 20 seconds" : "It's out of the Pi's range, or has no power";
  } else {
    $("nearTitle").textContent = s.feet ? rangeWords(s.feet) : "The Pi can hear it";
    $("nearNote").textContent = `Signal ${Math.round(s.strength)} dBm. ${s.feet ? "A rough guess: walls and people change it" : "Closer to 0 is stronger"}`;
  }
  if (!me.points) {
    const opening = $("setup").hidden && s.strength !== undefined;
    $("setup").hidden = s.strength === undefined;
    $("setupText").textContent = s.ready ? "Distances look wrong? You can measure again." : "To show feet, the Pi needs 4 readings at distances you measure. It takes about 3 minutes.";
    $("setupGo").textContent = s.ready ? "Measure again" : "Set up distance";
    $("setupGo").disabled = false;
    if (opening) $("setup").scrollIntoView({ block: "nearest" });
  }
}
function showSpot(me, problem = "") {
  const n = me.points.length;
  $("setupText").textContent = `${problem} Step ${n + 1} of ${SPOTS.length}: put the tag ${SPOTS[n]} ft from the Pi, with nothing in between. Step back, then tap Measure.`.trim();
  $("setupGo").textContent = "Measure";
  $("setupGo").disabled = false;
  $("setup").scrollIntoView({ block: "nearest" });
}
async function measure(me) {
  me.measuring = true;
  me.since = Date.now();
  $("setupGo").disabled = true;
  let problem = "";
  try {
    const end = Date.now() + MEASURE_S * 1000;
    while (Date.now() < end) {
      $("setupGo").textContent = `Measuring… ${Math.ceil((end - Date.now()) / 1000)}`;
      if (Math.ceil((end - Date.now()) / 1000) % 5 === 0) await signal(MEASURE_S); // keeps the Pi listening
      await pause(1000);
      if (near !== me) return;
    }
    const s = await signal(MEASURE_S);
    if (near !== me) return;
    if (s.count < 5) problem = "The Pi barely heard it there. Try again.";
    else me.points.push([SPOTS[me.points.length], s.strength]);
    if (me.points.length === SPOTS.length) {
      const points = me.points;
      me.points = null; // whatever happens next, a new try starts from the first step
      await ask("/api/distance", { method: "POST", headers: { "X-Tracker": "1" }, body: JSON.stringify(points) });
    }
  } catch (e) { problem = e.message; }
  if (near !== me) return;
  me.measuring = false;
  me.since = Date.now();
  if (me.points) showSpot(me, problem);
  else if (problem) { me.points = []; showSpot(me, problem); }
  else { $("setupText").textContent = "Done. The distance is showing above."; $("setupGo").textContent = "Measure again"; $("setupGo").disabled = false; }
}
$("near").onclick = () => near ? stopNear() : startNear();
$("setupGo").onclick = () => {
  if (!near) return;
  if (near.points) return measure(near);
  near.points = [];
  near.since = Date.now();
  showSpot(near);
};

$("sound").onclick = () => beep($("sound").classList.contains("on") ? "/api/stop" : "/api/ring");
$("refresh").onclick = refresh;
$("recenter").onclick = () => focusStop(0);
$("zoomIn").onclick = () => map.zoomIn(1);
$("zoomOut").onclick = () => map.zoomOut(1);
$("mapsNote").textContent = onIphone ? "Opens Apple Maps" : "Opens Google Maps";

/* ---------- warnings on the iPhone ---------- */
async function drawPush(problem = "") {
  const say = (text, button = "") => {
    $("pushText").textContent = `${problem} ${text}`.trim();
    $("pushGo").textContent = button;
    $("pushGo").hidden = !button;
    $("pushGo").disabled = false;
    $("push").hidden = false;
  };
  if (!onIphone || !isSecureContext || !(await fetch("/api/push").catch(() => ({}))).ok) return;
  if (!("PushManager" in window)) return say("To get left-behind warnings on this iPhone, tap Share, then Add to Home Screen, and open it from there.");
  const worker = await navigator.serviceWorker.register("/sw.js");
  if (Notification.permission === "denied") return say("Warnings are blocked. Turn them on in Settings, Notifications, My tags.");
  const on = await worker.pushManager.getSubscription();
  say(on ? "This iPhone gets a warning if a tag seems left behind." : "Get a warning on this iPhone if a tag seems left behind.", on ? "Turn off warnings" : "Turn on warnings");
}
async function togglePush() {
  $("pushGo").disabled = true;
  let problem = "";
  const send = (path, body) => ask(path, { method: "POST", headers: { "X-Tracker": "1" }, body: JSON.stringify(body) });
  try {
    // The iPhone only shows its question right after a tap, so this comes before anything slow.
    const allowed = await Notification.requestPermission() === "granted";
    const worker = await navigator.serviceWorker.ready, old = await worker.pushManager.getSubscription();
    if (old) {
      await send("/api/push/off", { endpoint: old.endpoint });
      await old.unsubscribe();
    } else if (allowed) {
      const { key } = await ask("/api/push");
      const bytes = Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
      const made = await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes });
      try { await send("/api/push", made); } catch (e) { await made.unsubscribe(); throw e; }
    }
  } catch (e) { problem = e.message; }
  drawPush(problem);
}
$("pushGo").onclick = togglePush;

/* On phones the panel is a sheet: tap or swipe its handle to shrink it. */
let grabbedAt = null;
function resize(small) {
  $("panel").classList.toggle("small", small);
  $("grab").setAttribute("aria-expanded", !small);
  focusStop(focused);
}
$("grab").onpointerdown = e => { grabbedAt = e.clientY; $("grab").setPointerCapture(e.pointerId); };
$("grab").onpointerup = e => {
  const by = e.clientY - grabbedAt;
  if (Math.abs(by) > 12) resize(by > 0); else resize(!$("panel").classList.contains("small"));
};
$("grab").onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); resize(!$("panel").classList.contains("small")); } };

/* A phone pauses the page in the background, so catch up when it comes back. */
document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() / 1000 - checkedAt > 60) refresh(); });
addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  const act = { r: refresh, c: () => focusStop(0), p: () => $("sound").disabled || $("sound").click() }[e.key.toLowerCase()];
  if (act && current) act();
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", drawMap);

setInterval(() => { drawTags(); fetch("/api/alive").catch(() => {}); }, 60 * 1000);
setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
if (KNOWN) show(KNOWN);
refresh();
drawPush().catch(() => { $("pushText").textContent = "Warnings can't start on this iPhone right now. Close the page and open it again."; $("pushGo").hidden = true; $("push").hidden = false; });
