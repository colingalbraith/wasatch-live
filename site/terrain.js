/* Glowing point-cloud + ridgeline model of the Wasatch from real elevation data.
   Primary source: a baked USGS 3DEP heightmap (site/data/terrain.json + .u16),
   regular lon/lat grid, uint16 in 0.1 m steps. Rebuild or widen it with
   tools/build_heightmap.py. Fallbacks: AWS Terrain Tiles fetched live, then a
   stand-in ridge, so the page never breaks. Viewer looks east from the valley. */
import * as THREE from "./vendor/three.module.min.js";

/* ---------- elevation sources ---------- */
async function loadBaked(url) {
  const meta = await (await fetch(url)).json();
  const bin = await (await fetch(new URL(meta.encoding.file || meta.file, new URL(url, location.href)))).arrayBuffer();
  const raw = new Uint16Array(bin);
  const { width: W, height: H, bounds: b } = meta;
  if (raw.length !== W * H) throw new Error("heightmap size mismatch");
  const { offset, scale } = meta.encoding;
  const at = (c, r) => raw[Math.max(0, Math.min(H - 1, r)) * W + Math.max(0, Math.min(W - 1, c))] * scale + offset;
  const sample = (lat, lon) => {
    const fx = ((lon - b.west) / (b.east - b.west)) * (W - 1);
    const fy = ((b.north - lat) / (b.north - b.south)) * (H - 1);   // rows north -> south
    const c = Math.floor(fx), r = Math.floor(fy), dx = fx - c, dy = fy - r;
    return at(c, r) * (1 - dx) * (1 - dy) + at(c + 1, r) * dx * (1 - dy) + at(c, r + 1) * (1 - dx) * dy + at(c + 1, r + 1) * dx * dy;
  };
  return { sample, bbox: { latMin: b.south, latMax: b.north, lonMin: b.west, lonMax: b.east }, source: "baked", attribution: meta.source && meta.source.attribution };
}

const lon2x = (lon, z) => ((lon + 180) / 360) * 2 ** z;
const lat2y = (lat, z) => { const r = (lat * Math.PI) / 180; return ((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2) * 2 ** z; };
async function loadTiles(template, bbox, z = 10, timeoutMs = 8000) {
  const x0 = Math.floor(lon2x(bbox.lonMin, z)), x1 = Math.floor(lon2x(bbox.lonMax, z));
  const y0 = Math.floor(lat2y(bbox.latMax, z)), y1 = Math.floor(lat2y(bbox.latMin, z));
  const T = 256, cv = document.createElement("canvas");
  cv.width = (x1 - x0 + 1) * T; cv.height = (y1 - y0 + 1) * T;
  const ctx = cv.getContext("2d", { willReadFrequently: true });
  const jobs = [];
  for (let ty = y0; ty <= y1; ty++) for (let tx = x0; tx <= x1; tx++) {
    jobs.push(new Promise((res, rej) => {
      const img = new Image(); img.crossOrigin = "anonymous";
      img.onload = () => { ctx.drawImage(img, (tx - x0) * T, (ty - y0) * T); res(); };
      img.onerror = rej;
      img.src = template.replace("{z}", z).replace("{x}", tx).replace("{y}", ty);
    }));
  }
  await Promise.race([Promise.all(jobs), new Promise((_, rej) => setTimeout(() => rej(new Error("tiles timeout")), timeoutMs))]);
  const px = ctx.getImageData(0, 0, cv.width, cv.height).data, W = cv.width, H = cv.height;
  const at = (ix, iy) => { ix = Math.max(0, Math.min(W - 1, ix)); iy = Math.max(0, Math.min(H - 1, iy)); const i = (iy * W + ix) * 4; return px[i] * 256 + px[i + 1] + px[i + 2] / 256 - 32768; };
  const sample = (lat, lon) => {
    const fx = (lon2x(lon, z) - x0) * T, fy = (lat2y(lat, z) - y0) * T;
    const ix = Math.floor(fx), iy = Math.floor(fy), dx = fx - ix, dy = fy - iy;
    return at(ix, iy) * (1 - dx) * (1 - dy) + at(ix + 1, iy) * dx * (1 - dy) + at(ix, iy + 1) * (1 - dx) * dy + at(ix + 1, iy + 1) * dx * dy;
  };
  return { sample, bbox, source: "tiles" };
}

function procedural(bbox) {
  const sample = (lat, lon) => {
    const crest = -111.63 + 0.06 * Math.sin((lat - 40.3) * 6.0);
    const d = (lon - crest) / 0.11;
    return 1300 + 2150 * Math.exp(-d * d) * (0.75 + 0.25 * Math.sin(lat * 61) * Math.cos(lon * 47));
  };
  return { sample, bbox, source: "stand-in" };
}

/* ---------- shaders ---------- */
const pointVert = `
  attribute float aH; attribute float aEdge; attribute float aE;
  uniform float uSize; uniform float uTime;
  varying float vH; varying float vEdge; varying float vC;
  void main() {
    vH = aH; vEdge = aEdge;
    float c = abs(fract(aE / 200.0) - 0.5);          // 200 m contours
    vC = smoothstep(0.40, 0.5, c);
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    float tw = 0.88 + 0.12 * sin(uTime * 1.3 + position.x * 9.0 + position.z * 7.0);
    gl_PointSize = uSize * (0.5 + vH * 0.8 + vC * 0.7) * tw * (8.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;
const pointFrag = `
  varying float vH; varying float vEdge; varying float vC;
  uniform vec3 uLow; uniform vec3 uMid; uniform vec3 uHigh;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    if (r > 0.5) discard;
    float a = smoothstep(0.5, 0.0, r);
    vec3 col = vH < 0.55 ? mix(uLow, uMid, vH / 0.55) : mix(uMid, uHigh, (vH - 0.55) / 0.45);
    col = mix(col, vec3(0.94, 0.88, 1.0), vC * 0.6);
    float body = 0.03 + 0.5 * pow(vH, 2.0);
    gl_FragColor = vec4(col, a * (body + vC * (0.3 + 0.6 * vH)) * vEdge);
  }`;
const lineVert = `attribute float aH; attribute float aEdge; varying float vH; varying float vEdge;
  void main() { vH = aH; vEdge = aEdge; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
const lineFrag = `varying float vH; varying float vEdge; uniform vec3 uLow; uniform vec3 uMid; uniform vec3 uHigh;
  void main() { vec3 col = vH < 0.55 ? mix(uLow, uMid, vH / 0.55) : mix(uMid, uHigh, (vH - 0.55) / 0.45);
    gl_FragColor = vec4(col, (0.08 + 0.8 * pow(vH, 1.25)) * vEdge); }`;

/* ---------- scene ---------- */
export async function initTerrain(canvas, { data, tiles, wideBbox, resorts, reducedMotion }) {
  let elev = null;
  if (data) { try { elev = await loadBaked(data); } catch (e) { console.warn("baked heightmap unavailable", e); } }
  if (!elev && tiles) { try { elev = await loadTiles(tiles, wideBbox); } catch (e) { console.warn("terrain tiles unavailable", e); } }
  if (!elev) elev = procedural(wideBbox);
  const BB = elev.bbox;

  // world frame: x = -north (north on the left when looking east), z = -east, y = up
  const lat0 = (BB.latMin + BB.latMax) / 2, lon0 = (BB.lonMin + BB.lonMax) / 2;
  const kmLat = 111.0, kmLon = 111.32 * Math.cos((lat0 * Math.PI) / 180);
  const spanKm = Math.max((BB.latMax - BB.latMin) * kmLat, (BB.lonMax - BB.lonMin) * kmLon);
  const S = 12 / spanKm;                       // longest side = 12 units
  const EXAG = 1.7, BASE = 1300;
  const world = (lat, lon, e) => new THREE.Vector3(-(lat - lat0) * kmLat * S, ((Math.max(e, BASE) - BASE) / 1000) * S * EXAG, -(lon - lon0) * kmLon * S);
  const inside = (lat, lon) => lat >= BB.latMin && lat <= BB.latMax && lon >= BB.lonMin && lon <= BB.lonMax;

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 100);

  // sample grid, ~110 m spacing on the baked map
  const ratio = ((BB.latMax - BB.latMin) * kmLat) / ((BB.lonMax - BB.lonMin) * kmLon);
  const NLON = 300, NLAT = Math.max(60, Math.round(NLON * ratio));
  const N = NLAT * NLON;
  const pos = new Float32Array(N * 3), hA = new Float32Array(N), edge = new Float32Array(N), eA = new Float32Array(N);
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < NLAT; i++) for (let j = 0; j < NLON; j++) {
    const lat = BB.latMin + (i / (NLAT - 1)) * (BB.latMax - BB.latMin);
    const lon = BB.lonMin + (j / (NLON - 1)) * (BB.lonMax - BB.lonMin);
    const e = elev.sample(lat, lon), k = i * NLON + j;
    eA[k] = e; lo = Math.min(lo, e); hi = Math.max(hi, e);
    const v = world(lat, lon, e); pos[k * 3] = v.x; pos[k * 3 + 1] = v.y; pos[k * 3 + 2] = v.z;
    const u = i / (NLAT - 1), w = j / (NLON - 1);
    edge[k] = Math.min(1, Math.min(u, 1 - u) * 8) * Math.min(1, Math.min(w, 1 - w) * 8);
  }
  for (let k = 0; k < N; k++) hA[k] = Math.pow((eA[k] - lo) / Math.max(1, hi - lo), 0.85);

  const uniforms = {
    uSize: { value: 1.7 }, uTime: { value: 0 },
    uLow: { value: new THREE.Color("#2a1f7a") }, uMid: { value: new THREE.Color("#5f7dff") }, uHigh: { value: new THREE.Color("#eaf4ff") },
  };
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("aH", new THREE.BufferAttribute(hA, 1));
  geo.setAttribute("aEdge", new THREE.BufferAttribute(edge, 1));
  geo.setAttribute("aE", new THREE.BufferAttribute(eA, 1));
  const blend = { transparent: true, depthWrite: false, blending: THREE.AdditiveBlending };
  scene.add(new THREE.Points(geo, new THREE.ShaderMaterial({ vertexShader: pointVert, fragmentShader: pointFrag, uniforms, ...blend })));

  // ridgelines: north-south profiles at constant longitude
  const lineMat = new THREE.ShaderMaterial({ vertexShader: lineVert, fragmentShader: lineFrag, uniforms, ...blend });
  for (let j = 0; j < NLON; j += 3) {
    const lp = new Float32Array(NLAT * 3), lh = new Float32Array(NLAT), le = new Float32Array(NLAT);
    for (let i = 0; i < NLAT; i++) { const k = i * NLON + j; lp.set(pos.subarray(k * 3, k * 3 + 3), i * 3); lh[i] = hA[k]; le[i] = edge[k]; }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(lp, 3));
    g.setAttribute("aH", new THREE.BufferAttribute(lh, 1));
    g.setAttribute("aEdge", new THREE.BufferAttribute(le, 1));
    scene.add(new THREE.Line(g, lineMat));
  }

  // resort anchors (only those on the map)
  const anchors = new Map();
  for (const r of resorts) if (inside(r.lat, r.lon)) anchors.set(r.id, world(r.lat, r.lon, elev.sample(r.lat, r.lon) + 60));

  // camera rig: from above the valley, looking east; slow sway
  const HOME = new THREE.Vector3(0, -0.4, -0.6);
  const target = HOME.clone(), want = HOME.clone();
  let dist = 13, wantDist = 13, t0 = performance.now();
  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h; camera.fov = w / h < 1 ? 50 : 32;
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(canvas);
  resize();

  const listeners = [];
  let running = true;
  document.addEventListener("visibilitychange", () => { running = !document.hidden; if (running) requestAnimationFrame(loop); });
  function loop(now) {
    if (!running) return;
    const t = (now - t0) / 1000;
    uniforms.uTime.value = reducedMotion ? 0 : t;
    target.lerp(want, 0.05);
    const narrow = camera.aspect < 1;
    dist += ((narrow ? wantDist * (wantDist < 10 ? 1.1 : 1.5) : wantDist) - dist) * 0.05;
    const yaw = reducedMotion ? -0.18 : -0.18 + Math.sin(t * 0.07) * 0.22;   // slightly from the southwest
    const h = dist * 0.48;
    camera.position.set(target.x + Math.sin(yaw) * dist, target.y + h, target.z + Math.cos(yaw) * dist);
    camera.lookAt(target);
    renderer.render(scene, camera);
    const w = canvas.clientWidth, hh = canvas.clientHeight, proj = {};
    for (const [id, v] of anchors) {
      const p = v.clone().project(camera);
      proj[id] = { x: (p.x * 0.5 + 0.5) * w, y: (-p.y * 0.5 + 0.5) * hh, visible: p.z < 1 && Math.abs(p.x) < 1.05 && Math.abs(p.y) < 1.05 };
    }
    listeners.forEach((fn) => fn(proj));
    requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);

  return {
    source: elev.source,
    attribution: elev.attribution,
    onMap: (id) => anchors.has(id),
    onFrame: (fn) => listeners.push(fn),
    focus(ids) {
      const pts = ids.map((id) => anchors.get(id)).filter(Boolean);
      if (!pts.length || ids.length > 4) { want.copy(HOME); wantDist = 13; return; }
      const c = pts.reduce((a, b) => a.add(b.clone()), new THREE.Vector3()).multiplyScalar(1 / pts.length);
      want.set(c.x, -0.3, c.z - 0.4); wantDist = 10;
    },
  };
}
