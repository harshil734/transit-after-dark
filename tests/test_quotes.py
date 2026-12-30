"""The README and page quote numbers by hand, so check them against the results."""
import json
import unittest

from shared import ROOT


def result(name):
    return json.loads((ROOT / "results" / f"{name}.json").read_text("utf8"))


class Quotes(unittest.TestCase):
    def setUp(self):
        self.alerts, self.labels, self.waits = result("alerts"), result("labels"), result("waits")
        self.readme = (ROOT / "README.md").read_text("utf8")
        self.page = (ROOT / "docs" / "index.html").read_text("utf8")

    def quoted(self, text, *places):
        for place in places or (self.readme, self.page):
            self.assertIn(text, place)

    def test_labels(self):
        ranked, flagged = self.labels["safest"]["ranked"], self.labels["equity"]["raw_count"]
        self.quoted(f"{ranked['property_share_of_score']['pct']:.0f}% of the score is property crime")
        self.quoted(f"{self.labels['visibility']['person']['no_location_pct']:.0f}% of crimes against people")
        self.quoted(f"wins {ranked['same_winner_alternate_weeks']['pct']:.0f}% of the time")
        self.quoted(f"{ranked['same_winner_by_chance']['pct']:.0f}% by chance", self.readme)
        self.quoted(f"{flagged['Highest Equity Priority']['pct']:.0f}% of stops in the")
        for change, one_in in ("person_only", 4), ("per_departure", 3):
            self.assertEqual(round(100 / ranked[f"winner_changes_{change}"]["pct"]), one_in)
            self.quoted(f"about 1 time in {one_in}")
        gaps = [self.labels["equity"][k]["highest_minus_lowest_points"] for k in ("raw_count", "per_departure")]
        self.quoted("from {:.0f} points to {:.0f}".format(*gaps))
        self.quoted(f"{flagged['Lowest']['pct']:.0f}% in the lowest")
        self.quoted(f"{self.labels['safest']['choices_with_different_stops']} ")

    def test_alerts(self):
        policies = self.alerts["after_dark"]["policies"]
        wireframe, serious = policies["broad, any remaining stop"], policies["serious, any remaining stop"]
        self.quoted(f"About 1 ride in {1 / wireframe['share_of_rides'][0]:.0f}", self.readme)
        self.quoted(f"About 1 ride in {1 / wireframe['share_of_rides'][0]:.0f}", self.page)
        self.quoted(f"only {wireframe['alerts_closed_as_violence_or_weapon']:.0%} of those calls", self.page)
        types = self.alerts["initial_types"]
        self.assertAlmostEqual(types["ROBBERY (INCL STRONG ARM)"]["without_location"], .5, delta=.01)
        self.quoted(f"{types['RAPE']['without_location']:.0%} of rape calls", self.page)
        self.quoted(f"raises that to {serious['alerts_closed_as_violence_or_weapon']:.0%}", self.page)

    def test_waits(self):
        dark, day = self.waits["after_dark"], self.waits["daytime"]
        self.quoted(f"{dark['by_cap']['10']['cut_5_min']['percent']}% of")
        self.quoted(f"{dark['base_wait_10_plus']['percent']}% of trips after dark", self.readme)
        long = dark["long_wait_stops"]
        way, total = long["way_around"], long["trips"]
        better = way["direct"] + way["leave_later"] + way["other_route"]
        self.quoted(f"About 1 in {total / better:.0f} of those have a better plan")
        self.quoted(f"For {way['none'] / total:.0%} I found nothing better", self.readme)
        self.quoted(f"That’s {total} trips", self.page)
        self.quoted(f"{long['still_10_plus_after']} of the {better} better ones", self.page)
        delayed = long["first_bus_late_by_minutes"]
        self.assertLess(delayed["5"]["plan_mean_wait"], delayed["5"]["base_mean_wait"])
        self.assertGreater(delayed["10"]["plan_mean_wait"], delayed["10"]["base_mean_wait"])
        self.quoted(f"no route for {100 - dark['routed']['percent']:.0f}% of", self.readme)
        doubling = self.waits["after_dark_if"]["doubling_back_allowed"]["base_wait_10_plus"]["percent"]
        self.quoted(f"from {dark['base_wait_10_plus']['percent']:.0f}% to {doubling:.0f}%", self.readme)
        virginia = long["top"][0]
        self.assertEqual(virginia["stop"], "3rd Ave & Virginia St")
        self.quoted(f"{virginia['trips'] / virginia['transfers']:.0%} of sampled transfers there are long, "
                    f"against {virginia['percent_of_transfers_elsewhere']:.0f}%", self.page)
        self.assertAlmostEqual(dark["base_wait_10_plus"]["percent"] / day["base_wait_10_plus"]["percent"], 2, delta=.2)
        self.quoted(f"{dark['risk']['helped_trips']} trips", self.page)
        late = dark["risk"]["first_bus_late_by_minutes"]
        self.assertLess(late["3"]["least_mean_wait"], late["3"]["base_mean_wait"])
        self.assertGreater(late["5"]["least_mean_wait"], late["5"]["base_mean_wait"])
        third = [s["percent_of_long_waits"] for s in dark["long_wait_stops"]["top"] if s["stop"].startswith("3rd Ave &")]
        self.assertEqual(len(third), 6)
        self.assertTrue(17 < sum(third) < 20)


if __name__ == "__main__":
    unittest.main()
