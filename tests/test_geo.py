from __future__ import annotations

import numpy as np
import pytest

from fuel.services.geo import (
    cumulative_distances_miles,
    decimate_polyline,
    haversine_miles,
    project_points_to_polyline,
)


def test_haversine_zero_distance():
    assert haversine_miles(39.7, -104.9, 39.7, -104.9) == pytest.approx(0.0, abs=1e-9)


def test_haversine_one_degree_latitude():
    # One degree of latitude is ~69.09 miles everywhere.
    assert haversine_miles(0.0, 0.0, 1.0, 0.0) == pytest.approx(69.09, abs=0.1)


def test_cumulative_distances_are_monotonic():
    lats = np.array([39.0, 39.0, 39.0])
    lons = np.array([-100.0, -99.0, -98.0])
    cumulative = cumulative_distances_miles(lats, lons)
    assert cumulative[0] == 0.0
    assert np.all(np.diff(cumulative) > 0)
    assert cumulative[-1] == pytest.approx(2 * 53.75, abs=0.5)


def test_projection_along_and_offset():
    route = np.array([[-100.0, 39.0], [-90.0, 39.0]])
    points = np.array([[39.0, -95.0], [39.1, -95.0]])
    along, offset = project_points_to_polyline(route, points)

    assert along[0] == pytest.approx(5 * 53.75, abs=0.5)
    assert offset[0] == pytest.approx(0.0, abs=0.05)
    # 0.1 degrees north of the route is ~6.9 miles.
    assert offset[1] == pytest.approx(6.9, abs=0.3)


def test_projection_of_empty_points():
    route = np.array([[-100.0, 39.0], [-90.0, 39.0]])
    along, offset = project_points_to_polyline(route, np.empty((0, 2)))
    assert along.size == 0
    assert offset.size == 0


def test_decimate_preserves_endpoints_and_count():
    coords = [[float(i), float(i)] for i in range(100)]
    reduced = decimate_polyline(coords, max_points=10)
    assert len(reduced) == 10
    assert reduced[0] == coords[0]
    assert reduced[-1] == coords[-1]


def test_decimate_noop_when_small():
    coords = [[0.0, 0.0], [1.0, 1.0]]
    assert decimate_polyline(coords, max_points=10) is coords
