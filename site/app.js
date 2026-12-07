import { initTerrain } from "./terrain.js";

const C = window.SITE_CONFIG || {};
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const has = (v) => v !== null && v !== undefined && !Number.isNaN(+v);
const fmt = (v) => (has(v) ? String(+(+v).toFixed(1)) : "–");
const SYM = { good: "go", ok: "fine", warn: "tough", bad: "stop" };
const SERIES = ["#ff6b9a", "#a46bff", "#ff9a3d", "#8fa4ff"];
const AREA_DOTS = ["#ff6b9a", "#a46bff", "#ff9a3d", "#34d399", "#60a5fa"];
// where each chip sits relative to its resort (px), before overlap relaxation
const OFFSET = { alta: [34, 34], snowbird: [-190, 26], brighton: [36, -64], solitude: [-176, -58], parkcity: [-90, -112],
  deervalley: [64, -100], snowbasin: [-150, 30], powdermountain: [-70, -84], sundance: [40, 26] };
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const narrow = () => innerWidth <= 820;

let data = null, area = "All", picked = null, terrain = null, focusId = null;

/* ---------- data helpers ---------- */
async function load() {
  for (const [url, sample] of [["data/latest.json", false], ["data/sample.json", true]]) {
    try {
      const r = await fetch(`${url}?t=${Date.now()}`, { cache: "no-store" });
      if (!r.ok) continue;
      const d = await r.json();
      d.is_sample = d.is_sample || sample;
      return d;
    } catch (_) { /* next */ }
  }
  return null;
}
const ago = (iso) => {
  const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
  if (!isFinite(m)) return "";
  if (m < 1) return "Updated just now";
  if (m < 60) return `Updated ${m} min ago`;
  const h = Math.round(m / 60);
  return h < 24 ? `Updated ${h} h ago` : `Updated ${Math.round(h / 24)} days ago`;
};
const newSnow = (r) => {
  const f = r.facts || {};
  if (has(f.new_snow_24h_in)) return { v: +f.new_snow_24h_in, src: "resort report" };
  const c = r.snowpack && r.snowpack.change_24h_in;
  return { v: has(c) ? Math.max(0, +c) : null, src: "nearest snow station" };
};
const restriction = (r) => { const d = r.road_status; return d && d.restriction && d.restriction.toLowerCase() !== "none" ? d.restriction : null; };
const lotsOf = (r) => (r.lots || []).filter((l) => has(l.fill_pct));
const isFull = (r) => { const f = r.facts || {}; return f.parking_full || f.parking_status === "full" || lotsOf(r).some((l) => l.fill_pct >= 97); };
const isSold = (r) => { const f = r.facts || {}; return f.parking_sold_out || f.parking_status === "sold_out"; };
const areas = () => [...new Set(data.resorts.map((r) => r.area))];
const inArea = () => data.resorts.filter((r) => area === "All" || r.area === area);
/* scope for everything below the map: one resort (focus), one canyon (area), or all */
const inScope = (r) => (focusId ? r.id === focusId : area === "All" || r.area === area);
const scoped = () => data.resorts.filter(inScope);
const scopedAreas = () => areas().filter((a) => scoped().some((r) => r.area === a));
const urgency = (r) => ({ bad: 3, warn: 2, good: 1, ok: 0 }[(r.verdict || {}).tone] ?? 0);
const shortTag = (r) => {
  const v = r.verdict || {}; const l = (v.label || "").toLowerCase();
  if (v.tone === "bad") return l.includes("sold") ? "Sold out" : l.includes("road") ? "Closed" : "Full";
  if (v.tone === "warn") return l.includes("go now") ? "Go now" : "Filling";
  if (v.tone === "good") return l.startsWith("powder") ? "Powder" : l.startsWith("storm") ? "Storm" : "Go";
  return "Good";
};

/* ---------- top nav ---------- */
function nav() {
  const list = ["All", ...areas()];
  $("areas").innerHTML = list.map((a, i) => `<button aria-pressed="${a === area}" data-a="${esc(a)}">${i ? `<i style="background:${AREA_DOTS[(i - 1) % 5]}"></i>` : `<i style="background:#fff"></i>`}${esc(areaLabel(a))}</button>`).join("");
  const on = $("areas").querySelector('[aria-pressed="true"]');
  if (on && narrow()) $("areas").scrollLeft = on.offsetLeft - ($("areas").clientWidth - on.offsetWidth) / 2;
}
const areaLabel = (a) => a === "All" ? (narrow() ? "All" : "All canyons")
  : narrow() ? a.replace(/^Little Cottonwood$/, "LCC").replace(/^Big Cottonwood$/, "BCC") : a;
$("areas").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  focusId = null;
  setArea(b.dataset.a);
});
function setArea(a, resortId) {
  area = a;
  const rs = inArea();
  picked = resortId || [...rs].sort((x, y) => urgency(y) - urgency(x))[0]?.id;
  if (terrain) terrain.focus(area === "All" ? [] : rs.map((r) => r.id));
  renderStage();
  const off = terrain && area !== "All" && rs.every((r) => !terrain.onMap(r.id));
  $("offmap").hidden = !off;
  if (off) $("offmap").textContent = `${area} is outside the 3D map for now. Its numbers are below.`;
  if (data && belowReady) renderBelow();
}
let belowReady = false;
function focusResort(id) {
  const r = data.resorts.find((x) => x.id === id);
  try { const p = JSON.parse(localStorage.getItem("wl-pick") || "null"); if (p && p.day === today()) localStorage.setItem("wl-pick", JSON.stringify({ day: p.day, id: r ? id : "" })); } catch {}
  if (!r) { focusId = null; return setArea("All"); }
  focusId = id;
  setArea(r.area, id);
}
/* everything under the map follows the scope; the URL hash makes it shareable (#brighton, #big-cottonwood) */
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
function renderBelow() {
  scopeBar(); drives(); lotCams(); belowCharts(); webcams(); board(); alertTopics();
  const h = focusId || (area !== "All" ? slug(area) : "");
  if (location.hash.slice(1) !== h) history.replaceState(null, "", h ? `#${h}` : location.pathname + location.search);
}
function fromHash() {
  const h = decodeURIComponent(location.hash.slice(1));
  if (!h || !data) return false;
  if (data.resorts.some((r) => r.id === h)) { focusResort(h); return true; }
  const a = areas().find((x) => slug(x) === h);
  if (a) { focusId = null; setArea(a); return true; }
  return false;
}
addEventListener("hashchange", () => { if (!fromHash() && data) { focusId = null; setArea("All"); } });
function scopeBar() {
  const all = !focusId && area === "All", r = focusId && data.resorts.find((x) => x.id === focusId);
  const chip = (x) => `<button class="sb-chip" data-focus="${esc(x.id)}" aria-pressed="${x.id === focusId}">${logoChip(x)}<span>${esc(x.name)}</span></button>`;
  const what = r ? `Showing <b>${esc(r.name)}</b> only` : all ? "Showing <b>every resort</b>" : `Showing <b>${esc(area)}</b>: ${esc(scoped().map((x) => x.name).join(", "))}`;
  $("scope-bar").innerHTML = `<div class="sb-row"><span class="sb-what">${what}</span>${all ? "" : `<button class="sb-all" data-focus="">Show all resorts</button>`}</div>
    <div class="sb-chips" role="group" aria-label="Show one resort">${data.resorts.map(chip).join("")}</div>`;
  const on = $("scope-bar").querySelector('.sb-chip[aria-pressed="true"]'), row = $("scope-bar").querySelector(".sb-chips");
  if (on) row.scrollLeft = on.offsetLeft - (row.clientWidth - on.offsetWidth) / 2;  // keep the picked resort in view on phones
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-focus]"); if (!b) return;
  e.preventDefault();
  const id = b.dataset.focus;
  if (!id || id === focusId) { focusId = null; setArea("All"); } else focusResort(id);
});

/* ---------- stage panels ---------- */
function rail() {
  const rs = data.resorts;
  const top = rs.map((r) => ({ r, s: newSnow(r).v ?? -1 })).sort((a, b) => b.s - a.s)[0];
  const storm = areas().map((a) => ({ a, v: Math.max(...rs.filter((r) => r.area === a).map((r) => (r.weather || {}).next_72h_in || 0)) })).sort((x, y) => y.v - x.v)[0];
  const blocked = rs.filter((r) => isFull(r) || isSold(r));
  const li = (k, n, v, sub) => `<li><span class="k">${k}</span><span class="n">${n}</span><span class="v">${v}<small>${sub}</small></span></li>`;
  $("rail").innerHTML = [
    li("Most new snow", "01", top && top.s >= 0 ? `${fmt(top.s)} in` : "–", top && top.s >= 0 ? esc(top.r.name) : ""),
    li("Biggest storm ahead", "02", storm && storm.v ? `${fmt(storm.v)} in` : "None", storm && storm.v ? esc(storm.a) : "dry 3 days"),
    li("Parking full or sold out", "03", `${blocked.length} of ${rs.length}`, blocked.map((r) => esc(r.name)).join(", ")),
  ].join("");
}

function headline() {
  const rs = inArea();
  const label = area === "All" ? "the Wasatch" : area;
  const storm = Math.max(0, ...rs.map((r) => (r.weather || {}).next_72h_in || 0));
  const restr = [...new Set(rs.map(restriction).filter(Boolean))];
  const ns = Math.max(-1, ...rs.map((r) => newSnow(r).v ?? -1));
  const depth = Math.max(-1, ...rs.map((r) => (r.facts || {}).base_in ?? (r.snowpack || {}).depth_in ?? -1));
  const lo = rs.reduce((a, r) => a + ((r.facts || {}).lifts_open || 0), 0), lt = rs.reduce((a, r) => a + ((r.facts || {}).lifts_total || 0), 0);
  const blocked = rs.filter((r) => isFull(r) || isSold(r)).length;
  $("headline").innerHTML = `
    <div class="row1">Snow on the way, ${esc(label)} <span class="pill ${restr.length ? "" : "calm"}">${esc(restr[0] || "Roads open")}</span></div>
    <div class="big">${fmt(storm)}<small>in</small></div>
    <p class="sub">Most forecast at any one resort over the next 3 days.</p>
    <dl class="minis">
      <div><dt>New snow, 24 hours</dt><dd>${ns >= 0 ? fmt(ns) : "–"}<small>in</small></dd></div>
      <div><dt>Deepest base</dt><dd>${depth >= 0 ? fmt(depth) : "–"}<small>in</small></dd></div>
      <div><dt>Lifts open</dt><dd>${lt ? `${lo}<small>of ${lt}</small>` : "–"}</dd></div>
      <div><dt>Lots full or sold out</dt><dd>${blocked}<small>of ${rs.length}</small></dd></div>
    </dl>`;
}

function forecast() {
  const rs = inArea().map((r) => (r.weather || {}).snow_timeline || []).filter((t) => t.length);
  $("fc-title").textContent = `Snowfall by 6-hour block, ${area === "All" ? "all resorts" : area}. Line is the average, hatching the range across resorts.`;
  if (!rs.length) { $("fc-chart").innerHTML = ""; return; }
  const pts = rs[0].map((b, i) => {
    const vs = rs.map((t) => (t[i] || {}).in || 0);
    return { t: Date.parse(b.start), mid: vs.reduce((a, v) => a + v, 0) / vs.length, lo: Math.min(...vs), hi: Math.max(...vs) };
  });
  Charts.band($("fc-chart"), pts, "Forecast snowfall");
}

function detail() {
  const r = data.resorts.find((x) => x.id === picked) || inArea()[0];
  if (!r) return;
  const v = r.verdict || {}, sym = SYM[v.tone] || "fine", s = newSnow(r), lot = lotsOf(r)[0];
  const facts = [
    has(s.v) ? `<b>${fmt(s.v)} in</b> new in 24 hours` : null,
    `<b>${fmt((r.weather || {}).next_72h_in)} in</b> forecast over 3 days`,
    lot ? `${esc(lot.lot)} <b>${lot.fill_pct}% full</b>` : null,
    restriction(r) ? `${esc(restriction(r))} on ${esc(r.road)}` : null,
  ].filter(Boolean).join(", ");
  const site = (r.pages || {}).status, book = (r.parking || {}).book, camsUrl = (r.pages || {}).webcams;
  $("detail").innerHTML = `
    <div class="who"><span class="av"><i class="sym ${sym}"></i></span>
      <div><h3>${esc(r.name)}</h3><div class="meta">${esc(r.area)}, ${esc(r.road)}</div></div>
      ${camsUrl ? `<a class="camlink" href="${esc(camsUrl)}" target="_blank" rel="noopener">Webcams</a>` : ""}</div>
    <p class="msg"><b>${esc(v.label || "No reading yet")}.</b> ${facts}.</p>
    <div class="actions">
      ${book ? `<a class="btn" href="${esc(book)}" target="_blank" rel="noopener">Book parking</a>` : ""}
      ${site ? `<a class="btn ${book ? "ghost" : ""}" href="${esc(site)}" target="_blank" rel="noopener">Resort report</a>` : ""}
      ${focusId === r.id ? `<button class="btn ghost" data-focus="">Show all resorts</button>` : ""}
    </div>`;
}

function lotsStrip() {
  const items = [];
  for (const r of data.resorts) {
    const l = lotsOf(r)[0];
    if (isSold(r)) items.push({ nm: r.name, sub: "Reservations sold out", pct: l ? l.fill_pct : 100, hot: true });
    else if (l) items.push({ nm: r.name, sub: has(l.minutes_to_full) ? `${l.lot}, full in about ${l.minutes_to_full} min` : l.lot, pct: l.fill_pct, hot: l.fill_pct >= 75 });
  }
  items.sort((a, b) => b.pct - a.pct);
  $("lots-strip").innerHTML = items.slice(0, 4).map((i) => `<li><span class="nm">${esc(i.nm)}</span><span class="pct">${i.pct}%</span><span class="sub">${esc(i.sub)}</span>
    <span class="bar${i.hot ? " hot" : ""}" role="img" aria-label="${i.pct}% full"><b style="width:${Math.min(100, i.pct)}%"></b></span></li>`).join("")
    || `<li><span class="sub">No lot cameras set up yet.</span></li>`;
}

/* ---------- chips over the terrain ---------- */
function chips() {
  $("chips").innerHTML = data.resorts.map((r) => {
    const sym = SYM[(r.verdict || {}).tone] || "fine";
    return `<button class="chip" data-id="${esc(r.id)}" aria-pressed="${r.id === picked}" aria-label="${esc(r.name)}: ${esc((r.verdict || {}).label || "")}">
      <span class="av"><i class="sym ${sym}"></i></span>${esc(narrow() ? r.name.replace(/ Mountain$/, "") : r.name)}<span class="tag ${sym}">${esc(shortTag(r))}</span></button>`;
  }).join("");
}
$("chips").addEventListener("click", (e) => {
  const b = e.target.closest(".chip"); if (!b) return;
  focusResort(b.dataset.id);
});

function placeChips(proj) {
  const els = [...$("chips").children];
  const boxes = [];
  for (const el of els) {
    const id = el.dataset.id, p = proj[id], r = data.resorts.find((x) => x.id === id);
    const show = p && p.visible && (area === "All" || r.area === area);
    if (!show) { el.style.visibility = "hidden"; continue; }
    el.style.visibility = "visible";
    el.classList.toggle("dim", area !== "All" && r.area !== area);
    const [dx, dy] = OFFSET[id] || [30, -30];
    const w = el.offsetWidth, h = el.offsetHeight;
    boxes.push({ el, id, ax: p.x, ay: p.y, x: p.x + dx, y: p.y + dy, w, h });
  }
  const W = $("chips").clientWidth, stageTop = $("chips").getBoundingClientRect().top;
  const dockTop = narrow() ? Infinity : Math.min(...[...document.querySelectorAll(".dock > *")].map((e) => e.getBoundingClientRect().top)) - stageTop - 12;
  const H = Math.min($("chips").clientHeight, dockTop);
  const railLeft = narrow() ? Infinity : $("rail").getBoundingClientRect().left - $("chips").getBoundingClientRect().left - 12;
  const railBottom = narrow() ? 0 : $("rail").getBoundingClientRect().bottom - stageTop + 8;
  for (const b of boxes) {
    b.x = Math.max(6, Math.min(W - b.w - 6, b.x));
    if (b.x + b.w > railLeft && b.y < railBottom) b.x = railLeft - b.w;
  }
  // relax overlaps (vertical nudges), a few passes
  for (let pass = 0; pass < 12; pass++) {
    boxes.sort((a, b) => a.y - b.y);
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      if (a.x < b.x + b.w + 6 && b.x < a.x + a.w + 6 && b.y < a.y + a.h + 6) { const d = (a.y + a.h + 6 - b.y) / 2; a.y -= d; b.y += d; }
    }
  }
  let lines = "";
  for (const b of boxes) {
    b.y = Math.max(6, Math.min(H - b.h - 6, b.y));
    b.el.style.transform = `translate(${b.x.toFixed(1)}px, ${b.y.toFixed(1)}px)`;
    const ex = Math.max(b.x, Math.min(b.x + b.w, b.ax)), ey = b.y + b.h / 2;
    const dim = area !== "All" && data.resorts.find((r) => r.id === b.id).area !== area;
    lines += `<line x1="${b.ax}" y1="${b.ay}" x2="${ex}" y2="${ey}" opacity="${dim ? .25 : 1}"/><circle cx="${b.ax}" cy="${b.ay}" r="3" opacity="${dim ? .3 : 1}"/>`;
  }
  $("leaders").innerHTML = lines;
}

/* ---------- canyon drives: time to the top, road temp along the way ---------- */
const DRIVE_COLORS = ["#8fa4ff", "#ff6b9a", "#ffb36b"];
function drives() {
  const names = new Set(scoped().map((r) => r.name));
  const ds = (data.drives || []).map((d, i) => ({ ...d, ci: i })).filter((d) => d.resorts.some((n) => names.has(n)));
  $("drives-wrap").hidden = !ds.length;
  if (!ds.length) return;
  const deg = (v) => (v == null ? "–" : `${Math.round(v)}°F`);
  $("drives").innerHTML = ds.map((d, i) => {
    const t = d.time, w = d.weather, rs = d.road_status || {};
    const restr = rs.restriction && rs.restriction.toLowerCase() !== "none" ? rs.restriction : null;
    const rtone = rs.severity >= 3 ? "stop" : rs.severity >= 2 ? "tough" : rs.severity >= 1 ? "fine" : "go";
    const over = t && d.usual != null ? t.minutes - d.usual : null;
    const otone = over == null ? "" : over >= 25 ? "stop" : over >= 10 ? "tough" : over >= 4 ? "fine" : "go";
    const delta = over == null ? `<span class="dr-delta muted">Learning the usual time</span>`
      : `<span class="dr-delta ${otone}">${over <= 1 ? "Usual time" : `+${over} min over usual`}</span>`;
    const risk = !w ? "" : w.risk === "ice"
      ? `<b class="tough">Ice likely</b>: road ${deg(w.coldest && w.coldest.surface_f)} and ${esc(surface((w.coldest && w.coldest.status) || "wet"))}${w.coldest ? ` at ${esc(stationName(w.coldest.name))}` : ""}`
      : w.risk === "freezing" ? `<b class="fine">Near freezing</b>: road ${deg(w.coldest.surface_f)} at ${esc(stationName(w.coldest.name))}`
      : `<b class="go">Above freezing</b>: coldest road ${deg(w.coldest && w.coldest.surface_f)}`;
    const gust = w && w.gust && w.gust.gust_mph >= 20 ? ` · gusts ${Math.round(w.gust.gust_mph)} mph` : "";
    const strip = (d.stations || []).filter((s) => s.surface_f != null).map((s) => {
      const tone = s.ice ? "tough" : s.surface_f != null && s.surface_f <= 34 ? "fine" : "go";
      const tipTxt = `<b>${esc(stationName(s.name))}</b><br>Road ${deg(s.surface_f)}${s.status ? `, ${esc(surface(s.status))}` : ""}<br>Air ${deg(s.air_f)}${s.gust_mph != null ? `, gusts ${Math.round(s.gust_mph)} mph` : ""}`;
      return `<li class="${tone}" data-tip="${esc(tipTxt)}"><i></i><span>${deg(s.surface_f)}</span></li>`;
    }).join("");
    return `<article class="drive">
      <header><i style="background:${DRIVE_COLORS[d.ci % 3]}"></i><h3>${esc(d.name)}</h3><small>${esc(d.resorts.join(" · "))}</small></header>
      <div class="dr-time">${t ? `${t.minutes}<small>min</small>` : `–<small>no sign reading</small>`}</div>
      <p class="dr-from">${t ? `to ${esc(d.to || "the top")}, from ${esc(t.from)}` : "UDOT sign not showing a time right now"}</p>
      <div class="dr-badges">${delta}<span class="road-st ${rtone}">${esc(restr || "No restrictions")}</span></div>
      ${w ? `<p class="dr-road">${risk}${gust}</p>` : ""}
      ${strip ? `<ol class="dr-strip" aria-label="Road temperature from the bottom of the drive to the top">${strip}</ol><div class="dr-ends"><span>Bottom</span><span>Top</span></div>` : ""}
    </article>`;
  }).join("");
  Charts.bindTips($("drives"));
  const series = ds.map((d) => ({ name: d.name, short: d.name.replace("Parleys to ", ""), color: DRIVE_COLORS[d.ci % 3],
    points: (d.history || []).map((p) => ({ t: Date.parse(p.t), v: p.min })) })).filter((s) => s.points.length);
  const top = Math.max(30, ...series.flatMap((s) => s.points.map((p) => p.v)));
  const stepM = top > 60 ? 20 : 10, max = Math.ceil((top * 1.1) / stepM) * stepM;
  $("drive-legend").innerHTML = series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("");
  Charts.lines($("drive-chart"), series, { unit: " min", max, full: false, height: 220,
    ticks: Array.from({ length: max / stepM }, (_, k) => k * stepM), label: "Drive time to the top of each canyon today",
    empty: "The chart fills in as readings come in, every 10 minutes." });
}
const surface = (s) => ({ ice: "icy", snow: "snowy", frost: "frosty" }[String(s).toLowerCase()] || String(s).toLowerCase());
/* "SR-210 @ White Pine" -> "White Pine", "I-80 @ MP 136 Lambs Canyon EB" -> "Lambs Canyon" */
const stationName = (n) => String(n || "").split(" @ ").pop().replace(/^MP [\d.]+\s*/, "").replace(/\s+[NSEW]B$/, "");

/* ---------- below the fold ---------- */
function belowCharts() {
  const g = scopedAreas().map((a) => {
    const tls = scoped().filter((r) => r.area === a).map((r) => (r.weather || {}).snow_timeline || []).filter((t) => t.length);
    if (!tls.length) return null;
    return { name: a, color: AREA_DOTS[areas().indexOf(a) % 5], blocks: tls[0].map((b, i) => ({ start: b.start, in: Math.max(...tls.map((t) => (t[i] || {}).in || 0)) })) };
  }).filter(Boolean);
  if (g.length) Charts.storm($("storm-chart"), g);
  const scopedAll = !focusId && area === "All";
  Charts.bars($("newsnow-chart"), data.resorts.map((r) => { const s = newSnow(r); return { label: r.name, value: s.v, note: s.src, hi: !scopedAll && inScope(r) }; })
    .sort((a, b) => (b.value ?? -1) - (a.value ?? -1)));
  const series = scoped().filter((r) => (lotsOf(r)[0]?.history || []).length > 1).slice(0, 4).map((r, i) => {
    const l = lotsOf(r)[0];
    return { name: `${r.name}, ${l.lot}`, short: r.name, color: SERIES[i], points: l.history.map((p) => ({ t: Date.parse(p.t), v: p.pct })) };
  });
  $("lots-legend").innerHTML = series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("");
  Charts.lines($("lots-chart"), series);
}

function board() {
  const row = (r) => {
    const v = r.verdict || { label: "No reading yet", tone: "ok" }, sym = SYM[v.tone] || "fine";
    const f = r.facts || {}, s = newSnow(r), w = r.weather || {}, sp = r.snowpack || {}, p = r.parking || {}, lot = lotsOf(r)[0];
    const lifts = has(f.lifts_open) ? `${f.lifts_open} of ${has(f.lifts_total) ? f.lifts_total : "?"} lifts open` : "";
    const why = [v.why, lifts].filter(Boolean).join(". ");
    const site = (r.pages || {}).status;
    const camsUrl = (r.pages || {}).webcams;
    const name = (site ? `<a class="name" href="${esc(site)}" target="_blank" rel="noopener">${esc(r.name)}</a>` : `<span class="name">${esc(r.name)}</span>`)
      + (camsUrl ? `<a class="camlink" href="${esc(camsUrl)}" target="_blank" rel="noopener">Webcams</a>` : "");
    let park = isFull(r) ? "<strong>Reported full</strong>" : isSold(r) ? "<strong>Reservations sold out</strong>" : lot ? `<strong>${lot.fill_pct}% full</strong>${has(lot.minutes_to_full) ? `, full in about ${lot.minutes_to_full} min` : ""}` : "";
    const bar = lot ? `<span class="meter${lot.fill_pct >= 75 ? " hot" : ""}"><b style="width:${Math.min(100, lot.fill_pct)}%"></b></span>` : (park ? "<br>" : "");
    park += `${bar}${esc(p.rule || "")}.${p.book ? ` <a href="${esc(p.book)}" target="_blank" rel="noopener">Book</a>` : ""}`;
    const depthNow = f.base_in ?? sp.depth_in;
    return `<article class="resort"><i class="sym ${sym}" aria-hidden="true"></i>
      <div class="who">${name}<span class="call ${sym}">${esc(v.label)}</span>${why ? `<span class="why">${esc(why)}</span>` : ""}</div>
      <div class="num n-new">${fmt(s.v)}<span class="unit">in</span><small>new, 24 hours</small></div>
      <div class="num n-fcst">${fmt(w.next_72h_in)}<span class="unit">in</span><small>next 3 days</small></div>
      <div class="depth">${Charts.spark(sp.depth_30d, r.name)}<b>${has(depthNow) ? `${fmt(depthNow)} in` : ""}</b></div>
      <div class="parking">${park}</div></article>`;
  };
  $("board").innerHTML = scopedAreas().map((a) => {
    const rs = scoped().filter((r) => r.area === a), d = rs[0].road_status || {}, restr = restriction(rs[0]);
    const cond = [d.road, d.weather].filter(Boolean).join(", ").toLowerCase();
    const road = restr ? `<strong>${esc(restr)}</strong>${cond ? `, ${esc(cond)}` : ""}` : esc(cond ? cond[0].toUpperCase() + cond.slice(1) : "No road report yet");
    return `<section class="canyon"><div class="canyon-head"><h3>${esc(a)}</h3><span class="plate">${esc(rs[0].road)}</span><span class="road">${road}</span></div>
      <div class="cols" aria-hidden="true"><span></span><span>Resort</span><span>New snow</span><span>Next 3 days</span><span>Snow depth, 30 days</span><span>Parking</span></div>
      ${rs.map(row).join("")}</section>`;
  }).join("");
  Charts.bindTips($("board"));
}

/* ---------- webcams: hot-linked from the source, never re-hosted ---------- */
const ytTile = (r, v, label = v.label) => `<figure class="ytf"><div class="cam yt" data-yt="${esc(v.id)}" data-title="${esc(`${r.name}: ${v.label}`)}">
    <img src="https://i.ytimg.com/vi/${esc(v.id)}/hqdefault_live.jpg" alt="" loading="lazy" referrerpolicy="no-referrer"
      onerror="this.onerror=null;this.src='https://i.ytimg.com/vi/${esc(v.id)}/hqdefault.jpg'">
    <em class="live">Live</em><button class="play" aria-label="Play ${esc(r.name)} live cam: ${esc(v.label)}"></button></div>
    <figcaption>${esc(label)}</figcaption></figure>`;
const logoChip = (r) => r.logo ? `<span class="logo-chip"><img src="${esc(r.logo)}" alt="" loading="lazy"></span>` : "";

/* ---------- parking-lot livestreams + the frame our detector counted ---------- */
const lotView = {};  // remembers each lot's chosen tab across refreshes
function lotCams() {
  const items = scoped().flatMap((r) => (r.youtube || []).filter((v) => v.lot).map((v) => ({ r, v })));
  $("lotcams-wrap").hidden = !items.length;
  setOnce("lotcams", items.map(({ r, v }) => {
    const lots = lotsOf(r), lot = lots.find((l) => l.youtube === v.id) || lots[0], p = r.parking || {};
    const status = isSold(r) ? "<strong class=\"hot\">Reservations sold out</strong>" : isFull(r) ? "<strong class=\"hot\">Reported full</strong>"
      : lot ? `<strong${lot.fill_pct >= 75 ? " class=\"hot\"" : ""}>${lot.fill_pct}% full</strong>${has(lot.minutes_to_full) ? `, full in about ${lot.minutes_to_full} min` : ""}` : "";
    const frame = lot && lot.frame, view = frame ? (lotView[v.id] || "count") : "live";
    const when = lot && lot.measured_at ? new Date(lot.measured_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";
    const cars = lot ? (lot.cars ?? lot.frame_cars) : null;
    const tabs = frame ? `<div class="lot-tabs" role="group" aria-label="${esc(r.name)} view">
        <button data-lot="${esc(v.id)}" data-v="count" aria-pressed="${view === "count"}">Cars counted <b>${cars ?? "–"}</b></button>
        <button data-lot="${esc(v.id)}" data-v="live" aria-pressed="${view === "live"}"><i class="dot"></i>Live</button></div>` : "";
    const counted = frame ? `<a class="lot-frame" href="${esc(frame)}" target="_blank" rel="noopener">
        <img src="${esc(frame)}" alt="${esc(r.name)} lot with ${cars} vehicles boxed by our detector" loading="lazy">
        <span class="stamp">${cars} cars counted${when ? ` · ${esc(when)}` : ""}</span></a>` : "";
    return `<article class="lotcam" data-view="${view}" data-lotid="${esc(v.id)}">${tabs}
      <div class="lot-view v-count">${counted}</div><div class="lot-view v-live">${ytTile(r, v, `${r.name}, ${v.label}`)}</div>
      <div class="lotcam-info">${logoChip(r)}<div><h3>${esc(r.name)} <span>${esc(v.label)}</span></h3>
        <p>${status}${status ? ". " : ""}${esc(p.rule || "")}${p.book ? `. <a href="${esc(p.book)}" target="_blank" rel="noopener">Book parking</a>` : ""}</p>
        ${lot && lot.zones && lot.zones.length > 1 ? `<p class="zones">${lot.zones.map((z) => `${esc(z.name)} <b>${z.method === "cover" || z.method === "edges" ? "~" : ""}${z.cars}/${z.capacity}</b>`).join(" · ")}</p>` : ""}
        ${frame ? `<p class="credit">Frame from ${esc(r.name)}'s <a href="https://www.youtube.com/watch?v=${esc(v.id)}" target="_blank" rel="noopener">live stream</a>; cars boxed by our detector every 10 min; packed back rows (~) are estimated from how much of the snow is covered.</p>` : ""}</div></div></article>`;
  }).join(""));
}
$("lotcams").addEventListener("click", (e) => {
  const b = e.target.closest("[data-v]"); if (!b) return;
  lotView[b.dataset.lot] = b.dataset.v;
  const art = b.closest(".lotcam"); art.dataset.view = b.dataset.v;
  art.querySelectorAll("[data-v]").forEach((x) => x.setAttribute("aria-pressed", x === b));
});

/* UDOT labels like "Big Cottonwood Canyon Rd / SR-190 @ Silver Fork / MP 12.54, SL"
   -> { place: "Silver Fork", sub: "SR-190 · mile 12.5" } */
function udotLabel(s) {
  s = String(s || "").replace(/\s+/g, " ").trim();
  const route = (s.match(/\b(SR|US|I)-\d+/) || [""])[0];
  const mp = s.match(/\b(?:MP|Milepost) ([\d.]+)/i);
  const [before, after = ""] = s.split(" @ ");
  const clean = (t) => t.split(" / ").map((x) => x.replace(/,\s*[A-Z]{2,3}$/, "").replace(/\b(RWIS|[NSEW]B)\b/g, "").trim())
    .filter((x) => x && !/^(SR|US|I)-\d+$/.test(x) && !/^(MP|Milepost)\b/i.test(x));
  const place = clean(after)[0] || clean(before)[0] || route || "UDOT camera";
  return { place, sub: [place !== route && route, mp && `mile ${(+mp[1]).toFixed(1).replace(/\.0$/, "")}`].filter(Boolean).join(" · ") };
}

function webcams() {
  const ai = (r) => areas().indexOf(r.area) % 5;
  const dot = (r) => `<i style="background:${AREA_DOTS[ai(r)]}"></i>`;
  const logo = logoChip;
  const img = (src, alt, href) => `<a class="cam" href="${esc(href)}" target="_blank" rel="noopener">
      <img src="${esc(src)}" alt="${esc(alt)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.closest('.cam').remove()"><span>${esc(alt)}</span></a>`;
  const yt = (r, v) => ytTile(r, v);
  const camsPage = (r) => (r.pages || {}).webcams || (r.pages || {}).status || "#";

  const streamers = scoped().filter((r) => (r.youtube || []).length).map((r) => ({ ...r, youtube: r.youtube.filter((v) => !v.lot) }));
  const others = scoped().filter((r) => !(r.youtube || []).length);
  const groups = streamers.map((r) => `<section class="stream-group">
      <div class="sg-head">${logo(r)}<h3>${esc(r.name)}</h3><span class="sg-meta">${dot(r)}${esc(r.area)}</span>
        <span class="sg-live">${r.youtube.length} live</span>
        <a class="camlink" href="${esc(r.youtube_channel || camsPage(r))}" target="_blank" rel="noopener">All on YouTube</a></div>
      <div class="cam-grid sm">${r.youtube.map((v) => yt(r, v)).join("")}${(r.cams || []).slice(0, 2).map((u) => img(u, r.name, camsPage(r))).join("")}</div>
    </section>`).join("");
  const logos = others.length ? `<div class="cam-logos"><h4>Webcams on the resort's own site</h4><div class="logo-row">${others.map((r) =>
      `<a class="cam-logo" href="${esc(camsPage(r))}" target="_blank" rel="noopener" title="${esc(r.name)} webcams">${logo(r)}<span><b>${esc(r.name.replace(/^Park City Mountain$/, "Park City").replace(/^Powder Mountain$/, "Powder Mtn"))}</b><small>${dot(r)}${esc(r.area)}</small></span></a>`).join("")}</div></div>` : "";
  // UDOT road cams, one row per drive (Alta + Snowbird share SR-210, etc.), with that road's status
  const drives = {}, bust = Math.floor(Date.now() / 300000);
  scoped().forEach((r) => {
    const d = (drives[r.road] ||= { names: [], status: r.road_status, cams: [], seen: new Set() });
    d.names.push(r.name);
    (r.road_cams || []).forEach((c) => { if (c.image && !d.seen.has(c.image)) { d.seen.add(c.image); d.cams.push(c); } });
  });
  const roadRows = Object.values(drives).filter((d) => d.cams.length).map((d) => {
    const s = d.status || {}, restr = s.restriction && s.restriction.toLowerCase() !== "none" ? s.restriction : null;
    const tone = s.severity >= 3 ? "stop" : s.severity >= 2 ? "tough" : s.severity >= 1 ? "fine" : "go";
    return `<div class="road-row"><div class="road-head"><h5>${esc(d.names.join(" · "))}</h5>
        <span class="road-st ${tone}">${esc(restr || "No restrictions")}${s.road ? ` · ${esc(s.road)}` : ""}</span>
        ${s.segment ? `<small>${esc(s.segment)}</small>` : ""}</div>
      <div class="cam-grid sm">${d.cams.slice(0, 4).map((c) => { const l = udotLabel(c.label);
        return `<figure class="road-cam"><a class="cam" href="https://udottraffic.utah.gov/" target="_blank" rel="noopener">
          <img src="${esc(`${c.image}?t=${bust}`)}" alt="${esc(c.label || "UDOT camera")}" loading="lazy" referrerpolicy="no-referrer" onerror="this.closest('figure').remove()"></a>
          <figcaption><b>${esc(l.place)}</b>${l.sub ? `<small>${esc(l.sub)}</small>` : ""}</figcaption></figure>`; }).join("")}</div></div>`;
  }).join("");
  const roads = roadRows ? `<div class="cam-logos"><h4>Canyon roads, live from UDOT</h4>${roadRows}</div>` : "";
  setOnce("cams", groups + logos + roads);
}

/* Live streams play by themselves (muted) while on screen and unload once
   scrolled away, so only the handful you can see are ever streaming. */
const lastHtml = {};
function setOnce(id, html) {
  if (lastHtml[id] === html) return;
  lastHtml[id] = html;
  $(id).querySelectorAll("[data-yt]").forEach((el) => ytObs.unobserve(el));
  $(id).innerHTML = html;
  $(id).querySelectorAll("[data-yt]").forEach((el) => ytObs.observe(el));
}
function startYT(el) {
  if (el.dataset.on) return;
  el.dataset.on = "1";
  const f = document.createElement("iframe");
  f.src = `https://www.youtube-nocookie.com/embed/${encodeURIComponent(el.dataset.yt)}?autoplay=1&mute=1&playsinline=1&rel=0&controls=1`;
  f.title = el.dataset.title;
  f.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen"; f.allowFullscreen = true;
  el.append(f); el.classList.add("playing");
}
function stopYT(el) {
  delete el.dataset.on;
  el.querySelector("iframe")?.remove(); el.classList.remove("playing");
}
const ytObs = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (e.isIntersecting && !reduceMotion) startYT(e.target);
    else if (!e.isIntersecting) stopYT(e.target);
  }
}, { rootMargin: "150px 0px" });
// reduced-motion visitors (or a blocked autoplay) still get click to play
const clickYT = (e) => { const b = e.target.closest("[data-yt]"); if (b) startYT(b); };
$("cams").addEventListener("click", clickYT);
$("lotcams").addEventListener("click", clickYT);

/* ---------- render ---------- */
function renderStage() { nav(); headline(); forecast(); detail(); chips(); }
function render() {
  if (!data) { $("headline").innerHTML = `<p class="sub">Conditions didn't load. The page will try again in a few minutes.</p>`; return; }
  $("sample-banner").hidden = !data.is_sample;
  $("updated").textContent = data.updated_at ? ago(data.updated_at) : "";
  if (!belowReady && fromHash()) { /* opened from a shared #resort link */ }
  else if (!belowReady && askPick()) { /* today's pick restored, or the picker is open */ }
  else if (!picked) setArea(narrow() ? ([...data.resorts].sort((a, b) => urgency(b) - urgency(a))[0].area) : "All"); else renderStage();
  rail(); lotsStrip();
  belowReady = true;
  renderBelow();
}

/* ---------- "where are you skiing today?" (once a day; the answer is remembered until tomorrow) ---------- */
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/Denver" });
function askPick() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem("wl-pick") || "null"); } catch {}
  if (saved && saved.day === today()) {
    if (saved.id && data.resorts.some((r) => r.id === saved.id)) { focusResort(saved.id); return true; }
    return false;
  }
  const dlg = $("picker");
  if (!dlg.showModal) return false;
  $("pick-grid").innerHTML = [...data.resorts].sort((a, b) => areas().indexOf(a.area) - areas().indexOf(b.area)).map((r) => {
    const v = r.verdict || {};
    return `<button class="pick" data-pick="${esc(r.id)}">${logoChip(r)}<span><b>${esc(r.name.replace(/^Park City Mountain$/, "Park City").replace(/^Powder Mountain$/, "Powder Mtn"))}</b><small class="${esc(v.tone || "")}">${esc(v.label || r.area)}</small></span></button>`;
  }).join("");
  dlg.showModal(); dlg.focus();
  focusId = null; setArea("All");
  return true;
}
$("picker").addEventListener("click", (e) => {
  const dlg = $("picker"), b = e.target.closest("[data-pick]");
  if (!b && e.target !== dlg) return;              // clicks inside the card that aren't a choice
  const id = b ? b.dataset.pick : "";
  try { localStorage.setItem("wl-pick", JSON.stringify({ day: today(), id })); } catch {}
  dlg.close();
  if (id) { focusResort(id); scrollTo({ top: 0 }); }
});
$("picker").addEventListener("cancel", () => {
  try { localStorage.setItem("wl-pick", JSON.stringify({ day: today(), id: "" })); } catch {}
});

function setupSupport() {
  if (C.name) $("site-name").textContent = C.name;
  if (C.kofiLink) {
    for (const id of ["kofi-btn", "kofi-top", "kofi-float"]) $(id).href = C.kofiLink;
    for (const id of ["kofi-top", "support", "kofi-float"]) $(id).hidden = false;
    // floating button shows once you're past the map
    new IntersectionObserver(([e]) => $("kofi-float").classList.toggle("show", !e.isIntersecting)).observe(document.querySelector(".stage"));
  }
}

/* ---------- free ntfy alerts: pick resorts + types -> fewest topics ---------- */
const ALERT_TYPES = [
  { id: "parking", name: "Parking", desc: "Lot filling (75%), almost full (90%), sold out" },
  { id: "roads", name: "Canyon roads", desc: "Traction law, chains, closures, and the all-clear" },
  { id: "powder", name: "Powder mornings", desc: '6"+ new snow, around 5am' },
  { id: "storm", name: "Big storms", desc: '12"+ forecast in the next 3 days' },
];
const abPick = { resorts: new Set(["all"]), types: new Set(ALERT_TYPES.map((t) => t.id)), touched: false };
function alertTopics() {
  if (!abPick.touched) abPick.resorts = new Set(!focusId && area === "All" ? ["all"] : scoped().map((r) => r.id));
  const server = (C.ntfyServer || "https://ntfy.sh").replace(/\/$/, ""), pre = C.ntfyPrefix || "wasatch-live";
  const ids = data.resorts.map((r) => r.id), byId = Object.fromEntries(data.resorts.map((r) => [r.id, r]));
  const allR = abPick.resorts.has("all") || ids.every((i) => abPick.resorts.has(i));
  const allT = ALERT_TYPES.every((t) => abPick.types.has(t.id));
  const chip = (id, label, inner) => `<button class="ab-chip" data-r="${id}" aria-pressed="${abPick.resorts.has(id)}">${inner}${esc(label)}</button>`;
  $("ab-resorts").innerHTML = chip("all", "Every resort", "") + data.resorts.map((r) => chip(r.id, r.name, logoChip(r))).join("");
  $("ab-types").innerHTML = ALERT_TYPES.map((t) => `<button class="ab-type" data-t="${t.id}" aria-pressed="${abPick.types.has(t.id)}">
      <b>${esc(t.name)}</b><small>${esc(t.desc)}</small></button>`).join("");
  const rs = allR ? ["all"] : ids.filter((i) => abPick.resorts.has(i)), ts = ALERT_TYPES.filter((t) => abPick.types.has(t.id));
  const subs = !rs.length || !ts.length ? [] : rs.flatMap((r) => allT ? [{ r, t: null }] : ts.map((t) => ({ r, t })));
  const label = ({ r, t }) => `${r === "all" ? "Every resort" : byId[r].name}: ${t ? t.name.toLowerCase() : "everything"}`;
  $("ab-hint").textContent = subs.length
    ? `${subs.length === 1 ? "One subscription covers" : `${subs.length} subscriptions cover`} your picks. Tap ${subs.length === 1 ? "it" : "each"}, then hit Subscribe in ntfy.`
    : "Pick at least one resort and one alert type.";
  $("ab-subs").innerHTML = subs.map((s) => {
    const topic = `${pre}-${s.r}${s.t ? `-${s.t.id}` : ""}`;
    return `<a class="ab-sub" href="${esc(`${server}/${topic}`)}" target="_blank" rel="noopener">
      ${s.r === "all" ? `<span class="logo-chip all"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 20 9 7l4 7 3-4 6 10z"/></svg></span>` : logoChip(byId[s.r])}
      <span><b>${esc(label(s))}</b><small class="topic">${esc(topic)}</small></span><em>Subscribe</em></a>`;
  }).join("");
}
document.addEventListener("click", (e) => {
  const r = e.target.closest(".ab-chip"), t = e.target.closest(".ab-type");
  if (!r && !t) return;
  abPick.touched = true;
  if (r) {
    const id = r.dataset.r;
    if (id === "all") abPick.resorts = new Set(abPick.resorts.has("all") ? [] : ["all"]);
    else { abPick.resorts.delete("all"); abPick.resorts.has(id) ? abPick.resorts.delete(id) : abPick.resorts.add(id); }
  } else abPick.types.has(t.dataset.t) ? abPick.types.delete(t.dataset.t) : abPick.types.add(t.dataset.t);
  alertTopics();
});

let rt;
addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => data && (forecast(), drives(), belowCharts()), 150); });

setupSupport();
data = await load();
render();
setInterval(async () => { data = await load(); render(); }, (C.refreshSeconds || 300) * 1000);

if (data) {
  try {
    terrain = await initTerrain($("terrain"), {
      data: C.terrainData, tiles: C.terrainTiles, resorts: data.resorts, reducedMotion: reduceMotion,
      wideBbox: { latMin: 40.33, latMax: 41.45, lonMin: -111.98, lonMax: -111.36 },
    });
    terrain.onFrame(placeChips);
    terrain.focus(area === "All" ? [] : inArea().map((r) => r.id));
    document.documentElement.dataset.terrain = terrain.source;
  } catch (e) {
    console.warn("3D terrain unavailable", e);
  }
}
