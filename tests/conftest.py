from __future__ import annotations

import json

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from fuel.services.stations import get_city_gazetteer, get_station_index
from tests.support import TEST_CITIES, TEST_STATIONS, line_route


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def temp_data(tmp_path, settings):
    """Point the app at a tiny station index and gazetteer (no real data files)."""
    stations_path = tmp_path / "stations.json"
    stations_path.write_text(json.dumps(TEST_STATIONS), encoding="utf-8")

    cities_path = tmp_path / "us_cities.csv"
    lines = ["city,state,lat,lng,population"]
    lines += [f"{city},{state},{lat},{lng},{pop}" for city, state, lat, lng, pop in TEST_CITIES]
    cities_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    settings.FUEL = {
        **settings.FUEL,
        "STATIONS_PATH": stations_path,
        "CITIES_PATH": cities_path,
    }
    get_station_index.cache_clear()
    get_city_gazetteer.cache_clear()
    yield
    get_station_index.cache_clear()
    get_city_gazetteer.cache_clear()


@pytest.fixture
def provider(monkeypatch):
    """Stub the OSRM provider and expose a mutable state dict."""
    state: dict = {"calls": 0, "route": line_route(), "error": None}

    def fake_route(_self, _origin, _destination):
        state["calls"] += 1
        if state["error"] is not None:
            raise state["error"]
        return state["route"]

    monkeypatch.setattr("fuel.services.routing.OSRMProvider.route", fake_route)
    return state
