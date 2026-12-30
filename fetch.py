"""Download the public inputs into raw/. Files already there are kept."""
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

RAW = Path(__file__).parent / "raw"
CRIME = ("report_number,offense_id,report_date_time,offense_date,nibrs_crime_against_category,"
         "nibrs_offense_code_description,latitude,longitude")
CALLS = ("cad_event_number,cad_event_original_time_queued,priority,initial_call_type,final_call_type,event_group,"
         "call_type_received_classification,dispatch_latitude,dispatch_longitude")
EQUITY = ("https://services.arcgis.com/ZOyb2t4B0UYuYNYH/arcgis/rest/services/"
          "Race_and_Social_Equity_Composite_Index_Current/FeatureServer/0/query?where=1%3D1"
          "&outFields=GEOID,COMPOSITE_QUINTILE&outSR=4326&f=geojson")


def seattle(dataset, columns, field, start, end):
    query = urllib.parse.urlencode({"$select": columns, "$limit": 200_000,
                                    "$where": f"{field} >= '{start}' and {field} < '{end}'"})
    return f"https://data.seattle.gov/resource/{dataset}.csv?{query}"


def jobs():
    yield "kcm.zip", "https://metro.kingcounty.gov/GTFS/google_transit.zip"
    yield "link.zip", "https://www.soundtransit.org/GTFS-rail/40_gtfs.zip"
    yield "rse.geojson", EQUITY
    months = [date(2025, 12, 1)] + [date(2026, m, 1) for m in range(1, 13)] + [date(2027, 1, 1)]
    for start, end in zip(months, months[1:]):
        yield f"crime/{start:%Y-%m}.csv", seattle("tazs-3rd5", CRIME, "offense_date", start, end)
    for week in range(8):
        start = date(2026, 10, 5) + timedelta(weeks=week)
        yield f"calls/{start}.csv", seattle("33kz-ixgy", CALLS, "cad_event_original_time_queued",
                                            start, start + timedelta(weeks=1))


def download(job):
    path = RAW / job[0]
    if not path.exists():
        request = urllib.request.Request(job[1], headers={"User-Agent": "Mozilla/5.0"})
        body = urllib.request.urlopen(request, timeout=90).read()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return f"{job[0]}: {path.stat().st_size / 1e6:.1f} MB"


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        for line in pool.map(download, jobs()):
            print(line, flush=True)
