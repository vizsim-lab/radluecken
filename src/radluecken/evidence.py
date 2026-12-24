"""What Mapillary knows about a finding, from the weekly files on data.vizsim.de: traffic signs detected
close to it (vizsim/mapillary_trafficsigns) and whether there are images of its ways at all
(vizsim/mapillary_coverage)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv
import pyarrow.parquet as pq
import pyproj
import requests
import shapely
from shapely.geometry import shape

from radluecken.network import METRIC_CRS

SIGNS_URL = "https://data.vizsim.de/mapillary_trafficsigns/"
MANIFEST = "ml-ts_metadata.json"
COVERAGE_URL = "https://data.vizsim.de/mapillary_coverage/germany_osm-highways_mp-coverage_latest.csv"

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
# What lets bicycles onto a farm track: also the signs that are about motor vehicles only.
OPENS = frozenset({"237", "240", "241", "1022-10", "251", "260"})
REACH_M = 25.0
ANSWER_REACH_M = 15.0  # closer, so that it is about this way and not about the next
ENTRANCE_REACH_M = 17.0  # from where the sign should stand to where it does, but not across the road
BESIDE_WAY_M = 8.0  # further in than that a sign has to stand right beside the way, also at a cycleway
SEEN_WITHIN_YEARS = 3
ANSWER_WITHIN_YEARS = 6
ON_ROUTES_WITHIN_YEARS = 10  # there the signs hardly change, and few people come by with a camera


# --- Traffic signs ----------------------------------------------------------


def fetch_signs(folder: str | Path) -> None:
    """Mirror the sign files of all states, only what is newer on the server."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    manifest = requests.get(SIGNS_URL + MANIFEST, timeout=60)
    manifest.raise_for_status()
    for state in sorted(manifest.json()["bundeslaender"]):
        name = f"mapillary_traffic-signs_{state}_latest.parquet"
        _mirror(SIGNS_URL + name, folder / name)


def _mirror(url: str, file: Path) -> None:
    """Download a file, unless the one on the server is no newer."""
    headers = {"If-Modified-Since": _http_date(file.stat().st_mtime)} if file.exists() else {}
    with requests.get(url, headers=headers, stream=True, timeout=120) as r:
        if r.status_code == 304:
            return
        r.raise_for_status()
        part = file.with_suffix(".tmp")
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        part.replace(file)
        print(f"{file.name}: {file.stat().st_size / 1e6:.0f} MB")


def _http_date(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")


def read_signs(folder: str | Path, today: date, years: int | None = None):
    """The signs of NUMBER seen lately, as (metric points, degrees, numbers, last seen, feature ids)."""

    def since(years):
        return today.replace(year=today.year - years, day=min(today.day, 28)).isoformat()

    points, numbers, seen, ids = [], [], [], []
    files = sorted(Path(folder).glob("mapillary_traffic-signs_*_latest.parquet"))
    if not files:
        raise FileNotFoundError(f"no mapillary_traffic-signs_*_latest.parquet in {folder} (radluecken fetch --signs)")
    oldest = {value: since(years or (SEEN_WITHIN_YEARS if value in SIGNS else ANSWER_WITHIN_YEARS)) for value in NUMBER}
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
        gates = [g[:2] for side in (r.get("gates") or {}).values() for g in side]  # none in a ring
        if gates:  # the signs of a oneway street hang there, maybe a few houses further on
            spot = shapely.union(spot, shapely.multipoints(gates))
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
        ends = [g[:2] for g in (record.get("gates") or {}).get("out", [])]
        ends = shapely.transform(shapely.multipoints(ends), transform, interleaved=False) if ends else None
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


def add_signs_to_tracks(records, signs) -> int:
    """The same for farm tracks: into "signs" those that let bicycles in, into "look_at" those that do
    not, unless a plate below them says otherwise. Each with the entrance it stands at, None when it
    stands beside the way further in. Returns how many have any."""
    points, lonlat, numbers, seen, ids = signs
    transform = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform
    tree, known, close = shapely.STRtree(points), OPENS | set(ANSWERS.values()), []
    doors = [(n, k, door) for n, r in enumerate(records) for k, door in enumerate(r["entrances"])]
    places = shapely.points(*transform(*np.array([(door["lon"], door["lat"]) for *_, door in doors]).T))
    ways = [shapely.transform(shape(r["geometry"]), transform, interleaved=False) for r in records]
    for of, reach, shapes in ((doors, ENTRANCE_REACH_M, places), (None, BESIDE_WAY_M, np.array(ways))):
        i, j = tree.query(shapes, predicate="dwithin", distance=reach)
        for metres, a, b in sorted(zip(shapely.distance(shapes[i], points[j]).tolist(), i.tolist(), j.tolist())):
            close.append((*(of[a][:2] if of else (a, None)), metres, b))
    for r in records:
        r["signs"], r["look_at"] = [], []
    taken = set()
    for n, k, metres, b in close:
        number = str(numbers[b])
        # Of each number the nearest one, and each sign only where it is nearest.
        if number not in known or (n, b) in taken or (n, k, number) in taken:
            continue
        taken |= {(n, b), (n, k, number)}
        records[n]["signs" if number in OPENS else "look_at"].append(
            {
                "number": number,
                "metres": round(metres),
                "last_seen": str(seen[b]),
                "id": str(ids[b]),
                "lon": round(float(lonlat[b][0]), 6),
                "lat": round(float(lonlat[b][1]), 6),
                "entrance": k,
            }
        )
    return sum(bool(r["signs"] or r["look_at"]) for r in records)


def add_signs_to_cycleways(records, signs) -> int:
    """The same for the cycleways beside a road, also for those that are missing: into "signs" the blue ones
    that make them compulsory, into "look_at" those of a sidewalk, if there is no blue one. The newest first,
    each with the cycleway it stands at. Returns how many roads have a blue one."""
    points, lonlat, numbers, seen, ids = signs
    transform = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform
    beside = [(n, k, way["geometry"]) for n, r in enumerate(records) for k, way in enumerate(r["cycleways"])]
    lines = [shapely.transform(shape(geometry), transform, interleaved=False) for *_, geometry in beside]
    i, j = shapely.STRtree(points).query(lines, predicate="dwithin", distance=BESIDE_WAY_M)
    found = {}
    for a, b in zip(i.tolist(), j.tolist()):
        n, k, _ = beside[a]
        sign = {
            "number": str(numbers[b]),
            "metres": round(float(shapely.distance(lines[a], points[b]))),
            "last_seen": str(seen[b]),
            "id": str(ids[b]),
            "lon": round(float(lonlat[b][0]), 6),
            "lat": round(float(lonlat[b][1]), 6),
            "cycleway": k,
        }
        found.setdefault(n, []).append(sign)
    for n, r in enumerate(records):
        here = sorted(found.get(n, []), key=lambda s: (s["last_seen"], s["id"]), reverse=True)
        # "Except bicycles" below it answers the question what a footway without bicycle=* is.
        sidewalk = ("239", "1022-10") if r["campaign"] == "missing_cycleways" else ("239",)
        r["signs"] = [s for s in here if s["number"] in CYCLEWAY_SIGNS]
        r["look_at"] = [s for s in here if s["number"] in sidewalk and not r["signs"]]
    return sum(bool(r["signs"]) for r in records)


# --- Coverage ---------------------------------------------------------------


def fetch_coverage(file: str | Path) -> None:
    """The ways with images: at least 60 % of them lie within 10 m of images of the last 30 months."""
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    _mirror(COVERAGE_URL, file)


def read_coverage(file: str | Path, ways) -> dict[int, str]:
    """way -> "pano" or "regular", for those of `ways` that have images."""
    table = pyarrow.csv.read_csv(file)
    table = table.filter(pc.is_in(table["osm_id"], pa.array(sorted(ways), pa.int64())))
    return dict(zip(table["osm_id"].to_pylist(), table["mapillary_coverage"].to_pylist()))


def add_coverage(records, file: str | Path) -> int:
    """Put into each farm track which share of its length has images ("covered") and whether those are
    360° images ("pano"), and into each entrance whether the ways one comes from have any. Entrances
    with images come first. Returns how many have images on the way itself or at an entrance."""
    ways = {e["id"] for r in records for e in r["elements"]}
    ways |= {way for r in records for door in r["entrances"] for way in door["from"]}
    images = read_coverage(file, ways)
    for r in records:
        there = [e for e in r["elements"] if e["id"] in images]
        r["covered"] = round(sum(e["metres"] for e in there) / sum(e["metres"] for e in r["elements"]), 2)
        r["pano"] = any(images[e["id"]] == "pano" for e in there)
        for door in r["entrances"]:
            kinds = {images.get(way) for way in door["from"]}
            door["covered"] = "pano" if "pano" in kinds else "regular" if "regular" in kinds else None
        r["entrances"].sort(key=lambda door: ("pano", "regular", None).index(door["covered"]))
        r["lon"], r["lat"] = r["entrances"][0]["lon"], r["entrances"][0]["lat"]
    return sum(bool(r["covered"] or r["entrances"][0]["covered"]) for r in records)
