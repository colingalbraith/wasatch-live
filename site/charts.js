/* Small hand-rolled SVG charts. Specs: bars <=22px with 4px rounded data-end,
   2px lines, >=8px end dots with a 2px surface ring, hairline grids,
   text in text inks, hover tooltip on every mark. */
window.Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const SURFACE = "#11111b";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (v, d = 1) => String(+(+v).toFixed(d));
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const hourLabel = (d) => { const h = d.getHours(); return `${h % 12 || 12}${h < 12 ? "am" : "pm"}`; };
  const clock = (d) => `${d.getHours() % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")}`;

  /* ---- tooltip ---- */
  const tip = () => document.getElementById("tip");
  function show(html, x, y) {
    const t = tip(); t.innerHTML = html; t.hidden = false;
    const r = t.getBoundingClientRect();
    let left = x + 14, top = y - r.height - 10;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (top < 8) top = y + 16;
    t.style.left = `${left}px`; t.style.top = `${top}px`;
  }
  const hide = () => { tip().hidden = true; };
  function bindTips(svg) {
    svg.addEventListener("pointermove", (e) => {
      const h = e.target.closest("[data-tip]");
      if (h) show(h.dataset.tip, e.clientX, e.clientY); else hide();
    });
    svg.addEventListener("pointerleave", hide);
  }

  const svgEl = (w, h, label) => {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", `0 0 ${w} ${h}`);
    s.setAttribute("role", "img");
    s.setAttribute("aria-label", label);
    return s;
  };
  // column with 4px rounded top, square at baseline
  const colPath = (x, y, w, h, r = 4) => {
    if (h <= 0) return "";
    r = Math.min(r, h, w / 2);
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  };
  // bar with 4px rounded right end
  const barPath = (x, y, w, h, r = 4) => {
    if (w <= 0) return "";
    r = Math.min(r, w, h / 2);
    return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
  };

  const hatch = (id, color, op = .32) => `<pattern id="${id}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <line x1="0" y1="0" x2="0" y2="6" stroke="${color}" stroke-opacity="${op}" stroke-width="2"/></pattern>`;
  const uid = () => Math.random().toString(36).slice(2, 7);
  const sw = (c) => `<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:${c};margin-right:7px;vertical-align:1px"></span>`;

  /* ---- 1. storm ridgelines: one row per canyon, shared scale, hatched like the hero ---- */
  function storm(el, groups) {
    const W = Math.max(320, el.clientWidth);
    if (!groups.some((g) => g.blocks.some((b) => (b.in || 0) >= 0.05))) {
      el.innerHTML = `<p class="dry">No snow in the forecast for the next three days, in any canyon.</p>`;
      return;
    }
    const narrow = W < 640;
    const left = narrow ? 112 : 196, right = 12, rowH = narrow ? 70 : 84, top = 22, bottom = 30;
    const n = groups[0]?.blocks.length || 12;
    const band = (W - left - right) / n;
    const ymax = Math.max(1, ...groups.flatMap((g) => g.blocks.map((b) => b.in || 0)));
    const H = top + groups.length * rowH + bottom;
    const X = (i) => left + (i + .5) * band;
    const s = svgEl(W, H, "Forecast snowfall by canyon, next 72 hours");
    const id = uid();
    let html = `<defs>${groups.map((g, gi) => hatch(`${id}${gi}`, g.color)).join("")}</defs>`;
    const starts = groups[0].blocks.map((b) => new Date(b.start));
    starts.forEach((d, i) => {
      const x = left + i * band;
      const newDay = i === 0 || d.getDate() !== starts[i - 1].getDate();
      if (newDay && i > 0) html += `<line class="grid" x1="${x}" x2="${x}" y1="${top - 12}" y2="${H - bottom + 4}"/>`;
      if (newDay) html += `<text class="ink" x="${x + 4}" y="${H - 8}">${DAYS[d.getDay()]}</text>`;
      else if (!narrow) html += `<text x="${X(i)}" y="${H - 8}" text-anchor="middle">${hourLabel(d)}</text>`;
    });
    groups.forEach((g, gi) => {
      const base = top + (gi + 1) * rowH - 12, usable = rowH - 26;
      const Y = (v) => base - (v / ymax) * usable;
      const total = g.blocks.reduce((a, b) => a + (b.in || 0), 0);
      html += `<circle cx="4" cy="${base - 33}" r="3.5" fill="${g.color}"/>`;
      html += `<text class="ink" x="16" y="${base - 29}" style="font-size:13.5px">${esc(g.name)}</text>`;
      html += `<text class="ink light" x="0" y="${base}">${fmt(total)}<tspan class="unit" dx="6">in total</tspan></text>`;
      html += `<line class="axis" x1="${left}" x2="${W - right}" y1="${base}" y2="${base}"/>`;
      const line = g.blocks.map((b, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(b.in || 0).toFixed(1)}`).join("");
      html += `<path d="${line}L${X(n - 1)},${base}L${X(0)},${base}Z" fill="url(#${id}${gi})"/>`;
      html += `<path d="${line}" fill="none" stroke="${g.color}" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"/>`;
      let pk = 0; g.blocks.forEach((b, i) => { if ((b.in || 0) > (g.blocks[pk].in || 0)) pk = i; });
      g.blocks.forEach((b, i) => {
        if ((b.in || 0) < 0.05 || i === pk) return;
        html += `<circle cx="${X(i)}" cy="${Y(b.in)}" r="2.6" fill="${g.color}" stroke="${SURFACE}" stroke-width="1.5"/>`;
      });
      const pv = g.blocks[pk].in || 0;
      if (pv >= 0.5) {
        html += `<circle cx="${X(pk)}" cy="${Y(pv)}" r="4.5" fill="#fff" stroke="${g.color}" stroke-width="2" style="filter:drop-shadow(0 0 6px ${g.color})"/>`;
        html += `<text class="ink light" x="${X(pk)}" y="${Y(pv) - 11}" text-anchor="middle" style="font-size:15px">${fmt(pv)}<tspan class="unit" dx="3">in</tspan></text>`;
      }
    });
    html += `<line id="sx" class="now" x1="0" x2="0" y1="${top - 12}" y2="${H - bottom + 4}" visibility="hidden"/>`;
    starts.forEach((d, i) => {
      const e = new Date(d.getTime() + 6 * 3600e3);
      const t = `<span class="tt">${DAYS[d.getDay()]} ${hourLabel(d)} to ${hourLabel(e)}</span>` +
        groups.map((g) => `${sw(g.color)}${esc(g.name)} <b>${fmt(g.blocks[i].in || 0)} in</b>`).join("<br>");
      html += `<rect class="hit" data-i="${i}" x="${left + i * band}" y="${top - 12}" width="${band}" height="${H - top - bottom + 12}" data-tip="${esc(t)}"/>`;
    });
    s.innerHTML = html;
    el.replaceChildren(s);
    bindTips(s);
    const sx = s.querySelector("#sx");
    s.addEventListener("pointermove", (e) => {
      const h = e.target.closest("[data-i]");
      if (!h) return sx.setAttribute("visibility", "hidden");
      const x = X(+h.dataset.i); sx.setAttribute("x1", x); sx.setAttribute("x2", x); sx.setAttribute("visibility", "visible");
    });
    s.addEventListener("pointerleave", () => sx.setAttribute("visibility", "hidden"));
  }

  /* ---- 2. ranked list with thin meters, same build as the hero rail + lot strip ---- */
  function bars(el, items, unit = "in") {
    const vmax = Math.max(1, ...items.map((d) => d.value || 0));
    el.innerHTML = `<ol class="rank">${items.map((d, i) => {
      const t = `<b>${esc(d.label)}</b><br>${d.value == null ? "No reading" : `${fmt(d.value)} ${unit}`} new, ${esc(d.note)}`;
      return `<li data-tip="${esc(t)}"${d.hi ? ' class="hi"' : items.some((x) => x.hi) ? ' class="lo"' : ""}><span class="i">${String(i + 1).padStart(2, "0")}</span><span class="nm">${esc(d.label)}</span>
        <span class="v">${d.value == null ? "–" : fmt(d.value)}<small>${unit}</small></span>
        <span class="bar"><b style="width:${((d.value || 0) / vmax) * 100}%"></b></span></li>`;
    }).join("")}</ol>`;
    bindTips(el);
  }

  /* ---- 3. lines over time (lot % full, drive minutes), hatched leader like the hero ----
     opt: { unit: "%" | " min", max, ticks, full (dashed "Full" line), empty, label } */
  function lines(el, series, opt = {}) {
    const unit = opt.unit ?? "%", ymax = opt.max ?? 100, ticks = opt.ticks ?? [0, 25, 50, 75];
    const fv = (v) => `${v}${unit}`;
    const W = Math.max(300, el.clientWidth);
    const left = 40, right = W < 480 ? 16 : 128, top = 18, bottom = 26, H = opt.height ?? 260;
    const all = series.flatMap((s) => s.points);
    if (!series.some((s) => s.points.length > 1)) { el.innerHTML = `<svg viewBox="0 0 ${W} 80"><text class="empty" x="0" y="40">${esc(opt.empty ?? "No lot cameras set up yet.")}</text></svg>`; return; }
    const t0 = Math.min(...all.map((p) => p.t)), t1 = Math.max(...all.map((p) => p.t));
    const X = (t) => left + ((t - t0) / Math.max(1, t1 - t0)) * (W - left - right);
    const Y = (v) => top + (1 - v / ymax) * (H - top - bottom);
    const s = svgEl(W, H, opt.label ?? "Parking lot fill over the morning");
    const id = uid();
    const last = (sr) => sr.points[sr.points.length - 1];
    const lead = [...series].sort((a, b) => last(b).v - last(a).v)[0];
    let html = `<defs>${hatch(id, lead.color, .3)}</defs>`;
    ticks.forEach((v) => {
      html += `<line class="${v === 0 ? "axis" : "grid"}" x1="${left}" x2="${W - right}" y1="${Y(v)}" y2="${Y(v)}"/>`;
      if (opt.ticks || v % 50 === 0) html += `<text x="${left - 8}" y="${Y(v) + 4}" text-anchor="end">${opt.ticks ? v : fv(v)}</text>`;
    });
    if (opt.full !== false) {
      html += `<line x1="${left}" x2="${W - right}" y1="${Y(100)}" y2="${Y(100)}" stroke="#ff6b9a" stroke-opacity=".55" stroke-dasharray="2 4"/>`;
      html += `<text x="${left - 8}" y="${Y(100) + 4}" text-anchor="end" style="fill:#ff8fb1">Full</text>`;
    }
    const span = t1 - t0, step = (span > 8 * 3600e3 ? 120 : span > 3 * 3600e3 ? 60 : 30) * 60e3;
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) html += `<text x="${X(t)}" y="${H - 6}" text-anchor="middle">${clock(new Date(t))}</text>`;
    const path = (sr) => sr.points.map((p, i) => `${i ? "L" : "M"}${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`).join("");
    html += `<path d="${path(lead)}L${X(last(lead).t)},${Y(0)}L${X(lead.points[0].t)},${Y(0)}Z" fill="url(#${id})"/>`;
    series.forEach((sr) => { html += `<path d="${path(sr)}" fill="none" stroke="${sr.color}" stroke-width="${sr === lead ? 2 : 1.5}" stroke-opacity="${sr === lead ? 1 : .8}" stroke-linejoin="round" stroke-linecap="round"/>`; });
    const ends = series.map((sr) => ({ sr, x: X(last(sr).t), y: Y(last(sr).v), v: last(sr).v }));
    ends.forEach((e) => { html += `<circle cx="${e.x}" cy="${e.y}" r="${e.sr === lead ? 4.5 : 3.5}" fill="${e.sr === lead ? "#fff" : e.sr.color}" stroke="${e.sr === lead ? e.sr.color : SURFACE}" stroke-width="2"${e.sr === lead ? ` style="filter:drop-shadow(0 0 6px ${e.sr.color})"` : ""}/>`; });
    if (right > 60) {
      const sorted = [...ends].sort((a, b) => a.y - b.y);
      for (let i = 1; i < sorted.length; i++) sorted[i].ly = Math.max(sorted[i].y, (sorted[i - 1].ly ?? sorted[i - 1].y) + 16);
      sorted.forEach((e) => { html += `<text class="ink light" x="${e.x + 12}" y="${(e.ly ?? e.y) + 4}" style="font-size:14px">${fv(e.v)}<tspan class="unit" dx="6">${esc(e.sr.short)}</tspan></text>`; });
    }
    html += `<line id="xh" class="now" x1="0" x2="0" y1="${top}" y2="${H - bottom}" visibility="hidden"/>`;
    html += `<rect class="hit" x="${left}" y="${top}" width="${W - left - right}" height="${H - top - bottom}"/>`;
    s.innerHTML = html;
    el.replaceChildren(s);
    const xh = s.querySelector("#xh");
    s.addEventListener("pointermove", (ev) => {
      const r = s.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (W / r.width);
      if (px < left || px > W - right) { hide(); xh.setAttribute("visibility", "hidden"); return; }
      const t = t0 + ((px - left) / (W - left - right)) * (t1 - t0);
      const rows = series.map((sr) => ({ sr, p: sr.points.reduce((a, b) => (Math.abs(b.t - t) < Math.abs(a.t - t) ? b : a)) }));
      const tx = X(rows[0].p.t);
      xh.setAttribute("x1", tx); xh.setAttribute("x2", tx); xh.setAttribute("visibility", "visible");
      show(`<span class="tt">${clock(new Date(rows[0].p.t))}</span>` + rows.sort((a, b) => b.p.v - a.p.v)
        .map(({ sr, p }) => `${sw(sr.color)}${esc(sr.name)} <b>${fv(p.v)}</b>`).join("<br>"), ev.clientX, ev.clientY);
    });
    s.addEventListener("pointerleave", () => { hide(); xh.setAttribute("visibility", "hidden"); });
  }

  /* ---- 4. sparkline: 30-day snow depth ---- */
  function spark(points, label) {
    if (!points || points.length < 2) return "";
    const W = 140, H = 38, p = 5;
    const vs = points.map((d) => d.in);
    const lo = Math.min(...vs), hi = Math.max(...vs);
    const X = (i) => p + (i / (points.length - 1)) * (W - 2 * p);
    const Y = (v) => p + (1 - (v - lo) / Math.max(1, hi - lo)) * (H - 2 * p);
    const line = points.map((d, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(d.in).toFixed(1)}`).join("");
    const area = `${line}L${X(points.length - 1)},${H}L${X(0)},${H}Z`;
    const last = points[points.length - 1];
    const tipTxt = esc(`<b>${label}</b><br>Snow depth ${points[0].in} in on ${points[0].date}, ${last.in} in now`);
    return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(label)}: snow depth over 30 days, now ${last.in} inches" data-tip="${tipTxt}">
      <path d="${area}" fill="var(--snow)" fill-opacity=".12"/>
      <path d="${line}" fill="none" stroke="var(--snow)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
    </svg>`;
  }

  /* ---- 5. forecast line with resort range band (hatched), dots, pinned card ---- */
  function band(el, pts, title) {
    const W = Math.max(300, el.clientWidth), H = 172;
    const left = 4, right = 4, top = 18, bottom = 22;
    const vmax = Math.max(1, ...pts.map((p) => p.hi));
    const X = (i) => left + (i / (pts.length - 1)) * (W - left - right);
    const Y = (v) => top + (1 - v / vmax) * (H - top - bottom);
    const s = svgEl(W, H, title);
    const hatchId = `h${Math.random().toString(36).slice(2, 7)}`;
    let html = `<defs><pattern id="${hatchId}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <line x1="0" y1="0" x2="0" y2="6" stroke="rgba(170,185,255,.28)" stroke-width="2"/></pattern></defs>`;
    html += `<line class="axis" x1="${left}" x2="${W - right}" y1="${Y(0)}" y2="${Y(0)}"/>`;
    const up = pts.map((p, i) => `${i ? "L" : "M"}${X(i)},${Y(p.hi)}`).join("");
    const down = pts.map((p, i) => [X(i), Y(p.lo)]).reverse().map(([x, y]) => `L${x},${y}`).join("");
    html += `<path d="${up}${down}Z" fill="url(#${hatchId})"/>`;
    const line = pts.map((p, i) => `${i ? "L" : "M"}${X(i)},${Y(p.mid)}`).join("");
    html += `<path d="${line}" fill="none" stroke="#c9d3ff" stroke-width="2" stroke-linejoin="round"/>`;
    pts.forEach((p, i) => {
      const d = new Date(p.t);
      if (i === 0 || d.getDate() !== new Date(pts[i - 1].t).getDate()) html += `<text x="${X(i)}" y="${H - 4}" text-anchor="${i === 0 ? "start" : "middle"}">${DAYS[d.getDay()]}</text>`;
      html += `<circle cx="${X(i)}" cy="${Y(p.mid)}" r="4" fill="#e6b3ff" stroke="${SURFACE}" stroke-width="2"/>`;
    });
    // pinned card on the peak block, like a callout
    let pk = 0; pts.forEach((p, i) => { if (p.mid > pts[pk].mid) pk = i; });
    html += `<g id="card"></g>`;
    pts.forEach((p, i) => { html += `<rect class="hit" data-i="${i}" x="${X(i) - (W / pts.length) / 2}" y="0" width="${W / pts.length}" height="${H}"/>`; });
    s.innerHTML = html;
    el.replaceChildren(s);
    const card = s.querySelector("#card");
    const pin = (i) => {
      const p = pts[i], d = new Date(p.t), e = new Date(p.t + 6 * 3600e3);
      const cw = 132, ch = 50;
      let cx = X(i) + 10; if (cx + cw > W) cx = X(i) - cw - 10;
      const cy = Math.max(0, Math.min(Y(p.mid) - ch - 8, H - ch - bottom));
      card.innerHTML = `<line x1="${X(i)}" x2="${X(i)}" y1="${top - 6}" y2="${Y(0)}" stroke="rgba(255,255,255,.25)"/>
        <rect x="${cx}" y="${cy}" width="${cw}" height="${ch}" rx="10" fill="rgba(30,30,48,.92)" stroke="rgba(255,255,255,.1)"/>
        <text x="${cx + 12}" y="${cy + 18}" style="font-size:11px">${DAYS[d.getDay()]} ${hourLabel(d)} to ${hourLabel(e)}</text>
        <text class="ink" x="${cx + 12}" y="${cy + 38}" style="font-size:17px;letter-spacing:.06em;font-weight:300">${fmt(p.mid)} in</text>
        <text x="${cx + cw - 10}" y="${cy + 38}" text-anchor="end" style="font-size:11px">${fmt(p.lo)} to ${fmt(p.hi)}</text>`;
    };
    if (vmax > 0.5) pin(pk);
    s.addEventListener("pointermove", (ev) => { const h = ev.target.closest("[data-i]"); if (h) pin(+h.dataset.i); });
    s.addEventListener("pointerleave", () => { if (vmax > 0.5) pin(pk); });
  }

  return { storm, bars, lines, spark, band, bindTips, show, hide };
})();
