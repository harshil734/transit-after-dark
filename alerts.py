"""How often would a perfect live feed of Seattle police calls interrupt a transit rider?

Replays sampled rides from the published schedule against eight weeks of real calls.
"""
import random
from bisect import bisect_left
from collections import Counter, defaultdict, namedtuple
from datetime import date, datetime, timedelta
from itertools import groupby
from math import inf, sqrt
from operator import itemgetter

from shared import Nearby, read, save, xy

SEED = 20261005
RIDES = 3000
PERIODS = {"daytime": (6, 18), "after_dark": (18, 24)}
RADII, WINDOWS = (120, 250, 400), (10, 30, 60)
HOLIDAYS = {date(2026, 11, 11), date(2026, 11, 26), date(2026, 11, 27)}
DAYS = [day for day in (date(2026, 10, 5) + timedelta(n) for n in range(56))
        if day.weekday() < 5 and day not in HOLIDAYS]
T_CRITICAL = 2.03  # 95%, 36 degrees of freedom: days are the scarcer cluster

# Violence or a weapon. Only priorities 1 and 2 count as in progress; the rest are probably late reports.
SERIOUS = {
    "ASLT - CRITICAL (NO SHOOTINGS)", "ASLT - PERSON SHOT OR SHOT AT", "ASLT - WITH OR W/O WPNS (NO SHOOTINGS)",
    "CARJACKING - IP/JO - ROBBERY", "CARJACKING - ROBBERY", "FIGHT - CRITICAL WITH WEAPONS",
    "FIGHT - PHYSICAL (NO WEAPONS)", "FIGHT - WITH WEAPONS", "ROBBERY (INCL STRONG ARM)",
    "ROBBERY - CRITICAL (INCLUDES STRONG ARM)", "SHOTS HEARD - IN PROGRESS",
    "WEAPN - GUN,DEADLY WPN (NO THRTS/ASLT/DIST)",
}
SUSPICIOUS = "SUSPICIOUS PERSON, VEHICLE, OR INCIDENT"
# Anything a passer-by might call a safety incident. Leaves out domestic calls, medical and mental health
# calls, trespass, drugs, burglary, open lines, physical hazards, and phone reports of past events ("TRU -").
BROAD = SERIOUS | {
    SUSPICIOUS, "ASLT - MOLESTED ADULT (GROPED, FONDLED, ETC.)", "BIAS", "DISTURBANCE", "HARAS - NO BIAS OR THREATS",
    "LEWD -  (EXPOSING, FLASHING)", "PANHANDLING, AGGRESSIVE", "RAPE", "SEX IN PUBLIC PLACE (INCL MASTURBATION)",
    "SHOTS HEARD - DELAY", "THREATS (INCLS IN-PERSON/BY PHONE/IN WRITING)",
}
# Most of what BROAD leaves out, to see how much that choice matters
UNCURATED = BROAD | {
    "ASLT - DV", "ASLT - DV CRITICAL", "BURG - COMM BURGLARY", "BURG - OCCUPIED RESD",
    "BURG - RESD (INCL UNOCC STRUCTURES ON PROP)", "DISTURBANCE - DV - NO ASLT", "DISTURBANCE - DV CRITICAL",
    "DOWN - CHECK FOR DOWN PERSON", "HAZ - CRITICAL", "HAZ - POTENTIAL THRT TO PHYS SAFETY",
    "NARCOTICS - VIOLATIONS (LOITER, USE, SELL, NARS)", "NUISANCE", "OVERDOSE",
    "PERSON IN BEHAVIORAL/EMOTIONAL CRISIS", "PROPERTY - DAMAGE", "SERVICE - WELFARE CHECK", "SUICIDE - CRITICAL",
    "SUICIDE - SUICIDAL PERSON AND ATTEMPTS", "THREATS - DV - NO ASSAULT", "TRESPASS",
    "UNKNOWN - ANI/ALI - LANDLINE (INCLUDES OPEN LINE)", "UNKNOWN - ANI/ALI - WRLS PHNS (INCL OPEN LINE)",
    "UNKNOWN - COMPLAINT OF UNKNOWN NATURE",
}
CALL_SETS = {
    "uncurated": lambda c: True,
    "broad": lambda c: c["initial_type"] in BROAD,
    "broad_without_suspicious": lambda c: c["initial_type"] in BROAD - {SUSPICIOUS},
    "priority_1": lambda c: c["initial_type"] in BROAD and c["priority"] == "1",
    "serious": lambda c: c["initial_type"] in SERIOUS and c["priority"] in "12",
}
VIOLENT_ENDINGS = (
    "ASSAULTS, OTHER", "ASSAULTS - FIREARM", "ASSAULTS - GANG", "DISTURBANCE - FIGHT", "DRIVE BY SHOOTING",
    "DV - DOMESTIC VIOL/ASLT", "HOMICIDE", "KIDNAP", "RAPE - ", "ROBBERY - ", "SEX OFFENSES (RAPE)", "WEAPON",
)

Ride = namedtuple("Ride", "stops times")  # times: departure from the first stop, then arrivals
Hit = namedtuple("Hit", "call position distance lead")  # lead: seconds from the call to boarding
Policy = namedtuple("Policy", "calls ends_only radius window")
WIREFRAME = Policy("broad", False, 120, 30)
SERIOUS_ONLY = Policy("serious", False, 120, 30)


def sample_rides(seattle, rng):
    """Every scheduled departure from a Seattle stop is equally likely, then every alighting stop in range."""
    trips = [[(r["stop"], int(r["arrive"]), int(r["depart"])) for r in rows]
             for _, rows in groupby(read("schedule"), itemgetter("trip"))]
    rides = {}
    for period, (first, last) in PERIODS.items():
        boardings = [(trip, i) for trip in trips for i, (stop, _, depart) in enumerate(trip)
                     if stop in seattle and first * 3600 <= depart < last * 3600]
        rng.shuffle(boardings)
        chosen = rides[period] = []
        for trip, i in boardings:
            depart, options = trip[i][2], []
            for j in range(i + 1, len(trip)):
                stop, arrive, _ = trip[j]
                if stop not in seattle or arrive - depart > 40 * 60:
                    break
                if arrive - depart >= 10 * 60:
                    options.append(j)
            if options:
                part = trip[i:rng.choice(options) + 1]
                chosen.append(Ride([s for s, _, _ in part], [depart] + [a for _, a, _ in part[1:]]))
                if len(chosen) == RIDES:
                    break
    return rides


def seconds(moment):
    return (moment - datetime(2026, 1, 1)).total_seconds()


def find_hits(ride, midnight, nearby, window):
    """Calls near each stop, from `window` seconds before boarding until the vehicle gets there."""
    start = midnight + ride.times[0]
    for position, (stop, clock) in enumerate(zip(ride.stops, ride.times)):
        calls = nearby[stop]  # sorted (time, distance, call id)
        for time, distance, call in calls[bisect_left(calls, (start - window,)):
                                          bisect_left(calls, (midnight + clock, inf))]:
            yield Hit(call, position, distance, start - time)


def alerts(hits, last, radius, window, ends_only=False):
    """Distinct calls that would interrupt the rider. `last` is the position of the alighting stop."""
    return {h.call for h in hits if h.distance <= radius and h.lead <= window * 60
            and (not ends_only or h.position in (0, last))}


def estimate(cells, rides, days):
    """Mean over every ride and day, with a 95% interval clustered both ways. `cells` holds the nonzero ones."""
    n, mean = rides * days, sum(cells.values()) / (rides * days)

    def variance(axis, size):
        totals = Counter()
        for key, value in cells.items():
            totals[key[axis]] += value
        squares = sum((t * size / n - mean) ** 2 for t in totals.values()) + (size - len(totals)) * mean ** 2
        return squares / (size * (size - 1))

    # Adding both cluster variances counts independent noise twice, so take one copy out
    noise = (sum(v * v for v in cells.values()) / n - mean ** 2) / n
    margin = T_CRITICAL * sqrt(max(variance(0, rides) + variance(1, days) - noise, noise))
    return mean, max(mean - margin, 0), mean + margin


def rounded(values, digits=4):
    return [round(v, digits) for v in values]


def replay(hits, rides, calls, policy):
    keep = CALL_SETS[policy.calls]
    fired = {}
    for (ride, day), found in hits.items():
        ids = {c for c in alerts(found, len(rides[ride].stops) - 1, policy.radius, policy.window, policy.ends_only)
               if keep(calls[c])}
        if ids:
            fired[ride, day] = ids
    return fired


def summarize(fired, calls):
    share = estimate(dict.fromkeys(fired, 1), RIDES, len(DAYS))
    per_ride = estimate({key: len(ids) for key, ids in fired.items()}, RIDES, len(DAYS))
    endings = [violent(calls[c]) for found in fired.values() for c in found]
    return {
        "share_of_rides": rounded(share),
        "alerts_per_ride": rounded(per_ride),
        "rides_with_alert_per_10": round(10 * share[0], 2),
        "alerts_closed_as_violence_or_weapon": round(sum(endings) / len(endings), 3),
    }


def violent(call):
    return call["final_type"].startswith(VIOLENT_ENDINGS)


def spread(fired):
    """How unequal rides are if each one is somebody's fixed commute."""
    days = Counter(ride for ride, _ in fired)
    shares = sorted(days[r] / len(DAYS) for r in range(RIDES))
    return {"never_in_8_weeks": round(shares.count(0) / RIDES, 3), "median_ride": round(shares[RIDES // 2], 3),
            "90th_percentile_ride": round(shares[RIDES * 9 // 10], 3)}


def boarding_areas(fired, rides, stops, size=800):
    """Alerted rides by the 800 m square they start in, each named after its busiest stop."""
    square = {key: tuple(int(v // size) for v in stop["at"]) for key, stop in stops.items()}
    busiest = {}
    for key, stop in stops.items():
        best = busiest.setdefault(square[key], stop)
        if int(stop["weekday_departures"]) > int(best["weekday_departures"]):
            busiest[square[key]] = stop
    boarded = Counter(square[r.stops[0]] for r in rides)
    alerted = Counter(square[rides[ride].stops[0]] for ride, _ in fired)
    return [{"area_around": busiest[s]["name"], "sampled_rides": boarded[s],
             "share_of_sampled_rides": round(boarded[s] / len(rides), 3),
             "share_of_alerted_rides": round(n / len(fired), 3),
             "alert_rate": round(n / boarded[s] / len(DAYS), 3)} for s, n in alerted.most_common(8)]


def alert_sources(fired, hits, rides, calls, stops):
    names, types = Counter(), Counter()
    for key, ids in fired.items():
        for call in ids:
            nearest = min((h for h in hits[key] if h.call == call), key=lambda h: h.distance)
            names[stops[rides[key[0]].stops[nearest.position]]["name"]] += 1
            types[calls[call]["initial_type"]] += 1
    total = types.total()
    return {"stops": {k: round(n / total, 3) for k, n in names.most_common(10)},
            "initial_types": {k: round(n / total, 3) for k, n in types.most_common(8)}}


def describe_calls(calls, keep):
    chosen = [c for c in calls if keep(c)]
    where, final = Counter(c["location"] for c in chosen), Counter(c["final_type"] for c in chosen)
    return {"calls": len(chosen), "mapped": where["mapped"], "redacted": where["redacted"], "missing": where["missing"],
            "by_priority": dict(sorted(Counter(c["priority"] for c in chosen).items())),
            "closed_as_violence_or_weapon": round(sum(map(violent, chosen)) / len(chosen), 3),
            "top_final_types": {k: round(n / len(chosen), 3) for k, n in final.most_common(6)}}


def describe_type(calls, kind):
    chosen = [c for c in calls if c["initial_type"] == kind]
    unmapped = sum(c["location"] != "mapped" for c in chosen)
    return {"calls": len(chosen), "without_location": round(unmapped / len(chosen), 3),
            "closed_as_violence_or_weapon": round(sum(map(violent, chosen)) / len(chosen), 3)}


def main():
    stops = {s["stop"]: s | {"at": xy(s["lat"], s["lon"])} for s in read("stops") if s["equity_quintile"]}
    calls = [c for c in read("calls") if c["source"] == "COMMUNITY_GENERATED" and c["initial_type"] in UNCURATED]
    times = [seconds(datetime.fromisoformat(c["queued_at"])) for c in calls]
    points = Nearby((i, xy(c["lat"], c["lon"])) for i, c in enumerate(calls) if c["location"] == "mapped")
    rides = sample_rides(stops, random.Random(SEED))
    used = {stop for sample in rides.values() for ride in sample for stop in ride.stops}
    nearby = {stop: sorted((times[i], distance, i) for i, distance in points.within(stops[stop]["at"], max(RADII)))
              for stop in used}
    midnights = [seconds(datetime.combine(day, datetime.min.time())) for day in DAYS]

    result = {
        "weekdays": len(DAYS), "rides_per_period": RIDES, "interval": "95%, clustered by ride and by day",
        "sampling": "scheduled departures in Seattle, equally likely; not ridership",
        "calls": {name: describe_calls(calls, keep) for name, keep in CALL_SETS.items()},
        "initial_types": {kind: describe_type(calls, kind) for kind in sorted(BROAD)},
    }
    for period, sample in rides.items():
        hits = {}
        for r, ride in enumerate(sample):
            for d, midnight in enumerate(midnights):
                if found := list(find_hits(ride, midnight, nearby, max(WINDOWS) * 60)):
                    hits[r, d] = found

        def run(policy):
            return summarize(replay(hits, sample, calls, policy), calls)

        wireframe = replay(hits, sample, calls, WIREFRAME)
        result[period] = {
            "median_minutes": round(sorted(r.times[-1] - r.times[0] for r in sample)[RIDES // 2] / 60, 1),
            "median_stops": sorted(len(r.stops) for r in sample)[RIDES // 2],
            "policies": {f"{name}, {'boarding and alighting' if ends else 'any remaining stop'}":
                         run(Policy(name, ends, 120, 30)) for ends in (False, True) for name in CALL_SETS},
            "sensitivity": {label: {f"{radius} m, {window} min":
                                    run(base._replace(radius=radius, window=window))["share_of_rides"]
                                    for radius in RADII for window in WINDOWS}
                            for label, base in (("wireframe", WIREFRAME), ("serious", SERIOUS_ONLY))},
            "wireframe_by_ride": spread(wireframe),
            "wireframe_boarding_areas": boarding_areas(wireframe, sample, stops),
            "wireframe_alert_sources": alert_sources(wireframe, hits, sample, calls, stops),
        }
    save("alerts", result)


if __name__ == "__main__":
    main()
