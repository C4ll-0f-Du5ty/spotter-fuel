from __future__ import annotations

import pytest

from fuel.services.routing import RoutingError
from tests.support import TEST_STATIONS, line_route

pytestmark = pytest.mark.django_db


def test_health(api_client, temp_data):
    response = api_client.get("/health/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["stations_indexed"] == len(TEST_STATIONS)
    assert body["routing_provider"] == "osrm"
    assert body["max_range_miles"] == 500
    assert body["mpg"] == 10


def test_root_exposes_links(api_client):
    response = api_client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert "fuel_plan" in body
    assert "docs" in body
    assert "demo_map" in body


def test_demo_page_renders(api_client):
    response = api_client.get("/demo/")
    assert response.status_code == 200
    assert b"Spotter" in response.content


def test_get_plan_by_city(api_client, temp_data, provider):
    response = api_client.get(
        "/api/v1/fuel-plan/",
        {"start": "Denver, CO", "finish": "Kansas City, MO"},
    )
    assert response.status_code == 200, response.content
    body = response.json()

    assert body["origin"]["label"] == "Denver, CO"
    assert body["destination"]["label"] == "Kansas City, MO"
    assert body["route"]["distance_miles"] == pytest.approx(537.5, abs=1.0)
    assert len(body["route"]["geometry"]["coordinates"]) > 2

    assert body["summary"]["num_stops"] == 1
    stop = body["fuel_stops"][0]
    assert stop["name"] == "Cheap Stop"
    assert stop["gallons"] == pytest.approx(5.0, abs=0.05)
    assert stop["cost_usd"] == pytest.approx(15.0, abs=0.1)

    assert body["meta"]["routing_provider"] == "osrm"
    assert body["meta"]["route_api_calls"] == 1
    assert body["meta"]["cache_hit"] is False
    assert provider["calls"] == 1


def test_repeated_request_hits_cache(api_client, temp_data, provider):
    params = {"start": "Denver, CO", "finish": "Kansas City, MO"}
    first = api_client.get("/api/v1/fuel-plan/", params).json()
    second = api_client.get("/api/v1/fuel-plan/", params).json()

    assert first["meta"]["route_api_calls"] == 1
    assert second["meta"]["route_api_calls"] == 0
    assert second["meta"]["cache_hit"] is True
    assert provider["calls"] == 1  # the upstream provider was called exactly once


def test_new_york_alias_resolves_to_the_official_city(api_client, temp_data, provider):
    response = api_client.get(
        "/api/v1/fuel-plan/",
        {"start": "Denver, CO", "finish": "New York, NY"},
    )
    assert response.status_code == 200, response.content
    assert response.json()["destination"]["label"] == "New York City, NY"


def test_post_with_coordinates(api_client, temp_data, provider):
    response = api_client.post(
        "/api/v1/fuel-plan/",
        {"start_lat": 39.0, "start_lng": -100.0, "finish_lat": 39.0, "finish_lng": -90.0},
        format="json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["summary"]["num_stops"] == 1


def test_min_purchase_option(api_client, temp_data, provider):
    body = api_client.get(
        "/api/v1/fuel-plan/",
        {"start": "Denver, CO", "finish": "Kansas City, MO", "min_purchase_gallons": 0},
    ).json()
    assert body["assumptions"]["min_purchase_gallons"] == 0
    assert body["fuel_stops"][0]["gallons"] < 5.0


def test_missing_input_returns_400(api_client, temp_data):
    response = api_client.get("/api/v1/fuel-plan/")
    assert response.status_code == 400


def test_unknown_city_returns_400(api_client, temp_data):
    response = api_client.get(
        "/api/v1/fuel-plan/", {"start": "Atlantis, TX", "finish": "Denver, CO"}
    )
    assert response.status_code == 400
    assert "start" in response.json()


def test_identical_endpoints_rejected(api_client, temp_data):
    response = api_client.get(
        "/api/v1/fuel-plan/",
        {"start_lat": 39.0, "start_lng": -100.0, "finish_lat": 39.0, "finish_lng": -100.0},
    )
    assert response.status_code == 400


def test_outside_us_rejected(api_client, temp_data):
    response = api_client.get(
        "/api/v1/fuel-plan/",
        {"start_lat": 51.5, "start_lng": -0.1, "finish_lat": 39.0, "finish_lng": -90.0},
    )
    assert response.status_code == 400


def test_infeasible_route_returns_422(api_client, temp_data, provider):
    provider["route"] = line_route(lon_start=-120.0, lon_end=-70.0)
    response = api_client.get(
        "/api/v1/fuel-plan/", {"start": "Denver, CO", "finish": "Kansas City, MO"}
    )
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "infeasible_route"
    assert error["max_range_miles"] == 500
    assert error["gap_miles"] > 500


def test_routing_failure_returns_502(api_client, temp_data, provider):
    provider["error"] = RoutingError("upstream down")
    response = api_client.get(
        "/api/v1/fuel-plan/", {"start": "Denver, CO", "finish": "Kansas City, MO"}
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "routing_provider_error"


def test_openapi_schema_available(api_client):
    response = api_client.get("/api/schema/")
    assert response.status_code == 200
    assert b"openapi" in response.content.lower()
