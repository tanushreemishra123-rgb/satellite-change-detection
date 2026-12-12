# Third-party datasets, models, libraries and services

## Datasets / services (all public, open, free)
| Name | Type | Licence / terms |
|---|---|---|
| Sentinel-2 L2A | Imagery (optical) | Copernicus — free, full and open |
| Sentinel-1 GRD | Imagery (SAR) | Copernicus — free, full and open |
| Landsat Collection 2 L2 | Imagery (optical) | Public domain (USGS/NASA) |
| Copernicus DEM GLO-30 | Terrain | Copernicus — free, full and open |
| EU-Hydro River Network | Vector hydrography | Copernicus / EEA standard terms |
| OpenStreetMap (Overpass, OSM API) | Map features + history | ODbL 1.0 |
| ERA5 precipitation (Open-Meteo archive) | Reanalysis | ERA5 (Copernicus) / Open-Meteo terms |
| Microsoft Planetary Computer STAC | Catalogue API | Open access; per-dataset licences above |

## Python libraries
| Library | Licence |
|---|---|
| fastapi, starlette | MIT |
| uvicorn | BSD-3-Clause |
| pydantic | MIT |
| shapely | BSD-3-Clause |
| pyproj | MIT |
| numpy | BSD-3-Clause |
| rasterio | BSD-3-Clause |
| pystac-client | Apache-2.0 |
| planetary-computer | MIT |
| requests | Apache-2.0 |
| jsonschema, referencing | MIT |

## Models
No model weights are bundled. An optional hosted language model (OpenAI-compatible or
Anthropic) may be configured via environment variables for intent reading and explanation
only; it is never the source of a measured value. With no key configured, no model is used.
