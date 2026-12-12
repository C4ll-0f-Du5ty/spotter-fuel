from __future__ import annotations

import random

import pytest

from fuel.services.optimizer import InfeasibleRouteError, optimize_refueling
from fuel.services.stations import Candidate
from tests.support import brute_force_cost, make_station


def _candidates(pairs: list[tuple[float, float]]) -> list[Candidate]:
    return [
        Candidate(station=make_station(i, 0.0, 0.0, price), along_miles=position, offset_miles=0.0)
        for i, (position, price) in enumerate(pairs)
    ]


def test_no_stop_needed_when_route_fits_in_tank():
    plan = optimize_refueling([], 300.0, capacity_miles=500, mpg=10)
    assert plan.stops == []
    assert plan.total_cost_usd == 0.0
    assert plan.final_fuel_miles == pytest.approx(200.0)


def test_buys_at_the_cheapest_reachable_station():
    candidates = _candidates([(90.0, 3.00), (40.0, 4.00)])
    plan = optimize_refueling(candidates, 150.0, capacity_miles=100, mpg=10)
    assert len(plan.stops) == 1
    assert plan.stops[0].station.along_miles == 90.0
    assert plan.stops[0].gallons == pytest.approx(5.0, abs=0.05)
    assert plan.total_cost_usd == pytest.approx(15.0, abs=0.05)


def test_min_purchase_removes_micro_stops():
    total = 510.0
    candidates = _candidates([(260.0, 2.50), (500.0, 3.00)])

    pure = optimize_refueling(candidates, total, min_purchase_gallons=0)
    assert pure.gallons_purchased == pytest.approx(1.0, abs=0.05)

    realistic = optimize_refueling(candidates, total, min_purchase_gallons=5)
    assert len(realistic.stops) == 1
    assert realistic.stops[0].gallons == pytest.approx(5.0, abs=0.05)
    assert realistic.total_cost_usd == pytest.approx(12.5, abs=0.1)


def test_infeasible_gap_raises():
    with pytest.raises(InfeasibleRouteError) as excinfo:
        optimize_refueling([], 800.0, capacity_miles=500)
    assert excinfo.value.gap_miles == pytest.approx(800.0)


def test_gap_between_stations_raises():
    candidates = _candidates([(200.0, 3.0)])
    with pytest.raises(InfeasibleRouteError) as excinfo:
        optimize_refueling(candidates, 900.0, capacity_miles=500)
    assert excinfo.value.gap_start_miles == pytest.approx(200.0)
    assert excinfo.value.gap_end_miles == pytest.approx(900.0)


def test_insufficient_initial_fuel_raises():
    candidates = _candidates([(300.0, 3.0)])
    with pytest.raises(InfeasibleRouteError):
        optimize_refueling(candidates, 600.0, capacity_miles=500, initial_fuel_miles=100)


def test_zero_distance_returns_empty_plan():
    plan = optimize_refueling([], 0.0)
    assert plan.stops == []
    assert plan.initial_fuel_miles == plan.final_fuel_miles


def test_purchase_equals_consumption_minus_initial():
    # Mass balance: purchased = consumed - initial + final.
    candidates = _candidates([(200.0, 3.0), (450.0, 3.2), (700.0, 2.9), (900.0, 3.4)])
    plan = optimize_refueling(candidates, 1000.0)
    expected = (1000.0 - plan.initial_fuel_miles + plan.final_fuel_miles) / 10.0
    assert plan.gallons_purchased == pytest.approx(expected, abs=0.05)


@pytest.mark.parametrize("min_purchase_gallons", [0.0, 1.0, 2.0])
def test_matches_independent_brute_force(min_purchase_gallons):
    """The production DP must equal an independent O(N·C²) solver exactly."""
    rng = random.Random(20241212)
    capacity = 50
    checked = 0

    for _ in range(60):
        total = rng.randint(40, 160)
        # Build a chain of stations whose gaps fit comfortably, so the route is
        # feasible by construction (infeasibility has dedicated tests).  Gaps of
        # 10-20 miles keep the tank realistic relative to the minimum purchase.
        chain = [0.0]
        while chain[-1] < total:
            remaining = total - chain[-1]
            if remaining <= 20:
                chain.append(float(total))
            else:
                chain.append(chain[-1] + rng.randint(10, 20))
        positions = chain[1:-1]
        candidates = _candidates(
            [(position, round(rng.uniform(2.5, 4.5), 3)) for position in positions]
        )

        reference = brute_force_cost(
            candidates,
            float(total),
            capacity=capacity,
            mpg=10,
            min_purchase_gallons=min_purchase_gallons,
        )
        if reference == float("inf"):
            with pytest.raises(InfeasibleRouteError):
                optimize_refueling(
                    candidates,
                    float(total),
                    capacity_miles=capacity,
                    min_purchase_gallons=min_purchase_gallons,
                )
            continue

        plan = optimize_refueling(
            candidates,
            float(total),
            capacity_miles=capacity,
            min_purchase_gallons=min_purchase_gallons,
        )
        checked += 1
        assert plan.total_cost_usd == pytest.approx(reference, abs=1e-6)
        if min_purchase_gallons:
            for stop in plan.stops:
                assert stop.gallons >= min_purchase_gallons - 1e-6

    assert checked >= 55  # all routes are feasible by construction
