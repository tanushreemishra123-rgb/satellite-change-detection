# Method Note — Satellite Change Detection Assistant

This note documents the data sources, formulas, thresholds, the river-connectivity and
removal analysis, and known failure cases. It is intended to be read in under four pages.

## 1. Pipeline overview

```
request (location|site_id + question + optional params)
  -> geometry resolution (point/polygon/coord-string/GeoJSON/WKT/site_id)   app/geometry.py
  -> zones: metre buffer, comparison ring, named zones                      app/geometry.py
  -> NL extraction: indicators, event_date, before/after periods, language  app/analysis/nl_extract.py
  -> question routing: analysis type + indicators, or explicit decline      app/analysis/question_router.py
  -> retrieval: STAC (S2/S1/Landsat), OSM, DEM, EU-Hydro, ERA5              app/retrieval/*
  -> quality masking + season matching                                      app/retrieval/{quality,seasonal}.py
  -> indicator computation per scene -> change + data-driven uncertainty     app/indicators/*
  -> river removal: reaches, up/down, presence, flood comparison            app/analysis/{presence,pipeline}.py
  -> calibration: confidence band + needs_review (7 triggers)               app/analysis/confidence.py
  -> answer text from computed values (+ optional LLM phrasing)             app/analysis/{pipeline,llm}.py
```

Every external call is guarded: an unreachable catalogue or an empty result yields an
explicit **insufficient-evidence** answer (Uncertain, low confidence, `needs_review`, no
measurements), never a fabricated value.

## 2. Geometry and zones

- A plain decimal pair is latitude-first: `45.0100, 10.0100` → GeoJSON point `[10.01, 45.01]`.
  DMS and hemisphere-letter notations are also parsed. GeoJSON, WKT and manifest `site_id`
  are all resolved to one normalised geometry.
- Point buffers, the comparison ring and areas are computed in a **local azimuthal
  equidistant projection** centred on the geometry, so radii and areas are true metres and
  hectares, not degrees. `radius_m` is validated to [50, 5000]; out-of-range is rejected, and
  any defensive clamp is reported in the response.

## 3. Indicators, bands and thresholds

Thresholds are named constants in `app/config.py` (`IndicatorThresholds`); there is no
per-site tuning. Sentinel-2 bands: B03 green, B04 red, B05 red-edge, B08 NIR, B11 SWIR1,
B12 SWIR2, SCL scene classification.

| Indicator | Formula | Threshold → class | Output |
|---|---|---|---|
| Water area | MNDWI = (Green − SWIR1)/(Green + SWIR1) | water where MNDWI > 0.0 | hectares |
| Flood extent | Sentinel-1 VV backscatter (dB) water, permanent water removed | water where VV < −17 dB | hectares |
| Vegetation | NDVI = (NIR − Red)/(NIR + Red) | vegetated where NDVI > 0.3 | hectares and index |
| Built-up / bare | NDBI = (SWIR1 − NIR)/(SWIR1 + NIR) | built-up where NDBI > 0.0 | hectares |
| Burned area | dNBR = NBR_pre − NBR_post, NBR = (NIR − SWIR2)/(NIR + SWIR2) | burned where dNBR ≥ 0.27 | hectares |
| Turbidity | NDTI = (Red − Green)/(Red + Green) | — | index |
| Chlorophyll | NDCI = (RedEdge − Red)/(RedEdge + Red) | — | index |

Areas are computed as `valid_pixel_count × pixel_area_m² / 10 000`. Pixel area comes from the
read window's transform, not an assumed resolution.

## 4. Quality filtering and comparable periods

- Sentinel-2 pixels are masked with the SCL layer (no-data, saturated, cloud shadow, cloud
  medium/high, thin cirrus, snow are dropped); Landsat uses the QA_PIXEL bitmask. A scene
  whose usable-pixel fraction over the geometry is below 0.4 is discarded.
- Before/after scenes are paired by **day-of-year** (±45 days of the target season) so that
  seasonal differences are not mistaken for change.
- Hydrological comparability is checked with ERA5 precipitation (Open-Meteo archive): if mean
  daily rainfall differs ≥ 2× between periods, a mismatch caveat is recorded and `needs_review`
  is set.

## 5. Uncertainty (data-driven)

For each indicator the result carries before, after, difference, uncertainty and scene count.
Uncertainty combines, in quadrature, (a) the scene-to-scene spread within each period and
(b) threshold sensitivity — the area recomputed at threshold ±0.05 (optical) or ±1 dB (SAR).
It is never a constant or placeholder; with fewer than two scenes the spread term is zero and
the result is additionally flagged for review.

## 6. Presence, removal status and timing

- Classes are **Present / Absent / Uncertain** (barrier status also uses the schema's
  `present / removed / absent / uncertain / not_applicable`). With no supporting observation
  the result is **Uncertain** — Present is never the default.
- Disappearance timing is a window bounded by the **last observation in the old state** and
  the **first observation in the new state**; both are capture dates of retrieved
  observations (imagery capture dates and/or OSM element-history timestamps).
- Imagery-derived evidence and record-based (map-history) evidence are stored separately,
  each with its own source. Conflicts between them are surfaced as caveats and trigger review.

## 7. Connected river reaches and the removal use case

- River and barrier context near the coordinates is queried from OpenStreetMap (Overpass),
  falling back to the EU-Hydro river network. The lookup runs for raw coordinates, not only
  for manifest sites.
- River lines are split at the barrier point into candidate reaches. Upstream vs downstream
  is decided from **Copernicus DEM GLO-30** terrain elevation sampled along each reach: the
  higher-elevation reach is upstream, the lower is downstream.
- Water extent / level proxies are measured per reach zone before and after; flood extent is
  compared with the Sentinel-1 method (permanent water excluded); channel connectivity is
  assessed from the reach topology.
- The analysis runs for the mandatory pattern — coordinates plus a period beginning in
  2019/2020 with no removal date — by estimating the removal window from observations and OSM
  history. When connectivity or hydrological impact cannot be resolved, the result is
  Uncertain with `needs_review`.

## 8. Responsible AI: association vs causation

Causal questions ("did the removal cause more flooding?") report the observed association and
its uncertainty. `causal_conclusion` is only `not_assessed` or `not_established` from timing;
`supported_by_external_evidence` is never set from temporal association. The optional language
model is constrained by a system prompt to use only the computed JSON values and never to
invent numbers, dates, classes or scene IDs; any value in the structured result is written by
the pipeline (`app/analysis/pipeline.py`), not the model.

## 9. `needs_review` triggers (all set by code)

low confidence · too few valid scenes · unresolved river connectivity · object below sensor
resolution · conflicting sources · unmatched hydrological conditions · insufficient support
for a claimed removal date.

## 10. Known failure cases

- **Sub-resolution structures.** Weirs narrower than ~10–20 m are near or below Sentinel
  resolution; status is reported Uncertain with a resolution caveat.
- **Persistent cloud.** Optical-only requests over cloudy periods may drop below the usable
  scene count; Sentinel-1 is used for water/flood to mitigate this.
- **Short elapsed time.** Too little time between periods for a detectable signal is explained
  rather than forced into a measurement.
- **Pre-sensor periods.** Requests before a sensor's launch return insufficient evidence.
- **Hydrological mismatch.** Very different rainfall regimes between periods are flagged; a
  larger post-event flood extent is reported as association, not causation.
- **Egress-restricted environments.** With no network the system returns schema-valid
  insufficient-evidence answers; it never substitutes sample or model-generated values.
