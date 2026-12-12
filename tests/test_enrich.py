from __future__ import annotations

import json

import pytest
from django.core.management import call_command

pytestmark = pytest.mark.django_db


def test_enrich_stations_collapses_duplicates_and_skips_non_us(tmp_path):
    csv_path = tmp_path / "fuel.csv"
    csv_path.write_text(
        "OPIS Truckstop ID,Truckstop Name,Address,City,State,Retail Price\n"
        "1,Alpha,Addr 1,Dallas,TX,3.10\n"
        "1,Alpha,Addr 1,Dallas,TX,2.95\n"  # duplicate id, cheaper -> wins
        "2,Beta,Addr 2,Calgary,AB,4.00\n"  # non-US -> skipped
        "3,Gamma,Addr 3,Austin,TX,3.50\n",
        encoding="utf-8",
    )

    cities_path = tmp_path / "cities.csv"
    cities_path.write_text(
        "city,state,lat,lng,population\n"
        "Dallas,TX,32.7767,-96.7970,1300000\n"
        "Austin,TX,30.2672,-97.7431,960000\n",
        encoding="utf-8",
    )

    out_path = tmp_path / "stations.json"
    call_command(
        "enrich_stations",
        "--csv",
        str(csv_path),
        "--cities",
        str(cities_path),
        "--out",
        str(out_path),
    )

    payload = json.loads(out_path.read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in payload}

    assert set(by_id) == {"1", "3"}
    assert by_id["1"]["price"] == pytest.approx(2.95)  # cheapest duplicate kept
    assert by_id["1"]["lat"] == pytest.approx(32.7767)
    assert by_id["3"]["state"] == "TX"
