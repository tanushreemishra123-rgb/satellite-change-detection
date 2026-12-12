"""Output artifact writers (REQ_06, CONSTR_29-31).

Change layers are written as Cloud-Optimized GeoTIFF (internal tiling + overviews), change
polygons as GeoJSON derived from the change raster, before/after chips as PNG, and answer
and evidence records as JSONL. Heavy libraries are imported lazily.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable


def write_cog(array: Any, transform: Any, crs: Any, path: str | Path) -> Path:
    """Write a single-band Cloud-Optimized GeoTIFF with internal tiling and overviews."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling

    arr = np.asarray(array)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "GTiff",
        "height": arr.shape[0],
        "width": arr.shape[1],
        "count": 1,
        "dtype": arr.dtype.name if arr.dtype.name != "bool" else "uint8",
        "crs": crs,
        "transform": transform,
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
        "compress": "deflate",
        "predictor": 2,
    }
    data = arr.astype(profile["dtype"])
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)
        dst.build_overviews([2, 4, 8], Resampling.nearest)
        dst.update_tags(ns="rio_overview", resampling="nearest")
    return path


def write_change_polygons(mask: Any, transform: Any, crs: Any, path: str | Path) -> Path:
    """Vectorise a boolean change mask into GeoJSON polygons (CONSTR_30)."""
    import numpy as np
    import rasterio
    from rasterio.features import shapes
    from rasterio.warp import transform_geom

    arr = np.asarray(mask).astype("uint8")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    features = []
    for geom, value in shapes(arr, mask=arr.astype(bool), transform=transform):
        if value != 1:
            continue
        geom_ll = transform_geom(crs, "EPSG:4326", geom) if str(crs) not in ("EPSG:4326",) else geom
        features.append({"type": "Feature", "properties": {"change": 1}, "geometry": geom_ll})
    fc = {"type": "FeatureCollection", "features": features}
    path.write_text(json.dumps(fc), encoding="utf-8")
    return path


def write_png_chip(rgb_or_gray: Any, path: str | Path) -> Path:
    """Write a visual chip as PNG (before/after preview; CONSTR_30)."""
    import numpy as np
    import rasterio

    arr = np.asarray(rgb_or_gray)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if arr.ndim == 2:
        arr = np.stack([arr, arr, arr], axis=0)
    elif arr.ndim == 3 and arr.shape[2] in (3, 4):
        arr = np.transpose(arr[:, :, :3], (2, 0, 1))
    count, height, width = arr.shape[0], arr.shape[1], arr.shape[2]
    with rasterio.open(
        path, "w", driver="PNG", height=height, width=width, count=count, dtype="uint8"
    ) as dst:
        dst.write(arr.astype("uint8"))
    return path


def write_jsonl(records: Iterable[dict[str, Any]], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path
