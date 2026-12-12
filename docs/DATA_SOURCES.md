# Data sources and update approach

Imagery, terrain and hydrography are retrieved **live** from public catalogues at request
time (see `app/retrieval/`): Sentinel-1/2 and Landsat and Copernicus DEM via the Microsoft
Planetary Computer STAC API, river/barrier context via the OpenStreetMap Overpass and OSM
history APIs (EU-Hydro WFS as a fallback), and precipitation via the ERA5 Open-Meteo archive.

The committed `data/` and `sites/` folders hold only the development manifest, the
development questions and the per-site geometry needed to resolve manifest `site_id`s in an
offline review. They are **not** a source of measurements and the pipeline never reads
reference answers to build a response. No bulk raw imagery is bundled; new or unseen
coordinates trigger the same live retrieval and analysis path.
