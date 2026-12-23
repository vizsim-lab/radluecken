"""Signed cycle routes on a road that is closed to bicycles because of the cycleway beside it.

`bicycle=use_sidepath` says that the cycleway is compulsory, so no route can run on the road. Where the
cycleway is mapped on its own and leads from one end of the road to the other, the route belongs there.
For each direction this looks for that way, on the right-hand side if there is one on both, and the
record names what has to go into the route.
"""

from __future__ import annotations

import heapq
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby
from pathlib import Path

import numpy as np
import shapely

from radluecken import findings, regions, rules
from radluecken.cycle_routes import Routes, Ways, read_routes_file, read_ways, verdict
from radluecken.findings import SHOWN_TAGS, TO_DEGREES

KIND = "on_road"
REACH_M = 40.0  # from the road to its cycleway
MIN_M = 100.0  # shorter ones are mostly crossings, or the tags of the road change all the time
START_M = 30.0  # so far from the end of the road one may get onto the cycleway
STEP_M = 20.0  # cycleways get a point at least this often, to get on and off anywhere
DETOUR, DETOUR_M = 1.3, 40.0  # so much longer than the road may the cycleway be
SHARE = 0.6  # of the way beside the road has to be a cycleway
PATH, STREET, LEFT = 1.5, 2.0, 1.3  # so much more counts a metre that is no cycleway, or on the left
SAME = 0.8  # share of the way that is the same in both directions
USED_M = 3.0  # a way that is touched for less does not belong into the route
ALREADY = 0.6  # share of the cycleway that is on a route when only the road has to go out of it
LONGER_M = 25.0  # a cycleway that goes on for so much more may have to be split
AHEAD_M, CLOSE_M = (20.0, 30.0, 40.0), 25.0  # is there a cycleway behind the end of the road, too


def search(osm: regions.Osm, work: Path, within, known=frozenset()) -> tuple[list[dict], dict[str, int]]:
    """A record for every road that a cycle route should leave for the cycleway beside it, and why others
    are none. `within` is a metric area, `known` are ways that another campaign asks about already."""
    file = read_routes_file(osm, work)
    routes = Routes(file, _signposted)
    closed = read_ways(file, lambda t, ref: "highway" in t and ref in routes.on and _closed(t, routes.on[ref]))
    if not len(closed.ref):
        return [], {}
    roads = Roads(_surroundings(osm, work, closed.lines), routes)
    true = {k: np.memmap(osm.ids / f"{k}.idx", np.int64, "r") for k in ("way", "relation")}
    records, dropped = [], Counter()
    chains, dropped["ring"] = roads.chains()
    for chain in chains:
        length = float(sum(roads.ways.length[i] for i, _ in chain))
        if length < MIN_M:
            dropped["short"] += 1
        elif not shapely.contains(within, _middle(roads.ways, chain)):
            dropped["outside"] += 1
        elif known & {int(true["way"][roads.ways.ref[i] - 1]) for i, _ in chain}:
            dropped["in another campaign"] += 1
        elif (beside := roads.cycleways(chain, length)) is None:
            dropped["no cycleway from end to end"] += 1
        else:
            records.append(_record(roads, chain, length, beside, true, osm.as_of))
    return records, {why: n for why, n in dropped.items() if n}


def _signposted(tags) -> bool:
    """A route with a name but no network is a race, or a tour that someone likes: it may stay on the road.
    Those with neither are pieces of the Radverkehrsnetz NRW."""
    return "network" in tags or not tags.get("name")


def _along(roles) -> set[bool]:
    """In which directions routes with these roles take a way: along it (True), against it (False)."""
    roles = set(roles)
    return ({True} if roles != {"backward"} else set()) | ({False} if roles != {"forward"} else set())


def _directions(tags, on) -> dict[bool, int]:
    """The same for the routes on a way -> why it is closed in that direction."""
    fwd, bwd = verdict(tags)
    return {along: fwd if along else bwd for along in _along(role for _, role in on)}


def _closed(tags, on) -> bool:
    """Whether use_sidepath closes a road, and it is open in no direction that a route takes."""
    why = _directions(tags, on).values()
    return rules.USE_SIDEPATH in why and rules.OPEN not in why


def _surroundings(osm: regions.Osm, work: Path, lines) -> Ways:
    """All ways close to these roads."""
    area, cut, file = work / "area.geojson", work / "beside-plain.osm.pbf", work / "beside.osm.pbf"
    around = shapely.union_all(shapely.simplify(shapely.buffer(lines, REACH_M + 5, quad_segs=2), 2))
    around = shapely.transform(shapely.segmentize(around, 500), TO_DEGREES.transform, interleaved=False)
    shape = {"type": "Feature", "properties": {}, "geometry": json.loads(shapely.to_geojson(around))}
    area.write_text(json.dumps(shape))
    regions._osmium("extract", "--overwrite", "-s", "complete_ways", "-p", area, "-o", cut, osm.file)
    regions._osmium("add-locations-to-ways", "--overwrite", "-f", "pbf,locations_on_ways=true", "-o", file, cut)
    return read_ways(file, lambda t, _: "highway" in t)


# --- What the tags say ------------------------------------------------------


def is_cycleway(tags) -> bool:
    """Whether a way is made for bicycles, alone or together with people on foot."""
    return tags["highway"] == "cycleway" or tags.get("bicycle") in ("designated", "official")


def blue_sign(tags) -> bool:
    """Whether traffic_sign=* has one of the blue signs that make a cycleway compulsory."""
    return bool(re.search(r"(?<![\d.\-\[])(237|240|241)(-\d+)?(?![\d\]])", tags.get("traffic_sign") or ""))


def signed(record) -> bool:
    """Whether one of the cycleways of a record has such a sign in OSM."""
    return any(blue_sign(e["tags"]) for way in record["cycleways"] for e in way["elements"])


def _cost(tags) -> float:
    if is_cycleway(tags):
        return 1.0
    return PATH if tags["highway"] in ("path", "footway", "track", "pedestrian", "bridleway") else STREET


# --- The roads and what lies beside them ------------------------------------


@dataclass
class Beside:
    """The way beside a road in one direction: (way, metres of it, whether that leads along it) in the
    order one rides them, and its line."""

    parts: list[tuple[int, float, bool]]
    line: shapely.LineString

    @cached_property
    def length(self) -> float:
        return sum(metres for _, metres, _ in self.parts)

    @cached_property
    def used(self) -> dict[int, tuple[float, bool]]:
        """way -> (metres of it, whether one rides along it), without those it only touches."""
        out = {}
        for i, metres, along in self.parts:
            out[i] = (out.get(i, (0.0, along))[0] + metres, along)
        return {i: part for i, part in out.items() if part[0] >= USED_M}


@dataclass
class Roads:
    """The roads that a route should not use, and all ways around them."""

    ways: Ways
    routes: Routes

    @cached_property
    def closed(self) -> list[int]:
        return [i for i, t in enumerate(self.ways.tags) if (on := self.on(i)) and _closed(t, on)]

    @cached_property
    def verdicts(self) -> list[tuple[int, int]]:
        return [verdict(t) for t in self.ways.tags]

    @cached_property
    def tree(self) -> shapely.STRtree:
        return shapely.STRtree(self.ways.lines)

    def on(self, i: int) -> list:
        """The routes on a way: (index of the relation, role)."""
        return self.routes.on.get(int(self.ways.ref[i]), [])

    def relations(self, i: int) -> set[int]:
        """The same as refs."""
        return {self.routes.relations[r][0] for r, _ in self.on(i)}

    def share(self, way: Beside, ref: int) -> float:
        """How much of the way beside a road is on a route already."""
        return sum(metres for i, metres, _ in way.parts if ref in self.relations(i)) / way.length

    def chains(self) -> tuple[list[list[tuple[int, bool]]], int]:
        """Roads in a row with the same routes, from end to end: (way, whether that leads along it).
        Where three meet, each of them ends. The number of rings comes second, they have no end."""
        at, key = defaultdict(list), {i: frozenset(self.relations(i)) for i in self.closed}
        for i in self.closed:
            for node in self.ways.ends(i):
                at[node, key[i]].append(i)
        done, chains = set(), []
        for i in self.closed:
            for node in self.ways.ends(i):
                if i in done or len(at[node, key[i]]) == 2:
                    continue
                chain, here = [], i
                while True:
                    first, last = self.ways.ends(here)
                    chain.append((here, first == node))
                    done.add(here)
                    node = last if first == node else first
                    both = at[node, key[i]]
                    if len(both) != 2:
                        break
                    here = both[0] if both[1] == here else both[1]
                chains.append(chain)
        return chains, len(self.closed) - len(done)

    def cycleways(self, chain, length: float) -> dict[bool, Beside] | None:
        """The way beside a chain of roads in every direction that a route takes there: True is from its
        first road to its last. None when there is none in one of them."""
        needed = {
            along == way
            for i, along in chain
            for way, why in _directions(self.ways.tags[i], self.on(i)).items()
            if why == rules.USE_SIDEPATH
        }
        net, out = _Net(self, chain), {}
        for there in sorted(needed, reverse=True):
            way = net.path(there)
            if way is None or not length * 0.5 <= way.length <= length * DETOUR + DETOUR_M:
                return None
            if sum(m for i, m, _ in way.parts if is_cycleway(self.ways.tags[i])) < SHARE * way.length:
                return None
            out[there] = way
        return out

    def goes_on(self, chain, first: bool) -> bool:
        """Whether a route goes on behind an end of the chain on a road that is open to bicycles, but has a
        cycleway beside it as well. Then the question is the same there."""
        i, along = chain[0 if first else -1]
        node, mine = self.ways.ends(i)[0 if along == first else 1], {i for i, _ in chain}
        for j in self.tree.query(shapely.points(*_end(self.ways, i, along, first)), "dwithin", distance=0.5).tolist():
            street = _cost(self.ways.tags[j]) == STREET and rules.OPEN in self.verdicts[j]
            if j not in mine and street and self.relations(i) & self.relations(j) and node in self.ways.ends(j):
                if self._beside_cycleway(j, from_start=self.ways.ends(j)[0] == node):
                    return True
        return False

    def _beside_cycleway(self, j: int, from_start: bool) -> bool:
        length = self.ways.length[j]
        at = [metres if from_start else length - metres for metres in AHEAD_M if metres <= length]
        points = shapely.line_interpolate_point(self.ways.lines[j], at)
        close = [self.tree.query(p, "dwithin", distance=CLOSE_M).tolist() for p in points]
        return bool(close) and all(any(is_cycleway(self.ways.tags[k]) for k in some) for some in close)


class _Net:
    """The ways beside one chain of roads as a graph. Its nodes are those of OSM and points in between."""

    def __init__(self, roads: Roads, chain):
        self.edges, self.place, pieces = defaultdict(list), {}, []
        ways, mine, line = roads.ways, {i for i, _ in chain}, _line(roads.ways, chain)
        for i in roads.tree.query(line, predicate="dwithin", distance=REACH_M).tolist():
            if i not in mine and rules.OPEN in roads.verdicts[i]:
                pieces += self._pieces(ways, i)
        self.ends = [shapely.get_coordinates(line)[k].tolist() for k in (0, -1)]
        close = shapely.dwithin(shapely.points(_array(self.place.values())), line, REACH_M).tolist()
        self.inside = {node for node, yes in zip(self.place, close) if yes}
        middles = ([(p + q) / 2 for p, q in zip(self.place[a], self.place[b])] for a, b, *_ in pieces)
        for (a, b, metres, i), left in zip(pieces, _left_of(line, _array(middles)).tolist()):
            cost = metres * _cost(ways.tags[i])
            # What is on the left on the way there is on the right on the way back.
            costs = {True: cost * (LEFT if left else 1), False: cost * (1 if left else LEFT)}
            for frm, to, along in ((a, b, True), (b, a, False)):
                if roads.verdicts[i][0 if along else 1] == rules.OPEN:
                    self.edges[frm].append((to, costs, (i, metres, along)))

    def _pieces(self, ways: Ways, i: int):
        """A way in steps of STEP_M or less: (from, to, metres, way)."""
        last = None
        for k in range(ways.offs[i], ways.offs[i + 1]):
            node, xy = int(ways.node[k]), (float(ways.x[k]), float(ways.y[k]))
            if last is not None:
                start, metres = self.place[last], math.dist(self.place[last], xy)
                n = max(1, math.ceil(metres / STEP_M))
                for step in range(1, n + 1):
                    here = node if step == n else (i, k, step)
                    self.place[here] = tuple(a + (b - a) * step / n for a, b in zip(start, xy))
                    yield last, here, metres / n, i
                    last = here
            self.place[node], last = xy, node

    def path(self, there: bool) -> Beside | None:
        """The best way from the first end of the roads to the last (there) or back, by Dijkstra."""
        start, goal = (self._around(end) for end in (self.ends if there else self.ends[::-1]))
        heap = [(cost, n, node, None, None) for n, (node, cost) in enumerate(start.items())]
        heapq.heapify(heap)
        came, n = {}, len(heap)  # n only decides between equal costs
        while heap and "goal" not in came:
            cost, _, node, before, step = heapq.heappop(heap)
            if node in came:
                continue
            came[node] = before, step
            further = [(to, costs[there], part) for to, costs, part in self.edges.get(node, ()) if to in self.inside]
            if node in goal:
                further.append(("goal", goal[node], None))
            for to, more, part in further:
                if to not in came:
                    n += 1
                    heapq.heappush(heap, (cost + more, n, to, node, part))
        if "goal" not in came or came[came["goal"][0]][1] is None:
            return None
        node, steps = came["goal"][0], []
        points = [self.place[node]]
        while came[node][1]:
            node, step = came[node]
            steps.append(step)
            points.append(self.place[node])
        parts = [
            (i, sum(metres for _, metres, _ in same), along)
            for (i, along), same in groupby(reversed(steps), key=lambda s: (s[0], s[2]))
        ]
        return Beside(parts, shapely.simplify(shapely.linestrings(points[::-1]), 0.1))

    def _around(self, end) -> dict:
        """node -> what it costs to get from there to an end of the roads."""
        away = {node: math.dist(self.place[node], end) for node in self.inside}
        return {node: PATH * metres for node, metres in away.items() if metres <= START_M}


def _array(points) -> np.ndarray:
    return np.array(list(points), float).reshape(-1, 2)


def _left_of(line, points) -> np.ndarray:
    """Whether metric points lie on the left of a line."""
    at = shapely.line_locate_point(line, shapely.points(points))
    before = shapely.get_coordinates(shapely.line_interpolate_point(line, np.maximum(at - 1, 0)))
    after = shapely.get_coordinates(shapely.line_interpolate_point(line, np.minimum(at + 1, line.length)))
    u, v = after - before, points - before
    return u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0] > 0


def _line(ways: Ways, chain):
    """The chain as one metric line, from its first road to its last."""
    points = []
    for i, along in chain:
        part = slice(ways.offs[i], ways.offs[i + 1])
        points.append(np.stack([ways.x[part], ways.y[part]], 1)[:: 1 if along else -1])
    points = np.concatenate(points)
    return shapely.linestrings(points[np.r_[True, np.any(np.diff(points, axis=0), axis=1)]])


def _end(ways: Ways, i: int, along: bool, first: bool) -> tuple[float, float]:
    """The first or the last point of a road, when one rides along it or against it."""
    k = ways.offs[i] if along == first else ways.offs[i + 1] - 1
    return float(ways.x[k]), float(ways.y[k])


def _middle(ways: Ways, chain):
    """A point on the longest road."""
    longest = max((i for i, _ in chain), key=lambda i: ways.length[i])
    return shapely.line_interpolate_point(ways.lines[longest], 0.5, normalized=True)


# --- Records ----------------------------------------------------------------


def _record(roads: Roads, chain, length: float, beside: dict[bool, Beside], true, as_of) -> dict:
    ways, mine = roads.ways, sorted((i for i, _ in chain), key=lambda i: -roads.ways.length[i])
    refs = [int(ways.ref[i]) for i in mine]
    first, last = _end(ways, *chain[0], first=True), _end(ways, *chain[-1], first=False)
    towards = {True: _bearing(first, last), False: _bearing(last, first)}

    def element(i, metres) -> dict:
        tags = ways.tags[i]
        return {
            "type": "way",
            "id": int(true["way"][ways.ref[i] - 1]),
            "kind": KIND,
            "metres": round(float(metres), 1),
            "name": tags.get("name"),
            "tags": {k: tags[k] for k in SHOWN_TAGS if k in tags},
        }

    relations, on_road = [], set().union(*(roads.relations(i) for i in mine))
    for ref, tags in roads.routes.along(refs):
        taken = {
            along == way
            for i, along in chain
            if (roles := [role for r, role in roads.on(i) if roads.routes.relations[r][0] == ref])
            for way in _along(roles)
        } & beside.keys()
        if taken:
            relations.append(
                {
                    "id": int(true["relation"][ref - 1]),
                    "name": tags.get("name") or tags.get("ref"),
                    # The direction, if this route takes only one of those that others take.
                    "towards": towards[min(taken)] if len(taken) < len(beside) else None,
                    "moved": min(roads.share(beside[there], ref) for there in taken) >= ALREADY,
                }
            )
    numbers = {r["id"] for r in relations}
    cycleways = []
    for there, used in _into_route(roads, beside):
        elements = [
            element(i, metres)
            | {
                "role": role,
                "longer": bool(ways.length[i] - metres > LONGER_M),
                "on": sorted(numbers & {int(true["relation"][ref - 1]) for ref in roads.relations(i)}),
            }
            for i, metres, role in used
        ]
        line = max((beside[there],) if there is not None else beside.values(), key=lambda b: b.length).line
        cycleways.append(
            {
                "towards": None if there is None else towards[there],
                "elements": elements,
                "geometry": findings._geojson([line]),
            }
        )
    middle = _middle(ways, chain)
    lon, lat = findings._degrees(middle.x, middle.y)
    return {
        "id": f"way/{int(true['way'][refs[0] - 1])}@{KIND}",
        "campaign": "sidepaths",
        "kinds": [KIND],
        "lon": lon,
        "lat": lat,
        "geometry": findings._geojson(ways.lines[mine]),
        "length": round(length),
        "route": {"start": findings._degrees(*first), "end": findings._degrees(*last)},
        "elements": [element(i, ways.length[i]) for i in mine],
        "cycleways": cycleways,
        # In these directions it goes on beside a cycleway, but there the road is open to bicycles.
        "goes_on": [towards[not end] for end in (True, False) if roads.goes_on(chain, first=end)],
        "routes": list(dict.fromkeys(r["name"] for r in relations if r["name"])),
        "relations": relations,
        # Other routes that are on the cycleway already.
        "others": [
            {"id": int(true["relation"][ref - 1]), "name": tags.get("name") or tags.get("ref")}
            for ref, tags in roads.routes.along(int(ways.ref[i]) for way in beside.values() for i in way.used)
            if ref not in on_road and max(roads.share(way, ref) for way in beside.values()) >= ALREADY
        ],
        "networks": roads.routes.networks(refs),
        "as_of": as_of.isoformat(),
    }


def _into_route(roads: Roads, beside: dict[bool, Beside]) -> list[tuple[bool | None, list]]:
    """What goes into the route: (direction, [(way, metres of it, role)]). Only once, with None for the
    direction and no roles, when both directions share the way but for some metres at the ends."""

    def with_roles(ways):
        return [(i, metres, "forward" if along else "backward") for i, (metres, along) in ways.items()]

    if len(beside) == 2:
        long, short = sorted((b.used for b in beside.values()), key=lambda used: -sum(m for m, _ in used.values()))
        both = long.keys() & short.keys()
        if sum(min(long[i][0], short[i][0]) for i in both) >= SAME * sum(m for m, _ in short.values()):
            apart = {i: used for ways in (long, short) for i, used in ways.items() if i not in both}
            if all(roads.verdicts[i] == (rules.OPEN, rules.OPEN) for i in long.keys() - both):
                apart = {}  # these metres serve both directions as well
            shared = [(i, metres, None) for i, (metres, _) in long.items() if i not in apart]
            return [(None, shared + with_roles(apart))]
    return [(there, with_roles(beside[there].used)) for there in sorted(beside, reverse=True)]


def _bearing(a, b) -> int:
    return round(math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))) % 360
