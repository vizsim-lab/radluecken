"""Traffic signs that Mapillary detected close to a finding, from the weekly files of
vizsim/mapillary_trafficsigns."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pyproj
import requests
import shapely
from shapely.geometry import shape

from radluecken.network import METRIC_CRS

SIGNS_URL = "https://data.vizsim.de/mapillary_trafficsigns/"
MANIFEST = "ml-ts_metadata.json"

# Signs that say bicycles may ride here. The classes are Mapillary's.
SIGNS = {
    "regulatory--bicycles-only--g1": "237",
    "regulatory--shared-path-pedestrians-and-bicycles--g1": "240",
    "regulatory--dual-path-bicycles-and-pedestrians--g1": "241",
    "regulatory--dual-path-pedestrians-and-bicycles--g1": "241",
    "complementary--except-bicycles--g1": "1022-10",
    "complementary--bike-route--g1": "1000-33",
}
# For a oneway street only the two signs that open it against the direction count.
ONEWAY_SIGNS = frozenset({"1022-10", "1000-33"})
# These say nothing about the street, but a cycleway beside it may lead against the direction.
CYCLEWAY_SIGNS = frozenset({"237", "240", "241"})
# Signs that answer the question of a task either way. They are no clue that bicycles may pass, but
# an image that shows them is worth more than any other (images.py).
ANSWERS = {
    "regulatory--road-closed-to-vehicles--g3": "250",
    "regulatory--no-motor-vehicles--g1": "260",
    "regulatory--no-motor-vehicles-except-motorcycles--g1": "251",
    "regulatory--no-bicycles--g1": "254",
    "regulatory--pedestrians-only--g1": "239",
}
# The same for a oneway street: "no entry" where one drives out, the oneway sign where one drives in.
ONEWAY_ANSWERS = {
    "regulatory--no-entry--g1": "267",
    "regulatory--one-way-left--g1": "220-10",
    "regulatory--one-way-right--g1": "220-20",
}
NUMBER = SIGNS | ANSWERS | ONEWAY_ANSWERS
REACH_M = 25.0
ANSWER_REACH_M = 15.0  # closer, so that it is about this way and not about the next
SEEN_WITHIN_YEARS = 3
ANSWER_WITHIN_YEARS = 6


# --- Traffic signs ----------------------------------------------------------


def fetch_signs(folder: str | Path) -> None:
    """Mirror the sign files of all states, only what is newer on the server."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    manifest = requests.get(SIGNS_URL + MANIFEST, timeout=60)
    manifest.raise_for_status()
    for state in sorted(manifest.json()["bundeslaender"]):
        file = folder / f"mapillary_traffic-signs_{state}_latest.parquet"
        headers = {"If-Modified-Since": _http_date(file.stat().st_mtime)} if file.exists() else {}
        with requests.get(SIGNS_URL + file.name, headers=headers, stream=True, timeout=120) as r:
            if r.status_code == 304:
                continue
            r.raise_for_status()
            part = file.with_suffix(".tmp")
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            part.replace(file)
            print(f"{file.name}: {file.stat().st_size / 1e6:.0f} MB")


def _http_date(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")


def read_signs(folder: str | Path, today: date):
    """The signs of NUMBER seen lately, as (metric points, degrees, numbers, last seen, feature ids)."""

    def since(years):
        return today.replace(year=today.year - years, day=min(today.day, 28)).isoformat()

    points, numbers, seen, ids = [], [], [], []
    files = sorted(Path(folder).glob("mapillary_traffic-signs_*_latest.parquet"))
    if not files:
        raise FileNotFoundError(f"no mapillary_traffic-signs_*_latest.parquet in {folder} (radluecken fetch --signs)")
    oldest = {value: since(SEEN_WITHIN_YEARS if value in SIGNS else ANSWER_WITHIN_YEARS) for value in NUMBER}
    for file in files:
        t = pq.read_table(
            file, columns=["id", "value", "last_seen_at", "geometry"], filters=[("value", "in", list(NUMBER))]
        )
        value, feature, wkb = t["value"].to_pylist(), t["id"].to_pylist(), t["geometry"].to_pylist()
        last = [str(d)[:10] for d in t["last_seen_at"].to_pylist()]
        keep = [i for i, d in enumerate(last) if d >= oldest[value[i]]]
        points += [wkb[i] for i in keep]
        numbers += [NUMBER[value[i]] for i in keep]
        seen += [last[i] for i in keep]
        ids += [str(feature[i]) for i in keep]
    lonlat = shapely.get_coordinates(shapely.from_wkb(np.array(points, object))) if points else np.empty((0, 2))
    x, y = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform(lonlat[:, 0], lonlat[:, 1])
    return shapely.points(x, y), lonlat, np.array(numbers), np.array(seen), np.array(ids)


def add_signs(records, signs) -> int:
    """Put the signs close to each finding into the record: into "signs" the nearest of every number
    that says bicycles may ride here, into "look_at" those that answer the question either way, and
    into "cycleway_signs" the numbers of cycleways where a oneway street ends.
    Returns how many findings have the first kind.
    """
    points, lonlat, numbers, seen, ids = signs
    transform = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform
    shapes = []
    for r in records:
        spot = shape(r["geometry"])
        if r.get("gates"):  # the signs of a oneway street hang there, maybe a few houses further on
            spot = shapely.union(spot, shapely.multipoints([g[:2] for side in r["gates"].values() for g in side]))
        shapes.append(shapely.transform(spot, transform, interleaved=False))
    i, j = shapely.STRtree(points).query(shapes, predicate="dwithin", distance=REACH_M)
    found = {}
    for a, b in zip(i.tolist(), j.tolist()):
        found.setdefault(a, []).append((float(shapely.distance(shapes[a], points[b])), b))
    good = set(SIGNS.values())
    for a, record in enumerate(records):
        oneway = record["campaign"] == "oneways"
        clues = ONEWAY_SIGNS if oneway else good
        answers = set((ONEWAY_ANSWERS if oneway else ANSWERS).values())
        nearest, look_at, cycleway = {}, [], set()
        ends = shapely.multipoints([g[:2] for g in record["gates"]["out"]]) if record.get("gates") else None
        ends = shapely.transform(ends, transform, interleaved=False) if ends else None
        for metres, b in sorted(found.get(a, [])):
            sign = {
                "number": str(numbers[b]),
                "metres": round(metres),
                "last_seen": str(seen[b]),
                "id": str(ids[b]),
                "lon": round(float(lonlat[b][0]), 6),
                "lat": round(float(lonlat[b][1]), 6),
            }
            if numbers[b] in clues and numbers[b] not in nearest:
                nearest[numbers[b]] = sign
            elif oneway and numbers[b] in clues | answers:
                look_at.append(sign)  # which one hangs at the right end is for images.py to find out
            elif oneway and numbers[b] in CYCLEWAY_SIGNS:
                if ends and shapely.distance(ends, points[b]) <= ANSWER_REACH_M:
                    cycleway.add(sign["number"])
            elif numbers[b] in answers and metres <= ANSWER_REACH_M:
                look_at.append(sign)
        record["signs"], record["look_at"] = list(nearest.values()), look_at
        if oneway:
            record["cycleway_signs"] = sorted(cycleway)
    return sum(bool(r["signs"]) for r in records)
