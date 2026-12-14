"use strict";
/* Minimal, dependency-free viewer client. Calls the same-origin REST API and renders the
   resolved geometry as inline SVG, so the viewer loads and draws without any external
   script or basemap tile (CONSTR_11-15). All five functions are wired to the API. */

var currentSiteId = null;

function byId(id) { return document.getElementById(id); }

function readJsonResponse(response) {
  return response.json().then(function (body) {
    return { ok: response.ok, status: response.status, body: body };
  });
}

function postSite(payload) {
  return fetch("/sites", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  }).then(readJsonResponse);
}

function postQuestion(payload) {
  return fetch("/ask", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  }).then(readJsonResponse);
}

function validSiteId(siteId) {
  var value = String(siteId || "");
  if (!/^[A-Za-z0-9_-]{1,64}$/.test(value)) {
    throw new Error("invalid site identifier");
  }
  return value;
}

function getIndicators(siteId) {
  return fetch("/sites/" + validSiteId(siteId) + "/indicators").then(readJsonResponse);
}

function getEvidence(siteId) {
  return fetch("/sites/" + validSiteId(siteId) + "/evidence").then(readJsonResponse);
}

function getArtifactPreview(siteId, question) {
  return fetch("/artifact-preview", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ site_id: validSiteId(siteId), question: String(question || "") })
  }).then(readJsonResponse);
}

function errorText(body, status) {
  return body.detail || body.error || ("HTTP " + status);
}

function showError(target, message) {
  target.replaceChildren();
  var span = document.createElement("span");
  span.className = "err";
  span.textContent = String(message);
  target.appendChild(span);
}

function appendText(parent, value) {
  parent.appendChild(document.createTextNode(String(value)));
}

function appendCell(row, value) {
  var cell = document.createElement("td");
  cell.textContent = value == null ? "—" : String(value);
  row.appendChild(cell);
}

function clearArtifactPreview(message) {
  ["chip-before", "chip-after"].forEach(function (id) {
    byId(id).replaceChildren(document.createTextNode(message));
  });
}

function addArtifactImage(targetId, url, label) {
  var target = byId(targetId);
  target.replaceChildren();
  var image = document.createElement("img");
  image.src = url;
  image.alt = label + " generated satellite preview";
  image.loading = "lazy";
  image.addEventListener("error", function () {
    target.replaceChildren(document.createTextNode("Local preview could not be loaded."));
  });
  target.appendChild(image);
}

function loadArtifactPreview(siteId, question) {
  if (!siteId || !question) { clearArtifactPreview("No local preview available"); return; }
  getArtifactPreview(siteId, question).then(function (res) {
    if (!res.ok || !res.body.available) {
      clearArtifactPreview("No local preview available");
      return;
    }
    addArtifactImage("chip-before", res.body.before_url, "Before");
    addArtifactImage("chip-after", res.body.after_url, "After");
  }).catch(function () { clearArtifactPreview("No local preview available"); });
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
  var svg = byId("map");
  svg.replaceChildren();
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
byId("site-form").addEventListener("submit", function (e) {
  e.preventDefault();
  var loc = byId("site-location").value.trim();
  var sid = byId("site-id").value.trim();
  var payload = { radius_m: parseInt(byId("site-radius").value, 10) || 500 };
  if (sid) payload.site_id = sid; else if (loc) payload.location = loc;
  byId("site-result").textContent = "Resolving…";
  postSite(payload)
    .then(function (res) {
      if (!res.ok) { showError(byId("site-result"), errorText(res.body, res.status)); return; }
      currentSiteId = res.body.site_id;
      byId("ask-question").dataset.site = currentSiteId;
      var result = byId("site-result");
      result.replaceChildren();
      appendText(result, "Site ");
      var name = document.createElement("b");
      name.textContent = currentSiteId;
      result.appendChild(name);
      appendText(result, " created · radius " + res.body.radius_m + " m");
      drawGeometry([res.body.geometry, res.body.comparison_ring]);
      loadArtifactPreview(currentSiteId, byId("ask-question").value.trim());
    })
    .catch(function (err) { showError(byId("site-result"), "request failed: " + err.message); });
});

function renderAnswer(answer) {
  var target = byId("ask-answer");
  target.replaceChildren();

  var text = document.createElement("p");
  text.className = "answer";
  text.textContent = answer.answer;
  target.appendChild(text);

  var summary = document.createElement("p");
  appendText(summary, "Analysis: ");
  var analysis = document.createElement("b");
  analysis.textContent = answer.analysis_type;
  summary.appendChild(analysis);
  appendText(summary, " · confidence ");
  var confidence = document.createElement("b");
  confidence.textContent = answer.confidence;
  summary.appendChild(confidence);
  appendText(summary, " ");
  var review = document.createElement("span");
  review.className = answer.needs_review ? "badge review" : "badge ok";
  review.textContent = answer.needs_review ? "needs review" : "review not flagged";
  summary.appendChild(review);
  if (answer.barrier_status) {
    appendText(summary, " · barrier_status ");
    var barrier = document.createElement("b");
    barrier.textContent = answer.barrier_status;
    summary.appendChild(barrier);
  }
  target.appendChild(summary);

  if (answer.caveats && answer.caveats.length) {
    var details = document.createElement("details");
    details.open = true;
    var title = document.createElement("summary");
    title.textContent = "Caveats";
    details.appendChild(title);
    var list = document.createElement("ul");
    answer.caveats.forEach(function (caveat) {
      var item = document.createElement("li");
      item.textContent = caveat;
      list.appendChild(item);
    });
    details.appendChild(list);
    target.appendChild(details);
  }
}

/* ---- Ask a question (CONSTR_15) ---------------------------------------------------- */
byId("ask-form").addEventListener("submit", function (e) {
  e.preventDefault();
  var q = byId("ask-question").value.trim();
  var loc = byId("site-location").value.trim();
  var sid = byId("site-id").value.trim() || currentSiteId;
  var payload = { question: q, radius_m: parseInt(byId("site-radius").value, 10) || 500 };
  if (sid) payload.site_id = sid; else if (loc) payload.location = loc; else payload.location = q;
  byId("ask-answer").textContent = "Analysing…";
  postQuestion(payload)
    .then(function (res) {
      if (!res.ok) { showError(byId("ask-answer"), errorText(res.body, res.status)); return; }
      var answer = res.body;
      currentSiteId = answer.site_id || currentSiteId;
      renderAnswer(answer);
      if (answer.geometry) drawGeometry([answer.geometry]);
      loadArtifactPreview(currentSiteId, answer.question || q);
    })
    .catch(function (err) { showError(byId("ask-answer"), "request failed: " + err.message); });
});

/* Allow a development artifact preview to update without submitting a new analysis. */
byId("ask-question").addEventListener("change", function () {
  var siteId = byId("site-id").value.trim() || currentSiteId;
  loadArtifactPreview(siteId, this.value.trim());
});

/* ---- Indicators (CONSTR_13) -------------------------------------------------------- */
byId("load-indicators").addEventListener("click", function () {
  if (!currentSiteId) { byId("site-result").textContent = "Create a site first."; return; }
  getIndicators(currentSiteId).then(function (res) {
    var tableBody = byId("indicators-table").querySelector("tbody");
    tableBody.replaceChildren();
    (res.body.indicators || []).forEach(function (row) {
      var tableRow = document.createElement("tr");
      appendCell(tableRow, row.name);
      appendCell(tableRow, row.before);
      appendCell(tableRow, row.after);
      appendCell(tableRow, row.difference);
      appendCell(tableRow, row.unit);
      appendCell(tableRow, row.uncertainty);
      appendCell(tableRow, row.scene_count);
      tableBody.appendChild(tableRow);
    });
    if (!res.body.indicators || !res.body.indicators.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = document.createElement("td");
      emptyCell.colSpan = 7;
      emptyCell.textContent = res.body.note || "no indicators yet";
      emptyRow.appendChild(emptyCell);
      tableBody.appendChild(emptyRow);
    }
  }).catch(function (err) { showError(byId("site-result"), "request failed: " + err.message); });
});

/* ---- Evidence (CONSTR_14) ---------------------------------------------------------- */
byId("load-evidence").addEventListener("click", function () {
  if (!currentSiteId) { byId("site-result").textContent = "Create a site first."; return; }
  getEvidence(currentSiteId).then(function (res) {
    var tableBody = byId("evidence-table").querySelector("tbody");
    tableBody.replaceChildren();
    (res.body.evidence || []).forEach(function (row) {
      var tableRow = document.createElement("tr");
      appendCell(tableRow, row.provider);
      appendCell(tableRow, row.collection);
      appendCell(tableRow, row.scene_or_item_id);
      appendCell(tableRow, row.capture_date);
      appendCell(tableRow, row.role);
      appendCell(tableRow, row.licence);
      tableBody.appendChild(tableRow);
    });
    if (!res.body.evidence || !res.body.evidence.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = document.createElement("td");
      emptyCell.colSpan = 6;
      emptyCell.textContent = "No evidence yet · ask a question first (external catalogues required).";
      emptyRow.appendChild(emptyCell);
      tableBody.appendChild(emptyRow);
    }
  }).catch(function (err) { showError(byId("site-result"), "request failed: " + err.message); });
});
