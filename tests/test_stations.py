from __future__ import annotations

import json

import numpy as np
import pytest

from fuel.services.stations import StationIndex
from tests.support import make_station

# A straight route on the 39th parallel from -100 to -90.
ROUTE = np.array([[-100.0, 39.0], [-95.0, 39.0], [-90.0, 39.0]])


def test_candidates_are_projected_and_sorted():
    index = StationIndex(
        [
            make_station(1, 39.0, -94.0, 3.4),
            make_station(2, 39.0, -97.0, 3.1),
        ]
    )
    candidates = index.candidates_along_route(ROUTE, corridor_miles=5)
    assert [c.station.id for c in candidates] == ["2", "1"]
    assert candidates[0].along_miles < candidates[1].along_miles
    assert all(c.offset_miles < 0.1 for c in candidates)


def test_stations_outside_corridor_are_excluded():
    index = StationIndex(
        [
            make_station(1, 39.0, -95.0, 3.0),
            make_station(2, 41.0, -95.0, 2.0),  # ~138 miles north
        ]
    )
    candidates = index.candidates_along_route(ROUTE, corridor_miles=5)
    assert [c.station.id for c in candidates] == ["1"]


def test_cheapest_station_wins_within_merge_distance():
    index = StationIndex(
        [
            make_station(1, 39.0, -95.0, 3.50),
            make_station(2, 39.0, -95.001, 3.20),  # ~0.05 miles apart -> merged
        ]
    )
    candidates = index.candidates_along_route(ROUTE, corridor_miles=5)
    assert len(candidates) == 1
    assert candidates[0].station.price == pytest.approx(3.20)


def test_bounding_box_prefilter_returns_nothing_for_far_route():
    index = StationIndex([make_station(1, 39.0, -95.0, 3.0)])
    far_route = np.array([[-120.0, 25.0], [-119.0, 25.0]])
    assert index.candidates_along_route(far_route, corridor_miles=5) == []


def test_load_from_json(tmp_path):
    payload = [
        {
            "id": "7",
            "name": "Test Stop",
            "address": "I-70",
            "city": "Hays",
            "state": "KS",
            "lat": 39.0,
            "lng": -99.0,
            "price": 3.25,
        }
    ]
    path = tmp_path / "stations.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    index = StationIndex.from_json(path)
    assert len(index) == 1
    station = index.stations[0]
    assert station.id == "7"
    assert station.name == "Test Stop"
    assert station.price == pytest.approx(3.25)
