"""In-memory fuel-station index.

Loading ~6.7k stations as NumPy arrays keeps lookups off the database and makes
route matching essentially free.  The index is built once per process (lru_cache).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .geo import project_points_to_polyline


@dataclass(frozen=True, slots=True)
class Station:
    id: str
    name: str
    address: str
    city: str
    state: str
    lat: float
    lng: float
    price: float


@dataclass(frozen=True, slots=True)
class Candidate:
    """A station mapped onto the route."""

    station: Station
    along_miles: float
    offset_miles: float


class StationIndex:
    def __init__(self, stations: list[Station]) -> None:
        self.stations = stations
        self._lats = np.array([s.lat for s in stations], dtype=float)
        self._lngs = np.array([s.lng for s in stations], dtype=float)
        self._prices = np.array([s.price for s in stations], dtype=float)

    @classmethod
    def from_json(cls, path: str | Path) -> StationIndex:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        stations = [
            Station(
                id=str(row["id"]),
                name=row["name"],
                address=row.get("address", ""),
                city=row["city"],
                state=row["state"],
                lat=float(row["lat"]),
                lng=float(row["lng"]),
                price=float(row["price"]),
            )
            for row in payload
        ]
        return cls(stations)

    def __len__(self) -> int:
        return len(self.stations)

    def candidates_along_route(
        self,
        route_lonlat: np.ndarray,
        *,
        corridor_miles: float,
        merge_miles: float = 0.25,
    ) -> list[Candidate]:
        """Return stations within ``corridor_miles`` of the route, sorted by
        along-route distance.

        Stations from the same town share a centroid, so near-duplicates within
        ``merge_miles`` are collapsed to the cheapest one.  That keeps the
        optimiser fast without changing the optimal choice.
        """
        if len(self.stations) == 0:
            return []

        # Cheap bounding-box prefilter before the NumPy projection.
        route = np.asarray(route_lonlat, dtype=float)
        pad_lat = corridor_miles / 69.0 + 0.05
        pad_lng = (
            corridor_miles / (69.0 * max(np.cos(np.radians(np.mean(route[:, 1]))), 0.1)) + 0.05
        )
        lat_min, lat_max = route[:, 1].min() - pad_lat, route[:, 1].max() + pad_lat
        lng_min, lng_max = route[:, 0].min() - pad_lng, route[:, 0].max() + pad_lng
        mask = (
            (self._lats >= lat_min)
            & (self._lats <= lat_max)
            & (self._lngs >= lng_min)
            & (self._lngs <= lng_max)
        )
        if not mask.any():
            return []

        subset_idx = np.nonzero(mask)[0]
        points = np.column_stack([self._lats[subset_idx], self._lngs[subset_idx]])
        along, offset = project_points_to_polyline(route, points)

        inside = offset <= corridor_miles
        if not inside.any():
            return []
        subset_idx = subset_idx[inside]
        along = along[inside]
        offset = offset[inside]

        order = np.argsort(along, kind="stable")
        subset_idx = subset_idx[order]
        along = along[order]
        offset = offset[order]

        candidates: list[Candidate] = []
        cheapest_price = np.inf
        cheapest: Candidate | None = None
        group_start = -np.inf
        for station_idx, s, o in zip(subset_idx, along, offset, strict=False):
            station = self.stations[int(station_idx)]
            candidate = Candidate(station=station, along_miles=float(s), offset_miles=float(o))
            if s - group_start > merge_miles:
                if cheapest is not None:
                    candidates.append(cheapest)
                group_start = s
                cheapest_price = np.inf
                cheapest = None
            if station.price < cheapest_price:
                cheapest_price = station.price
                cheapest = candidate
        if cheapest is not None:
            candidates.append(cheapest)
        return candidates


@lru_cache(maxsize=1)
def get_station_index() -> StationIndex:
    from django.conf import settings

    return StationIndex.from_json(settings.FUEL["STATIONS_PATH"])


@lru_cache(maxsize=1)
def get_city_gazetteer():
    from django.conf import settings

    from .geocode import CityGazetteer

    return CityGazetteer(settings.FUEL["CITIES_PATH"])
