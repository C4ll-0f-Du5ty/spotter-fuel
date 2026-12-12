"""Offline US city gazetteer utilities.

The assessment CSV contains **no coordinates** — only city / state.  To place a
truck stop on a route we therefore need a name -> coordinate lookup.  Rather than
calling a geocoding web service for every request (slow, rate-limited, extra API
calls), we ship a compact US gazetteer (built once from GeoNames) and resolve
names in-process.

Keeping this dependency-free (stdlib only) means it can be imported by the
stand-alone data-preparation scripts without booting Django.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

# US states + DC.  Used to reject the Canadian provinces present in the CSV.
US_STATES: frozenset[str] = frozenset(
    [
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "DC",
    ]
)

_PREFIX = {
    "ST": "SAINT",
    "STE": "SAINTE",
    "MT": "MOUNT",
    "FT": "FORT",
    "N": "NORTH",
    "S": "SOUTH",
    "E": "EAST",
    "W": "WEST",
}

# Everyday names that differ from the gazetteer's official entry.  Keyed by
# (normalised city, state) so an alias can never leak into another state.
_CITY_ALIASES: dict[tuple[str, str], str] = {
    ("NEW YORK", "NY"): "NEW YORK CITY",
    ("NYC", "NY"): "NEW YORK CITY",
}


def normalize_city(name: str) -> str:
    """Normalise a place name so ``De Forest`` == ``DeForest`` etc."""
    text = (name or "").upper().strip()
    text = text.replace(".", " ").replace("&", " AND ").replace("-", " ")
    text = text.replace("'", "")
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    parts = text.split()
    if parts and parts[0] in _PREFIX:
        parts[0] = _PREFIX[parts[0]]
    return " ".join(parts)


def city_variants(name: str) -> set[str]:
    """Return the normalised name plus a whitespace-stripped variant."""
    normalised = normalize_city(name)
    return {normalised, normalised.replace(" ", "")}


def normalize_state(state: str) -> str:
    return re.sub(r"[^A-Z]", "", (state or "").upper())


@dataclass(frozen=True, slots=True)
class City:
    name: str
    state: str
    lat: float
    lng: float
    population: int = 0


class CityGazetteer:
    """In-memory ``(city, state) -> coordinates`` lookup backed by a CSV file."""

    def __init__(self, path: str | Path) -> None:
        self._index: dict[tuple[str, str], City] = {}
        with Path(path).open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                state = normalize_state(row["state"])
                if state not in US_STATES:
                    continue
                city = City(
                    name=row["city"],
                    state=state,
                    lat=float(row["lat"]),
                    lng=float(row["lng"]),
                    population=int(float(row.get("population") or 0)),
                )
                for variant in city_variants(city.name):
                    key = (variant, state)
                    existing = self._index.get(key)
                    if existing is None or city.population > existing.population:
                        self._index[key] = city

    def __len__(self) -> int:
        return len({(c.name, c.state) for c in self._index.values()})

    def resolve(self, city: str, state: str) -> City | None:
        state = normalize_state(state)
        if state not in US_STATES:
            return None
        normalised = normalize_city(city)
        alias = _CITY_ALIASES.get((normalised, state))
        for variant in city_variants(alias or city):
            match = self._index.get((variant, state))
            if match is not None:
                return match
        return None


def parse_location(text: str) -> tuple[str, str]:
    """Split ``"Denver, CO"`` into ``("Denver", "CO")``."""
    if "," not in text:
        raise ValueError(f"Location {text!r} must be in 'City, ST' format (e.g. 'Denver, CO').")
    city, state = text.rsplit(",", 1)
    city, state = city.strip(), state.strip()
    if not city or not state:
        raise ValueError(f"Could not parse location {text!r}.")
    return city, state
