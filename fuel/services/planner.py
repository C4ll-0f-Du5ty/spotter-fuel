"""Application service that builds a complete fuel plan response."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from django.conf import settings

from .geo import decimate_polyline
from .optimizer import RefuelPlan, optimize_refueling
from .routing import fetch_route
from .stations import get_station_index

RESPONSE_MAX_ROUTE_POINTS = 2500


@dataclass(frozen=True, slots=True)
class Location:
    label: str | None
    lat: float
    lng: float


def _round(value: float, digits: int = 2) -> float:
    return round(float(value), digits)


def _stop_payload(plan: RefuelPlan) -> list[dict]:
    stops = []
    for sequence, stop in enumerate(plan.stops, start=1):
        station = stop.station.station
        stops.append(
            {
                "sequence": sequence,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,
                "lat": _round(station.lat, 6),
                "lng": _round(station.lng, 6),
                "price_per_gallon": _round(station.price, 4),
                "distance_from_start_miles": _round(stop.station.along_miles, 1),
                "detour_from_route_miles": _round(stop.station.offset_miles, 2),
                "gallons": _round(stop.gallons, 2),
                "cost_usd": _round(stop.cost_usd, 2),
            }
        )
    return stops


def build_fuel_plan(
    origin: Location,
    destination: Location,
    *,
    corridor_miles: float | None = None,
    initial_fuel_miles: float | None = None,
    min_purchase_gallons: float | None = None,
    refresh: bool = False,
) -> dict:
    """Resolve a route, choose optimal fuel stops, and build the API payload."""
    started = time.perf_counter()

    capacity = float(settings.FUEL["MAX_RANGE_MILES"])
    mpg = float(settings.FUEL["MPG"])
    corridor = float(
        corridor_miles if corridor_miles is not None else settings.FUEL["CORRIDOR_MILES"]
    )
    initial_fuel = (
        capacity
        if initial_fuel_miles is None
        else max(0.0, min(float(initial_fuel_miles), capacity))
    )
    min_purchase = (
        float(min_purchase_gallons)
        if min_purchase_gallons is not None
        else float(settings.FUEL["MIN_PURCHASE_GALLONS"])
    )

    route, cache_hit, upstream_calls = fetch_route(
        (origin.lat, origin.lng),
        (destination.lat, destination.lng),
        refresh=refresh,
    )
    upstream_ms = (time.perf_counter() - started) * 1000.0
    local_started = time.perf_counter()

    route_array = np.asarray(route.coordinates, dtype=float)
    candidates = get_station_index().candidates_along_route(route_array, corridor_miles=corridor)
    plan = optimize_refueling(
        candidates,
        route.distance_miles,
        capacity_miles=capacity,
        mpg=mpg,
        initial_fuel_miles=initial_fuel,
        min_purchase_gallons=min_purchase,
    )

    gallons_consumed = route.distance_miles / mpg
    candidate_prices = [c.station.price for c in candidates]
    route_average_price = float(np.mean(candidate_prices)) if candidate_prices else 0.0
    cost_at_route_average = (
        plan.gallons_purchased * route_average_price if plan.gallons_purchased else 0.0
    )

    geometry = decimate_polyline(route.coordinates, max_points=RESPONSE_MAX_ROUTE_POINTS)
    local_ms = (time.perf_counter() - local_started) * 1000.0
    compute_ms = (time.perf_counter() - started) * 1000.0

    return {
        "origin": {
            "label": origin.label,
            "lat": _round(origin.lat, 6),
            "lng": _round(origin.lng, 6),
        },
        "destination": {
            "label": destination.label,
            "lat": _round(destination.lat, 6),
            "lng": _round(destination.lng, 6),
        },
        "route": {
            "distance_miles": _round(route.distance_miles, 1),
            "duration_minutes": _round(route.duration_seconds / 60.0, 0),
            "geometry": {"type": "LineString", "coordinates": geometry},
            "geometry_points": len(geometry),
        },
        "vehicle": {
            "max_range_miles": capacity,
            "mpg": mpg,
            "tank_gallons": _round(capacity / mpg, 2),
            "initial_fuel_miles": _round(initial_fuel, 1),
        },
        "fuel_stops": _stop_payload(plan),
        "summary": {
            "num_stops": len(plan.stops),
            "gallons_consumed": _round(gallons_consumed, 2),
            "gallons_purchased": _round(plan.gallons_purchased, 2),
            "total_fuel_cost_usd": _round(plan.total_cost_usd, 2),
            "average_price_paid_per_gallon": _round(plan.total_cost_usd / plan.gallons_purchased, 4)
            if plan.gallons_purchased
            else None,
            "route_average_price_per_gallon": _round(route_average_price, 4),
            "cost_at_route_average_price_usd": _round(cost_at_route_average, 2),
            "savings_vs_route_average_usd": _round(cost_at_route_average - plan.total_cost_usd, 2),
            "final_fuel_remaining_miles": _round(plan.final_fuel_miles, 1),
        },
        "assumptions": {
            "start_with_full_tank": initial_fuel_miles is None,
            "corridor_miles": corridor,
            "min_purchase_gallons": min_purchase,
            "fuel_stops_chosen_by": "minimum total fuel cost (exact dynamic program)",
            "prices_source": "OPIS fuel-prices-for-be-assessment.csv",
        },
        "meta": {
            "routing_provider": route.provider,
            "route_api_calls": upstream_calls,
            "cache_hit": cache_hit,
            "candidate_stations": len(candidates),
            "stations_in_index": len(get_station_index()),
            "upstream_ms": _round(upstream_ms, 1),
            "local_compute_ms": _round(local_ms, 1),
            "compute_ms": _round(compute_ms, 1),
        },
    }
