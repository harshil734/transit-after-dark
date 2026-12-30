"""Turn the raw city and transit downloads into the small snapshot in data/.

Usage: python prepare.py raw
fetch.py downloads everything raw/ needs.
"""
import csv, glob, gzip, io, json, sys, zipfile
from collections import Counter
from datetime import date
from pathlib import Path

SERVICE_DAY = date(2027, 1, 13)  # an ordinary Wednesday inside both published feeds
OUT = Path(__file__).parent / "data"


def table(archive, name):
    return csv.DictReader(io.TextIOWrapper(archive.open(name), "utf-8-sig"))


def write(name, header, rows):
    # mtime=0 keeps the file identical when the inputs are identical
    with open(OUT / name, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as gz:
        text = io.TextIOWrapper(gz, "utf-8", newline="")
        out = csv.writer(text, lineterminator="\n")
        out.writerow(header)
        count = 0
        for row in rows:
            out.writerow(row)
            count += 1
        text.flush()
        text.detach()
    print(f"{name}: {count:,} rows, {(OUT / name).stat().st_size / 1e6:.1f} MB")


def active_services(archive):
    day, weekday = SERVICE_DAY.strftime("%Y%m%d"), SERVICE_DAY.strftime("%A").lower()
    active = {r["service_id"] for r in table(archive, "calendar.txt")
              if r[weekday] == "1" and r["start_date"] <= day <= r["end_date"]}
    for r in table(archive, "calendar_dates.txt"):
        if r["date"] == day:
            (active.add if r["exception_type"] == "1" else active.discard)(r["service_id"])
    return active


def seconds(clock):
    h, m, s = clock.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def inside(lon, lat, ring):
    hit, j = False, len(ring) - 1
    for i in range(len(ring)):
        (xi, yi), (xj, yj) = ring[i][:2], ring[j][:2]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def tracts(path):
    shapes = []
    for f in json.loads(Path(path).read_text("utf8"))["features"]:
        geometry = f["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            xs, ys = [p[0] for p in polygon[0]], [p[1] for p in polygon[0]]
            shapes.append((min(xs), min(ys), max(xs), max(ys), polygon, f["properties"]))

    def locate(lon, lat):
        for x0, y0, x1, y1, polygon, properties in shapes:
            if x0 <= lon <= x1 and y0 <= lat <= y1 and inside(lon, lat, polygon[0]) \
                    and not any(inside(lon, lat, hole) for hole in polygon[1:]):
                return properties
    return locate


def stop_rows(stops, served, locate):
    for key in sorted(served):
        name, lat, lon = stops[key]
        tract = locate(lon, lat)
        yield [key, name, f"{lat:.6f}", f"{lon:.6f}", served[key], tract["GEOID"] if tract else "",
               tract["COMPOSITE_QUINTILE"] if tract else ""]


def main(raw):
    raw = Path(raw)
    OUT.mkdir(exist_ok=True)
    locate = tracts(raw / "rse.geojson")
    # Sound Transit's terms ask that its data not be changed and republished, so git ignores the link_ files.
    for name, prefix, wanted in (("kcm.zip", "", None), ("link.zip", "L-", {"100479", "2LINE"})):
        output, stops, schedule = "link_" if prefix else "", {}, []
        with zipfile.ZipFile(raw / name) as archive:
            active = active_services(archive)
            routes = {r["route_id"]: r["route_short_name"] or r["route_id"] for r in table(archive, "routes.txt")
                      if wanted is None or r["route_id"] in wanted}
            trips = {r["trip_id"]: routes[r["route_id"]] for r in table(archive, "trips.txt")
                     if r["service_id"] in active and r["route_id"] in routes}
            for r in table(archive, "stops.txt"):
                stops[prefix + r["stop_id"]] = [r["stop_name"], float(r["stop_lat"]), float(r["stop_lon"])]
            for r in table(archive, "stop_times.txt"):
                if r["trip_id"] in trips and r["departure_time"]:
                    schedule.append((prefix + r["trip_id"], trips[r["trip_id"]], int(r["stop_sequence"]),
                                     prefix + r["stop_id"], seconds(r["arrival_time"]), seconds(r["departure_time"])))
        if not schedule:
            raise SystemExit(f"{name} has no service on {SERVICE_DAY}. Pick a SERVICE_DAY inside the current feeds.")
        schedule.sort()
        write(f"{output}schedule.csv.gz", ["trip", "route", "seq", "stop", "arrive", "depart"], schedule)
        write(f"{output}stops.csv.gz", ["stop", "name", "lat", "lon", "weekday_departures", "tract", "equity_quintile"],
              stop_rows(stops, Counter(r[3] for r in schedule), locate))

    def status(lat):
        return "redacted" if lat == "REDACTED" else "mapped" if lat.startswith("47") else "missing"

    def coordinate(value, ok):
        return f"{float(value):.5f}" if ok == "mapped" else ""

    def crimes():
        seen = set()
        for path in sorted(glob.glob(str(raw / "crime" / "*.csv"))):
            for r in csv.DictReader(open(path, encoding="utf8")):
                if r["offense_id"] in seen:
                    continue
                seen.add(r["offense_id"])
                s = status(r["latitude"])
                yield [r["offense_date"][:16], r["report_date_time"][:16], r["nibrs_crime_against_category"],
                       r["nibrs_offense_code_description"], s, coordinate(r["latitude"], s), coordinate(r["longitude"], s)]
    write("crimes.csv.gz", ["offense_at", "reported_at", "against", "offense", "location", "lat", "lon"], sorted(crimes()))

    def calls():
        seen = {}
        for path in sorted(glob.glob(str(raw / "calls" / "*.csv"))):
            for r in csv.DictReader(open(path, encoding="utf8")):
                seen.setdefault(r["cad_event_number"], r)  # the source repeats an event for every unit sent
        for r in seen.values():
            s = status(r["dispatch_latitude"])
            yield [r["cad_event_original_time_queued"][:19], r["priority"], r["call_type_received_classification"],
                   r["initial_call_type"], r["final_call_type"], r["event_group"], s,
                   coordinate(r["dispatch_latitude"], s), coordinate(r["dispatch_longitude"], s)]
    write("calls.csv.gz", ["queued_at", "priority", "source", "initial_type", "final_type", "group", "location", "lat", "lon"],
          sorted(calls()))


if __name__ == "__main__":
    main(sys.argv[1])
