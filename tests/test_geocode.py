from __future__ import annotations

from pathlib import Path

import pytest

from fuel.services.geocode import (
    CityGazetteer,
    city_variants,
    normalize_city,
    normalize_state,
    parse_location,
)

REAL_GAZETTEER = Path(__file__).resolve().parents[1] / "data" / "us_cities.csv"


@pytest.fixture
def gazetteer(tmp_path):
    path = tmp_path / "cities.csv"
    path.write_text(
        "city,state,lat,lng,population\n"
        "Denver,CO,39.7392,-104.9903,715000\n"
        "De Forest,WI,43.2478,-89.3437,9500\n"
        "Calgary,AB,51.0447,-114.0719,1300000\n",
        encoding="utf-8",
    )
    return CityGazetteer(path)


def test_normalize_city_expands_prefixes():
    assert normalize_city("St. Louis") == "SAINT LOUIS"
    assert normalize_city("Ft. Worth") == "FORT WORTH"


def test_city_variants_include_compact_form():
    assert "DEFOREST" in city_variants("De Forest")


def test_resolve_is_case_insensitive(gazetteer):
    city = gazetteer.resolve("denver", "co")
    assert city is not None
    assert city.name == "Denver"
    assert city.lat == pytest.approx(39.7392)


def test_resolve_handles_spacing_variants(gazetteer):
    assert gazetteer.resolve("DeForest", "WI") is not None


def test_non_us_states_are_rejected(gazetteer):
    assert gazetteer.resolve("Calgary", "AB") is None


def test_unknown_city_returns_none(gazetteer):
    assert gazetteer.resolve("Atlantis", "TX") is None


def test_parse_location():
    assert parse_location("Denver, CO") == ("Denver", "CO")


def test_parse_location_requires_comma():
    with pytest.raises(ValueError, match="City, ST"):
        parse_location("Denver CO")


def test_normalize_state_ignores_periods_and_spaces():
    assert normalize_state("d.c.") == "DC"
    assert normalize_state(" ny ") == "NY"


@pytest.fixture(scope="module")
def real_gazetteer():
    return CityGazetteer(REAL_GAZETTEER)


@pytest.mark.parametrize(
    ("name", "state"),
    [
        ("Denver", "CO"),
        ("Kansas City", "MO"),
        ("Los Angeles", "CA"),
        ("New York", "NY"),
        ("New York City", "NY"),
        ("Chicago", "IL"),
        ("Miami", "FL"),
        ("Seattle", "WA"),
        ("San Diego", "CA"),
    ],
)
def test_real_gazetteer_resolves_demo_cities(real_gazetteer, name, state):
    assert real_gazetteer.resolve(name, state) is not None


def test_new_york_alias_returns_the_official_city(real_gazetteer):
    city = real_gazetteer.resolve("New York", "NY")
    assert city is not None
    assert city.name.upper() == "NEW YORK CITY"
    assert city.state == "NY"
