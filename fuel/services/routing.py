"""Routing providers.

Design goals:
* one outbound routing call per unique trip — the provider is abstracted so the
  demo can run key-free on the public OSRM server or against OpenRouteService.
* results are cached so repeated requests never touch the upstream API.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


class RoutingError(Exception):
    """Upstream routing provider failed or returned an unusable response."""


@dataclass(frozen=True, slots=True)
class RouteResult:
    coordinates: list[list[float]]  # GeoJSON order: [lon, lat]
    distance_miles: float
    duration_seconds: float
    provider: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "coordinates": self.coordinates,
            "distance_miles": self.distance_miles,
            "duration_seconds": self.duration_seconds,
            "provider": self.provider,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RouteResult:
        return cls(
            coordinates=payload["coordinates"],
            distance_miles=float(payload["distance_miles"]),
            duration_seconds=float(payload["duration_seconds"]),
            provider=payload["provider"],
        )


class RoutingProvider:
    name = "base"

    def route(self, origin: tuple[float, float], destination: tuple[float, float]) -> RouteResult:
        raise NotImplementedError


def _client() -> httpx.Client:
    timeout = float(settings.FUEL["HTTP_TIMEOUT"])
    return httpx.Client(timeout=timeout, headers={"User-Agent": "spotter-fuel/1.0"})


class OSRMProvider(RoutingProvider):
    """Public OSRM demo server — free and key-less (ideal for a demo)."""

    name = "osrm"

    def route(self, origin: tuple[float, float], destination: tuple[float, float]) -> RouteResult:
        lat1, lon1 = origin
        lat2, lon2 = destination
        base = settings.FUEL["OSRM_BASE_URL"].rstrip("/")
        url = f"{base}/route/v1/driving/{lon1},{lat1};{lon2},{lat2}"
        params = {
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
            "alternatives": "false",
        }
        try:
            with _client() as client:
                response = client.get(url, params=params)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RoutingError(f"OSRM request failed: {exc}") from exc

        if payload.get("code") != "Ok" or not payload.get("routes"):
            raise RoutingError(f"OSRM returned no route: {payload.get('code')}")

        route = payload["routes"][0]
        geometry = route.get("geometry", {})
        coordinates = geometry.get("coordinates") or []
        if len(coordinates) < 2:
            raise RoutingError("OSRM returned an empty geometry")
        return RouteResult(
            coordinates=coordinates,
            distance_miles=float(route["distance"]) / 1609.344,
            duration_seconds=float(route["duration"]),
            provider=self.name,
        )


class OpenRouteServiceProvider(RoutingProvider):
    """OpenRouteService driving-hgv profile (free tier)."""

    name = "openrouteservice"

    def route(self, origin: tuple[float, float], destination: tuple[float, float]) -> RouteResult:
        api_key = settings.FUEL["ORS_API_KEY"]
        if not api_key:
            raise RoutingError("ORS_API_KEY is not configured")
        lat1, lon1 = origin
        lat2, lon2 = destination
        base = settings.FUEL["ORS_BASE_URL"].rstrip("/")
        url = f"{base}/v2/directions/driving-hgv/geojson"
        headers = {"Authorization": api_key, "Content-Type": "application/json"}
        body = {"coordinates": [[lon1, lat1], [lon2, lat2]]}
        try:
            with _client() as client:
                response = client.post(url, json=body, headers=headers)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise RoutingError(f"OpenRouteService request failed: {exc}") from exc

        features = payload.get("features") or []
        if not features:
            raise RoutingError("OpenRouteService returned no route")
        feature = features[0]
        coordinates = feature["geometry"]["coordinates"]
        summary = feature.get("properties", {}).get("summary", {})
        return RouteResult(
            coordinates=coordinates,
            distance_miles=float(summary.get("distance", 0.0)) / 1609.344,
            duration_seconds=float(summary.get("duration", 0.0)),
            provider=self.name,
        )


def get_provider() -> RoutingProvider:
    provider = settings.FUEL["ROUTING_PROVIDER"].lower()
    if provider == "openrouteservice" or provider == "ors":
        return OpenRouteServiceProvider()
    if provider == "osrm":
        return OSRMProvider()
    raise RoutingError(f"Unknown routing provider: {provider!r}")


def _cache_key(provider: str, origin: tuple[float, float], destination: tuple[float, float]) -> str:
    lat1, lon1 = origin
    lat2, lon2 = destination
    return f"route:v1:{provider}:{lat1:.4f}:{lon1:.4f}:{lat2:.4f}:{lon2:.4f}"


def fetch_route(
    origin: tuple[float, float],
    destination: tuple[float, float],
    *,
    refresh: bool = False,
) -> tuple[RouteResult, bool, int]:
    """Return ``(route, cache_hit, upstream_calls)``."""
    provider = get_provider()
    key = _cache_key(provider.name, origin, destination)
    if not refresh:
        cached = cache.get(key)
        if cached is not None:
            return RouteResult.from_dict(cached), True, 0

    route = provider.route(origin, destination)
    # Cache the full-resolution geometry so station matching is always exact;
    # the response layer decimates it for a compact payload.
    cache.set(key, route.to_dict(), timeout=int(settings.FUEL["ROUTE_CACHE_TTL"]))
    return route, False, 1
