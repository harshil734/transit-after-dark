import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from shared import METERS_PER_DEGREE, SHRINK, read
from waits import CAPS, Network, clock, fastest, least_wait, leave_later

PLACES = {"O": (0, 0), "X": (3000, 0), "Y": (3000, 1000), "W": (4000, 0), "D": (6000, 0)}
EIGHT = 20 * 3600


def network(*trips, **settings):
    """Trips are (route, (stop, minutes after 20:00), ...)."""
    stops = [{"stop": key, "lat": y / METERS_PER_DEGREE, "lon": x / METERS_PER_DEGREE / SHRINK}
             for key, (x, y) in PLACES.items()]
    schedule = [{"trip": f"t{n}", "route": route, "stop": stop, "arrive": EIGHT + m * 60, "depart": EIGHT + m * 60}
                for n, (route, *calls) in enumerate(trips) for stop, m in calls]
    return Network(stops, schedule, **settings)


CITY = [("A", ("O", 5), ("X", 15)),
        ("G", ("X", 16), ("D", 26)),  # one minute is too tight to board
        ("B", ("X", 27), ("D", 37)), ("B", ("X", 57), ("D", 67)),
        ("C", ("O", 12), ("Y", 25)),
        ("E", ("Y", 28), ("D", 45)), ("E", ("Y", 88), ("D", 105)),
        ("F", ("O", 20), ("D", 50))]


class Planner(unittest.TestCase):
    def setUp(self):
        self.net = network(*CITY)
        self.options = self.net.options("O", "D", EIGHT)

    def test_fastest_waits_twelve_minutes(self):
        base = fastest(self.options)
        self.assertEqual((base.wait, base.walk, base.arrive - EIGHT), (12 * 60, 0, 37 * 60))

    def test_arrival_cap(self):
        waits = [least_wait(self.options, cap).wait // 60 for cap in CAPS]
        self.assertEqual(waits, [12, 12, 3, 0])  # the direct ride is 13 minutes later
        self.assertEqual(least_wait(self.options, 10, floor=300), fastest(self.options))

    def test_missed_connection(self):
        base, least = fastest(self.options), least_wait(self.options, 10)
        self.assertEqual(self.net.if_missed(base, "D"), (30 * 60, EIGHT + 67 * 60))
        self.assertEqual(self.net.if_missed(least, "D"), (60 * 60, EIGHT + 105 * 60))
        self.assertEqual([self.net.if_late(o, "D", 300) // 60 for o in (base, least)], [7, 58])

    def test_stranded_after_the_last_bus(self):
        net = network(CITY[0], CITY[2])
        self.assertIsNone(net.if_missed(fastest(net.options("O", "D", EIGHT)), "D"))

    def test_leaves_later_when_arrival_ties(self):
        net = network(*CITY[:3], ("A", ("O", 13), ("X", 23)))
        self.assertEqual(fastest(net.options("O", "D", EIGHT)).wait, 4 * 60)

    def test_leave_later_keeps_the_arrival_and_a_safe_connection(self):
        late = ("A", ("O", 35), ("X", 45)), ("B", ("X", 55), ("D", 65))
        early = ("A", ("O", 5), ("X", 15)), ("H", ("X", 47), ("D", 66))
        plan = lambda net: leave_later(net, ("O", "D", EIGHT), fastest(net.options("O", "D", EIGHT)))
        self.assertEqual(plan(network(*early, *late)).wait, 10 * 60)
        self.assertIsNone(plan(network(*early, late[0], ("B", ("X", 48), ("D", 65)))))  # 3 minutes to connect
        self.assertIsNone(plan(network(*early, late[0], ("B", ("X", 55), ("D", 67)))))  # arrives later

    def test_departure_window(self):
        self.assertEqual(network(("A", ("O", 31), ("D", 50))).options("O", "D", EIGHT), [])


class FakeChoices(unittest.TestCase):
    def test_riding_past_and_coming_back(self):
        trips = ("A", ("O", 0), ("X", 10), ("W", 14)), ("B", ("W", 17), ("X", 21), ("D", 31))
        self.assertEqual(fastest(network(*trips).options("O", "D", EIGHT)).wait, 11 * 60)
        self.assertEqual(fastest(network(*trips, same_place=-1).options("O", "D", EIGHT)).wait, 3 * 60)

    def test_same_route_is_not_a_transfer(self):
        self.assertEqual(network(("A", ("O", 0), ("X", 10)), ("A", ("X", 15), ("D", 25))).options("O", "D", EIGHT), [])

    def test_bus_that_changes_route_number_is_one_ride(self):
        trips = ("5", ("O", 0), ("X", 10)), ("21", ("X", 10), ("D", 20))
        self.assertIsNone(fastest(network(*trips).options("O", "D", EIGHT)).second)
        self.assertEqual(network(*trips, join=False).options("O", "D", EIGHT), [])


class SavedResult(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = json.loads((ROOT / "results" / "waits.json").read_text("utf8"))

    def test_looser_caps_never_help_less(self):
        for period in ("after_dark", "daytime"):
            shares = [self.result[period]["by_cap"][str(cap)]["cut_5_min"]["percent"] for cap in CAPS]
            self.assertEqual(shares, sorted(shares))

    def test_example_legs_are_in_the_schedule(self):
        rows = {}
        for r in read("schedule"):
            rows.setdefault((r["trip"], r["stop"]), []).append(r)
        for example in self.result["examples"]:
            plans = [example[k] for k in ("fastest", "least_wait", "leave_later") if example[k]]
            for leg in (leg for plan in plans for leg in plan["legs"]):
                for end, column in (("board", "depart"), ("alight", "arrive")):
                    calls = [r for trip in leg["trip"].split("+") for r in rows.get((trip, leg[end]["stop"]), [])]
                    self.assertIn(leg[end]["time"], [clock(int(r[column])) for r in calls])
                    self.assertTrue({r["route"] for r in calls} & set(leg["route"].split(" then ")))


if __name__ == "__main__":
    unittest.main()
