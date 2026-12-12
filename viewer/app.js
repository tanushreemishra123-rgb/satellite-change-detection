"use strict";
/* Minimal, dependency-free viewer client. Calls the same-origin REST API and renders the
   resolved geometry as inline SVG, so the viewer loads and draws without any external
   script or basemap tile (CONSTR_11-15). All five functions are wired to the API. */

var currentSiteId = null;

function $(id) { return document.getElementById(id); }

function api(path, options) {
  return fetch(path, options).then(function (r) {
    return r.json().then(function (body) { return { ok: r.ok, status: r.status, body: body }; });
  });
}

/* ---- SVG geometry rendering (no map library) --------------------------------------- */
function collectCoords(geom, out) {
  if (!geom) return;
  if (geom.type === "Point") { out.push(geom.coordinates); return; }
  var c = geom.coordinates || [];
  (function walk(a) {
    if (typeof a[0] === "number") { out.push(a); return; }
    a.forEach(walk);
  })(c);
}

function drawGeometry(geometries) {
  var svg = $("map");
  svg.innerHTML = "";
  var pts = [];
  geometries.forEach(function (g) { collectCoords(g, pts); });
  if (!pts.length) return;
  var xs = pts.map(function (p) { return p[0]; });
  var ys = pts.map(function (p) { return p[1]; });
  var minx = Math.min.apply(null, xs), maxx = Math.max.apply(null, xs);
  var miny = Math.min.apply(null, ys), maxy = Math.max.apply(null, ys);
  var padx = (maxx - minx) * 0.15 || 0.001, pady = (maxy - miny) * 0.15 || 0.001;
  minx -= padx; maxx += padx; miny -= pady; maxy += pady;
  function sx(x) { return ((x - minx) / (maxx - minx)) * 400; }
  function sy(y) { return 400 - ((y - miny) / (maxy - miny)) * 400; }

  geometries.forEach(function (g, i) {
    if (!g) return;
    var cls = i === 0 ? "geom-analysis" : "geom-ring";
    if (g.type === "Point") {
      addCircle(svg, sx(g.coordinates[0]), sy(g.coordinates[1]), 5, "geom-point");
    } else if (g.type === "Polygon") {
      g.coordinates.forEach(function (ring) { addPoly(svg, ring, sx, sy, cls); });
    } else if (g.type === "MultiPolygon") {
      g.coordinates.forEach(function (poly) { poly.forEach(function (ring) { addPoly(svg, ring, sx, sy, cls); }); });
    } else if (g.type === "LineString") {
      addPoly(svg, g.coordinates, sx, sy, "geom-line", true);
    }
  });
}
function addPoly(svg, ring, sx, sy, cls, open) {
  var d = ring.map(function (p, i) { return (i ? "L" : "M") + sx(p[0]) + " " + sy(p[1]); }).join(" ") + (open ? "" : " Z");
  var el = document.createElementNS("http://www.w3.org/2000/svg", "path");
  el.setAttribute("d", d); el.setAttribute("class", cls); svg.appendChild(el);
}
function addCircle(svg, x, y, r, cls) {
  var el = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  el.setAttribute("cx", x); el.setAttribute("cy", y); el.setAttribute("r", r); el.setAttribute("class", cls); svg.appendChild(el);
}

/* ---- Site entry (CONSTR_11) -------------------------------------------------------- */
$("site-form").addEventListener("submit", function (e) {
  e.preventDefault();
  var loc = $("site-location").value.trim();
  var sid = $("site-id").value.trim();
  var payload = { radius_m: parseInt($("site-radius").value, 10) || 500 };
  if (sid) payload.site_id = sid; else if (loc) payload.location = loc;
  $("site-result").textContent = "Resolving…";
  api("/sites", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(payload) })
    .then(function (res) {
      if (!res.ok) { $("site-result").innerHTML = '<span class="err">' + (res.body.detail || res.body.error || ("HTTP " + res.status)) + "</span>"; return; }
      currentSiteId = res.body.site_id;
      $("ask-question").dataset.site = currentSiteId;
      $("site-result").innerHTML = "Site <b>" + currentSiteId + "</b> created · radius " + res.body.radius_m + " m";
      drawGeometry([res.body.geometry, res.body.comparison_ring]);
    })
    .catch(function (err) { $("site-result").innerHTML = '<span class="err">request failed: ' + err + "</span>"; });
});

/* ---- Ask a question (CONSTR_15) ---------------------------------------------------- */
$("ask-form").addEventListener("submit", function (e) {
  e.preventDefault();
  var q = $("ask-question").value.trim();
  var loc = $("site-location").value.trim();
  var sid = $("site-id").value.trim() || currentSiteId;
  var payload = { question: q, radius_m: parseInt($("site-radius").value, 10) || 500 };
  if (sid) payload.site_id = sid; else if (loc) payload.location = loc; else payload.location = q;
  $("ask-answer").textContent = "Analysing…";
  api("/ask", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(payload) })
    .then(function (res) {
      if (!res.ok) { $("ask-answer").innerHTML = '<span class="err">' + (res.body.detail || res.body.error || ("HTTP " + res.status)) + "</span>"; return; }
      var a = res.body;
      currentSiteId = a.site_id || currentSiteId;
      var caveats = (a.caveats || []).map(function (c) { return "<li>" + escapeHtml(c) + "</li>"; }).join("");
      var review = a.needs_review ? '<span class="badge review">needs review</span>' : '<span class="badge ok">review not flagged</span>';
      $("ask-answer").innerHTML =
        "<p class='answer'>" + escapeHtml(a.answer) + "</p>" +
        "<p>Analysis: <b>" + a.analysis_type + "</b> · confidence <b>" + a.confidence + "</b> " + review +
        (a.barrier_status ? " · barrier_status <b>" + a.barrier_status + "</b>" : "") + "</p>" +
        (caveats ? "<details open><summary>Caveats</summary><ul>" + caveats + "</ul></details>" : "");
      if (a.geometry) drawGeometry([a.geometry]);
    })
    .catch(function (err) { $("ask-answer").innerHTML = '<span class="err">request failed: ' + err + "</span>"; });
});

/* ---- Indicators (CONSTR_13) -------------------------------------------------------- */
$("load-indicators").addEventListener("click", function () {
  if (!currentSiteId) { alert("Create a site first."); return; }
  api("/sites/" + encodeURIComponent(currentSiteId) + "/indicators").then(function (res) {
    var tb = $("indicators-table").querySelector("tbody"); tb.innerHTML = "";
    (res.body.indicators || []).forEach(function (r) {
      var tr = document.createElement("tr");
      tr.innerHTML = cell(r.name) + cell(r.before) + cell(r.after) + cell(r.difference) +
        cell(r.unit) + cell(r.uncertainty) + cell(r.scene_count);
      tb.appendChild(tr);
    });
    if (!res.body.indicators || !res.body.indicators.length) {
      tb.innerHTML = "<tr><td colspan='7'>" + escapeHtml(res.body.note || "no indicators yet") + "</td></tr>";
    }
  });
});

/* ---- Evidence (CONSTR_14) ---------------------------------------------------------- */
$("load-evidence").addEventListener("click", function () {
  if (!currentSiteId) { alert("Create a site first."); return; }
  api("/sites/" + encodeURIComponent(currentSiteId) + "/evidence").then(function (res) {
    var tb = $("evidence-table").querySelector("tbody"); tb.innerHTML = "";
    (res.body.evidence || []).forEach(function (r) {
      var tr = document.createElement("tr");
      tr.innerHTML = cell(r.provider) + cell(r.collection) + cell(r.scene_or_item_id) +
        cell(r.capture_date) + cell(r.role) + cell(r.licence);
      tb.appendChild(tr);
    });
    if (!res.body.evidence || !res.body.evidence.length) {
      tb.innerHTML = "<tr><td colspan='6'>No evidence yet · ask a question first (external catalogues required).</td></tr>";
    }
  });
});

function cell(v) { return "<td>" + escapeHtml(v == null ? "—" : String(v)) + "</td>"; }
function escapeHtml(s) { return String(s).replace(/[&<>\"]/g, function (c) { return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]; }); }
