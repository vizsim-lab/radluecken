"""Signed cycle routes on ways that OSM closes to bicycles, for now those on farm tracks.

Both cannot be right. On a farm track it is nearly always the same question: does "no vehicles" (250)
hang at the entrance, which keeps bicycles out as well, or "no motor vehicles" (260), which does not?
So a record says where one gets onto these ways: there hangs the sign.
"""

from __future__ import annotations

import json
import math
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import combinations
from pathlib import Path

import numpy as np
import osmium
import shapely

from radluecken import classify, findings, regions, rules
from radluecken.findings import SHOWN_TAGS, TO_DEGREES, TO_METRES

KEEP = frozenset(k for k in rules.KEYS if not k.startswith("_")) | frozenset(
    "name ref footway crossing service construction foot motor_vehicle traffic_sign note fixme description "
    "opening_date check_date check_date:construction end_date bicycle:conditional access:conditional "
    "vehicle:conditional is_sidepath tracktype surface bridge tunnel area route building amenity".split()
)
STREETS = frozenset("trunk primary secondary tertiary unclassified residential living_street".split())
SIGN_M = 10.0  # behind the node where one turns in: about there the sign stands
NETWORKS = ("icn", "ncn", "rcn", "lcn")  # the long routes are named first
# The sketch on the website: half its height at most, and how much wider it is than high on a large screen.
SKETCH_M, OF_TRACKS_M, WIDE = 200.0, 400.0, 2.4

# --- Reading ----------------------------------------------------------------


@dataclass
class Ways:
    """Ways as flat arrays: the points of way i are offs[i]:offs[i + 1], in metres."""

    ref: np.ndarray
    tags: list
    edited: np.ndarray
    offs: np.ndarray
    node: np.ndarray
    x: np.ndarray
    y: np.ndarray

    @cached_property
    def lines(self) -> np.ndarray:
        n = np.diff(self.offs)
        return shapely.linestrings(np.stack([self.x, self.y], 1), indices=np.repeat(np.arange(len(n)), n))

    @cached_property
    def length(self) -> np.ndarray:
        return shapely.length(self.lines)

    def ends(self, i: int) -> tuple[int, int]:
        """The nodes at both ends of a way."""
        return int(self.node[self.offs[i]]), int(self.node[self.offs[i + 1] - 1])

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
    refs, edited, nodes, offs = array("q"), array("q"), array("q"), array("q", [0])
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
        nodes.extend(p[0] for p in points)
        lon.extend(p[1] for p in points)
        lat.extend(p[2] for p in points)
        offs.append(len(lon))
        tags.append(t)
    x, y = TO_METRES.transform(np.array(lon), np.array(lat)) if len(lon) else (np.empty(0), np.empty(0))
    refs, edited, offs, nodes = (np.array(a, np.int64) for a in (refs, edited, offs, nodes))
    return Ways(refs, tags, edited, offs, nodes, x, y)


def ways_around(osm: regions.Osm, work: Path, shapes, reach: float) -> Ways:
    """All ways within `reach` metres of these lines or areas."""
    area, cut, file = work / "area.geojson", work / "beside-plain.osm.pbf", work / "beside.osm.pbf"
    around = shapely.union_all(shapely.simplify(shapely.buffer(shapes, reach + 5, quad_segs=2), 2))
    around = shapely.transform(shapely.segmentize(around, 500), TO_DEGREES.transform, interleaved=False)
    shape = {"type": "Feature", "properties": {}, "geometry": json.loads(shapely.to_geojson(around))}
    area.write_text(json.dumps(shape))
    regions._osmium("extract", "--overwrite", "-s", "complete_ways", "-p", area, "-o", cut, osm.file)
    regions._osmium("add-locations-to-ways", "--overwrite", "-f", "pbf,locations_on_ways=true", "-o", file, cut)
    return read_ways(file, lambda t, _: "highway" in t)


def add_surroundings(records, osm: regions.Osm, work: Path) -> None:
    """The ways around every spot, for its sketch on the website. A farm track that is too long for it is
    shown where the sign hangs."""
    if not records:
        return
    work.mkdir(parents=True, exist_ok=True)
    shown = []
    for r in records:
        of_track = r["campaign"] == "farm_tracks"
        sign = next(iter(r.get("signs") or r.get("look_at") or []), None) if of_track else None
        spot, most_m = sign or r, OF_TRACKS_M if of_track else SKETCH_M
        shown.append(findings.window(r["geometry"], (spot["lon"], spot["lat"]), most_m, WIDE, whole=True))
    ways = ways_around(osm, work, [area for _, _, area in shown], 0)
    tree = shapely.STRtree(ways.lines)

    def near(area):
        for i in tree.query(area, predicate="intersects").tolist():
            yield ways.lines[i], ways.tags[i], rules.OPEN in verdict(ways.tags[i])

    for record, window in zip(records, shown):
        record["around"] = findings.surroundings(window, near)


def read_routes_file(osm: regions.Osm, work: Path) -> Path:
    """The relations of cycle routes with their ways, and the coordinates on the ways."""
    work.mkdir(parents=True, exist_ok=True)
    plain, file = work / "routes-plain.osm.pbf", work / "routes.osm.pbf"
    regions._osmium("tags-filter", "--overwrite", "-o", plain, osm.file, "r/route=bicycle")
    regions._osmium("add-locations-to-ways", "--overwrite", "-f", "pbf,locations_on_ways=true", "-o", file, plain)
    return file


class Routes:
    """The signed cycle routes: relations as (ref, tags), and way -> [(index of a relation, role)]."""

    def __init__(self, path: Path, wanted=lambda tags: True):
        self.relations, self.on = [], defaultdict(list)
        for o in osmium.FileProcessor(str(path), osmium.osm.RELATION):
            t = {k.k: k.v for k in o.tags}
            if t.get("type") != "route" or t.get("route") != "bicycle":
                continue
            if t.get("state") == "proposed" or t.get("proposed") == "yes" or not wanted(t):
                continue
            for m in o.members:
                if m.type == "w":
                    self.on[m.ref].append((len(self.relations), m.role))
            self.relations.append((o.id, t))

    def along(self, refs) -> list[tuple[int, dict]]:
        """The relations of these ways, the long routes first."""
        seen = {r for ref in refs for r, _ in self.on.get(ref, ())}

        def rank(relation):
            network = relation[1].get("network")
            return NETWORKS.index(network) if network in NETWORKS else len(NETWORKS)

        return sorted((self.relations[r] for r in seen), key=lambda r: (rank(r), r[1].get("name") or "~", r[0]))

    def names(self, refs) -> list[str]:
        return list(dict.fromkeys(t.get("name") or t.get("ref") or "?" for _, t in self.along(refs)))

    def networks(self, refs) -> list[str]:
        return sorted({t.get("network", "?") for _, t in self.along(refs)})


def relations_of(routes: Routes, refs) -> list[tuple[int, str | None]]:
    """(relation, name) of the routes on these ways, of those with the same name the first."""
    named = {}
    for ref, tags in routes.along(refs):
        named.setdefault(tags.get("name") or tags.get("ref"), ref)
    return [(ref, name) for name, ref in named.items()]


# --- Where a route is closed ------------------------------------------------


def verdict(tags) -> tuple[int, int]:
    """rules.verdict, also for members without highway=* (as network.read_pbf does it)."""
    if "highway" not in tags:
        other = "ferry" if tags.get("route") == "ferry" else "pier" if tags.get("man_made") == "pier" else None
        if other is None and tags.get("railway") == "platform":
            other = "platform"
        tags = tags | {"_other": other}
    return rules.verdict(tags)


def why_closed(ways: Ways, i: int, routes: Routes):
    """(reason, closed in every direction the route takes), None when it is open."""
    roles = {role for _, role in routes.on[int(ways.ref[i])]}
    fwd, bwd = verdict(ways.tags[i])
    used = [fwd] if roles == {"forward"} else [bwd] if roles == {"backward"} else [fwd, bwd]
    closed = [r for r in used if r != rules.OPEN]
    return (closed[0], len(closed) == len(used)) if closed else None


def group(ways: Ways, index, key) -> list[list[int]]:
    """Ways that share an end and the value of `key` belong to one spot."""
    parent, at = {i: i for i in index}, defaultdict(list)

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in index:
        for node in ways.ends(i):
            at[(node, key(i))].append(i)
    for same in at.values():
        for i in same[1:]:
            parent[root(i)] = root(same[0])
    out = defaultdict(list)
    for i in index:
        out[root(i)].append(i)
    return list(out.values())


def in_a_row(ways: Ways, index, key) -> tuple[list[list[tuple[int, bool]]], int]:
    """Ways in a row with the same value of `key`, from end to end: (way, whether that leads along it).
    Where three meet, each of them ends. The number of ways in rings comes second, they have no end."""
    at, same = defaultdict(list), {i: key(i) for i in index}
    for i in index:
        for node in ways.ends(i):
            at[node, same[i]].append(i)
    done, chains = set(), []
    for i in index:
        for node in ways.ends(i):
            if i in done or len(at[node, same[i]]) == 2:
                continue
            chain, here = [], i
            while True:
                first, last = ways.ends(here)
                chain.append((here, first == node))
                done.add(here)
                node = last if first == node else first
                both = at[node, same[i]]
                if len(both) != 2:
                    break
                here = both[0] if both[1] == here else both[1]
            chains.append(chain)
    return chains, len(index) - len(done)


def closed_kind(ways: Ways, spot, reason: int, as_of) -> tuple[str, bool]:
    """(kind, worth a task) of a spot on which the route is closed."""
    longest = max(spot, key=lambda i: ways.length[i])
    t, edited = ways.tags[longest], int(ways.edited[longest])
    name = rules.REASON[reason]
    if reason in (rules.DISMOUNT, rules.STEPS):
        return name, False
    if reason == rules.USE_SIDEPATH:
        return name, False  # the question is then why the route is not on the cycleway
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


# --- Farm tracks ------------------------------------------------------------


def farm_tracks(osm: regions.Osm, work: Path, within, known=frozenset()) -> tuple[list[dict], dict[str, int]]:
    """A record for every farm track on a cycle route that is closed to bicycles, and why others are none.

    `within` is a metric area, `known` are ways that another campaign asks about already.
    """
    file = read_routes_file(osm, work)
    routes = Routes(file)
    ways = read_ways(file, lambda t, ref: "highway" in t and ref in routes.on)
    true = {k: np.memmap(osm.ids / f"{k}.idx", np.int64, "r") for k in ("way", "relation")}
    closed = {i: why for i in range(len(ways.ref)) if (why := why_closed(ways, i, routes))}
    whole = [i for i, (_, every) in closed.items() if every]
    spots, dropped = [], Counter()
    for spot in group(ways, whole, lambda i: closed[i][0]):
        if closed_kind(ways, spot, closed[spot[0]][0], osm.as_of)[0] != "farm track":
            continue
        spot.sort(key=lambda i: -ways.length[i])
        says = {classify.sign_says(ways.tags[i]) for i in spot}
        if not shapely.contains(within, shapely.line_interpolate_point(ways.lines[spot[0]], 0.5, normalized=True)):
            dropped["outside"] += 1
        elif False in says and True not in says:
            dropped["a sign in OSM says so"] += 1
        elif any(classify.explained(ways.tags[i]) for i in spot):
            dropped["a note explains it"] += 1
        elif known & {int(true["way"][ways.ref[i] - 1]) for i in spot}:
            dropped["in another campaign"] += 1
        else:
            spots.append(spot)
    at = _meeting(osm, work, {int(n) for s in spots for i in s for n in ways.node[ways.offs[i] : ways.offs[i + 1]]})
    return [_record(ways, spot, routes, at, true, osm.as_of) for spot in spots], dict(dropped)


def _meeting(osm: regions.Osm, work: Path, nodes: set[int]) -> dict[int, list]:
    """node -> the ways that meet there, as (ref, tags)."""
    ids, file, at = work / "nodes.txt", work / "meeting.osm.pbf", defaultdict(list)
    if not nodes:
        return at
    ids.write_text("\n".join(f"n{n}" for n in sorted(nodes)))
    regions._osmium("getparents", "--overwrite", "-i", ids, "-o", file, osm.file)
    for o in osmium.FileProcessor(str(file), osmium.osm.WAY):
        if "highway" in o.tags:
            tags = {k.k: k.v for k in o.tags if k.k in KEEP}
            for node in {n.ref for n in o.nodes} & nodes:
                at[node].append((o.id, tags))
    return at


def _doors(ways: Ways, spot, at) -> tuple[list, list]:
    """The entrances of these ways, and their ends.

    One gets in at an end where a way leads on that is not closed itself, and in between where a
    street meets them. Entrances are (way, point, direction along the way, refs of the ways one
    comes from), ends (x, y).
    """
    mine, places = {int(ways.ref[i]) for i in spot}, defaultdict(list)
    for i in spot:
        for k in range(ways.offs[i], ways.offs[i + 1]):
            places[int(ways.node[k])].append((i, k))
    found, others, ends = [], [], []
    for node, here in places.items():
        outside = [(ref, tags) for ref, tags in at[node] if ref not in mine]
        doors = [
            (i, k, step, [ref for ref, _ in outside])
            for i, k in here
            for step in (1, -1)
            if ways.offs[i] <= k + step < ways.offs[i + 1]
        ]
        end = len(doors) == 1
        if end:
            ends.append((float(ways.x[here[0][1]]), float(ways.y[here[0][1]])))
        opened = not outside or any(rules.ACCESS not in verdict(tags) for _, tags in outside)
        if (end and opened) or any(tags["highway"] in STREETS for _, tags in outside):
            found += doors
        elif end:
            others += doors
    # A ring has no end, then its first point has to do.
    return found or others or [(spot[0], int(ways.offs[spot[0]]), 1, [])], ends


def _into(ways: Ways, i: int, k: int, step: int) -> tuple[float, float, float]:
    """The place SIGN_M behind point k of a way, or half way when it is short, and the direction there."""
    part = slice(k, ways.offs[i + 1]) if step > 0 else slice(ways.offs[i], k + 1)
    xy = np.stack([ways.x[part], ways.y[part]], 1)[::step]
    line = shapely.linestrings(xy)
    p = shapely.line_interpolate_point(line, min(SIGN_M, line.length / 2))
    return p.x, p.y, math.degrees(math.atan2(p.x - xy[0][0], p.y - xy[0][1])) % 360


def _record(ways: Ways, spot, routes: Routes, at, true, as_of) -> dict:
    refs = [int(ways.ref[i]) for i in spot]
    entrances, ends = _doors(ways, spot, at)
    doors = []
    for i, k, step, outside in entrances:
        x, y, into = _into(ways, i, k, step)
        lon, lat = findings._degrees(x, y)
        doors.append(
            {"lon": lon, "lat": lat, "into": round(into), "from": [int(true["way"][ref - 1]) for ref in outside]}
        )
    apart = max(combinations(ends, 2), key=lambda p: math.dist(*p), default=None)
    relations = relations_of(routes, refs)
    return {
        "id": f"way/{true['way'][refs[0] - 1]}@{classify.ACCESS}",
        "campaign": "farm_tracks",
        "kinds": [classify.ACCESS],
        "lon": doors[0]["lon"],
        "lat": doors[0]["lat"],
        "geometry": findings._geojson(ways.lines[spot]),
        "length": round(float(ways.length[spot].sum())),
        "route": {"start": findings._degrees(*apart[0]), "end": findings._degrees(*apart[1])} if apart else None,
        "elements": [
            {
                "type": "way",
                "id": int(true["way"][ways.ref[i] - 1]),
                "kind": classify.ACCESS,
                "metres": round(float(ways.length[i]), 1),
                "name": ways.tags[i].get("name"),
                "tags": {k: ways.tags[i][k] for k in SHOWN_TAGS if k in ways.tags[i]},
            }
            for i in spot
        ],
        "routes": [name for _, name in relations if name],
        "relations": [[int(true["relation"][ref - 1]), name] for ref, name in relations],
        "networks": routes.networks(refs),
        "entrances": doors,
        "as_of": as_of.isoformat(),
    }
