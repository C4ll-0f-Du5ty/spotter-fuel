from __future__ import annotations

import httpx
import pytest
import respx

from fuel.services.routing import (
    OpenRouteServiceProvider,
    OSRMProvider,
    RoutingError,
    fetch_route,
    get_provider,
)

OSRM_PAYLOAD = {
    "code": "Ok",
    "routes": [
        {
            "distance": 972073.5,  # metres
            "duration": 37126.5,
            "geometry": {"coordinates": [[-104.99, 39.74], [-99.0, 39.4], [-94.58, 39.1]]},
        }
    ],
}

ORS_PAYLOAD = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[-104.99, 39.74], [-94.58, 39.1]]},
            "properties": {"summary": {"distance": 972073.5, "duration": 37126.5}},
        }
    ],
}


@respx.mock
def test_osrm_success():
    respx.get(url__startswith="https://router.project-osrm.org/route/v1/driving/").mock(
        return_value=httpx.Response(200, json=OSRM_PAYLOAD)
    )
    route = OSRMProvider().route((39.74, -104.99), (39.1, -94.58))
    assert route.provider == "osrm"
    assert route.distance_miles == pytest.approx(972073.5 / 1609.344, rel=1e-6)
    assert route.duration_seconds == pytest.approx(37126.5)
    assert len(route.coordinates) == 3


@respx.mock
def test_osrm_error_code_raises():
    respx.get(url__startswith="https://router.project-osrm.org/route/v1/driving/").mock(
        return_value=httpx.Response(200, json={"code": "NoRoute", "routes": []})
    )
    with pytest.raises(RoutingError, match="no route"):
        OSRMProvider().route((39.74, -104.99), (39.1, -94.58))


@respx.mock
def test_osrm_http_error_raises():
    respx.get(url__startswith="https://router.project-osrm.org/route/v1/driving/").mock(
        return_value=httpx.Response(500, text="boom")
    )
    with pytest.raises(RoutingError):
        OSRMProvider().route((39.74, -104.99), (39.1, -94.58))


@respx.mock
def test_route_is_cached_after_first_call():
    route_mock = respx.get(
        url__startswith="https://router.project-osrm.org/route/v1/driving/"
    ).mock(return_value=httpx.Response(200, json=OSRM_PAYLOAD))

    first, hit_first, calls_first = fetch_route((39.74, -104.99), (39.1, -94.58))
    second, hit_second, calls_second = fetch_route((39.74, -104.99), (39.1, -94.58))

    assert (hit_first, calls_first) == (False, 1)
    assert (hit_second, calls_second) == (True, 0)
    assert route_mock.call_count == 1
    assert first.distance_miles == second.distance_miles


@respx.mock
def test_openrouteservice_provider(settings):
    settings.FUEL = {
        **settings.FUEL,
        "ROUTING_PROVIDER": "openrouteservice",
        "ORS_API_KEY": "test-key",
    }
    respx.post(url__startswith="https://api.openrouteservice.org/v2/directions/").mock(
        return_value=httpx.Response(200, json=ORS_PAYLOAD)
    )
    provider = get_provider()
    assert isinstance(provider, OpenRouteServiceProvider)
    route = provider.route((39.74, -104.99), (39.1, -94.58))
    assert route.provider == "openrouteservice"
    assert route.distance_miles == pytest.approx(972073.5 / 1609.344, rel=1e-6)


def test_unknown_provider_raises(settings):
    settings.FUEL = {**settings.FUEL, "ROUTING_PROVIDER": "magic"}
    with pytest.raises(RoutingError, match="Unknown routing provider"):
        get_provider()
