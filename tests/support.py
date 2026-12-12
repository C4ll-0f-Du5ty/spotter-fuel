"""Shared test helpers and deterministic fixtures (no network, no real data)."""

from __future__ import annotations

import numpy as np

from fuel.services.geo import cumulative_distances_miles
from fuel.services.routing import RouteResult
from fuel.services.stations import Candidate, Station

# A straight east-west "interstate" on the 39th parallel, ~537 miles long.
# Stations are ordered west -> east; the cheapest reachable one is at -97.5.
TEST_STATIONS: list[dict] = [
    {
        "id": "1",
        "name": "Prairie Fuel",
        "address": "I-70 Exit 1",
        "city": "Hays",
        "state": "KS",
        "lat": 39.0,
        "lng": -99.0,
        "price": 3.60,
    },
    {
        "id": "2",
        "name": "Cheap Stop",
        "address": "I-70 Exit 2",
        "city": "Salina",
        "state": "KS",
        "lat": 39.0,
        "lng": -97.5,
        "price": 3.00,
    },
    {
        "id": "3",
        "name": "Midway Diesel",
        "address": "I-70 Exit 3",
        "city": "Abilene",
        "state": "KS",
        "lat": 39.0,
        "lng": -96.0,
        "price": 3.75,
    },
    {
        "id": "4",
        "name": "Flint Hills",
        "address": "I-70 Exit 4",
        "city": "Topeka",
        "state": "KS",
        "lat": 39.0,
        "lng": -94.0,
        "price": 3.10,
    },
    {
        "id": "5",
        "name": "Gateway",
        "address": "I-70 Exit 5",
        "city": "Kansas City",
        "state": "MO",
        "lat": 39.0,
        "lng": -92.0,
        "price": 3.20,
    },
]

TEST_CITIES: list[tuple[str, str, float, float, int]] = [
    ("Denver", "CO", 39.7392, -104.9903, 715000),
    ("Kansas City", "MO", 39.0997, -94.5786, 508000),
    ("Los Angeles", "CA", 34.0522, -118.2437, 3898000),
    ("New York City", "NY", 40.7128, -74.0060, 8804000),
]


def make_station(
    index: int,
    lat: float,
    lng: float,
    price: float,
    *,
    city: str = "Test",
    state: str = "KS",
) -> Station:
    return Station(
        id=str(index),
        name=f"Station {index}",
        address=f"{index} Main St",
        city=city,
        state=state,
        lat=lat,
        lng=lng,
        price=price,
    )


def line_route(
    lat: float = 39.0,
    lon_start: float = -100.0,
    lon_end: float = -90.0,
    points: int = 257,
) -> RouteResult:
    """A synthetic straight route used to stub the routing provider."""
    lons = np.linspace(lon_start, lon_end, points)
    lats = np.full(points, lat)
    distance = float(cumulative_distances_miles(lats, lons)[-1])
    coordinates = [[float(lon), float(lat)] for lon, lat in zip(lons, lats, strict=False)]
    return RouteResult(
        coordinates=coordinates,
        distance_miles=distance,
        duration_seconds=distance * 60.0,  # ~60 mph
        provider="osrm",
    )


def brute_force_cost(
    candidates: list[Candidate],
    total_distance: float,
    *,
    capacity: int = 500,
    mpg: float = 10.0,
    initial_fuel_miles: int | None = None,
    min_purchase_gallons: float = 0.0,
) -> float:
    """Independent O(N·C²) reference implementation of the refuelling problem.

    Deliberately simple so it can validate the production dynamic program.
    Returns ``float('inf')`` when the route is infeasible.
    """
    capacity = int(capacity)
    initial = capacity if initial_fuel_miles is None else int(initial_fuel_miles)
    min_miles = min(round(min_purchase_gallons * mpg), capacity)

    ordered = sorted(candidates, key=lambda candidate: candidate.along_miles)
    positions = [0] + [min(max(round(c.along_miles), 0), round(total_distance)) for c in ordered]
    positions.append(round(total_distance))
    for i in range(1, len(positions)):
        positions[i] = max(positions[i], positions[i - 1])
    prices: list[float | None] = [None] + [c.station.price for c in ordered] + [None]

    infinity = float("inf")
    dp = [infinity] * (capacity + 1)
    dp[initial] = 0.0

    for node in range(len(positions) - 1):
        distance = positions[node + 1] - positions[node]
        price = prices[node]
        nxt = [infinity] * (capacity + 1)
        for fuel in range(capacity + 1):
            base = dp[fuel]
            if base == infinity:
                continue
            if price is None:
                if fuel >= distance and base < nxt[fuel - distance]:
                    nxt[fuel - distance] = base
                continue
            # Option 1: skip the station.
            if fuel >= distance and base < nxt[fuel - distance]:
                nxt[fuel - distance] = base
            # Option 2: buy at least the minimum purchase (or any positive amount).
            for bought in range(max(min_miles, 1), capacity - fuel + 1):
                if fuel + bought >= distance:
                    cost = base + bought / mpg * price
                    if cost < nxt[fuel + bought - distance]:
                        nxt[fuel + bought - distance] = cost
        dp = nxt

    return min(dp)
