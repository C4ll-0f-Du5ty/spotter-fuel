"""Build ``data/stations.json`` from the OPIS CSV + offline gazetteer.

Usage:
    python manage.py enrich_stations

The output is committed to the repository so the API starts with no external
data dependencies.  Re-run if the source CSV or gazetteer changes.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from fuel.services.geocode import US_STATES, CityGazetteer, normalize_state


class Command(BaseCommand):
    help = "Enrich the OPIS fuel-price CSV with coordinates and write stations.json"

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--csv",
            type=Path,
            default=Path(settings.BASE_DIR) / "data" / "fuel-prices-for-be-assessment.csv",
        )
        parser.add_argument(
            "--cities",
            type=Path,
            default=Path(settings.FUEL["CITIES_PATH"]),
        )
        parser.add_argument(
            "--out",
            type=Path,
            default=Path(settings.FUEL["STATIONS_PATH"]),
        )

    def handle(self, *args, **options) -> None:
        csv_path: Path = options["csv"]
        cities_path: Path = options["cities"]
        out_path: Path = options["out"]

        gazetteer = CityGazetteer(cities_path)
        total = non_us = duplicates = unresolved = 0
        stations: dict[str, dict] = {}

        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                total += 1
                state = normalize_state(row["State"])
                if state not in US_STATES:
                    non_us += 1
                    continue
                try:
                    price = float(row["Retail Price"])
                except (TypeError, ValueError):
                    continue

                station_id = row["OPIS Truckstop ID"].strip()
                existing = stations.get(station_id)
                if existing is not None:
                    duplicates += 1
                    if price >= existing["price"]:
                        continue

                city = row["City"].strip()
                match = gazetteer.resolve(city, state)
                if match is None:
                    unresolved += 1
                    continue

                stations[station_id] = {
                    "id": station_id,
                    "name": row["Truckstop Name"].strip(),
                    "address": row["Address"].strip(),
                    "city": city,
                    "state": state,
                    "lat": round(match.lat, 6),
                    "lng": round(match.lng, 6),
                    "price": round(price, 5),
                }

        payload = sorted(stations.values(), key=lambda item: int(item["id"]))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

        self.stdout.write(
            self.style.SUCCESS(
                f"Read {total:,} rows -> {len(payload):,} US stations "
                f"({duplicates:,} duplicate IDs collapsed, {non_us:,} non-US skipped, "
                f"{unresolved:,} unresolved). Wrote {out_path}"
            )
        )
