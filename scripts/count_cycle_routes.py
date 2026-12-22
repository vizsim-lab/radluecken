"""How many spots there are where a signed cycle route and the tags of the ways do not fit together.

    uv run python scripts/count_cycle_routes.py --osm data/osm --out cycle_routes

Three questions, answered with osmium from the prepared extract (regions.prepare), without rides:

    closed    the route runs on a way that `radluecken.rules` calls closed to bicycles
    no_path   a road says that its cycleway is mapped beside it, but nothing is there (all roads)
    on_road   the cycleway is there, but the route runs on the road

This only counts and draws samples, to decide whether campaigns are worth it. Nothing is uploaded.
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import re
import subprocess
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
import osmium
import pyproj
import shapely

from radluecken import classify, evidence, findings, paths, regions, rules
from radluecken.network import METRIC_CRS

ROADS = frozenset(
    "primary primary_link secondary secondary_link tertiary tertiary_link unclassified residential living_street "
    "trunk trunk_link service road".split()
)
SIDES = {"cycleway:left": "L", "cycleway:right": "R", "cycleway:both": "LR"}
DUTY = ("bicycle", "bicycle:forward", "bicycle:backward")  # use_sidepath: the cycleway is compulsory
STEP_M = 10.0  # between the points along a road at which one looks for a cycleway
REACH_M = 30.0  # from the middle of the road to the cycleway
PARALLEL = np.cos(np.radians(25))
MISSING_SHARE = 0.3  # of a road without a cycleway where it should be
MIN_MISSING_M = 50.0  # shorter ones are mostly junctions
SIGN_REACH_M = 25.0
ALLOW = {"237", "240", "241", "1022-10", "251", "260"}  # 251 and 260 are for motor vehicles only

KEEP = frozenset(k for k in rules.KEYS if not k.startswith("_")) | frozenset(
    "name ref footway crossing service construction foot motor_vehicle traffic_sign note fixme description "
    "opening_date check_date check_date:construction end_date bicycle:conditional access:conditional "
    "vehicle:conditional is_sidepath tracktype surface bridge tunnel area route building amenity".split()
)

TO_METRES = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True)
TO_DEGREES = pyproj.Transformer.from_crs(METRIC_CRS, 4326, always_xy=True)


# --- Reading ----------------------------------------------------------------


@dataclass
class Ways:
    """Ways as flat arrays: the points of way i are offs[i]:offs[i + 1], in metres."""

    ref: np.ndarray
    tags: list
    edited: np.ndarray
    first: np.ndarray  # end nodes
    last: np.ndarray
    offs: np.ndarray
    x: np.ndarray
    y: np.ndarray

    @cached_property
    def lines(self) -> np.ndarray:
        n = np.diff(self.offs)
        return shapely.linestrings(np.stack([self.x, self.y], 1), indices=np.repeat(np.arange(len(n)), n))

    @cached_property
    def length(self) -> np.ndarray:
        return shapely.length(self.lines)

    def segments(self):
        """(from, to, way) of every piece between two points."""
        way = np.repeat(np.arange(len(self.ref)), np.diff(self.offs))
        s = np.flatnonzero(way[:-1] == way[1:])
        p = np.stack([self.x, self.y], 1)
        return p[s], p[s + 1], way[s]


CELL = 200  # cells per degree, about 350 by 550 m


def cells_around(lines) -> set:
    """The cells these metric lines lie in, and their neighbours."""
    lon, lat = TO_DEGREES.transform(*shapely.get_coordinates(shapely.segmentize(lines, 200)).T)
    at = set(zip((lon * CELL).astype(int).tolist(), (lat * CELL).astype(int).tolist()))
    return {(x + dx, y + dy) for x, y in at for dx in (-1, 0, 1) for dy in (-1, 0, 1)}


def read_ways(path: Path, wanted, cells: set | None = None) -> Ways:
    """The ways of a file with coordinates for which wanted(tags, ref) holds, only those in `cells`."""
    refs, edited, first, last, offs = array("q"), array("q"), array("q"), array("q"), array("q", [0])
    lon, lat, tags = array("d"), array("d"), []
    once = {}.setdefault
    for o in osmium.FileProcessor(str(path), osmium.osm.WAY):
        t = {once(k.k, k.k): once(k.v, k.v) for k in o.tags if k.k in KEEP or k.k in ("man_made", "railway")}
        if not wanted(t, o.id):
            continue
        points = [(n.ref, n.lon, n.lat) for n in o.nodes if n.location.valid()]
        if len(points) < 2:
            continue
        if cells is not None and not any((int(x * CELL), int(y * CELL)) in cells for _, x, y in points):
            continue
        refs.append(o.id)
        edited.append(int(o.timestamp.timestamp()))
        first.append(points[0][0])
        last.append(points[-1][0])
        lon.extend(p[1] for p in points)
        lat.extend(p[2] for p in points)
        offs.append(len(lon))
        tags.append(t)
    x, y = TO_METRES.transform(np.array(lon), np.array(lat)) if len(lon) else (np.empty(0), np.empty(0))
    refs, edited, first, last, offs = (np.array(a, np.int64) for a in (refs, edited, first, last, offs))
    return Ways(refs, tags, edited, first, last, offs, x, y)


def read_routes(path: Path):
    """(relations as (ref, tags), way -> [(relation index, role)]) of all signed cycle routes."""
    relations, on = [], defaultdict(list)
    for o in osmium.FileProcessor(str(path), osmium.osm.RELATION):
        t = {k.k: k.v for k in o.tags}
        if t.get("type") != "route" or t.get("route") != "bicycle":
            continue
        if t.get("state") == "proposed" or t.get("proposed") == "yes":
            continue
        for m in o.members:
            if m.type == "w":
                on[m.ref].append((len(relations), m.role))
        relations.append((o.id, t))
    return relations, on


def cut(osm: regions.Osm, work: Path) -> dict[str, Path]:
    """Small files with the coordinates on the ways, so that nothing has to look up nodes."""
    work.mkdir(parents=True, exist_ok=True)
    files = {name: work / f"{name}.osm.pbf" for name in ("located", "routes", "claims", "cycleways", "paths", "lanes")}
    form = ("--overwrite", "-f", "pbf,locations_on_ways=true", "-o")
    _osmium("add-locations-to-ways", *form, files["located"], osm.file)
    source = files["located"]
    _osmium("tags-filter", *form, files["routes"], source, "r/route=bicycle")
    claims = [f"w/{k}=separate" for k in ("cycleway", *SIDES)] + [f"w/{k}=use_sidepath" for k in DUTY]
    _osmium("tags-filter", "-R", *form, files["claims"], source, *claims)
    allowed = "w/bicycle=designated,yes,official,permissive"
    _osmium("tags-filter", "-R", *form, files["cycleways"], source, "w/highway=cycleway", allowed)
    _osmium("tags-filter", "-R", *form, files["paths"], source, "w/highway=cycleway,path,footway")
    lanes = "w/highway=track,service,residential,unclassified,living_street"
    _osmium("tags-filter", "-R", *form, files["lanes"], source, lanes)
    return files


def _osmium(*args) -> None:
    result = subprocess.run(["osmium", *map(str, args)], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"osmium {args[0]} failed: {result.stderr.strip()[-1500:]}")


# --- What the tags say ------------------------------------------------------


def verdict(tags) -> tuple[int, int]:
    """rules.verdict, also for members without highway=* (as network.read_pbf does it)."""
    if "highway" not in tags:
        other = "ferry" if tags.get("route") == "ferry" else "pier" if tags.get("man_made") == "pier" else None
        if other is None and tags.get("railway") == "platform":
            other = "platform"
        tags = tags | {"_other": other}
    return rules.verdict(tags)


def is_cycleway(tags, _=None) -> bool:
    """Whether this can be the cycleway beside a road."""
    highway = tags.get("highway")
    if highway == "cycleway":
        return rules.OPEN in rules.verdict(tags)
    if highway == "service":
        return tags.get("bicycle") == "designated"
    return highway in ("path", "footway", "track", "pedestrian") and tags.get("bicycle") in (
        "designated",
        "yes",
        "official",
        "permissive",
    )


def claimed(tags) -> str:
    """The sides on which a road says its cycleway is mapped beside it; X: on one of them."""
    sides = "".join(v for k, v in SIDES.items() if tags.get(k) == "separate")
    if not sides and (tags.get("cycleway") == "separate" or compulsory(tags)):
        return "X"
    return "".join(sorted(set(sides)))


def compulsory(tags) -> bool:
    return any(tags.get(k) == "use_sidepath" for k in DUTY)


def blue_sign(tags) -> bool:
    """Whether traffic_sign=* has one of the blue signs that make a cycleway compulsory."""
    return bool(re.search(r"(?<![\d.\-\[])(237|240|241)(-\d+)?(?![\d\]])", tags.get("traffic_sign") or ""))


def osmose(tags) -> bool:
    """Whether Osmose reports a way like this on a cycle route (item 3240, class 1)."""
    if tags.get("route") == "ferry" or tags.get("building", "no") != "no" or "amenity" in tags:
        return False
    if "bicycle:conditional" in tags or tags.get("cycleway", "no") != "no":
        return False
    highway, bicycle = tags.get("highway"), tags.get("bicycle")
    if highway is None or bicycle in ("no", "false", "private", "discouraged"):
        return True
    return highway in ("footway", "pedestrian", "trunk", "motorway", "trunk_link", "motorway_link") and (
        bicycle not in ("yes", "permissive", "true", "designated", "shoulder", "dismount")
    )


# --- Beside a road ----------------------------------------------------------


class Beside:
    """Finds the ways that run along a road, by side."""

    def __init__(self, ways: Ways):
        self.a, self.b, self.way = ways.segments()
        self.d = self.b - self.a
        self.norm = np.maximum(np.hypot(*self.d.T), 1e-6)
        self.ref = ways.ref
        self.tree = shapely.STRtree(shapely.linestrings(np.stack([self.a, self.b], 1)))

    def shares(self, roads: Ways, index, reach: float = REACH_M, pairs=None):
        """For every road of `index`: points looked at, share with a way on the left, on the right, on
        either side. `pairs` collects (road, way, side) when given."""
        index = np.asarray(index)
        lines, length = roads.lines[index], roads.length[index]
        n = np.maximum(1, np.round(length / STEP_M)).astype(int)
        found = np.zeros((3, len(index)))
        # In chunks of about 200,000 points, to keep the memory small.
        for part in np.split(np.arange(len(index)), np.flatnonzero(np.diff(np.cumsum(n) // 200_000)) + 1):
            if len(part) == 0:
                continue
            road = np.repeat(part, n[part])
            step = np.concatenate([np.arange(k) for k in n[part]])
            at, line, l = (step + 0.5) * length[road] / n[road], lines[road], length[road]
            p = shapely.get_coordinates(shapely.line_interpolate_point(line, at))
            u = shapely.get_coordinates(shapely.line_interpolate_point(line, np.minimum(at + 1, l)))
            u = u - shapely.get_coordinates(shapely.line_interpolate_point(line, np.maximum(at - 1, 0)))
            u /= np.maximum(np.hypot(*u.T), 1e-6)[:, None]
            i, j = self.tree.query(shapely.points(p), predicate="dwithin", distance=reach)
            keep = np.abs((self.d[j] * u[i]).sum(1)) / self.norm[j] >= PARALLEL
            keep &= self.ref[self.way[j]] != roads.ref[index[road[i]]]
            i, j = i[keep], j[keep]
            t = np.clip(((p[i] - self.a[j]) * self.d[j]).sum(1) / self.norm[j] ** 2, 0, 1)
            v = self.a[j] + t[:, None] * self.d[j] - p[i]
            across, along = u[i, 0] * v[:, 1] - u[i, 1] * v[:, 0], (u[i] * v).sum(1)
            keep = (np.abs(along) <= 6) & (np.abs(across) >= 1)
            i, j, left = i[keep], j[keep], across[keep] > 0
            hit = np.zeros((3, len(road)), bool)
            hit[0, i[left]] = hit[1, i[~left]] = hit[2, i] = True
            for side in range(3):
                found[side] += np.bincount(road, hit[side], len(index))
            if pairs is not None:
                pairs.append(np.unique(np.stack([index[road[i]], self.way[j], left]), axis=1))
        return n, *(found / n)


def missing_share(sides: str, left, right, either) -> float:
    if sides == "X":
        return 1 - either
    return max(1 - (left if side == "L" else right) for side in sides)


# --- Spots ------------------------------------------------------------------


def group(ways: Ways, index, key) -> list[list[int]]:
    """Ways that share an end and the value of `key` belong to one spot."""
    parent, at = {i: i for i in index}, defaultdict(list)

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in index:
        for node in (int(ways.first[i]), int(ways.last[i])):
            at[(node, key(i))].append(i)
    for same in at.values():
        for i in same[1:]:
            parent[root(i)] = root(same[0])
    out = defaultdict(list)
    for i in index:
        out[root(i)].append(i)
    return list(out.values())


class Routes:
    def __init__(self, relations, on):
        self.relations, self.on = relations, on

    def names(self, refs) -> list[str]:
        seen = {r for ref in refs for r, _ in self.on.get(ref, ())}
        return sorted({self.relations[r][1].get("name") or self.relations[r][1].get("ref") or "?" for r in seen})

    def networks(self, refs) -> list[str]:
        return sorted({self.relations[r][1].get("network", "?") for ref in refs for r, _ in self.on.get(ref, ())})


def why_closed(ways: Ways, i: int, routes: Routes):
    """(reason, closed in every direction the route takes), None when it is open."""
    roles = {role for _, role in routes.on[int(ways.ref[i])]}
    fwd, bwd = verdict(ways.tags[i])
    used = [fwd] if roles == {"forward"} else [bwd] if roles == {"backward"} else [fwd, bwd]
    closed = [r for r in used if r != rules.OPEN]
    return (closed[0], len(closed) == len(used)) if closed else None


def closed_kind(ways: Ways, spot, reason: int, as_of) -> tuple[str, bool]:
    """(kind, worth a task) of a spot on which the route is closed."""
    longest = max(spot, key=lambda i: ways.length[i])
    t, edited = ways.tags[longest], int(ways.edited[longest])
    name = rules.REASON[reason]
    if reason in (rules.DISMOUNT, rules.STEPS):
        return name, False
    if reason == rules.USE_SIDEPATH:
        return name, False  # that is the question of on_road
    shut = reason == rules.CONSTRUCTION or any(ways.tags[i].get("access") == "no" for i in spot)
    if shut and reason in (rules.CONSTRUCTION, rules.ACCESS, rules.FORBIDDEN):
        if classify.maintained(t, edited, as_of) or classify.explained(t):
            return "works", False
        return "old closure", True
    if t.get("bicycle:conditional"):
        return "hours", False
    if reason == rules.ACCESS:
        value = t.get("vehicle") or t.get("access") or ""
        return ("farm track" if "agricultural" in value or "forestry" in value else "access"), True
    if reason == rules.FOOTWAY:
        return ("crossing" if t.get("footway") == "crossing" else "footway"), True
    return name, True


def path_kind(sides: str, oneway: bool, l30, r30, l60, r60, lx, rx, ll, rl) -> str:
    """What is wrong where a cycleway is missing beside a road: from the shares of the road with a
    cycleway within 30 m and 60 m, a path without bicycle=* and a lane, each on the left and right."""
    if not oneway:
        if "L" in sides and "R" in sides and max(l30, r30) >= 0.7:
            return "one side only"
        if sides in ("L", "R") and max(l30, r30) >= 0.7:
            return "other side"
    look = [k for k, side in enumerate("LR") if side in sides] or [0, 1]
    if max((l60, r60)[k] for k in look) >= 0.7:
        return "further away"
    if max((lx, rx)[k] for k in look) >= 0.6:
        return "path without bicycle=*"
    if max((ll, rl)[k] for k in look) >= 0.6:
        return "lane beside it"  # a farm track or side street takes the bicycles
    return "nothing there"


NO_PATH_TASKS = ("one side only", "other side", "path without bicycle=*", "nothing there")


# --- The count --------------------------------------------------------------


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--osm", type=Path, default=paths.OSM, help="folder of regions.prepare")
    parser.add_argument("--signs", type=Path, default=paths.SIGNS)
    parser.add_argument("--known", type=Path, help="findings.json of the running campaigns")
    parser.add_argument("--work", type=Path, default=paths.WORK / "cycle_routes")
    parser.add_argument("--out", type=Path, default=paths.ROOT / "cycle_routes")
    parser.add_argument("--samples", type=int, default=24, help="per kind of question, to look at")
    args = parser.parse_args(argv)

    osm, summary = regions.Osm(args.osm), {}
    as_of = osm.as_of
    true_way, true_relation = (np.memmap(osm.ids / f"{what}.idx", np.int64, "r") for what in ("way", "relation"))
    files = cut(osm, args.work)
    print({k: f"{f.stat().st_size / 1e6:.0f} MB" for k, f in files.items()}, flush=True)
    germany = regions.boundary(paths.BOUNDARY, inside_m=0)
    shapely.prepare(germany)

    relations, on = read_routes(files["routes"])
    routes = Routes(relations, on)
    members = read_ways(files["routes"], lambda t, ref: ref in on)
    print(f"{len(relations)} cycle routes, {len(members.ref)} ways", flush=True)
    summary |= {
        "osm": as_of.isoformat(),
        "routes": len(relations),
        "route_ways": len(members.ref),
        "route_km": round(float(members.length.sum()) / 1000),
    }

    known = set()
    if args.known:
        for r in json.loads(args.known.read_text(encoding="utf-8"))["records"]:
            if r["campaign"] == "gaps":
                known |= {e["id"] for e in r["elements"] if e["type"] == "way"}

    def record(ways: Ways, spot, case, kind, **more):
        longest = max(spot, key=lambda i: ways.length[i])
        mid = shapely.line_interpolate_point(ways.lines[longest], 0.5, normalized=True)
        if not shapely.contains(germany, mid):
            return None
        lon, lat = TO_DEGREES.transform(mid.x, mid.y)
        refs = [int(ways.ref[i]) for i in spot]
        box = shapely.total_bounds(ways.lines[spot])
        return {
            "case": case,
            "kind": kind,
            "lon": round(lon, 6),
            "lat": round(lat, 6),
            "metres": round(float(ways.length[spot].sum()), 1),
            "way": int(true_way[ways.ref[longest] - 1]),
            "ways": [int(true_way[r - 1]) for r in refs],
            "tags": {k: v for k, v in ways.tags[longest].items() if k in KEEP},
            "routes": routes.names(refs),
            "networks": routes.networks(refs),
            "known": any(int(true_way[r - 1]) in known for r in refs),
            "refs": refs,
            "box": [round(float(v), 1) for v in box],
        } | more

    spots = []

    # 1. The route is closed to bicycles.
    closed = {i: v for i in range(len(members.ref)) if (v := why_closed(members, i, routes))}
    whole = [i for i, (_, every) in closed.items() if every]
    outside = 0
    for spot in group(members, whole, lambda i: closed[i][0]):
        kind, task = closed_kind(members, spot, closed[spot[0]][0], as_of)
        says = [classify.sign_says(members.tags[i]) for i in spot]
        r = record(
            members,
            spot,
            "closed",
            kind,
            task=task,
            osmose=any(osmose(members.tags[i]) for i in spot),
            sign_on_way=True if True in says else False if False in says else None,
        )
        outside += r is None
        spots += [r] if r else []
    streets = ("residential", "living_street", "unclassified", "tertiary", "pedestrian")
    against = [
        i
        for i, (reason, every) in closed.items()
        if not every
        and reason == rules.ONEWAY
        and members.tags[i].get("highway") in streets
        and "oneway:bicycle" not in members.tags[i]
    ]
    summary["oneway streets with a route in both directions"] = len(group(members, against, lambda i: 0))

    # 2. Roads that say their cycleway is mapped beside them.
    roads = read_ways(files["claims"], lambda t, _: t.get("highway") in ROADS and claimed(t))
    near = shapely.STRtree(roads.lines)
    cycleways = read_ways(files["cycleways"], is_cycleway)
    cycleways = pick(cycleways, near.query(cycleways.lines, predicate="dwithin", distance=70.0)[0])
    print(f"{len(roads.ref)} roads with a cycleway of its own, {len(cycleways.ref)} cycleways near them", flush=True)
    beside, pairs = Beside(cycleways), []
    every = np.arange(len(roads.ref))
    n, left, right, either = beside.shares(roads, every, pairs=pairs)
    sides = [claimed(t) for t in roads.tags]
    missing = np.array([missing_share(s, *v) for s, *v in zip(sides, left, right, either)])
    on_route = np.array([int(ref) in on for ref in roads.ref])
    summary |= {
        "roads": len(roads.ref),
        "roads_km": round(float(roads.length.sum()) / 1000),
        "roads_on_routes": int(on_route.sum()),
        "roads_on_routes_km": round(float(roads.length[on_route].sum()) / 1000),
    }

    # 2a. Nothing beside them.
    lost = [
        g
        for g in group(roads, np.flatnonzero(missing > MISSING_SHARE).tolist(), lambda i: roads.tags[i].get("name"))
        if (missing[g] * roads.length[g]).sum() >= MIN_MISSING_M
    ]
    of = sorted({i for g in lost for i in g})
    around = shapely.STRtree(roads.lines[of])
    shut = read_ways(files["paths"], lambda t, _: not is_cycleway(t), cells_around(roads.lines[of]))
    shut = pick(shut, around.query(shut.lines, predicate="dwithin", distance=40.0)[0])
    lanes = read_ways(files["lanes"], lambda t, _: rules.OPEN in rules.verdict(t), cells_around(roads.lines[of]))
    lanes = pick(lanes, around.query(lanes.lines, predicate="dwithin", distance=40.0)[0])
    _, l60, r60, _ = beside.shares(roads, of, reach=60.0)
    _, lx, rx, _ = Beside(shut).shares(roads, of)
    _, ll, rl, _ = Beside(lanes).shares(roads, of)
    place = {i: k for k, i in enumerate(of)}
    for g in lost:
        k, w = [place[i] for i in g], n[g] / n[g].sum()
        shares = [float((v * w).sum()) for v in (left[g], right[g], l60[k], r60[k], lx[k], rx[k], ll[k], rl[k])]
        oneway = all(roads.tags[i].get("oneway") in ("yes", "-1", "1", "true") for i in g)
        kind = path_kind("".join(sorted({s for i in g for s in sides[i]})), oneway, *shares)
        longest = roads.tags[max(g, key=lambda i: roads.length[i])]
        if longest.get("junction") in ("roundabout", "circular") or longest["highway"].endswith("_link"):
            kind = "roundabout or ramp"
        r = record(
            roads,
            g,
            "no_path",
            kind,
            task=kind in NO_PATH_TASKS,
            missing=round(float((missing[g] * roads.length[g]).sum())),
            sides="".join(sorted({s for i in g for s in sides[i]})),
            on_route=bool(on_route[g].any()),
            compulsory=any(compulsory(roads.tags[i]) for i in g),
        )
        outside += r is None
        spots += [r] if r else []

    # 2b. The cycleway is there, the route is not on it.
    along = defaultdict(set)
    for part in pairs:
        for road, way, is_left in part.T.tolist():
            if on_route[road] and (sides[road] == "X" or ("L" if is_left else "R") in sides[road]):
                along[road].add(int(cycleways.ref[way]))
    row = {int(ref): i for i, ref in enumerate(cycleways.ref)}

    def with_blue_sign(spot) -> float:
        """Share of the cycleways beside a spot, by length, that carry a blue sign in OSM."""
        ways = sorted({row[ref] for i in spot for ref in along[i]})
        total = sum(cycleways.length[k] for k in ways)
        return float(sum(cycleways.length[k] for k in ways if blue_sign(cycleways.tags[k])) / max(total, 1e-6))

    beside_route, both = [], 0
    for i in np.flatnonzero(on_route & (missing <= MISSING_SHARE)).tolist():
        mine = {r for r, _ in on[int(roads.ref[i])]}
        if any(r in mine for ref in along[i] for r, _ in on.get(ref, ())):
            both += 1
        else:
            beside_route.append(i)
    summary["roads whose cycleway is on the route as well"] = both
    for strict in (True, False):
        chosen = [i for i in beside_route if compulsory(roads.tags[i]) == strict]
        for g in group(roads, chosen, lambda i: roads.tags[i].get("name") or roads.tags[i].get("ref")):
            longest = max(g, key=lambda i: roads.length[i])
            kind = "compulsory" if strict else roads.tags[longest].get("bicycle", "untagged")
            w = n[g] / n[g].sum()
            r = record(
                roads,
                g,
                "on_road",
                kind,
                task=strict,
                two_sided=bool((left[g] * w).sum() >= 0.7 and (right[g] * w).sum() >= 0.7),
                blue=round(with_blue_sign(g), 2),
                junction=roads.tags[longest].get("junction"),
            )
            outside += r is None
            spots += [r] if r else []
    summary["spots outside Germany"] = outside

    # What else is known about them.
    findings.name_places(spots, regions.read_places(osm, args.work))
    if any(args.signs.glob("*.parquet")):
        points, _, numbers, _, _ = evidence.read_signs(args.signs, as_of)
        shapes = [shapely.union_all(way_lines(members if s["case"] == "closed" else roads, s["refs"])) for s in spots]
        i, j = shapely.STRtree(points).query(shapes, predicate="dwithin", distance=SIGN_REACH_M)
        seen = defaultdict(set)
        for a, b in zip(i.tolist(), j.tolist()):
            seen[a].add(str(numbers[b]))
        for k, s in enumerate(spots):
            s["signs"] = sorted(seen[k])

    save(spots, summary, osm, args)


def way_lines(ways: Ways, refs):
    if not hasattr(ways, "_row"):
        ways._row = {int(r): i for i, r in enumerate(ways.ref)}
    return ways.lines[[ways._row[r] for r in refs]]


def pick(ways: Ways, rows) -> Ways:
    """Only these ways."""
    rows = np.unique(rows)
    n = np.diff(ways.offs)[rows]
    points = np.repeat(ways.offs[rows], n) + np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
    return Ways(
        ways.ref[rows],
        [ways.tags[i] for i in rows.tolist()],
        ways.edited[rows],
        ways.first[rows],
        ways.last[rows],
        np.concatenate([[0], np.cumsum(n)]).astype(np.int64),
        ways.x[points],
        ways.y[points],
    )


def save(spots, summary, osm, args) -> None:
    """The numbers, all spots, and the surroundings of some to look at."""
    args.out.mkdir(parents=True, exist_ok=True)
    table = defaultdict(lambda: {"spots": 0, "km": 0.0, "task": 0})
    for s in spots:
        for key in (s["case"], f"{s['case']}: {s['kind']}"):
            table[key]["spots"] += 1
            table[key]["km"] += s["metres"] / 1000
            table[key]["task"] += s["task"]
    tasks = [s for s in spots if s["task"]]
    closed = [s for s in tasks if s["case"] == "closed"]
    no_path = [s for s in tasks if s["case"] == "no_path"]
    summary["table"] = {k: v | {"km": round(v["km"], 1)} for k, v in sorted(table.items())}
    summary["closed, tasks"] = {
        "spots": len(closed),
        "km": round(sum(s["metres"] for s in closed) / 1000),
        "reported by Osmose": sum(s["osmose"] for s in closed),
        "in a running campaign": sum(s["known"] for s in closed),
        "sign that allows bicycles close by": sum(bool(ALLOW & set(s.get("signs", ()))) for s in closed),
        "sign on the way allows bicycles": sum(s["sign_on_way"] is True for s in closed),
        "shorter than 30 m": sum(s["metres"] < 30 for s in closed),
        "not reported by Osmose, by kind": dict(Counter(s["kind"] for s in closed if not s["osmose"]).most_common()),
    }
    summary["no_path, tasks"] = {
        "spots": len(no_path),
        "on a route": sum(s["on_route"] for s in no_path),
        "on a route, by kind": dict(Counter(s["kind"] for s in no_path if s["on_route"]).most_common()),
    }
    strict = [s for s in tasks if s["case"] == "on_road"]
    summary["on_road, compulsory"] = {
        "spots": len(strict),
        "from 50 m": sum(s["metres"] >= 50 for s in strict),
        "cycleway on both sides": sum(s["two_sided"] for s in strict),
        "from 50 m, no roundabout, one side": sum(
            s["metres"] >= 50 and not s["two_sided"] and not s["junction"] for s in strict
        ),
        "networks": dict(Counter(n for s in strict for n in s["networks"]).most_common(8)),
    }
    loose = [s for s in spots if s["case"] == "on_road" and s["kind"] != "compulsory" and s["blue"] >= 0.5]
    summary["on_road, use_sidepath missing but blue sign on the cycleway"] = {
        "spots": len(loose),
        "from 50 m": sum(s["metres"] >= 50 for s in loose),
        "km": round(sum(s["metres"] for s in loose) / 1000),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    chooser, per = random.Random(1), defaultdict(list)
    for s in spots:
        if s["task"] or s["case"] == "on_road":
            per[(s["case"], s["kind"] if s["case"] == "closed" else s["task"])].append(s)
    samples = [s for same in per.values() for s in chooser.sample(same, min(args.samples, len(same)))]
    for s in spots:
        s["sample"] = False
    for s in samples:
        s["sample"] = True
    windows = []
    for s in samples:
        west, south, east, north = s["box"]
        half = float(np.clip(max(east - west, north - south) / 2 + 45, 70, 260))
        x, y = TO_METRES.transform(s["lon"], s["lat"])
        corners = shapely.segmentize(shapely.box(x - half, y - half, x + half, y + half), 100)
        windows.append(shapely.transform(corners, TO_DEGREES.transform, interleaved=False))
    area = args.work / "samples.geojson"
    shape = json.loads(shapely.to_geojson(shapely.union_all(windows)))
    area.write_text(json.dumps({"type": "Feature", "properties": {}, "geometry": shape}))
    _osmium("extract", "--overwrite", "-s", "complete_ways", "-p", area, "-o", args.out / "samples.osm.pbf", osm.file)
    with gzip.open(args.out / "spots.ndjson.gz", "wt", encoding="utf-8") as f:
        for s in spots:
            f.write(json.dumps({k: v for k, v in s.items() if k != "refs" or s["sample"]}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
