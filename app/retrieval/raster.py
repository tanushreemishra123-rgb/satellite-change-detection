"""Read STAC assets as masked, clipped arrays over the analysis geometry.

Uses rasterio windowed reads against the Cloud-Optimized GeoTIFF assets a STAC item
exposes, reprojects the geometry to the asset CRS, clips to its window and returns the
pixel values plus the real pixel area in square metres (used to convert masks to
hectares). Planetary Computer asset URLs are signed when the signing package is present.

All heavy libraries are imported lazily so the API process starts without GDAL and the
runtime-checkable endpoints work even where rasterio is unavailable.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .http import RetrievalError
from .stac import StacItem


@dataclass
class BandArray:
    data: Any            # numpy masked-ready float array
    pixel_area_m2: float
    nodata: float | None
    crs: str


def _sign_href(href: str) -> str:
    """Sign a Planetary Computer asset href when the planetary_computer package exists."""
    try:
        import planetary_computer  # type: ignore

        return planetary_computer.sign(href)
    except Exception:  # noqa: BLE001 - signing is optional; unsigned href still attempted
        return href


def _asset_href(item: StacItem, asset_key: str) -> str:
    asset = item.assets.get(asset_key)
    if not asset or "href" not in asset:
        raise RetrievalError(f"item {item.item_id} has no asset {asset_key!r}")
    return _sign_href(str(asset["href"]))


def read_band(item: StacItem, asset_key: str, geom_lonlat: Any) -> BandArray:
    """Read one band of a STAC item, clipped to geom_lonlat, as a float array.

    geom_lonlat is a shapely geometry in EPSG:4326. Raises RetrievalError when the asset
    cannot be read (for example no network in the review sandbox).
    """
    try:
        import numpy as np
        import rasterio
        from rasterio.mask import mask as rio_mask
        from rasterio.warp import transform_geom
    except Exception as exc:  # noqa: BLE001
        raise RetrievalError(f"raster libraries unavailable: {exc}") from exc

    from shapely.geometry import mapping

    href = _asset_href(item, asset_key)
    try:
        with rasterio.open(href) as src:
            geom_in_crs = transform_geom("EPSG:4326", src.crs, mapping(geom_lonlat))
            out_image, out_transform = rio_mask(
                src, [geom_in_crs], crop=True, filled=False
            )
            band = out_image[0].astype("float64")
            px_w = abs(out_transform.a)
            px_h = abs(out_transform.e)
            pixel_area = float(px_w * px_h)
            nodata = src.nodata
            crs = str(src.crs)
    except RetrievalError:
        raise
    except Exception as exc:  # noqa: BLE001 - normalise GDAL/HTTP errors
        raise RetrievalError(f"could not read {asset_key} of {item.item_id}: {exc}") from exc

    return BandArray(data=band, pixel_area_m2=pixel_area, nodata=nodata, crs=crs)
