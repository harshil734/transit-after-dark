import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

import labels
from labels import Option, agreement, distinct, find_choices, flag_top, pick_places, score, top_two, weighted_mean


class Ranking(unittest.TestCase):
    def test_agreement(self):
        self.assertEqual(agreement([3, 5], [10, 11]), 1)
        self.assertEqual(agreement([3, 5], [11, 10]), 0)
        self.assertEqual(agreement([4, 4], [1, 2]), .5)
        self.assertEqual(agreement([0, 0, 0], [0, 0, 0]), 1 / 3)

    def test_routes_with_identical_stops_are_one_option(self):
        options = [Option("1 Line", ("a", "b"), 5), Option("2 Line", ("a", "b"), 6), Option("7", ("a", "c"), 9)]
        self.assertEqual(len(distinct(options)), 2)

    def test_top_two_compares_the_lowest_scores(self):
        options = [Option("1", ("a", "b", "c"), 5), Option("2", ("x", "y"), 5), Option("3", ("a", "b", "d"), 5)]
        shared, gap = top_two(options, [90, 500, 100])
        self.assertEqual(shared, .5)
        self.assertAlmostEqual(gap, .1)

    def test_route_sets_count_once(self):
        self.assertEqual(weighted_mean([1, 1, 1, 0], ["a", "a", "a", "b"]), .5)
        self.assertEqual(weighted_mean([1, None, 0], ["a", "a", "b"]), .5)
        self.assertEqual(weighted_mean([1, 0, 0], ["a", "a", "b"], [2, 0, 1]), .5)

    def test_flag_top_keeps_ties(self):
        self.assertEqual(flag_top({"a": 9, "b": 5, "c": 5, "d": 1, "e": 0}, .4), {"a", "b", "c"})


class Scoring(unittest.TestCase):
    def test_a_crime_near_two_stops_counts_once(self):
        crimes = [{"against": kind, "week": week} for kind, week in
                  (("PROPERTY", 0), ("PERSON", 1), ("PROPERTY", 30))]
        near_stop = {"a": {0, 1}, "b": {1, 2}}
        circle = {"a": {"a"}, "b": {"b", "c"}}
        s = score(Option("7", ("a", "b"), 5), crimes, near_stop, circle, {"a": 10, "b": 15, "c": 5})
        self.assertEqual((s["all"], s["person"], s["even"], s["odd"], s["property"]), (3, 1, 2, 1, 2))
        self.assertEqual((s["earlier"], s["later"], s["boarding"]), (2, 1, 2))
        self.assertAlmostEqual(s["per_departure"], .1)

    def test_delay_drops_negative_and_unsettled_reports(self):
        start = datetime(2026, 1, 1, 12)
        def crime(day, minutes):
            at = start + timedelta(days=day)
            return {"at": at, "reported": at + timedelta(minutes=minutes), "offense_at": at.isoformat()[:16],
                    "against": "PERSON", "offense": "Robbery"}
        rows = [crime(0, 10), crime(0, 60), crime(0, 120), crime(0, -5), crime(200, 1)]
        found = labels.delays(rows)["all"]
        self.assertEqual((found["offenses"], found["negative_dropped"], found["median_hours"]), (3, 1, 1))
        self.assertEqual(found["within_30_min_pct"], 33.3)


class Choices(unittest.TestCase):
    def setUp(self):
        self.stops = {"a": {"xy": (0, 0)}, "a2": {"xy": (300, 0)}, "b": {"xy": (3000, 0)}, "c": {"xy": (1000, 0)}}
        self.places = pick_places(self.stops, ["a", "a2", "b", "c"])

    def test_places_keep_their_distance(self):
        self.assertEqual(list(self.places), ["a", "b", "c"])

    def test_direct_rides_go_one_way_and_need_regular_service(self):
        out = [[(0, 0), (10, 11), (20, 20)]]
        patterns = {("often", ("a2", "c", "b")): out * 20, ("rare", ("a", "c", "b")): out * 3,
                    ("back", ("b", "c", "a")): out * 20, ("outside", ("a", "suburb", "b")): out * 20}
        rides = labels.direct_rides(patterns, self.places, self.stops)
        self.assertEqual(rides["a", "b", "often"], Option("often", ("a2", "c", "b"), 20))
        self.assertEqual({route for a, b, route in rides if (a, b) == ("a", "b")}, {"often"})

    def test_slow_and_short_rides_are_not_choices(self):
        fast, slow, near = Option("1", ("a", "b"), 10), Option("2", ("a", "c", "b"), 21), Option("3", ("a", "b"), 20)
        rides = {("a", "b", "1"): fast, ("a", "b", "2"): slow, ("a", "b", "3"): near,
                 ("a", "c", "1"): fast, ("a", "c", "3"): near}
        self.assertEqual(find_choices(rides, self.places), {("a", "b"): [fast, near]})


class SavedResult(unittest.TestCase):
    def test_result_is_consistent(self):
        result = json.loads((ROOT / "results" / "labels.json").read_text("utf8"))
        seen, safest, equity = result["visibility"], result["safest"], result["equity"]
        self.assertEqual(seen["all"]["offenses"], sum(seen[k.lower()]["offenses"] for k in labels.CRIMES))
        self.assertEqual(sum(safest["options_per_choice"].values()), safest["choices_with_different_stops"])
        for row in list(safest["similar"].values()) + list(safest["ranked"].values()):
            self.assertTrue(0 <= row["ci95"][0] <= row["pct"] <= row["ci95"][1] <= 100)
        for name in ("raw_count", "person_count", "per_departure"):
            rows = [equity[name][q] for q in labels.QUINTILES]
            self.assertEqual(sum(r["stops"] for r in rows), equity["stops"])
            # ties at the cutoff can push it a little past a fifth
            self.assertTrue(.2 <= sum(r["flagged"] for r in rows) / equity["stops"] < .22)


if __name__ == "__main__":
    unittest.main()
