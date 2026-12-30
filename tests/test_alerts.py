import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
from alerts import Ride, alerts, estimate, find_hits  # noqa: E402

MIDNIGHT = 1_000_000
BOARDING = MIDNIGHT + 8 * 3600
RIDE = Ride(["a", "b", "c"], [8 * 3600, 8 * 3600 + 600, 8 * 3600 + 1200])


def fired(near, radius=120, window=30, **rule):
    nearby = {stop: sorted(near.get(stop, [])) for stop in RIDE.stops}
    return alerts(find_hits(RIDE, MIDNIGHT, nearby, 3600), 2, radius, window, **rule)


class AlertRule(unittest.TestCase):
    def test_window_opens_30_minutes_before_boarding(self):
        self.assertEqual(fired({"b": [(BOARDING - 1800, 50, 1), (BOARDING - 1801, 50, 2)]}), {1})

    def test_window_closes_when_the_vehicle_arrives(self):
        self.assertEqual(fired({"b": [(BOARDING + 600, 50, 1), (BOARDING + 601, 50, 2)]}), {1})

    def test_a_stop_already_passed_stays_quiet(self):
        after_boarding = (BOARDING + 60, 50, 1)
        self.assertEqual(fired({"a": [after_boarding]}), set())
        self.assertEqual(fired({"c": [after_boarding]}), {1})

    def test_radius_includes_its_edge(self):
        self.assertEqual(fired({"c": [(BOARDING, 120, 1), (BOARDING, 120.1, 2)]}), {1})

    def test_one_call_near_two_stops_counts_once(self):
        call = (BOARDING - 60, 80, 7)
        self.assertEqual(fired({"a": [call], "b": [call]}), {7})

    def test_ends_only_ignores_stops_in_between(self):
        near = {"a": [(BOARDING, 10, 1)], "b": [(BOARDING, 10, 2)], "c": [(BOARDING, 10, 3)]}
        self.assertEqual(fired(near, ends_only=True), {1, 3})


class Results(unittest.TestCase):
    def test_estimate_averages_over_silent_rides_too(self):
        mean, low, high = estimate({(0, 0): 1, (1, 3): 1}, rides=4, days=5)
        self.assertAlmostEqual(mean, 0.1)
        self.assertTrue(0 <= low < mean < high)

    def test_saved_policies_nest(self):
        saved = json.loads((ROOT / "results" / "alerts.json").read_text("utf8"))
        for period in ("daytime", "after_dark"):
            policies = saved[period]["policies"]
            for scope in ("any remaining stop", "boarding and alighting"):
                share = [policies[f"{name}, {scope}"]["share_of_rides"][0]
                         for name in ("uncurated", "broad", "broad_without_suspicious", "serious")]
                self.assertEqual(share, sorted(share, reverse=True))
            grid = saved[period]["sensitivity"]["wireframe"]
            self.assertEqual(grid["120 m, 30 min"], policies["broad, any remaining stop"]["share_of_rides"])
            self.assertLess(grid["120 m, 10 min"][0], grid["400 m, 60 min"][0])


if __name__ == "__main__":
    unittest.main()
