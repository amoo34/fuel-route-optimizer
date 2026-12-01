from django.test import SimpleTestCase

from routing.services.optimizer import Candidate, NoFeasiblePlan, plan_fuel_stops


def plan(stations, miles, start=None):
    return plan_fuel_stops(
        [Candidate(m, p, ref=name) for name, m, p in stations], miles, range_miles=500, mpg=10, start_range_miles=start
    )


class OptimizerTests(SimpleTestCase):
    def test_short_trip_needs_no_stops(self):
        self.assertEqual(plan([("A", 100, 3.0)], 450), [])

    def test_buys_only_what_is_needed_to_finish(self):
        stops = plan([("A", 400, 3.0)], 700)
        self.assertEqual(len(stops), 1)
        self.assertAlmostEqual(stops[0].miles_bought, 200)  # arrive with 100 mi, need 300 more
        self.assertAlmostEqual(stops[0].cost, 20 * 3.0)

    def test_skips_expensive_station_when_cheaper_one_is_reachable(self):
        stops = plan([("pricey", 300, 5.0), ("cheap", 450, 3.0)], 800)
        self.assertEqual([s.candidate.ref for s in stops], ["cheap"])
        self.assertAlmostEqual(stops[0].gallons, 30)  # 50 mi left on arrival, 350 to go

    def test_fills_up_at_cheap_station_before_expensive_stretch(self):
        stops = plan([("cheap", 100, 2.0), ("pricey", 550, 6.0)], 1000)
        self.assertEqual(stops[0].candidate.ref, "cheap")
        self.assertAlmostEqual(stops[0].miles_bought, 100)  # top up to a full tank
        # Arrive at mile 550 with 50 mi left; buy only the 400 mi still needed at the pricey one.
        self.assertAlmostEqual(stops[1].miles_bought, 400)
        self.assertAlmostEqual(sum(s.cost for s in stops), 10 * 2.0 + 40 * 6.0)

    def test_matches_brute_force_on_small_case(self):
        stations = [("a", 120, 3.4), ("b", 260, 3.1), ("c", 480, 3.9), ("d", 610, 2.9), ("e", 900, 3.5)]
        stops = plan(stations, 1300)
        best = _brute_force_cost(stations, 1300)
        self.assertAlmostEqual(sum(s.cost for s in stops), best, places=6)

    def test_stop_penalty_removes_micro_top_up(self):
        stations = [Candidate(450, 3.00, "A"), Candidate(520, 2.90, "B")]
        cheapest = plan_fuel_stops(stations, 950, range_miles=500, mpg=10)
        # Pure cheapest: 2 gal at A just to reach the cheaper B, then 43 gal at B.
        self.assertEqual([s.candidate.ref for s in cheapest], ["A", "B"])
        self.assertAlmostEqual(cheapest[0].gallons, 2)
        practical = plan_fuel_stops(stations, 950, range_miles=500, mpg=10, stop_penalty=10)
        self.assertEqual([s.candidate.ref for s in practical], ["A"])  # one fill-up: $4.30 more, 1 stop fewer

    def test_raises_when_gap_exceeds_range(self):
        with self.assertRaises(NoFeasiblePlan):
            plan([("A", 100, 3.0), ("B", 700, 3.0)], 900)


def _brute_force_cost(stations, miles, step=10):
    """Dynamic programme over (station, fuel in 10-mile units) as an independent check."""
    import math

    points = [(0, math.inf)] + [(m, p) for _, m, p in sorted(stations, key=lambda s: s[1])] + [(miles, math.inf)]
    cap = 500 // step
    cost = {(0, cap): 0.0}
    for i in range(len(points) - 1):
        nxt = {}
        for (idx, fuel), c in cost.items():
            if idx != i:
                continue
            price = points[i][1]
            for buy in range(0, cap - fuel + 1) if price != math.inf else [0]:
                f = fuel + buy
                leg = math.ceil((points[i + 1][0] - points[i][0]) / step)
                if leg > f:
                    continue
                key = (i + 1, f - leg)
                total = c + buy * step / 10 * (0 if price == math.inf else price)
                nxt[key] = min(nxt.get(key, math.inf), total)
        cost.update(nxt)
    return min(c for (idx, _), c in cost.items() if idx == len(points) - 1)
