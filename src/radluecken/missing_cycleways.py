"""Signed cycle routes on a road whose cycleway is said to be a way of its own, but there is none.

`cycleway:right=separate` on a road says that its cycleway is mapped beside it, and so does
`bicycle=use_sidepath`. Where nothing is there, the cycleway is missing on the map, or a footway beside
the road lacks its `bicycle=*` or is closed to bicycles by mistake, or the tag of the road is wrong. For
every such stretch the record says on which side it is, what lies there instead and whether a cycleway goes
on at its ends.
"""

from __future__ import annotations

import itertools
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np
import shapely
from shapely.ops import substring

from radluecken import classify, findings, regions, rules
from radluecken.cycle_routes import (
    Routes,
    Ways,
    in_a_row,
    read_routes_file,
    read_ways,
    relations_of,
    verdict,
    ways_around,
)
from radluecken.findings import SHOWN_TAGS
from radluecken.sidepaths import Net, Roads, signposted

# What is there instead.
NOTHING, PATH, CLOSED = "no_cycleway", "path_without_bicycle", "footway_closed_to_bicycles"
STEP_M = 10.0  # between the points of a road at which one looks to both sides
REACH_M = 30.0  # from the middle of the road to its cycleway
PATH_M = 20.0  # the same to a footway that may be the cycleway
FAR_M = 60.0  # beyond a second carriageway or a wide verge there may be one, too
PARALLEL = math.cos(math.radians(25))
MIN_M = 50.0  # shorter ones are mostly crossings
BRIDGED_M = 25.0  # so much of a cycleway in between does not end a stretch, a crossing for example
MOST = 0.6  # share of a stretch along which something has to run to be named
AWAY_M = 7.0  # from the middle of the road to where a cycleway would be
ROUND_M, ON_M = 100.0, 45.0  # so far off the road may a cycleway swing, so close to its ends one gets on it
DETOUR, DETOUR_M = 1.4, 60.0  # and so much longer may it be
JOINS_M = 20.0  # from the end of a stretch to a cycleway that goes on there
CLEAR = 0.8  # length of the mean direction from which on it is one
BACK = math.cos(math.radians(120))  # a sharper turn is where the two carriageways of a road part

ROADS = frozenset(
    "primary secondary tertiary unclassified residential living_street trunk trunk_link service road".split()
)
LEFT, RIGHT = 0, 1
CLAIMS = {"cycleway:left": (LEFT,), "cycleway:right": (RIGHT,), "cycleway:both": (LEFT, RIGHT)}
CYCLEWAY, FOOTWAY, SIDEWALK, LANE, WORKS = range(5)


# --- What the tags say ------------------------------------------------------


def claimed(tags) -> tuple[frozenset[int], bool]:
    """(the sides on which the cycleway of a road should be mapped beside it, whether one of them will do)."""
    sides = {side for key, sides in CLAIMS.items() if tags.get(key) == "separate" for side in sides}
    if sides:
        return frozenset(sides), False
    # use_sidepath alone means the same. With cycleway=track or lane the road contradicts itself, and that is
    # what other campaigns are about.
    alone = not any(key.startswith("cycleway") for key in tags)
    if tags.get("cycleway") == "separate" or (alone and rules.USE_SIDEPATH in verdict(tags)):
        return frozenset((LEFT, RIGHT)), True
    return frozenset(), False


def asks(tags) -> bool:
    """Whether a road says that its cycleway is mapped beside it."""
    return (
        tags.get("highway") in ROADS
        and tags.get("junction") not in ("roundabout", "circular")
        and bool(claimed(tags)[0])
    )


def what(tags) -> int | None:
    """What a way beside a road is good for."""
    highway, bicycle = tags["highway"], tags.get("bicycle")
    if highway != "cycleway" and (bicycle in rules.NO or (not bicycle and classify.sign_says(tags) is False)):
        return SIDEWALK if highway in ("path", "footway", "pedestrian") else None  # somebody has made sure
    if highway == "construction":
        return WORKS if tags.get("construction") in ("cycleway", "path", "footway") else None
    if highway == "cycleway":
        return CYCLEWAY
    if highway in ("path", "footway", "track", "pedestrian", "bridleway"):
        if bicycle in ("designated", "official", "yes", "permissive"):
            return CYCLEWAY
        return LANE if highway == "track" else FOOTWAY
    if highway in ("service", "residential", "unclassified", "living_street"):
        return CYCLEWAY if bicycle == "designated" else LANE
    return None


# --- Beside a road ----------------------------------------------------------


class Beside:
    """What runs along some roads on either side, looked up every STEP_M: way[kind, side, step] is the
    nearest way of that kind on that side, -1 where there is none, away[kind, side, step] how far off it is.
    The steps of road i are those of `of[i]`, `metres` is how long each is."""

    def __init__(self, ways: Ways, roads: list[int]):
        index = np.array(roads)
        lines, length = ways.lines[index], ways.length[index]
        n = np.maximum(1, np.round(length / STEP_M)).astype(int)
        ends = np.cumsum(n)
        self.of = {i: slice(end - k, end) for i, end, k in zip(roads, ends.tolist(), n.tolist())}
        self.metres = np.repeat(length / n, n)
        road = np.repeat(np.arange(len(index)), n)
        at = (np.arange(len(road)) - np.repeat(ends - n, n) + 0.5) * self.metres
        here = shapely.get_coordinates(shapely.line_interpolate_point(lines[road], at))
        before = shapely.line_interpolate_point(lines[road], np.maximum(at - 1, 0))
        after = shapely.line_interpolate_point(lines[road], np.minimum(at + 1, length[road]))
        u = shapely.get_coordinates(after) - shapely.get_coordinates(before)
        self.u = u = u / np.maximum(np.hypot(*u.T), 1e-6)[:, None]

        kinds = np.array([-1 if (k := what(t)) is None else k for t in ways.tags])
        a, b, way = ways.segments()
        keep = kinds[way] >= 0
        a, b, way = a[keep], b[keep], way[keep]
        d = b - a
        norm = np.maximum(np.hypot(*d.T), 1e-6)
        tree = shapely.STRtree(shapely.linestrings(np.stack([a, b], 1)))
        i, j = tree.query(shapely.points(here), predicate="dwithin", distance=FAR_M)
        keep = np.abs((d[j] * u[i]).sum(1)) / norm[j] >= PARALLEL
        keep &= way[j] != index[road[i]]
        i, j = i[keep], j[keep]
        t = np.clip(((here[i] - a[j]) * d[j]).sum(1) / norm[j] ** 2, 0, 1)
        v = a[j] + t[:, None] * d[j] - here[i]
        across, along = u[i, 0] * v[:, 1] - u[i, 1] * v[:, 0], (u[i] * v).sum(1)
        keep = (np.abs(along) <= 6) & (np.abs(across) >= 1)
        i, j, across = i[keep], j[keep], across[keep]
        order = np.argsort(-np.abs(across), kind="stable")  # the nearest is written last
        i, j, across = i[order], j[order], across[order]
        where = kinds[way[j]], np.where(across > 0, LEFT, RIGHT), i
        self.way = np.full((WORKS + 1, 2, len(road)), -1)
        self.away = np.full((WORKS + 1, 2, len(road)), np.inf)
        self.way[where], self.away[where] = way[j], np.abs(across)


@dataclass
class Row:
    """The steps of a row of roads from its first end to its last, left and right as one rides there."""

    chain: list[tuple[int, bool]]
    road: np.ndarray  # the way of each step
    metres: np.ndarray
    at: np.ndarray  # metres along that way, in the direction in which it is drawn
    u: np.ndarray
    way: np.ndarray
    away: np.ndarray
    claimed: np.ndarray  # [side, step]
    either: np.ndarray  # whether a cycleway on one side will do

    @classmethod
    def of(cls, ways: Ways, beside: Beside, chain) -> Row:
        parts = defaultdict(list)
        for i, along in chain:
            steps = np.arange(beside.of[i].start, beside.of[i].stop)[:: 1 if along else -1]
            metres = beside.metres[steps]
            sides, either = claimed(ways.tags[i])
            says = np.array([[side in sides] for side in (LEFT, RIGHT)]).repeat(len(steps), 1)
            turned = slice(None, None, 1 if along else -1)
            parts["road"].append(np.full(len(steps), i))
            parts["metres"].append(metres)
            parts["at"].append((steps - beside.of[i].start + 0.5) * metres)
            parts["u"].append(beside.u[steps] * (1 if along else -1))
            parts["way"].append(beside.way[:, turned, :][:, :, steps])
            parts["away"].append(beside.away[:, turned, :][:, :, steps])
            parts["claimed"].append(says[turned])
            parts["either"].append(np.full(len(steps), either))
        return cls(chain, **{k: np.concatenate(v, 0 if k in ("u",) else -1) for k, v in parts.items()})

    @cached_property
    def cycleway(self) -> np.ndarray:
        return self.away[CYCLEWAY] <= REACH_M

    @cached_property
    def missing(self) -> np.ndarray:
        """[side, step]: whether there should be a cycleway and is none."""
        none = ~self.cycleway
        return self.claimed & np.where(self.either, none.all(0), none)

    def stretches(self) -> list[tuple[int, int, int]]:
        """(side, first step, step behind the last) of what is missing on each side."""
        out = []
        for side in (LEFT, RIGHT):
            start = np.concatenate([[0], np.cumsum(self.metres)])
            runs = []
            for k in np.flatnonzero(self.missing[side]).tolist():
                if runs and start[k] - start[runs[-1][1]] <= BRIDGED_M:
                    runs[-1][1] = k + 1
                else:
                    runs.append([k, k + 1])
            out += [(side, a, b) for a, b in runs if start[b] - start[a] >= MIN_M]
        return out

    def share(self, yes: np.ndarray, part: slice) -> float:
        """Share of the metres of a stretch for which this holds."""
        return float((yes[part] * self.metres[part]).sum() / self.metres[part].sum())


@dataclass
class Found:
    """What is there where the cycleway is missing on one side of a road."""

    part: slice  # the steps of the row
    kind: str
    instead: Counter  # the footways there -> metres
    facing: bool  # on the other side there is a cycleway, but only for the other direction


@dataclass
class Gap:
    """A stretch without the cycleway, on one side or on both."""

    row: Row
    sides: dict[int, Found] = field(default_factory=dict)

    @property
    def part(self) -> slice:
        return slice(min(f.part.start for f in self.sides.values()), max(f.part.stop for f in self.sides.values()))

    @cached_property
    def roads(self) -> Counter:
        """Its roads -> metres without the cycleway, the one with the most first."""
        metres = Counter()
        for i, m in zip(self.row.road[self.part].tolist(), self.row.metres[self.part].tolist()):
            metres[i] += m
        return Counter(dict(sorted(metres.items(), key=lambda road: -road[1])))


def look(row: Row, side: int, part: slice, roads: Roads) -> Found | str:
    """What is there where the cycleway is missing, or why that is no question."""
    ways, way, away = roads.ways, row.way[:, side], row.away[:, side]
    if row.share(away[WORKS] <= REACH_M, part) >= MOST:
        return "works"
    if row.share((away[CYCLEWAY] <= FAR_M) & (away[CYCLEWAY] > REACH_M), part) >= MOST:
        return "a cycleway further away"
    kind, instead = NOTHING, Counter()
    for some, name in ((FOOTWAY, PATH), (SIDEWALK, CLOSED)):
        here = away[some] <= PATH_M
        if row.share(here, part) >= MOST:
            for k, m in zip(way[some, part][here[part]].tolist(), row.metres[part][here[part]].tolist()):
                instead[k] += m
            kind = name
            break
    if kind != PATH and row.share(away[LANE] <= REACH_M, part) >= MOST:
        return "a side road or track beside it"
    other = row.cycleway[1 - side]
    facing = row.share(other, part) >= MOST
    if facing:
        on = [verdict(ways.tags[k]) for k in np.unique(row.way[CYCLEWAY, 1 - side, part][other[part]]).tolist()]
        if all(v == (rules.OPEN, rules.OPEN) for v in on):
            return "a cycleway for both directions on the other side"
    # On the right one rides along the row, on the left against it.
    needed = (True, False) if row.either[part].all() else (side == RIGHT,)
    line = joined(_lines(ways, row, part))
    if all(_led_round(roads, row, line, there) for there in needed):
        return "a cycleway that swings away from the road"
    return Found(part, kind, instead, facing)


def _led_round(roads: Roads, row: Row, line, there: bool) -> bool:
    """Whether a cycleway leads from one end of a stretch to the other all the same, further off."""
    way = Net(roads, line, {i for i, _ in row.chain}, ROUND_M, ON_M).path(there)
    if way is None or way.length > DETOUR * line.length + DETOUR_M:
        return False
    return sum(m for i, m, _ in way.parts if what(roads.ways.tags[i]) == CYCLEWAY) >= MOST * way.length


# --- The search -------------------------------------------------------------


def search(osm: regions.Osm, work: Path, within, known=frozenset()) -> tuple[list[dict], dict[str, int]]:
    """A record for every stretch of a cycle route whose separate cycleway is not there, and why others are
    none. `within` is a metric area, `known` are ways that another campaign asks about already."""
    file = read_routes_file(osm, work)
    routes = Routes(file, signposted)
    asking = read_ways(file, lambda t, ref: ref in routes.on and asks(t))
    if not len(asking.ref):
        return [], {}
    ways = ways_around(osm, work, asking.lines, FAR_M)
    roads = [i for i, t in enumerate(ways.tags) if int(ways.ref[i]) in routes.on and asks(t)]
    true = {k: np.memmap(osm.ids / f"{k}.idx", np.int64, "r") for k in ("way", "relation")}
    beside, around, gaps, dropped = Beside(ways, roads), Roads(ways, routes), [], Counter()
    chains, dropped["ring"] = in_a_row(ways, roads, lambda i: ways.tags[i].get("name") or ways.tags[i].get("ref"))
    for chain in itertools.chain.from_iterable(_one_way_on(ways, chain) for chain in chains):
        row = Row.of(ways, beside, chain)
        for gap in _gaps(row, around, dropped):
            longest = ways.lines[next(iter(gap.roads))]
            if not shapely.contains(within, shapely.line_interpolate_point(longest, 0.5, normalized=True)):
                dropped["outside"] += 1
            elif known & {int(true["way"][ways.ref[i] - 1]) for i in gap.roads}:
                dropped["in another campaign"] += 1
            else:
                gaps.append(gap)
    records, seen = [], Counter()
    for gap in sorted(gaps, key=lambda gap: -gap.roads.total()):
        record = _record(around, gap, true, osm.as_of)
        seen[record["id"]] += 1
        if seen[record["id"]] > 1:  # a second stretch along the same long way
            record["id"] += f"-{seen[record['id']]}"
        records.append(record)
    return records, {why: n for why, n in dropped.items() if n}


def _one_way_on(ways: Ways, chain):
    """A row of roads in pieces that do not turn back on themselves."""
    lines = [shapely.get_coordinates(ways.lines[i])[:: 1 if along else -1] for i, along in chain]
    first = 0
    for k, (before, after) in enumerate(zip(lines, lines[1:]), 1):
        u, v = before[-1] - before[-2], after[1] - after[0]
        if u @ v < BACK * np.hypot(*u) * np.hypot(*v):
            yield chain[first:k]
            first = k
    yield chain[first:]


def _gaps(row: Row, roads: Roads, dropped: Counter) -> list[Gap]:
    """The stretches of a row that are a question, those on both sides at the same place as one."""
    gaps = []
    for side, first, last in sorted(row.stretches(), key=lambda s: s[1]):
        found = look(row, side, slice(first, last), roads)
        if isinstance(found, str):
            dropped[found] += 1
            continue
        beside = (g for g in gaps if side not in g.sides and first < g.part.stop and g.part.start < last)
        if (gap := next(beside, None)) is None:
            gaps.append(gap := Gap(row))
        gap.sides[side] = found
    return gaps


def _lines(ways: Ways, row: Row, part: slice) -> list:
    """The roads of a stretch as metric lines, cut at its ends, each in the direction of the row."""
    out = []
    for i, along in row.chain:
        steps = np.arange(part.start, part.stop)[row.road[part] == i]
        if len(steps):
            at, half = row.at[steps], float(row.metres[steps[0]]) / 2
            line = substring(ways.lines[i], float(at.min()) - half, float(at.max()) + half)
            out.append(line if along else shapely.reverse(line))
    return out


def joined(lines):
    """Lines that go on from one to the next as one."""
    points = np.concatenate([shapely.get_coordinates(line) for line in lines])
    return shapely.linestrings(points[np.r_[True, np.any(np.diff(points, axis=0), axis=1)]])


def _joins(roads: Roads, point, mine: set[int]) -> bool:
    """Whether a cycleway begins or ends here."""
    near = roads.tree.query(shapely.points(point), "dwithin", distance=JOINS_M).tolist()
    return any(what(roads.ways.tags[i]) == CYCLEWAY for i in near if i not in mine)


def _record(roads: Roads, gap: Gap, true, as_of) -> dict:
    ways, routes, row = roads.ways, roads.routes, gap.row
    refs, longest = [int(ways.ref[i]) for i in gap.roads], next(iter(gap.roads))
    turned = not dict(row.chain)[longest]  # then its left is the right of the row
    lines = _lines(ways, row, gap.part)

    def elements(metres: Counter, kind: str) -> list[dict]:
        return [
            {
                "type": "way",
                "id": int(true["way"][ways.ref[i] - 1]),
                "kind": kind,
                "metres": round(float(m), 1),
                "name": ways.tags[i].get("name"),
                "tags": {k: ways.tags[i][k] for k in (*SHOWN_TAGS, *CLAIMS) if k in ways.tags[i]},
            }
            for i, m in metres.most_common()
        ]

    cycleways = []
    for side, found in sorted(gap.sides.items()):
        road = joined(_lines(ways, row, found.part))
        supposed = shapely.offset_curve(road, AWAY_M if side == LEFT else -AWAY_M)
        supposed = road if supposed.is_empty else supposed  # inside a small loop there is no room
        ends = shapely.get_coordinates(supposed)[[0, -1]]
        metres = row.metres[found.part]
        x, y = (row.u[found.part] * metres[:, None]).sum(0) / metres.sum()
        x, y = (-y, x) if side == LEFT else (y, -x)
        cycleways.append(
            {
                "kind": found.kind,
                # On which side of the road: as a direction, unless the road winds too much to say, and as its
                # tags put it.
                "towards": round(math.degrees(math.atan2(x, y))) % 360 if math.hypot(x, y) >= CLEAR else None,
                "side": "left" if (side == LEFT) != turned else "right",
                "either": bool(row.either[found.part].all()),
                "metres": round(float(metres.sum())),
                "elements": elements(found.instead, found.kind),
                "facing": found.facing,
                "joins": sum(_joins(roads, end, {i for i, _ in row.chain}) for end in ends),
                "geometry": findings._geojson([supposed]),
            }
        )
    middle = shapely.line_interpolate_point(max(lines, key=lambda line: line.length), 0.5, normalized=True)
    lon, lat = findings._degrees(middle.x, middle.y)
    relations = relations_of(routes, refs)
    first, last = shapely.get_coordinates(lines[0])[0], shapely.get_coordinates(lines[-1])[-1]
    return {
        "id": f"way/{int(true['way'][ways.ref[longest] - 1])}@{NOTHING}",
        "campaign": "missing_cycleways",
        "kinds": sorted({c["kind"] for c in cycleways}),
        "lon": lon,
        "lat": lat,
        "geometry": findings._geojson(lines),
        "length": round(gap.roads.total()),
        "route": {"start": findings._degrees(*first), "end": findings._degrees(*last)},
        "elements": elements(gap.roads, NOTHING),
        "cycleways": cycleways,
        # Then nobody gets along here on a bicycle, as far as a router knows.
        "closed": all(rules.OPEN not in verdict(ways.tags[i]) for i in gap.roads),
        "routes": [name for _, name in relations if name],
        "relations": [[int(true["relation"][ref - 1]), name] for ref, name in relations],
        "networks": routes.networks(refs),
        "as_of": as_of.isoformat(),
    }
