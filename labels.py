"""Would a "Safest" route label built from city crime data mean anything?"""
import random
from collections import Counter, defaultdict, namedtuple
from datetime import datetime, timedelta
from itertools import combinations
from math import dist
from statistics import mean, median, quantiles

from shared import Nearby, read, save, xy

NEAR_STOP = 120      # meters, crime to stop
WALK = 400           # meters, place to stop
PLACE_SPACING = 800  # catchments of two places never overlap
MIN_TRIP = 1600      # meters, below this people can walk
MAX_EXTRA = 10       # minutes slower than the fastest option
MIN_TRIPS = 15       # direct trips a weekday, roughly hourly service
SETTLED = 90         # days a report is given to arrive before an offense enters the delay figures
DRAWS = 1000

START = datetime(2025, 12, 1)  # a Monday
CRIMES = {"PERSON", "PROPERTY", "SOCIETY", "ANY"}  # leaves out "not a crime" and unclassified rows
RIDER = {"Robbery", "Aggravated Assault", "Simple Assault", "Intimidation", "Rape", "Fondling",
         "Pocket-picking", "Purse-snatching", "Murder & Nonnegligent Manslaughter"}
QUINTILES = ["Highest Equity Priority", "Second Highest", "Middle", "Second Lowest", "Lowest"]

Option = namedtuple("Option", "route stops minutes")


def pct(share):
    return round(100 * share, 1)


# What the data can see

def visibility(crimes):
    def row(rows):
        seen = Counter(r["location"] for r in rows)
        return {"offenses": len(rows), "redacted": seen["redacted"], "missing": seen["missing"],
                "no_location_pct": pct(1 - seen["mapped"] / len(rows))}

    groups = {"all": crimes, "rider_types": [r for r in crimes if r["offense"] in RIDER]}
    for kind in sorted(CRIMES):
        groups[kind.lower()] = [r for r in crimes if r["against"] == kind]
    for offense in sorted(RIDER):
        groups[offense] = [r for r in crimes if r["offense"] == offense]
    return {name: row(rows) for name, rows in groups.items()}


def delays(crimes):
    last = max(r["reported"] for r in crimes)
    settled = [r for r in crimes if r["at"] <= last - timedelta(days=SETTLED)]

    def row(rows):
        minutes = [(r["reported"] - r["at"]).total_seconds() / 60 for r in rows]
        valid = [m for m in minutes if m >= 0]
        return {"offenses": len(valid), "negative_dropped": len(minutes) - len(valid),
                "median_hours": round(median(valid) / 60, 1), "p90_days": round(quantiles(valid, n=10)[-1] / 1440, 1),
                "within_30_min_pct": pct(mean(m <= 30 for m in valid))}

    timed = [r for r in settled if r["offense_at"][-5:] != "00:00"]
    return {"all": row(settled), "person": row([r for r in settled if r["against"] == "PERSON"]),
            "rider_types": row([r for r in settled if r["offense"] in RIDER]),
            "all_without_midnight_times": row(timed)}


# Finding real choices

def pick_places(stops, order):
    """Take stops in order, skipping any too close to a place already picked."""
    places = {}
    for key in order:
        if all(dist(stops[key]["xy"], p) >= PLACE_SPACING for p in places.values()):
            places[key] = stops[key]["xy"]
    return places


def ride_patterns(schedule):
    """Trips of a route with the same stops, as {(route, stops): [(arrive, depart) minutes per trip]}."""
    trips, patterns = defaultdict(list), defaultdict(list)
    for r in schedule:
        trips[r["trip"], r["route"]].append((int(r["seq"]), r["stop"], int(r["arrive"]) / 60, int(r["depart"]) / 60))
    for (_, route), calls in trips.items():
        calls.sort()
        patterns[route, tuple(c[1] for c in calls)].append([c[2:] for c in calls])
    return patterns


def direct_rides(patterns, places, stops):
    """The most frequent ride of each route between each pair of places, using the stop nearest each place."""
    near = Nearby((key, s["xy"]) for key, s in stops.items())
    reach = defaultdict(dict)
    for place, point in places.items():
        for stop, distance in near.within(point, WALK):
            reach[stop][place] = distance
    rank = {place: i for i, place in enumerate(places)}
    rides = defaultdict(list)
    for (route, sequence), times in patterns.items():
        calls = defaultdict(list)
        for i, stop in enumerate(sequence):
            for place, distance in reach.get(stop, {}).items():
                calls[place].append((distance, i))
        nearest = {place: min(found)[1] for place, found in calls.items()}
        for a, b in combinations(sorted(nearest, key=rank.get), 2):
            i, j = nearest[a], nearest[b]
            # One direction per pair: the way back is the same choice from across the street.
            # Crime data stops at the city line, so a ride that leaves Seattle cannot be scored.
            if i < j and all(s in stops for s in sequence[i:j + 1]):
                minutes = median(t[j][0] - t[i][1] for t in times)
                rides[a, b, route].append((len(times), Option(route, sequence[i:j + 1], minutes)))
    return {key: max(found)[1] for key, found in rides.items() if sum(n for n, _ in found) >= MIN_TRIPS}


def find_choices(rides, places):
    by_pair = defaultdict(list)
    for (a, b, _), option in rides.items():
        if dist(places[a], places[b]) >= MIN_TRIP:
            by_pair[a, b].append(option)
    choices = {}
    for pair, options in by_pair.items():
        fastest = min(o.minutes for o in options)
        options = [o for o in options if o.minutes <= fastest + MAX_EXTRA]
        if len(options) > 1:
            choices[pair] = sorted(options)
    return choices


# Scoring and ranking

def distinct(options):
    """Routes calling at exactly the same stops are one option to a score made from stops."""
    return list({frozenset(o.stops): o for o in options}.values())


def agreement(first, second):
    """Chance that two rankings name the same lowest option, with ties broken at random."""
    a = {i for i, s in enumerate(first) if s == min(first)}
    b = {i for i, s in enumerate(second) if s == min(second)}
    return len(a & b) / (len(a) * len(b))


def top_two(options, scores):
    """Shared stops and relative score gap between the lowest option and the next."""
    (low, a), (high, b) = sorted(zip(scores, (set(o.stops) for o in options)), key=lambda pair: pair[0])[:2]
    return len(a & b) / len(a | b), (high - low) / high if high else 0


def score(option, crimes, near_stop, circle, departures):
    found = [crimes[i] for i in set().union(*(near_stop[s] for s in option.stops))]
    person = [r for r in found if r["against"] == "PERSON"]
    even, person_even = (sum(r["week"] % 2 == 0 for r in rows) for rows in (found, person))
    busy = sum(departures[s] for s in set().union(*(circle[s] for s in option.stops)))
    return {
        "all": len(found), "even": even, "odd": len(found) - even,
        "person": len(person), "person_even": person_even, "person_odd": len(person) - person_even,
        "earlier": sum(r["week"] < 28 for r in found), "later": sum(r["week"] >= 28 for r in found),
        "per_departure": len(found) / busy, "stops": len(option.stops), "per_stop": len(found) / len(option.stops),
        "boarding": len(near_stop[option.stops[0]]), "property": sum(r["against"] == "PROPERTY" for r in found),
        "weeks": Counter(r["week"] for r in found)}


def weighted_mean(values, sets, extra=None):
    """Each set of competing routes counts once, however many pairs of places it connects."""
    size = Counter(s for s, v in zip(sets, values) if v is not None)
    weights = [w / size[s] if v is not None else 0 for v, s, w in zip(values, sets, extra or [1] * len(sets))]
    return sum(w * v for w, v in zip(weights, values) if w) / sum(weights)


def summarize(pairs, sets, measures, rng):
    """Percentages with 95% intervals from resampling places, since pairs that share a place are related."""
    places = sorted({p for pair in pairs for p in pair})
    draws = [Counter(rng.choices(places, k=len(places))) for _ in range(DRAWS)]
    weights = [[d[a] * d[b] for a, b in pairs] for d in draws]
    result = {}
    for name, values in measures.items():
        spread = quantiles((weighted_mean(values, sets, w) for w in weights), n=40)
        kept = [v for v in values if v is not None]
        result[name] = {"pct": pct(weighted_mean(values, sets)), "ci95": [pct(spread[0]), pct(spread[-1])],
                        "every_pair_pct": pct(mean(kept)), "pairs": len(kept)}
    return result


def random_splits(scored, sets, rng, repeats=200):
    """Alternate weeks are one arbitrary split; this shows how much the answer depends on it."""
    weeks, results = sorted({w for c in scored for o in c for w in o["weeks"]}), []
    for _ in range(repeats):
        half = set(rng.sample(weeks, len(weeks) // 2))
        values = []
        for options in scored:
            inside = [sum(n for w, n in o["weeks"].items() if w in half) for o in options]
            values.append(agreement(inside, [o["all"] - n for o, n in zip(options, inside)]))
        results.append(weighted_mean(values, sets))
    spread = quantiles(results, n=40)
    return {"pct": pct(mean(results)), "middle_95": [pct(spread[0]), pct(spread[-1])]}


def compare(choices, *lookups):
    """Per-choice measures: how alike the options are, then what happens to the winner."""
    top, scored = {}, {}
    for pair, options in choices.items():
        options = distinct(options)
        if len(options) == 1:
            top[pair] = 1, 0
            continue
        scored[pair] = [score(o, *lookups) for o in options]
        top[pair] = top_two(options, [s["all"] for s in scored[pair]])

    def same(a, b, keep=lambda pair: True):
        return [agreement([o[a] for o in c], [o[b] for o in c]) if keep(pair) else None for pair, c in scored.items()]

    def changed(name, keep=lambda pair: True):
        return [None if v is None else 1 - v for v in same("all", name, keep)]

    def boards_differ(pair):
        return len({o["boarding"] for o in scored[pair]}) > 1

    similar = {
        "identical_stops": [pair not in scored for pair in choices],
        "half_or_more_stops_shared": [shared >= .5 for shared, _ in top.values()],
        "score_gap_under_10pct": [gap < .1 for _, gap in top.values()],
        "both": [shared >= .5 and gap < .1 for shared, gap in top.values()]}
    ranked = {
        "same_winner_by_chance": [1 / len(c) for c in scored.values()],
        "same_winner_alternate_weeks": same("even", "odd"),
        "same_winner_gap_under_10pct": same("even", "odd", lambda pair: top[pair][1] < .1),
        "same_winner_gap_10pct_or_more": same("even", "odd", lambda pair: top[pair][1] >= .1),
        "same_winner_earlier_vs_later_weeks": same("earlier", "later"),
        "winner_changes_person_only": changed("person"),
        # If all crimes predict the other half's person ranking as well as person crimes do,
        # the changes above are mostly small counts and not a different ranking.
        "person_ranking_repeats": same("person_even", "person_odd"),
        "all_crimes_predict_person_ranking": [
            (a + b) / 2 for a, b in zip(same("even", "person_odd"), same("odd", "person_even"))],
        "winner_changes_per_departure": changed("per_departure"),
        "winner_changes_person_or_departure": list(map(max, changed("person"), changed("per_departure"))),
        "winner_changes_per_stop": changed("per_stop"),
        "boarding_scores_tied": [not boards_differ(pair) for pair in scored],
        "winner_changes_boarding_stop_only": changed("boarding", boards_differ),
        "chance_of_change_boarding_stop_only": [
            1 - 1 / len(c) if boards_differ(pair) else None for pair, c in scored.items()],
        "winner_has_fewest_stops": same("all", "stops"),
        "property_share_of_score": [mean(o["property"] / o["all"] for o in c if o["all"]) for c in scored.values()]}
    return scored, top, similar, ranked


def label_test(choices, lookups, rng):
    scored, top, similar, ranked = compare(choices, *lookups)
    sets = {pair: frozenset(o.route for o in options) for pair, options in choices.items()}
    ranked_sets = [sets[pair] for pair in scored]
    return {"choices": len(choices), "route_sets": len(set(sets.values())),
            "places_used": len({p for pair in choices for p in pair}),
            "choices_with_different_stops": len(scored), "route_sets_with_different_stops": len(set(ranked_sets)),
            "options_per_choice": dict(sorted(Counter(map(len, scored.values())).items())),
            "median_crimes_per_option": median(o["all"] for c in scored.values() for o in c),
            "median_gap_pct": pct(median(top[pair][1] for pair in scored)),
            "similar": summarize(list(choices), list(sets.values()), similar, rng),
            "ranked": summarize(list(scored), ranked_sets, ranked, rng),
            "same_winner_random_week_splits": random_splits(list(scored.values()), ranked_sets, rng)}


def headline(choices, lookups):
    scored, _, similar, ranked = compare(choices, *lookups)
    sets = {pair: frozenset(o.route for o in options) for pair, options in choices.items()}
    return {"choices": len(choices), "both": pct(weighted_mean(similar["both"], list(sets.values())))} | {
        name: pct(weighted_mean(ranked[name], [sets[pair] for pair in scored]))
        for name in ("same_winner_alternate_weeks", "winner_changes_person_only", "winner_changes_per_departure")}


# Who gets the red label

def flag_top(values, share=.2):
    """Mark the top share; stops tied at the cutoff are all marked."""
    cutoff = sorted(values.values(), reverse=True)[round(share * len(values)) - 1]
    return {key for key, v in values.items() if v >= cutoff}


def flag_rates(stops, measures, rng):
    """Share of stops marked in each equity quintile, with intervals from resampling whole census tracts."""
    by_tract = defaultdict(list)
    for key, s in stops.items():
        by_tract[s["tract"]].append(key)

    def rates(tracts, values):
        sample = {(n, key): values[key] for n, t in enumerate(tracts) for key in by_tract[t]}
        flagged = Counter(stops[key]["quintile"] for _, key in flag_top(sample))
        total = Counter(stops[key]["quintile"] for _, key in sample)
        return {q: flagged[q] / total[q] for q in QUINTILES}, flagged, total

    def interval(values):
        spread = quantiles(values, n=40)
        return [pct(spread[0]), pct(spread[-1])]

    tracts, high, low = sorted(by_tract), QUINTILES[0], QUINTILES[-1]
    draws = [rng.choices(tracts, k=len(tracts)) for _ in range(DRAWS)]
    result, gaps = {}, {}
    for name, values in measures.items():
        point, flagged, total = rates(tracts, values)
        resampled = [rates(d, values)[0] for d in draws]
        gaps[name] = [r[high] - r[low] for r in resampled]
        result[name] = {q: {"stops": total[q], "flagged": flagged[q], "pct": pct(point[q]),
                            "ci95": interval([r[q] for r in resampled])} for q in QUINTILES}
        result[name] |= {"highest_minus_lowest_points": pct(point[high] - point[low]), "gap_ci95": interval(gaps[name])}
    result["gap_change_after_dividing_ci95"] = interval(
        [after - before for before, after in zip(gaps["raw_count"], gaps["per_departure"])])
    return result


def main():
    rng = random.Random(7)
    crimes = [r for r in read("crimes") if r["against"] in CRIMES]
    for r in crimes:
        r["at"], r["reported"] = (datetime.fromisoformat(r[k]) for k in ("offense_at", "reported_at"))
        r["week"] = (r["at"] - START).days // 7
    stops = {r["stop"]: {"xy": xy(r["lat"], r["lon"]), "departures": int(r["weekday_departures"]), "tract": r["tract"],
                         "quintile": r["equity_quintile"]} for r in read("stops") if r["equity_quintile"]}
    departures = {key: s["departures"] for key, s in stops.items()}
    mapped = Nearby((i, xy(r["lat"], r["lon"])) for i, r in enumerate(crimes) if r["location"] == "mapped")
    stop_index = Nearby((key, s["xy"]) for key, s in stops.items())

    def lookups(radius):
        # Crimes come from both sides of the street, so departures are summed over the same circle.
        near_stop, circle = ({key: {k for k, _ in index.within(s["xy"], radius)} for key, s in stops.items()}
                             for index in (mapped, stop_index))
        return crimes, near_stop, circle, departures

    patterns = ride_patterns(read("schedule"))

    def choices_from(order):
        places = pick_places(stops, order)
        return find_choices(direct_rides(patterns, places, stops), places)

    base = lookups(NEAR_STOP)
    _, near_stop, circle, _ = base
    busiest_first = sorted(stops, key=lambda key: (-departures[key], key))
    choices = choices_from(busiest_first)
    checks = {f"radius_{radius}m": headline(choices, lookups(radius)) for radius in (60, 250)}
    for n in range(1, 4):
        checks[f"random_places_{n}"] = headline(choices_from(rng.sample(busiest_first, len(stops))), base)

    result = {
        "visibility": visibility(crimes),
        "delay": delays(crimes),
        "safest": label_test(choices, base, rng) | {"other_settings": checks},
        "equity": {"stops": len(stops), "tracts": len({s["tract"] for s in stops.values()})} | flag_rates(stops, {
            "raw_count": {key: len(found) for key, found in near_stop.items()},
            "person_count": {key: sum(crimes[i]["against"] == "PERSON" for i in found)
                             for key, found in near_stop.items()},
            "per_departure": {key: len(found) / sum(departures[k] for k in circle[key])
                              for key, found in near_stop.items()}}, rng)}
    save("labels", result)
    return result


if __name__ == "__main__":
    main()
