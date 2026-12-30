"""After dark, how often could a trip planner offer much less waiting at the transfer stop?

Plans sampled Seattle trips on one weekday timetable, with zero or one transfer. Waiting at the
first stop is left out: with known times a rider can leave later, which nobody can do mid-trip.
"""
import random
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from statistics import mean, median, quantiles
from typing import NamedTuple

from shared import Nearby, read, save, xy

WALK_SPEED, DETOUR = 1.2, 1.3  # meters per second; street distance over straight-line distance
END_WALK, TRANSFER_WALK = 400, 200  # straight-line meters
SAME_PLACE = 100  # a second bus this close to a stop the first bus already served has doubled back
BUFFER, WINDOW, LATER_WINDOW, HORIZON = 120, 30 * 60, 60 * 60, 3 * 3600
CAPS, CAP = (0, 5, 10, 15), 10  # extra minutes of arrival time; CAP is the proposed feature
WORTH_IT = 5 * 60
LATE = (0, 3, 5, 10)  # minutes the first bus runs late, with everything else on time
LONG = 60 * 60  # in averages, waits over an hour or with no later bus count as an hour
PAIRS, SEED, RESAMPLES = 4000, 2027, 1000

# Hand-picked from the sampled trips for the prototype: note, origin, destination, query time.
EXAMPLES = [
    ("Leave later", "43095", "24330", 81240),
    ("Direct bus", "1540", "12140", 82200),
    ("Tight connection", "37353", "28425", 73020),
    ("No better route found", "41988", "14960", 80220),
]


class Vehicle(NamedTuple):
    trip: str
    routes: list  # route shown when leaving each stop
    stops: list
    arrive: list
    depart: list


class Option(NamedTuple):
    arrive: int
    leave: int
    wait: int  # standing at the transfer stop, after any walk there
    walk: int  # walking between the two transfer stops
    first: tuple  # vehicle, board position, alight position
    second: tuple | None


def join_continuations(trips):
    """Metro often runs one bus as the 5 and then the 21, and riders may stay on.

    The snapshot has no block ids, so a trip that starts at the same stop in the same second
    another route's trip ends there is taken to be the same bus. Against the raw feed's block ids,
    86% of these joins are right, and using the real blocks moves the headline from 4.4% to 4.5%.
    """
    starts = defaultdict(list)
    for key, calls in trips.items():
        starts[calls[0]["stop"], calls[0]["depart"]].append(key)
    following = {}
    for key, calls in trips.items():
        ready = starts[calls[-1]["stop"], calls[-1]["arrive"]]
        match = next((k for k in ready if trips[k][0]["route"] != calls[0]["route"]), None)
        if match:
            ready.remove(match)
            following[key] = match
    vehicles = []
    for key in trips.keys() - set(following.values()):
        name, calls = key, list(trips[key])
        while key := following.get(key):
            name += "+" + key
            calls[-1:] = [{**trips[key][0], "arrive": calls[-1]["arrive"]}] + trips[key][1:]
        vehicles.append(Vehicle(name, *([c[k] for c in calls] for k in ("route", "stop", "arrive", "depart"))))
    return sorted(vehicles)


class Network:
    def __init__(self, stops, schedule, join=True, same_place=SAME_PLACE):
        self.same_place = same_place
        self.stops = {s["stop"]: s for s in stops}
        self.points = {key: xy(s["lat"], s["lon"]) for key, s in self.stops.items()}
        self.index, self.cache = Nearby(self.points.items()), {}
        trips = defaultdict(list)
        for r in schedule:
            trips[r["trip"]].append({**r, "arrive": int(r["arrive"]), "depart": int(r["depart"])})
        self.vehicles = join_continuations(trips) if join else [
            Vehicle(k, *([c[f] for c in calls] for f in ("route", "stop", "arrive", "depart"))) for k, calls in trips.items()]
        self.calls = defaultdict(list)
        for v, vehicle in enumerate(self.vehicles):
            for i, stop in enumerate(vehicle.stops):
                self.calls[stop].append((vehicle.depart[i], v, i))
        for calls in self.calls.values():
            calls.sort()

    def near(self, stop, radius):
        if (stop, radius) not in self.cache:
            self.cache[stop, radius] = [(key, round(d * DETOUR / WALK_SPEED), d)
                                        for key, d in self.index.within(self.points[stop], radius)]
        return self.cache[stop, radius]

    def departures(self, stop, start, end):
        calls = self.calls[stop]
        return calls[bisect_left(calls, (start,)):bisect_right(calls, (end + 1,))]

    def boardings(self, origin, query, window):
        """Latest time to leave for each vehicle: those inside the departure window, and those after it."""
        now, later = {}, {}
        for stop, walk, _ in self.near(origin, END_WALK):
            for depart, v, i in self.departures(stop, query + walk, query + HORIZON):
                leave = depart - walk
                group = now if leave <= query + window else later
                if v not in group or leave > group[v][0]:
                    group[v] = leave, i
        return now, later

    def arrivals(self, destination, start, end):
        best = {}
        for stop, walk, _ in self.near(destination, END_WALK):
            for _, v, i in self.departures(stop, start, end):
                arrive = self.vehicles[v].arrive[i] + walk
                if v not in best or arrive < best[v][0]:
                    best[v] = arrive, i
        return best

    def options(self, origin, destination, query, window=WINDOW):
        """Every useful pair of vehicles, up to the largest cap after the first arrival."""
        now, later = self.boardings(origin, query, window)
        reach = defaultdict(list)
        for v, (_, board) in now.items():
            vehicle = self.vehicles[v]
            for i in range(board, len(vehicle.stops)):
                for stop, walk, distance in self.near(vehicle.stops[i], TRANSFER_WALK):
                    reach[stop].append((v, i, vehicle.arrive[i] + walk, walk, distance <= self.same_place))
        found = []
        ends = self.arrivals(destination, query, query + HORIZON)
        for v, (arrive, end) in sorted(ends.items(), key=lambda item: item[1]):
            if found and arrive > found[0].arrive + CAPS[-1] * 60:
                break
            if v in now and now[v][1] < end:
                found.append(Option(arrive, now[v][0], 0, 0, (v, now[v][1], end), None))
            elif v not in later or later[v][1] >= end:  # else: riding elsewhere to meet a bus that comes here anyway
                for first, (_, walk, i, j) in self.transfers(reach, now, v, end).items():
                    wait = self.vehicles[v].depart[j] - self.vehicles[first].arrive[i] - walk
                    found.append(Option(arrive, now[first][0], wait, walk, (first, now[first][1], i), (v, j, end)))
        return found

    def transfers(self, reach, now, v, end):
        """One transfer point per first vehicle: the least time between getting off and boarding.

        Points where the second bus later returns to a stop the first bus already served are skipped,
        otherwise riding past and coming back would look like a shorter wait.
        """
        vehicle, best, passed = self.vehicles[v], {}, {}
        for j in range(end - 1, -1, -1):
            here = reach.get(vehicle.stops[j], ())
            for first, i, ready, walk, _ in here:
                if (first != v and i > now[first][1] and ready + BUFFER <= vehicle.depart[j]
                        and i <= passed.get(first, i) and self.vehicles[first].routes[i - 1] != vehicle.routes[j]):
                    point = vehicle.depart[j] - ready + walk, walk, i, j
                    best[first] = min(best.get(first, point), point)
            for first, i, _, _, close in here:
                if close:
                    passed[first] = min(passed.get(first, i), i)
        return best

    def next_ride(self, stop, destination, after, missed):
        """Wait for the next direct ride from this stop or one beside it, and its arrival."""
        ends = self.arrivals(destination, after, 2 * 86400)
        rides = [(depart - walk - after, ends[v][0])
                 for near, walk, _ in self.near(stop, TRANSFER_WALK)
                 for depart, v, i in self.departures(near, after + walk, 2 * 86400)
                 if v != missed and v in ends and ends[v][1] > i]
        return min(rides, default=None)

    def if_late(self, option, destination, late):
        """Transfer wait when the first bus runs late and everything else is on time. None if stranded."""
        if not option.second:
            return 0
        v, j, _ = option.second
        at, depart = self.vehicles[v].depart[j] - option.wait + late, self.vehicles[v].depart[j]
        if at <= depart:
            return depart - at
        ride = self.next_ride(self.vehicles[v].stops[j], destination, at, v)
        return ride and ride[0]

    def if_missed(self, option, destination):
        v, j, _ = option.second
        return self.next_ride(self.vehicles[v].stops[j], destination, self.vehicles[v].depart[j], v)


def fastest(options):
    return min(options, key=lambda o: (o.arrive, -o.leave, o.wait))


def least_wait(options, cap, floor=0):
    """Least waiting among options at most cap minutes later. A floor rejects tighter connections."""
    base = fastest(options)
    allowed = [o for o in options if o.arrive <= base.arrive + cap * 60 and (o is base or not o.second or o.wait >= floor)]
    return min(allowed, key=lambda o: (o.wait, o.arrive, -o.leave))


def leave_later(network, trip, base):
    """Leaving up to an hour after the query for the same arrival, without making the connection tight."""
    plans = [o for o in network.options(*trip, window=LATER_WINDOW)
             if o.leave > base.leave and o.arrive <= base.arrive and base.wait - o.wait >= WORTH_IT
             and (not o.second or o.wait >= WORTH_IT)]
    return min(plans, key=lambda o: (o.wait, -o.leave), default=None)


def sample_pairs(network, count, rng):
    """No ridership data here, so busier stops (more scheduled departures) stand in for more riders."""
    seattle = [s for s in network.stops.values() if s["equity_quintile"]]
    weights = [int(s["weekday_departures"]) for s in seattle]
    pairs = []
    while len(pairs) < count:
        a, b = (s["stop"] for s in rng.choices(seattle, weights, k=2))
        (ax, ay), (bx, by) = network.points[a], network.points[b]
        if 2000 <= ((ax - bx) ** 2 + (ay - by) ** 2) ** .5 <= 12000:
            pairs.append((a, b))
    return pairs


def study(network, trip):
    origin, destination, query = trip
    options = network.options(*trip)
    if not options:
        return {"trip": trip}
    base = fastest(options)
    row = {"trip": trip, "base": base, "early": min(options, key=lambda o: (o.arrive, o.leave)), "least": {cap: least_wait(options, cap) for cap in CAPS},
           "careful": least_wait(options, CAP, WORTH_IT)}
    least = row["least"][CAP]
    if base.wait >= 600:
        row["later"] = leave_later(network, trip, base)
    if base.wait - least.wait >= WORTH_IT:
        row["late"] = {m: (network.if_late(base, destination, m * 60), network.if_late(least, destination, m * 60))
                       for m in LATE}
        row["missed"] = network.if_missed(base, destination), least.second and network.if_missed(least, destination)
    return row


def interval(rows, stat):
    rng = random.Random(SEED)
    draws = sorted(stat(rng.choices(rows, k=len(rows))) for _ in range(RESAMPLES))
    return [round(draws[int(q * RESAMPLES)], 1) for q in (.025, .975)]


def percent(flags):
    return round(100 * sum(flags) / len(flags), 1)


def share(flags):
    return {"percent": percent(flags), "ci95": interval(flags, percent)}


def minutes(values):
    return round(median(values) / 60, 1)


def typical(gains):
    """Median over helped trips, resampling all trips."""
    def middle(rows):
        return median([g for g in rows if g is not None] or [0]) / 60
    return {"median": round(middle(gains), 1), "ci95": interval(gains, middle)}


def helped(row, cap=CAP):
    return "base" in row and row["base"].wait - row["least"][cap].wait >= WORTH_IT


def by_cap(rows, cap):
    flags = [helped(r, cap) for r in rows]
    return {"cut_5_min": share(flags),
            "minutes_saved": typical([r["base"].wait - r["least"][cap].wait if f else None for r, f in zip(rows, flags)]),
            "minutes_later": typical([r["least"][cap].arrive - r["base"].arrive if f else None for r, f in zip(rows, flags)])}


def capped(wait):
    return LONG if wait is None else min(wait, LONG)


def risk(rows):
    """What the feature costs when connections fail. Only its direct rides, counted first, carry no such risk."""
    rows = [r for r in rows if helped(r)]
    tight = [r for r in rows if r["least"][CAP].second]
    plans = [(r["base"].wait, r["least"][CAP].wait, *(ride and ride[0] for ride in r["missed"])) for r in tight]
    late = {}
    for m in LATE:
        waits = [[capped(w) for w in r["late"][m]] for r in rows]
        late[m] = {"base_mean_wait": round(mean(b for b, _ in waits) / 60, 1),
                   "least_mean_wait": round(mean(w for _, w in waits) / 60, 1),
                   "least_waits_longer_percent": percent([w > b for b, w in waits])}
    return {
        "helped_trips": len(rows),
        "helped_by_direct_ride": len(rows) - len(tight),
        "helped_by_other_connection": len(tight),
        "planned_wait_median": {"base": minutes(p[0] for p in plans), "least": minutes(p[1] for p in plans)},
        "planned_wait_under_5_percent": {"base": percent([p[0] < 300 for p in plans]), "least": percent([p[1] < 300 for p in plans])},
        "wait_if_missed_median": {"base": minutes(capped(p[2]) for p in plans), "least": minutes(capped(p[3]) for p in plans)},
        "no_later_direct_bus_percent": {"base": percent([p[2] is None for p in plans]), "least": percent([p[3] is None for p in plans])},
        "missed_wait_over_30_percent": {"base": percent([capped(p[2]) > 1800 for p in plans]), "least": percent([capped(p[3]) > 1800 for p in plans])},
        "missed_still_no_worse_than_base_plan_percent": percent([capped(p[3]) <= p[0] for p in plans]),
        # the share of misses at which average waiting equals the baseline's, if the baseline never misses
        "break_even_miss_percent": round(100 * sum(p[0] - p[1] for p in plans) / sum(capped(p[3]) - p[1] for p in plans)),
        "first_bus_late_by_minutes": late}


def summarize(network, rows):
    routed = [r for r in rows if "base" in r]
    waits = sorted(r["base"].wait / 60 for r in routed if r["base"].second)
    cuts = quantiles(waits, n=20)
    long = [r for r in routed if r["base"].wait >= 600]
    free = [r["base"].wait - r["least"][0].wait if "base" in r else 0 for r in rows]
    changed = [r for r in rows if helped(r)]
    quintiles = defaultdict(list)
    for r in rows:
        quintiles[network.stops[r["trip"][0]]["equity_quintile"]].append(helped(r))
    return {
        "trips": len(rows),
        "routed": share(["base" in r for r in rows]),
        "base_has_transfer": share(["base" in r and bool(r["base"].second) for r in rows]),
        "base_transfer_wait": {"trips": len(waits), "mean": round(mean(waits), 1),
                               **{f"p{p}": round(cuts[p // 5 - 1], 1) for p in (10, 25, 50, 75, 90)}},
        "base_wait_10_plus": share(["base" in r and r["base"].wait >= 600 for r in rows]),
        "base_wait_10_plus_and_helped_percent": percent([helped(r) for r in long]),
        "mean_wait_all_routed": {"base": round(mean(r["base"].wait for r in routed) / 60, 1),
                                 "least": round(mean(r["least"][CAP].wait for r in routed) / 60, 1)},
        "by_cap": {cap: by_cap(rows, cap) for cap in CAPS},
        "free_tie_break": {"any_cut": share([f > 0 for f in free]), "mean_minutes_over_all": round(mean(free) / 60, 2)},
        "helped_also_counting_transfer_walk": share(
            [helped(r) and r["base"].wait + r["base"].walk - r["least"][CAP].wait - r["least"][CAP].walk >= WORTH_IT for r in rows]),
        "helped_without_connections_under_5_min": share(
            ["base" in r and r["base"].wait - r["careful"].wait >= WORTH_IT for r in rows]),
        # a weaker planner that breaks arrival ties by leaving first, and what leaving later alone would fix
        "if_base_left_earliest": {
            "helped": share(["base" in r and r["early"].wait - r["least"][CAP].wait >= WORTH_IT for r in rows]),
            "fixed_by_leaving_later": share(["base" in r and r["early"].wait - r["base"].wait >= WORTH_IT for r in rows])},
        "helped_by_direct_ride": share([helped(r) and not r["least"][CAP].second for r in rows]),
        "leaves_later_by_median": minutes(r["least"][CAP].leave - r["base"].leave for r in changed),
        "risk": risk(rows),
        "by_origin_equity_quintile": {q: {"trips": len(f), **share(f)} for q, f in sorted(quintiles.items())}}


def way_around(row):
    """The simplest plan that cuts a long wait by 5+ minutes and leaves 5+ minutes to make the connection."""
    least = row["least"][CAP]
    if helped(row) and not least.second:
        return "direct", least
    if row["later"]:
        return "leave_later", row["later"]
    if row["base"].wait - row["careful"].wait >= WORTH_IT:
        return "other_route", row["careful"]
    return ("tight_connection" if helped(row) else "none"), None


def long_waits(network, rows):
    """Where the 10-minute-plus transfer waits happen, and how many have a way around them."""
    long, transfers, fixes, plans = Counter(), Counter(), Counter(), []
    for r in rows:
        if "base" not in r or not r["base"].second:
            continue
        v, j, _ = r["base"].second
        name = network.stops[network.vehicles[v].stops[j]]["name"]
        transfers[name] += 1
        if r["base"].wait >= 600:
            long[name] += 1
            kind, plan = way_around(r)
            fixes[kind] += 1
            if plan:
                plans.append((kind, r["trip"][1], r["base"], plan))
    later = [(base, plan) for kind, _, base, plan in plans if kind == "leave_later"]

    def mean_if_late(option, m):
        return round(mean(capped(network.if_late(p[option], p[1], m * 60)) for p in plans) / 60, 1)
    return {"trips": long.total(), "stop_names": len(long), "way_around": dict(fixes),
            "still_10_plus_after": sum(plan.wait >= 600 for *_, plan in plans),
            "first_bus_late_by_minutes": {m: {"base_mean_wait": mean_if_late(2, m), "plan_mean_wait": mean_if_late(3, m)} for m in LATE},
            "leave_later_minutes": minutes(plan.leave - base.leave for base, plan in later),
            "leave_later_saves": minutes(base.wait - plan.wait for base, plan in later),
            "top": [{"stop": name, "trips": n, "percent_of_long_waits": round(100 * n / long.total(), 1), "transfers": transfers[name],
                     "percent_of_transfers_elsewhere": round(100 * (long.total() - n) / (transfers.total() - transfers[name]), 1)}
                    for name, n in sorted(long.items(), key=lambda item: (-item[1], item[0]))[:12]]}


def clock(t):
    return f"{t // 3600 % 24:02}:{t // 60 % 60:02}:{t % 60:02}"


def leg(network, v, board, alight):
    vehicle = network.vehicles[v]

    def call(i, times):
        stop = network.stops[vehicle.stops[i]]
        return {"stop": stop["stop"], "name": stop["name"], "lat": float(stop["lat"]), "lon": float(stop["lon"]),
                "time": clock(times[i])}
    routes = list(dict.fromkeys(vehicle.routes[board:alight]))
    return {"route": " then ".join(routes), "trip": vehicle.trip,
            "board": call(board, vehicle.depart), "alight": call(alight, vehicle.arrive)}


def describe(network, option, destination):
    out = {"leave": clock(option.leave), "arrive": clock(option.arrive), "transfer_wait_min": round(option.wait / 60, 1),
           "transfer_walk_min": round(option.walk / 60, 1),
           "legs": [leg(network, *part) for part in (option.first, option.second) if part]}
    if option.second:
        ride = network.if_missed(option, destination)
        out["if_missed"] = ride and {"wait_min": round(ride[0] / 60, 1), "arrive": clock(ride[1])}
    return out


def example(network, note, *trip):
    origin, destination, query = trip
    options = network.options(*trip)
    places = {k: {f: network.stops[s][f] for f in ("stop", "name", "lat", "lon")}
              for k, s in (("origin", origin), ("destination", destination))}
    later = leave_later(network, trip, fastest(options))
    return {"note": note, "query": clock(query), **places, "fastest": describe(network, fastest(options), destination),
            "leave_later": later and describe(network, later, destination),
            "least_wait": describe(network, least_wait(options, CAP), destination)}


def main():
    stops, schedule = list(read("stops")), list(read("schedule"))
    network = Network(stops, schedule)
    rng = random.Random(SEED)
    dark = [(*pair, rng.randrange(20 * 60, 24 * 60) * 60) for pair in sample_pairs(network, PAIRS, rng)]
    day = [(a, b, t - 10 * 3600) for a, b, t in dark]  # the same trips ten hours earlier

    def check(**change):
        other = Network(stops, schedule, **change)
        rows = [study(other, t) for t in dark]
        return {"cut_5_min": share([helped(r) for r in rows]),
                "base_wait_10_plus": share(["base" in r and r["base"].wait >= 600 for r in rows])}
    night = [study(network, t) for t in dark]
    save("waits", {
        "settings": {"pairs": PAIRS, "seed": SEED, "walk_m_per_s": WALK_SPEED, "detour": DETOUR, "end_walk_m": END_WALK,
                     "transfer_walk_m": TRANSFER_WALK, "buffer_min": BUFFER // 60, "leave_within_min": WINDOW // 60,
                     "feature_cap_min": CAP, "worth_it_min": WORTH_IT // 60, "linked_trips": sum("+" in v.trip for v in network.vehicles)},
        "after_dark": summarize(network, night) | {"long_wait_stops": long_waits(network, night)},
        "daytime": summarize(network, [study(network, t) for t in day]),
        "after_dark_if": {"route_changes_on_one_bus_ignored": check(join=False), "doubling_back_allowed": check(same_place=-1),
                          "doubling_back_within_200_m_barred": check(same_place=TRANSFER_WALK)},
        "examples": [example(network, *e) for e in EXAMPLES]})


if __name__ == "__main__":
    main()
