"""Cost-optimal refuelling along an ordered route.

Given fuel stations projected onto a route (each with an along-route distance and
a price) this computes the cheapest set of fuel purchases for a vehicle with a
fixed range and fuel economy.

Why a dynamic program (and not greedy)
--------------------------------------
The intuitive "drive to the next cheaper station or fill up" greedy rule is a
*very* good heuristic, but it is **not** always optimal: because fuel bought
early is consumed before fuel bought later, a myopic choice can strand the
driver with expensive fuel, or force an extra stop.  We therefore solve the
problem exactly with a dynamic program over ``(station, fuel level)``.  The
test-suite cross-checks it against an independent O(N·C²) brute-force solver.

Fuel levels are discretised to one mile of range.  That is far below the
precision of the price data (nearest $0.001/gal) and keeps the DP at
``O(stations * range)`` — a few milliseconds for a cross-country route.

A station is either skipped or you buy at least ``min_purchase_gallons`` (real
drivers do not stop for 0.4 gallons).  Set it to ``0`` for the pure cost optimum.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np

from .stations import Candidate

_EPS = 1e-9
_INFINITY = float("inf")

# Rounding station positions to whole miles can move a gap by up to half a mile.
# Gaps within this tolerance are treated as feasible so rounding never produces
# a false "unreachable" on a route that is genuinely drivable.
_GAP_TOLERANCE_MILES = 0.5


class InfeasibleRouteError(Exception):
    """Raised when the gap between reachable stations exceeds the vehicle range."""

    def __init__(self, gap_start_miles: float, gap_end_miles: float, capacity_miles: float) -> None:
        self.gap_start_miles = gap_start_miles
        self.gap_end_miles = gap_end_miles
        self.capacity_miles = capacity_miles
        self.gap_miles = gap_end_miles - gap_start_miles
        super().__init__(
            f"No fuel station within {capacity_miles:.0f} miles between "
            f"{gap_start_miles:.1f} and {gap_end_miles:.1f} miles along the route."
        )


@dataclass(frozen=True, slots=True)
class FuelStop:
    station: Candidate
    gallons: float
    cost_usd: float


@dataclass(slots=True)
class RefuelPlan:
    stops: list[FuelStop] = field(default_factory=list)
    total_cost_usd: float = 0.0
    gallons_purchased: float = 0.0
    initial_fuel_miles: float = 0.0
    final_fuel_miles: float = 0.0


def _positions(
    ordered: list[Candidate], total_distance: float, capacity: int
) -> tuple[list[int], list[float]]:
    """Return integer along-route positions plus the raw float positions.

    The float positions are used for accurate feasibility reporting; the integer
    ones index the DP.  Consecutive integer gaps are clamped to ``capacity`` only
    when rounding would otherwise create a spurious half-mile gap.
    """
    raw: list[float] = [0.0]
    for candidate in ordered:
        raw.append(min(max(candidate.along_miles, 0.0), total_distance))
    raw.append(total_distance)

    positions = [round(value) for value in raw]
    for i in range(1, len(positions)):
        if positions[i] < positions[i - 1]:
            positions[i] = positions[i - 1]
        elif positions[i] - positions[i - 1] > capacity:
            # Only reachable via rounding noise (raw gap <= capacity + 0.5).
            positions[i] = positions[i - 1] + capacity
    return positions, raw


def _assert_reachable(raw: list[float], positions: list[int], capacity: int, initial: int) -> None:
    # True gaps, reported in real miles.
    for previous, current in itertools.pairwise(raw):
        if current - previous > capacity + _GAP_TOLERANCE_MILES:
            raise InfeasibleRouteError(previous, current, float(capacity))
    # A limited initial tank may not even reach the first station.
    first_leg = positions[1] - positions[0]
    if first_leg > initial:
        raise InfeasibleRouteError(float(positions[0]), float(positions[1]), float(initial))


def optimize_refueling(
    candidates: list[Candidate],
    total_distance_miles: float,
    *,
    capacity_miles: float = 500.0,
    mpg: float = 10.0,
    initial_fuel_miles: float | None = None,
    min_purchase_gallons: float = 5.0,
) -> RefuelPlan:
    """Compute the exact minimum-fuel-cost refuelling plan.

    Args:
        candidates: stations on the route (any order; they are sorted here).
        total_distance_miles: route length in miles.
        capacity_miles: usable range on a full tank.
        mpg: miles per gallon (converts miles of range to gallons).
        initial_fuel_miles: fuel in the tank at the start in miles of range.
            Defaults to a full tank, i.e. the first tank is already paid for.
        min_purchase_gallons: a visited station is either skipped or you buy at
            least this many gallons.  ``0`` gives the pure cost optimum.
    """
    total_distance = float(total_distance_miles)
    capacity = round(max(1.0, float(capacity_miles)))
    initial = (
        capacity
        if initial_fuel_miles is None
        else round(max(0.0, min(float(initial_fuel_miles), capacity)))
    )
    min_purchase_miles = min(round(max(0.0, float(min_purchase_gallons)) * mpg), capacity)

    if total_distance <= 0:
        return RefuelPlan(initial_fuel_miles=float(initial), final_fuel_miles=float(initial))

    ordered = sorted(candidates, key=lambda candidate: candidate.along_miles)
    positions, raw = _positions(ordered, total_distance, capacity)
    _assert_reachable(raw, positions, capacity, initial)

    # Node 0 is the start, the final node is the destination; both are free
    # (no purchase) and therefore carry a ``None`` price.
    n = len(positions)
    station_prices: list[float | None] = [None]
    station_prices.extend(candidate.station.price for candidate in ordered)
    station_prices.append(None)

    miles = np.arange(capacity + 1)
    dp = np.full(capacity + 1, _INFINITY)
    dp[initial] = 0.0
    choices: list[np.ndarray] = []

    for node in range(n - 1):
        distance = positions[node + 1] - positions[node]
        price = station_prices[node]

        if price is not None:
            unit = price / mpg
            # Skipping the station (buying nothing) is always allowed.
            post = dp.copy()
            choice = np.arange(capacity + 1, dtype=np.int64)

            # Buying at least ``min_purchase_miles``: for every target fuel level
            # ``t`` we want the cheapest source ``s <= t - min_purchase_miles``.
            # ``dp[s] - s*unit`` is the value of arriving with ``s``, so a prefix
            # minimum gives the best source in O(range).
            value = dp - miles * unit
            best_value = np.full(capacity + 1, _INFINITY)
            best_arg = np.full(capacity + 1, -1, dtype=np.int64)
            running_best = _INFINITY
            running_arg = -1
            for fuel in range(capacity + 1):
                if value[fuel] < running_best:
                    running_best = value[fuel]
                    running_arg = fuel
                best_value[fuel] = running_best
                best_arg[fuel] = running_arg

            for target in range(min_purchase_miles, capacity + 1):
                source = best_arg[target - min_purchase_miles]
                if source < 0:
                    continue
                cost = best_value[target - min_purchase_miles] + target * unit
                if cost < post[target] - _EPS:
                    post[target] = cost
                    choice[target] = source
            choices.append(choice)
        else:
            post = dp
            choices.append(np.arange(capacity + 1, dtype=np.int64))

        # Drive to the next node: arriving with ``f`` miles of fuel consumes
        # ``distance`` of it.
        if distance == 0:
            dp = post
        else:
            next_dp = np.full(capacity + 1, _INFINITY)
            next_dp[: capacity + 1 - distance] = post[distance:]
            dp = next_dp

    if not np.isfinite(dp).any():
        raise InfeasibleRouteError(0.0, float(total_distance), float(capacity))

    # ``dp`` indexes the remaining range on arrival; minimise it (extra fuel is
    # worthless at the destination) and walk the choices backwards.
    final_fuel = int(np.argmin(dp))
    fuel = final_fuel
    purchases: list[tuple[int, int]] = []  # (node index, miles bought)
    for node in range(n - 2, -1, -1):
        distance = positions[node + 1] - positions[node]
        post_buy = min(fuel + distance, capacity)
        source_fuel = int(choices[node][post_buy])
        if source_fuel < 0:
            source_fuel = post_buy
        bought = post_buy - source_fuel
        if bought > 0 and station_prices[node] is not None:
            purchases.append((node, bought))
        fuel = source_fuel
    purchases.reverse()

    stops: list[FuelStop] = []
    total_cost = 0.0
    total_gallons = 0.0
    for node, bought_miles in purchases:
        candidate = ordered[node - 1]
        gallons = bought_miles / mpg
        cost = gallons * candidate.station.price
        total_cost += cost
        total_gallons += gallons
        stops.append(FuelStop(station=candidate, gallons=gallons, cost_usd=cost))

    return RefuelPlan(
        stops=stops,
        total_cost_usd=total_cost,
        gallons_purchased=total_gallons,
        initial_fuel_miles=float(initial),
        final_fuel_miles=float(final_fuel),
    )
