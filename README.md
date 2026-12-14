# Satellite Change Detection Assistant

A reproducible proof of concept that accepts coordinates or geometry plus a natural-language question, retrieves public satellite and map observations, performs documented geospatial analysis, and returns a **traceable** answer through a REST API and a minimal web viewer.

Every number, date, classification and change statement is produced by the analytical pipeline and linked to the source observations it was computed from. A language model, when configured, only interprets intent and phrases explanations; it is never the source of a
value. When evidence is insufficient the system says so (Uncertain, `needs_review`) instead of inventing measurements.

---

## 1. Quick start

```bash
# From the repository root: 
docker compose up --build
```

- Web viewer:  <http://127.0.0.1:8000/>
- API health:  <http://127.0.0.1:8000/health>

The single `api` service serves **both** the REST API and the static web viewer on the same origin, so `docker compose up` starts the API and the viewer together. The image is CPU-only (Python 3.12, no GPU/CUDA) and runs as a non-root user.

No credentials are required to run. With no language-model key configured the assistant uses its deterministic rule-based wording.

### Run the tests

```bash
pip install -r requirements.txt
python -m pytest            # indicator maths, schemas, geometry, unknown-site handling
```

### Regenerate development answers and evidence-backed outputs

```bash
python scripts/generate_dev_outputs.py
# -> answers/development_answers.jsonl  (validated against schemas/answer.schema.json)
# -> outputs/<site_id>/<question_id>/{change_water_gain.tif,change_water_gain.geojson,before_chip.png,after_chip.png,measurements.jsonl,answer.json}
# -> outputs/<site_id>/<question_id>/artifact-status.json when evidence cannot support a raster export
# -> outputs/example/{*.tif,*.geojson,*.png,*.jsonl} (format-only synthetic demonstration)
```

---

## 2. REST API

| Method & path | Purpose |
|---|---|
| `GET /health` | Liveness probe. |
| `POST /sites` | Resolve a location (point, polygon, coordinate string, GeoJSON, WKT or manifest `site_id`) + radius + named zones; returns the resolved geometry used. |
| `POST /ask` | Run the analysis for a natural-language question; returns a structured JSON answer. |
| `GET /sites/{id}/indicators` | Per-indicator before/after/difference/unit/uncertainty/scene-count from the most recent analysis. |
| `GET /sites/{id}/evidence` | Evidence records (provider, collection, scene/item id, capture date, bands, role, licence, attribution) for the site's results. |

### Request fields (`POST /ask`)

`location` **or** `site_id` (one required), `question` (required), and the optional
`radius_m` (50–5000, default 500), `period_before`, `period_after`, `event_date`, `zones`
(named GeoJSON polygons), `indicators`, `language` (default `en`). Because the starter pack's strict `/ask` schema omits the extended parameters, the assistant also **infers**
`event_date`, target indicators, radius overrides, language and the before/after periods from the question text (for example "since 2020"), so no extra top-level keys are required.

### Example

```bash
curl -s http://127.0.0.1:8000/ask -H 'content-type: application/json' -d '{
  "location": "50.0100, 5.0100",
  "question": "Was a river barrier removed near this location after 2019?",
  "radius_m": 1500
}'
```

A river-removal answer additionally contains `barrier_status`, `removal_window`,
`connected_reaches`, `upstream_downstream_measurements` and `flood_comparison`.

---

## 3. Data sources and providers

| Source | Use | Access | Licence |
|---|---|---|---|
| Sentinel-2 L2A | Optical water, vegetation, bare/built-up, water quality | Microsoft Planetary Computer STAC | Copernicus (free, full and open) |
| Sentinel-1 GRD | Cloud-independent water and flood classification | Planetary Computer STAC | Copernicus (free, full and open) |
| Landsat C2 L2 (5–9) | Long-term optical archive | Planetary Computer STAC | Public domain (USGS/NASA) |
| Copernicus DEM GLO-30 | Terrain for upstream/downstream separation | Planetary Computer STAC | Copernicus (free, full and open) |
| EU-Hydro | European river network (optional) | EEA WFS | Copernicus / EEA terms |
| OpenStreetMap + history | Barrier/river context, map-history timing | Overpass API, OSM API | ODbL 1.0 |
| ERA5 (precipitation) | Hydrological-condition comparability | Open-Meteo archive API | ERA5 / Open-Meteo terms |

All sources are public/open and free; none requires a paid subscription, private credential or restricted scraping. Full attribution is in `docs/ATTRIBUTION.md` and licences in `docs/DATA_LICENSES.md`.

---

## 4. Environment variables

Copy `.env.example` to `.env` and adjust if needed. Credentials are **only** read from the environment and must never be committed.

| Variable | Meaning |
|---|---|
| `PLANETARY_COMPUTER_STAC_URL`, `CDSE_STAC_URL` | STAC catalogue endpoints. |
| `OSM_OVERPASS_URL`, `ERA5_ARCHIVE_URL`, `EU_HYDRO_WFS_URL` | Context service endpoints. |
| `DEFAULT_RADIUS_M`, `MAX_AREA_KM2`, `CACHE_DIR` | Analysis parameters. |
| `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL` | Optional hosted LLM; empty key → rule-based fallback. |

---

## 5. Resources and runtime

- Targets 4 vCPU and 16 GB RAM, **no GPU**.
- Cold two-period question: within ~3 minutes (dominated by catalogue reads).
- Cached result: within ~15 seconds. A cache (`CACHE_DIR`), when present, is keyed by request
  parameters and filled by real retrieval; it never substitutes for retrieval and analysis.

---

## 6. Repository layout

```
compose.yaml, Dockerfile, requirements.txt, .env.example
app/            FastAPI app, geometry, retrieval, indicators, analysis, evidence, artifacts
viewer/         self-contained web viewer (no CDN)
schemas/        authoritative answer/evidence/site/question JSON Schemas (bundled)
data/, sites/   committed development manifest, questions and per-site geometry
answers/        development_answers.jsonl (one record per development question)
outputs/        evidence-backed COG / GeoJSON / PNG / JSONL outputs by site and question
tests/          indicator, schema, geometry and unknown-site tests
docs/           attribution, data licences and sources
METHOD_NOTE.md  formulas, thresholds, river-connectivity and removal analysis
```

A separate list of every dataset, model, library and service with its licence is in `docs/DATA_LICENSES.md` and `docs/THIRD_PARTY.md`.

---

## 7. Responsible-AI boundary

The language model may interpret intent, select tools and explain results. It must not, and by code does not, invent measurements, fabricate dates or scene IDs, claim presence without evidence, or assert causation from temporal association. See `METHOD_NOTE.md` §Responsible AI.

## 8. Demonstration video

A ≤5-minute walkthrough is linked here: https://www.loom.com/share/9d79d7dcb48c4f24bb5e24bf6ea241d2