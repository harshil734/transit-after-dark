"""Loading and distance helpers used by the three analyses."""
import csv
import gzip
import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent
METERS_PER_DEGREE = 111_195
SHRINK = math.cos(math.radians(47.61))  # Seattle is small enough for a flat projection


def read(name):
    files = [name, f"link_{name}"] if name in ("schedule", "stops") else [name]
    for file in files:
        with gzip.open(ROOT / "data" / f"{file}.csv.gz", "rt", encoding="utf8", newline="") as f:
            yield from csv.DictReader(f)


def save(name, result):
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / f"{name}.json").write_text(json.dumps(result, indent=1) + "\n", "utf8")


def xy(lat, lon):
    """Meters east and north, accurate to well under 1% across the city."""
    return float(lon) * METERS_PER_DEGREE * SHRINK, float(lat) * METERS_PER_DEGREE


class Nearby:
    """Points on a grid, so a radius search only checks neighboring cells."""

    def __init__(self, points, cell=400):
        self.cell, self.grid = cell, defaultdict(list)
        for key, (x, y) in points:
            self.grid[int(x // cell), int(y // cell)].append((key, x, y))

    def within(self, point, radius):
        x, y = point
        reach = int(radius // self.cell) + 1
        cx, cy = int(x // self.cell), int(y // self.cell)
        for i in range(cx - reach, cx + reach + 1):
            for j in range(cy - reach, cy + reach + 1):
                for key, px, py in self.grid.get((i, j), ()):
                    distance = math.hypot(px - x, py - y)
                    if distance <= radius:
                        yield key, distance
