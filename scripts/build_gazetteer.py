"""Build the offline US city gazetteer shipped with the project.

Run this once (developers only) when you want to regenerate
``data/us_cities.csv``:

    python scripts/build_gazetteer.py --geonames US.txt

Download ``US.zip`` from https://download.geonames.org/export/dump/ and pass the
extracted ``US.txt`` path.  The output is committed so reviewers never need to
download anything.

Columns: city, state, lat, lng, population
"""

from __future__ import annotations

import argparse
import csv
import difflib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fuel.services.geocode import (  # noqa: E402
    US_STATES,
    city_variants,
    normalize_city,
    normalize_state,
)

# Places that are not standard populated places in GeoNames but appear in the
# OPIS feed.  Coordinates are town centroids.
MANUAL_OVERRIDES: dict[tuple[str, str], tuple[float, float]] = {
    ("Baileyville", "ME"): (45.1501, -67.4117),
    ("Bronx", "NY"): (40.8448, -73.8648),
    ("Corinth", "ME"): (44.9862, -69.0106),
    ("Crescent", "PA"): (40.5598, -80.2303),
    ("Derby", "VT"): (44.9484, -72.1323),
    ("Dundee", "IL"): (42.0983, -88.2912),
    ("East Lyme", "CT"): (41.3534, -72.2315),
    ("Hot Springs National Park", "AR"): (34.5218, -93.0424),
    ("Jacumba", "CA"): (32.6170, -116.1878),
    ("Pueblo Of Acoma", "NM"): (34.8964, -107.5823),
    ("Willow Beach", "AZ"): (35.8703, -114.6597),
}


def load_geonames(path: Path) -> dict[tuple[str, str], tuple[int, float, float, str]]:
    index: dict[tuple[str, str], tuple[int, float, float, str]] = {}
    per_state: dict[str, list[tuple[str, float, float]]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 15:
                continue
            # feature class P = populated place, country US
            if cols[6] != "P" or cols[8] != "US":
                continue
            state = normalize_state(cols[10])
            if state not in US_STATES:
                continue
            try:
                population = int(cols[14] or 0)
            except ValueError:
                population = 0
            lat, lng = float(cols[4]), float(cols[5])
            name = cols[1]
            per_state.setdefault(state, []).append((name, lat, lng))
            for variant in city_variants(cols[2]) | city_variants(name):
                key = (variant, state)
                existing = index.get(key)
                if existing is None or population > existing[0]:
                    index[key] = (population, lat, lng, name)
    return index, per_state  # type: ignore[return-value]


def resolve_cities(
    csv_path: Path,
    gaz: dict[tuple[str, str], tuple[int, float, float, str]],
    per_state: dict[str, list[tuple[str, float, float]]],
) -> list[tuple[str, str, float, float, int]]:
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        pairs = {
            (row["City"].strip(), normalize_state(row["State"]))
            for row in csv.DictReader(handle)
            if normalize_state(row["State"]) in US_STATES
        }

    resolved: list[tuple[str, str, float, float, int]] = []
    unresolved: list[tuple[str, str]] = []
    for city, state in sorted(pairs):
        hit = None
        for variant in city_variants(city):
            hit = gaz.get((variant, state))
            if hit:
                break
        if hit is None:
            override = MANUAL_OVERRIDES.get((city, state))
            if override:
                resolved.append((city, state, override[0], override[1], 0))
                continue
            # Fuzzy fallback within the same state.
            state_names = {normalize_city(n): (n, la, ln) for n, la, ln in per_state.get(state, [])}
            close = difflib.get_close_matches(
                normalize_city(city), list(state_names), n=1, cutoff=0.86
            )
            if close:
                _name, lat, lng = state_names[close[0]]
                resolved.append((city, state, lat, lng, 0))
                continue
            unresolved.append((city, state))
        else:
            population, lat, lng, _name = hit
            resolved.append((city, state, lat, lng, population))

    if unresolved:
        print(f"WARNING: {len(unresolved)} city/state pairs could not be geocoded:")
        for city, state in unresolved:
            print(f"  - {city}, {state}")
    return resolved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geonames", required=True, type=Path, help="Path to GeoNames US.txt")
    parser.add_argument(
        "--stations-csv",
        type=Path,
        default=ROOT / "data" / "fuel-prices-for-be-assessment.csv",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "us_cities.csv")
    parser.add_argument("--min-pop", type=int, default=500)
    args = parser.parse_args()

    print("Parsing GeoNames ...")
    gaz, per_state = load_geonames(args.geonames)
    print(f"  indexed {len(gaz):,} name/state keys")

    print("Resolving station cities ...")
    station_cities = resolve_cities(args.stations_csv, gaz, per_state)
    print(f"  resolved {len(station_cities):,} station city/state pairs")

    # Final output: well-populated places for arbitrary start/finish lookups,
    # plus every resolved station city (even very small ones).
    rows: dict[tuple[str, str], tuple[str, float, float, int]] = {}
    for (_variant, state), (population, lat, lng, name) in gaz.items():
        if population >= args.min_pop:
            rows[(normalize_city(name), state)] = (name, lat, lng, population)
    for city, state, lat, lng, population in station_cities:
        rows.setdefault((normalize_city(city), state), (city, lat, lng, population))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["city", "state", "lat", "lng", "population"])
        for (city, state), (_name, lat, lng, population) in sorted(
            rows.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            writer.writerow([city, state, f"{lat:.6f}", f"{lng:.6f}", population])

    print(f"Wrote {len(rows):,} rows -> {args.out}")


if __name__ == "__main__":
    main()
