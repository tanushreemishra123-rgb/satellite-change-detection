import numpy as np
from rasterio.transform import from_origin

from app.indicators import compute
from app.retrieval.raster import BandArray


def test_optical_bands_are_aligned_before_index_math(monkeypatch):
    """A 10 m green band and 20 m SWIR/SCL grid must share one output shape."""
    ten_m = from_origin(0, 4, 1, 1)
    twenty_m = from_origin(0, 4, 2, 2)
    values = {
        "B03": BandArray(np.full((4, 4), 0.6), 1.0, None, "EPSG:3857", ten_m),
        "B11": BandArray(np.full((2, 2), 0.2), 4.0, None, "EPSG:3857", twenty_m),
        "SCL": BandArray(np.full((2, 2), 4), 4.0, None, "EPSG:3857", twenty_m),
    }

    monkeypatch.setattr(compute, "read_band", lambda _item, asset, _geom: values[asset])
    arrays, pixel_area, valid = compute._read_s2_bands(None, None, ("green", "swir1", "scl"))

    assert arrays["green"].shape == (4, 4)
    assert arrays["swir1"].shape == (4, 4)
    assert valid.shape == (4, 4)
    assert pixel_area == 1.0
    assert np.isfinite(compute.spectral.mndwi(arrays["green"], arrays["swir1"])).all()
