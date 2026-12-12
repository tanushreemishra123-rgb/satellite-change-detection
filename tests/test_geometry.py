"""Geometry resolver tests (REQ_01, CONSTR_02, CONSTR_04)."""
import math

import pytest

from app.geometry import (
    GeometryError,
    build_zones,
    geodesic_area_ha,
    parse_coordinate_string,
    resolve_location,
    to_geojson,
)


def test_plain_pair_is_latitude_first():
    # The exact example from the spec: '45.0100, 10.0100' -> GeoJSON point [10.01, 45.01].
    pt = resolve_location("45.0100, 10.0100")
    assert list(to_geojson(pt)["coordinates"]) == [10.01, 45.01]


def test_dms_with_hemispheres():
    pt = parse_coordinate_string("50 0 36 N, 5 0 36 E")
    lon, lat = to_geojson(pt)["coordinates"]
    assert abs(lon - 5.01) < 1e-6 and abs(lat - 50.01) < 1e-6


def test_hemisphere_letters_decide_axis_order():
    pt = parse_coordinate_string("E10.01 N45.01")
    assert list(to_geojson(pt)["coordinates"]) == [10.01, 45.01]


def test_negative_decimal():
    pt = parse_coordinate_string("-33.9, 18.4")
    assert list(to_geojson(pt)["coordinates"]) == [18.4, -33.9]


def test_wkt_point():
    pt = resolve_location("POINT (10.01 45.01)")
    assert list(to_geojson(pt)["coordinates"]) == [10.01, 45.01]


def test_geojson_feature_polygon():
    feat = {
        "type": "Feature",
        "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [[[5, 50], [5.02, 50], [5.02, 50.02], [5, 50.02], [5, 50]]]},
    }
    geom = resolve_location(feat)
    assert geom.geom_type == "Polygon"


def test_point_buffer_is_metres_not_degrees():
    pt = resolve_location("45.01, 10.01")
    zones = build_zones(pt, 500)
    expected = math.pi * 500 * 500 / 10_000.0  # ~78.54 ha
    assert abs(geodesic_area_ha(zones.analysis_zone) - expected) < 1.0


def test_invalid_coordinates_raise():
    with pytest.raises(GeometryError):
        resolve_location("999, 999")


def test_empty_location_raises():
    with pytest.raises(GeometryError):
        resolve_location("")
