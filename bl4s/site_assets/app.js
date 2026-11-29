"use strict";
// Static viewer: everything comes from precomputed JSON under data/. No framework, Plotly.js from the CDN.
(function () {
  const $ = (id) => document.getElementById(id);
  const AXES = ["design", "barrier", "coupling", "source"];
  const KIND = {segment: ["Scintillator", "#4c9be8"], barrier: ["Barrier", "#9a9a9a"], pad: ["Optical pad", "#f2b134"],
                coupling: ["Coupling layer", "#2ca58d"], sipm: ["SiPM", "#d1495b"], divider: ["Pad divider", "#444444"]};
  const PHOTON = {sipm0: ["Detected, SiPM 1", "#2a78d6"], sipm1: ["Detected, SiPM 2", "#8a2be2"], sipmN: ["Detected, other SiPM", "#5aa0e8"],
                  absorbed: ["Absorbed", "#a3a19a"], escaped: ["Escaped", "#d6a52a"], other: ["Other", "#8a7bd6"]};
  const CHARGED = {13: "#0b0b0b", "-13": "#0b0b0b", 11: "#2e9e6b", "-11": "#2e9e6b", 22: "#d64a8a"};
  const COMP = [["optical", "Optical leakage", "#2a78d6"], ["particle", "Particle leakage", "#eb6834"],
                ["sipm", "SiPM internal", "#8a7bd6"], ["total", "Total", "#1c1b19"]];
  const PCFG = {responsive: true, displaylogo: false, modeBarButtonsToRemove: ["select2d", "lasso2d"]};

  let index = null, sel = {}, layers = {Geometry: true, Charged: true}, cache = new Map(), cur = null, token = 0;
  Object.keys(PHOTON).forEach((k) => (layers[k] = true));

  const fmt = (v, d = 3) => (v === null || v === undefined ? "n/a" : Number(v).toPrecision(d));
  const pm = (p, d = 2) => (p && p[0] !== null ? `${fmt(p[0], d)} ± ${fmt(p[1], 1)}` : "n/a");
  function fail(msg) { const e = $("error"); e.textContent = msg; e.hidden = false; document.body.dataset.state = "error"; }

  async function getJSON(path) {
    if (!cache.has(path)) {
      cache.set(path, fetch(path).then((r) => { if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`); return r.json(); }));
    }
    return cache.get(path);
  }
  const combo = (s) => index.combos.find((c) => AXES.every((a) => c[a] === s[a]));

  // ---- controls ----------------------------------------------------------------------------------------------
  function fillSelects() {
    for (const a of AXES) {
      const s = $("sel-" + a);
      s.innerHTML = "";
      for (const o of index.options[a]) {
        const e = document.createElement("option");
        e.value = o.id;
        e.textContent = a === "design" ? `${o.label}${o.segmented ? " (segmented)" : ""}` : o.label;
        s.appendChild(e);
      }
      s.addEventListener("change", () => { sel[a] = s.value; update(); });
    }
  }
  function syncControls() {
    for (const a of AXES) {
      const s = $("sel-" + a);
      for (const o of s.options) {
        const t = Object.assign({}, sel, {[a]: o.value});
        const ok = !!combo(t);
        o.disabled = !ok;
        if (!ok && !o.textContent.endsWith(" (not computed)")) o.textContent += " (not computed)";
        if (ok) o.textContent = o.textContent.replace(" (not computed)", "");
      }
      s.value = sel[a];
    }
    const d = index.options.design.find((x) => x.id === sel.design);
    $("design-desc").textContent = `${d.label}: ${d.description}.`;
    const nb = $("barrier-note");
    nb.hidden = d.segmented;
    nb.textContent = d.segmented ? "" : "This design has one unsegmented slab, so there is no barrier: the barrier setting changes nothing here.";
  }
  function readHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    const t = {};
    for (const a of AXES) t[a] = p.get(a);
    return AXES.every((a) => t[a]) && combo(t) ? t : null;
  }
  function writeHash() { history.replaceState(null, "", "#" + new URLSearchParams(sel).toString()); }

  // ---- update ------------------------------------------------------------------------------------------------
  async function update() {
    const my = ++token;
    const c = combo(sel);
    syncControls();
    writeHash();
    if (!c) return fail("No precomputed result for this selection.");
    try {
      const base = `data/${c.key}/`;
      const [geo, ev, res] = await Promise.all([getJSON(base + "geometry.json"), getJSON(base + "events.json"), getJSON(base + "results.json")]);
      if (my !== token) return;
      cur = {c, geo, ev, res};
      $("error").hidden = true;
      const eSel = $("sel-event");
      const keep = eSel.value;
      eSel.innerHTML = "";
      ev.events.forEach((e, i) => { const o = document.createElement("option"); o.value = i; o.textContent = `Event ${i + 1} (id ${e.id}, ${fmt(e.edep_MeV, 3)} MeV)`; eSel.appendChild(o); });
      if (keep && keep < ev.events.length) eSel.value = keep;
      drawView(); drawResults(); drawComparison();
      const lab = (a) => index.options[a].find((o) => o.id === sel[a]).label;
      $("view-title").textContent = `${lab("design")}, ${lab("barrier")} barrier, ${lab("coupling")} coupling, ${lab("source")}`;
      document.body.dataset.key = c.key;
      document.body.dataset.state = "ready";
    } catch (e) { fail("Could not load the results: " + e.message); }
  }

  // ---- 3D view -----------------------------------------------------------------------------------------------
  const TRIS = [[0,1,3],[0,3,2],[4,5,7],[4,7,6],[0,1,5],[0,5,4],[2,3,7],[2,7,6],[0,2,6],[0,6,4],[1,3,7],[1,7,5]];
  const EDGES = [[0,1],[2,3],[4,5],[6,7],[0,2],[1,3],[4,6],[5,7],[0,4],[1,5],[2,6],[3,7]];
  function corners(v) {
    const out = [];
    for (const sz of [-1, 1]) for (const sy of [-1, 1]) for (const sx of [-1, 1])
      out.push([v.center[0] + sx * v.half[0], v.center[1] + sy * v.half[1], v.center[2] + sz * v.half[2]]);
    return out;
  }
  function lines(paths) {
    const x = [], y = [], z = [];
    for (const p of paths) { for (let i = 0; i < p.length; i += 3) { x.push(p[i]); y.push(p[i + 1]); z.push(p[i + 2]); } x.push(null); y.push(null); z.push(null); }
    return {x, y, z};
  }
  function drawView() {
    const {geo, ev} = cur, e = ev.events[+$("sel-event").value || 0];
    const traces = [];
    if (layers.Geometry) {
      const ox = [], oy = [], oz = [];
      for (const v of geo.volumes) {
        const c = corners(v), [name, col] = KIND[v.kind] || [v.kind, "#888"];
        traces.push({type: "mesh3d", x: c.map((p) => p[0]), y: c.map((p) => p[1]), z: c.map((p) => p[2]),
          i: TRIS.map((t) => t[0]), j: TRIS.map((t) => t[1]), k: TRIS.map((t) => t[2]), color: col, opacity: v.kind === "segment" ? 0.1 : 0.45,
          flatshading: true, hoverinfo: "text", text: `${v.name} (${name}, ${v.material})`, showlegend: false});
        for (const [a, b] of EDGES) { ox.push(c[a][0], c[b][0], null); oy.push(c[a][1], c[b][1], null); oz.push(c[a][2], c[b][2], null); }
      }
      traces.push({type: "scatter3d", mode: "lines", x: ox, y: oy, z: oz, line: {color: "#333", width: 2}, hoverinfo: "skip", showlegend: false});
    }
    if (layers.Charged) {
      for (const t of e.charged) {
        const l = lines([t.xyz]);
        traces.push({type: "scatter3d", mode: "lines", ...l, line: {color: CHARGED[t.pdg] || "#8a7bd6", width: Math.abs(t.pdg) === 13 ? 7 : 3},
          hoverinfo: "skip", showlegend: false});
      }
    }
    for (const [k, [label, col]] of Object.entries(PHOTON)) {
      const paths = e.photons[k] || [];
      if (layers[k] && paths.length) traces.push({type: "scatter3d", mode: "lines", ...lines(paths), line: {color: col, width: 2}, opacity: 0.7, hoverinfo: "skip", showlegend: false});
    }
    const ax = (t) => ({title: {text: t}, backgroundcolor: "rgba(0,0,0,0)", showspikes: false});
    const layout = {margin: {l: 0, r: 0, t: 0, b: 0}, uirevision: "keep", showlegend: false,
      scene: {aspectmode: "data", xaxis: ax("x [mm]"), yaxis: ax("y [mm]"), zaxis: ax("z [mm]"), camera: {eye: {x: 1.3, y: -1.6, z: 0.9}}}};
    Plotly.react("view3d", traces, layout, PCFG);
    const n = Object.values(e.photons).reduce((s, p) => s + p.length, 0);
    $("event-info").textContent = `${e.charged.length} charged tracks, ${n} of ${e.photons_recorded} recorded photon paths shown`;
  }
  function buildLayers() {
    const box = $("layers");
    const items = [["Geometry", "Geometry", "#4c9be8"], ["Charged", "Charged tracks", "#0b0b0b"], ...Object.entries(PHOTON).map(([k, [l, c]]) => [k, l, c])];
    for (const [k, label, col] of items) {
      const l = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox"; cb.checked = layers[k]; cb.dataset.layer = k;
      cb.addEventListener("change", () => { layers[k] = cb.checked; if (cur) drawView(); });
      const sw = document.createElement("span"); sw.className = "sw"; sw.style.background = col;
      l.append(cb, sw, document.createTextNode(label));
      box.appendChild(l);
    }
  }

  // ---- results -----------------------------------------------------------------------------------------------
  function sipmName(r, j) { const s = r.sipms.find((x) => x.index === j); return s ? `SiPM ${j + 1} (x = ${fmt(s.x_mm, 3)} mm)` : `SiPM ${j + 1}`; }
  function drawResults() {
    const r = cur.res, log = $("log-y").checked;
    const sides = r.crosstalk.sides;
    const traces = COMP.map(([k, label, col]) => ({type: "bar", name: label, marker: {color: col},
      x: sides.map((s) => `Hit on side of ${sipmName(r, s.side)}`), y: sides.map((s) => s.components[k][0]),
      error_y: {type: "data", array: sides.map((s) => s.components[k][1]), visible: true, color: "#555"}}));
    Plotly.react("xt-plot", traces, {barmode: "group", margin: {l: 55, r: 10, t: 10, b: 60}, legend: {orientation: "h", y: -0.25},
      yaxis: {title: {text: "pe in other SiPM / pe in hit SiPM"}, type: log ? "log" : "linear", rangemode: "tozero", exponentformat: "e"}, uirevision: "xt"}, PCFG);
    let h = "<table><thead><tr><th>Hit side</th><th>Events</th>" + COMP.map((c) => `<th>${c[1]}</th>`).join("") + "</tr></thead><tbody>";
    for (const s of sides) h += `<tr><td>${sipmName(r, s.side)}</td><td>${s.n_events}</td>` + COMP.map(([k]) => `<td>${pm(s.components[k], 3)}</td>`).join("") + "</tr>";
    h += `<tr><td>Mean of sides</td><td></td>` + COMP.map(([k]) => `<td>${pm(r.crosstalk.mean[k], 3)}</td>`).join("") + "</tr></tbody></table>";
    $("xt-table").innerHTML = h;
    const ly = r.light_yield;
    $("ly-big").textContent = `${fmt(ly.pe_per_MeV, 4)} pe/MeV`;
    $("ly-detail").textContent = `± ${fmt(ly.pe_per_MeV_error, 2)} (statistical). Primary photoelectrons from both SiPMs per MeV deposited; mean deposit ${fmt(ly.mean_edep_MeV, 3)} MeV, ${r.n_events_with_edep} of ${r.n_events} simulated events deposited energy.`;
    const ph = r.pulse_height, mid = ph.edges.slice(0, -1).map((e, i) => (e + ph.edges[i + 1]) / 2);
    const cols = ["#2a78d6", "#8a2be2", "#2e9e6b", "#eb6834"];
    const pt = ph.sipms.map((s, j) => ({type: "bar", x: mid, y: s.counts, name: sipmName(r, s.sipm), marker: {color: cols[j % 4]}, opacity: 0.65}));
    const top = Math.max(1, ...ph.sipms.flatMap((s) => s.counts));
    Plotly.react("ph-plot", pt, {barmode: "overlay", margin: {l: 50, r: 10, t: 10, b: 60}, legend: {orientation: "h", y: -0.3},
      xaxis: {title: {text: "signal [pe]"}}, yaxis: {title: {text: "events"}},
      shapes: [{type: "line", x0: ph.threshold_pe, x1: ph.threshold_pe, y0: 0, y1: top * 1.05, line: {dash: "dash", color: "#1c1b19", width: 1}}], uirevision: "ph"}, PCFG);
    $("ph-detail").textContent = ph.sipms.map((s) => `${sipmName(r, s.sipm)}: mean ${fmt(s.mean_pe, 3)} pe, ${fmt(100 * s.triggered, 3)} % above the ${ph.threshold_pe} pe threshold`).join(". ") + ".";
    $("provenance").textContent = `Run ${cur.c.key}: ${r.provenance.events} events, seed ${r.provenance.seed}, SiPM model ${r.provenance.sipm_model}, git commit ${r.provenance.git_commit.slice(0, 8)}. Site built ${index.generated}.`;
  }

  // ---- comparison --------------------------------------------------------------------------------------------
  function drawComparison() {
    const rows = [];
    for (const d of index.options.design) {
      const t = Object.assign({}, sel, {design: d.id}), c = combo(t);
      if (c) rows.push({d, k: c.key, s: index.summary[c.key]});
    }
    rows.sort((a, b) => (a.s.crosstalk.total[0] ?? 9) - (b.s.crosstalk.total[0] ?? 9));
    let h = "<thead><tr><th>Rank</th><th>Design</th>" + COMP.map((c) => `<th>${c[1]}</th>`).join("") + "<th>Light yield [pe/MeV]</th><th>Events</th></tr></thead><tbody>";
    rows.forEach((r, i) => {
      h += `<tr data-design="${r.d.id}" class="${r.d.id === sel.design ? "cur" : ""}"><td>${i + 1}</td><td>${r.d.label}</td>` +
        COMP.map(([k]) => `<td>${pm(r.s.crosstalk[k], 3)}</td>`).join("") + `<td>${pm(r.s.pe_per_MeV, 4)}</td><td>${r.s.n_events}</td></tr>`;
    });
    $("cmp-table").innerHTML = h + "</tbody>";
    for (const tr of $("cmp-table").querySelectorAll("tbody tr")) tr.addEventListener("click", () => { sel.design = tr.dataset.design; update(); });
    const lab = (a) => index.options[a].find((o) => o.id === sel[a]).label;
    $("cmp-sub").textContent = `${lab("barrier")} barrier, ${lab("coupling")} coupling, ${lab("source")}; ranked by total crosstalk`;
  }

  // ---- start -------------------------------------------------------------------------------------------------
  async function init() {
    try {
      index = await getJSON("data/index.json");
      if (typeof Plotly === "undefined") throw new Error("Plotly.js did not load (check your connection to cdn.plot.ly)");
      fillSelects(); buildLayers();
      sel = readHash() || Object.fromEntries(AXES.map((a) => [a, index.combos[0][a]]));
      $("sel-event").addEventListener("change", drawView);
      $("log-y").addEventListener("change", () => cur && drawResults());
      window.addEventListener("hashchange", () => { const t = readHash(); if (t && AXES.some((a) => t[a] !== sel[a])) { sel = t; update(); } });
      await update();
    } catch (e) { fail("Could not start: " + e.message); }
  }
  init();
})();
