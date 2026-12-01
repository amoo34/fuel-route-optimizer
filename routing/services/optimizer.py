"""Cheapest refuelling plan along a fixed route.

Stations are points along the route (mile marker + price per gallon). The vehicle has a fixed
range on a full tank, starts with `start_range_miles` of fuel, and may buy any amount at any
station. We minimise

    total fuel cost  +  stop_penalty * number of stops

With stop_penalty = 0 this is the classic "gas station problem" (pure cheapest fuel). That
optimum tends to add many tiny top-ups that save cents, so a small penalty (default in
settings) keeps the plan practical. It barely changes the bill but removes most of the stops.

Algorithm: exact dynamic programme over (station, fuel in tank), fuel measured in whole miles
of range (0..500). Stations are visited in route order; at each one we either drive past or
buy fuel. The best "buy up to level g" cost is a prefix minimum, so each station is O(range)
with numpy, and a cross-country route (~500 candidate stations) solves in a few milliseconds.
"""

from dataclasses import dataclass, field

import numpy as np


class NoFeasiblePlan(Exception):
    """A stretch of the route longer than the vehicle's range has no station on it."""

    def __init__(self, gap_start_mile: float, gap_end_mile: float, range_miles: float):
        self.gap_start_mile, self.gap_end_mile = gap_start_mile, gap_end_mile
        super().__init__(
            f"No fuel station between mile {gap_start_mile:.0f} and mile {gap_end_mile:.0f} of the "
            f"route; the vehicle cannot cover that gap on a {range_miles:.0f}-mile tank."
        )


@dataclass(frozen=True)
class Candidate:
    mile: float  # distance from the start along the route
    price: float  # USD per gallon
    ref: object = field(default=None, compare=False)  # caller's payload


@dataclass(frozen=True)
class Purchase:
    candidate: Candidate
    arrival_range_miles: float  # fuel left on arrival, in miles of driving
    miles_bought: float
    gallons: float
    cost: float


def _drive(dp: np.ndarray, leg: int) -> np.ndarray:
    """Fuel levels after driving `leg` miles: level f now comes from level f + leg before."""
    out = np.full_like(dp, np.inf)
    if leg < len(dp):
        out[: len(dp) - leg] = dp[leg:]
    return out


def plan_fuel_stops(
    candidates: list[Candidate],
    route_miles: float,
    range_miles: float,
    mpg: float,
    start_range_miles: float | None = None,
    stop_penalty: float = 0.0,
) -> list[Purchase]:
    cap = int(round(range_miles))
    start_fuel = cap if start_range_miles is None else int(round(start_range_miles))
    total = int(round(route_miles))
    stations = sorted((c for c in candidates if 0 <= c.mile <= route_miles), key=lambda c: (c.mile, c.price))

    levels = np.arange(cap + 1)
    dp = np.full(cap + 1, np.inf)  # dp[f] = cheapest cost to be here with f miles of fuel
    dp[min(start_fuel, cap)] = 0.0
    position = 0
    bought_from: list[np.ndarray] = []  # per station: fuel level before buying, or -1 if not bought
    legs: list[int] = []

    for st in stations:
        mile = int(round(st.mile))
        leg = mile - position
        dp = _drive(dp, leg)
        if not np.isfinite(dp).any():
            raise NoFeasiblePlan(position, mile, range_miles)
        position = mile
        legs.append(leg)

        # Buying up to level g from level f < g costs (g - f) * price_per_mile + stop_penalty.
        price_per_mile = st.price / mpg
        shifted = dp - price_per_mile * levels
        running_min = np.minimum.accumulate(shifted)
        running_arg = np.maximum.accumulate(np.where(shifted == running_min, levels, 0))
        best_below = np.concatenate(([np.inf], running_min[:-1]))  # best f strictly below g
        arg_below = np.concatenate(([-1], running_arg[:-1]))
        buy_cost = best_below + price_per_mile * levels + stop_penalty

        take = buy_cost < dp
        bought_from.append(np.where(take, arg_below, -1))
        dp = np.where(take, buy_cost, dp)

    final_leg = total - position
    dp = _drive(dp, final_leg)
    if not np.isfinite(dp).any():
        raise NoFeasiblePlan(position, total, range_miles)

    # Walk the choices backwards from the cheapest arrival state.
    fuel_after = int(np.argmin(dp)) + final_leg
    purchases: list[Purchase] = []
    for k in range(len(stations) - 1, -1, -1):
        src = int(bought_from[k][fuel_after])
        before = fuel_after if src < 0 else src
        if src >= 0:
            miles = fuel_after - src
            gallons = miles / mpg
            st = stations[k]
            purchases.append(Purchase(st, float(src), float(miles), gallons, gallons * st.price))
        fuel_after = before + legs[k]
    purchases.reverse()
    return purchases
