"""Germany in boxes, small where many people ride, so each fits into 2 to 3 GB of memory.

A box is searched with 6 km of network around it, so routes near its edge find their way.
A finding belongs to the box its main spot lies in.
"""

from __future__ import annotations

import gzip
import json
import math
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import osmium
import pyproj
import shapely
from shapely.geometry import shape

from radluecken.network import METRIC_CRS

STEP = (0.9, 0.6)  # degrees, about 62 by 67 km
MOST = 200_000  # ridden segments in a box; with more it is cut in four (Berlin has 290,000)
MARGIN_M = 6000.0

# What the network and Valhalla need: ways to ride on with their nodes, turn restrictions, cycle routes.
PLACES = "n/place=city,town,village,suburb"
OSMIUM_FILTER = (
    "w/highway",
    "w/route=ferry",
    "w/man_made=pier",
    "w/railway=platform",
    "w/public_transport=platform",
    PLACES,
    "r/type=restriction",
    "r/route=bicycle",
)


@dataclass(frozen=True)
class Box:
    west: float
    south: float
    east: float
    north: float
    size: int = 0  # ridden segments, to share the boxes out evenly

    @property
    def key(self) -> str:
        return f"{self.west:.4f}_{self.south:.4f}_{self.east - self.west:.4f}"

    def around(self, metres: float) -> tuple[float, float, float, float]:
        dy = metres / 111_200
        dx = metres / (111_200 * math.cos(math.radians(self.north)))
        return self.west - dx, self.south - dy, self.east + dx, self.north + dy

    def holds(self, lon: float, lat: float) -> bool:
        return self.west <= lon < self.east and self.south <= lat < self.north


def boxes(rides, step=STEP, most: int = MOST, min_visits: int = 25, bbox=None) -> list[Box]:
    """The boxes in which there is something to search, from west to east."""
    lon, lat = rides.lon, rides.lat
    inside = np.arange(len(lon))
    if bbox is not None:
        west, south, east, north = bbox
        inside = np.flatnonzero((lon >= west) & (lon <= east) & (lat >= south) & (lat <= north))

    def cells(index, west, south, dx, dy):
        """The box and its rides, cut in four as long as there are too many."""
        if not len(index) or rides.visits[index].max() < min_visits:
            return
        if len(index) <= most or dx < 0.1:
            yield Box(*(round(float(v), 6) for v in (west, south, west + dx, south + dy)), len(index))
            return
        right, upper = lon[index] >= west + dx / 2, lat[index] >= south + dy / 2
        for a in (0, 1):
            for b in (0, 1):
                yield from cells(
                    index[(right == a) & (upper == b)], west + a * dx / 2, south + b * dy / 2, dx / 2, dy / 2
                )

    i, j = np.floor(lon[inside] / step[0]).astype(int), np.floor(lat[inside] / step[1]).astype(int)
    order = np.lexsort((j, i))
    i, j, inside = i[order], j[order], inside[order]
    starts = np.flatnonzero(np.r_[True, (i[1:] != i[:-1]) | (j[1:] != j[:-1])]) if len(i) else []
    out = []
    for a, z in zip(starts, [*starts[1:], len(i)]):
        out += cells(inside[a:z], i[a] * step[0], j[a] * step[1], *step)
    return sorted(out, key=lambda box: (box.west, box.south))


def part(items: list[Box], which: str) -> list[Box]:
    """ "2/8": the second of eight shares with about the same work each: the size of a box, plus
    something for each box."""
    n, of = (int(v) for v in which.split("/"))
    if not 1 <= n <= of:
        raise ValueError(f"--part {which}: must be like 1/8 to 8/8")
    if not items:
        return []
    weight = np.array([box.size for box in items], float)
    weight = weight / max(weight.sum(), 1) + 1 / len(items)
    middle = (np.cumsum(weight) - weight / 2) / weight.sum()
    return [box for box, at in zip(items, middle) if (n - 1) / of <= at < n / of]


def boundary(path: str | Path, inside_m: float = 300.0):
    """A boundary from GeoJSON (or .geojson.gz) in metres, pulled in a little: right on it the
    network of the extract ends."""
    opened = gzip.open if str(path).endswith(".gz") else open
    with opened(path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    features = data.get("features") or [data]
    area = shapely.union_all([shape(f.get("geometry") or f) for f in features])
    transform = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform
    return shapely.transform(area, transform, interleaved=False).buffer(-inside_m)


def area_of(box: Box, within, margin_m: float = 500.0):
    """Where a box looks for findings, metric: a little beyond its edge, inside `within`."""
    west, south, east, north = box.around(margin_m)
    corners = shapely.segmentize(shapely.box(west, south, east, north), 0.05)
    transform = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform
    area = shapely.transform(corners, transform, interleaved=False)
    return area if within is None else shapely.intersection(area, within)


# --- OSM extracts -----------------------------------------------------------


@dataclass(frozen=True)
class Osm:
    """The prepared OSM data: a small file with ids counted from 1, and the true ids beside it.

    Osmium keeps sets of ids in memory, as large as the largest id. With the true ids cutting
    out a single box takes 4 GB, with counted ones 0.1 GB.
    """

    folder: Path

    @property
    def file(self) -> Path:
        return self.folder / "ways.osm.pbf"

    @property
    def ids(self) -> Path:
        return self.folder / "ids"

    @property
    def as_of(self) -> date:
        return date.fromisoformat(json.loads((self.folder / "about.json").read_text())["as_of"])


def prepare(source: str | Path, folder: str | Path) -> Osm:
    """Filter and renumber an extract into `folder`, unless that has been done with this very file."""
    source, osm = Path(source), Osm(Path(folder))
    about = osm.folder / "about.json"
    state = {"source": source.name, "bytes": source.stat().st_size, "as_of": osm_date(source).isoformat()}
    state["filter"] = list(OSMIUM_FILTER)
    if about.exists() and json.loads(about.read_text()) == state:
        return osm
    osm.ids.mkdir(parents=True, exist_ok=True)
    about.unlink(missing_ok=True)
    filtered = osm.folder / "filtered.osm.pbf"
    _osmium("tags-filter", "--overwrite", "-o", str(filtered), str(source), *OSMIUM_FILTER)
    for old in osm.ids.iterdir():
        old.unlink()  # osmium would go on counting from an older run
    _osmium("renumber", "--overwrite", "-i", str(osm.ids), "-o", str(osm.file), str(filtered))
    filtered.unlink()
    about.write_text(json.dumps(state))
    return osm


def read_places(osm: Osm, work: Path) -> list[tuple]:
    """(name, kind, inhabitants, x, y) of all towns, villages and suburbs, to say where a finding is."""
    work.mkdir(parents=True, exist_ok=True)
    file = work / "places.osm.pbf"
    _osmium("tags-filter", "--overwrite", "-R", "-o", str(file), str(osm.file), PLACES)
    to_metres = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True)
    places = []
    for o in osmium.FileProcessor(str(file), osmium.osm.NODE):
        if "name" in o.tags:
            digits = "".join(c for c in o.tags.get("population", "") if c.isdigit())
            people = int(digits) if digits else {"city": 100_000, "town": 10_000}.get(o.tags["place"], 0)
            places.append((o.tags["name"], o.tags["place"], people, *to_metres.transform(o.lon, o.lat)))
    return places


def osm_date(pbf: str | Path) -> date:
    """The day the OSM data are from, as the extract itself says."""
    reader = osmium.io.Reader(str(pbf))
    stamp = reader.header().get("osmosis_replication_timestamp") or reader.header().get("timestamp")
    reader.close()
    if not stamp:
        raise ValueError(f"{pbf} does not say how old its data are")
    return date.fromisoformat(stamp[:10])


def cut(osm: Osm, wanted: list[Box], folder: Path) -> list[Path]:
    """One extract per box with 6 km around it, all in one pass over the file."""
    folder.mkdir(parents=True, exist_ok=True)
    files = [folder / f"{box.key}.osm.pbf" for box in wanted]
    config = folder / "extracts.json"
    config.write_text(
        json.dumps(
            {
                "directory": str(folder),
                "extracts": [
                    {"output": file.name, "output_format": "pbf", "bbox": list(box.around(MARGIN_M))}
                    for box, file in zip(wanted, files)
                ],
            }
        )
    )
    _osmium("extract", "--overwrite", "--strategy=complete_ways", "-c", str(config), str(osm.file))
    return files


def _osmium(*args) -> None:
    result = subprocess.run(["osmium", *map(str, args)], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"osmium {args[0]} failed: {result.stderr.strip()[-1500:]}")
