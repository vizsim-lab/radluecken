"""From the pieces and streets that were found to records a task can be written from.

A record holds what the task text needs and nothing of the shape of the rides: MOVEBIS is
CC BY-NC and must not end up in OSM, so the rides only say where to look. What a task shows
on the map are the OSM elements in question.
"""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pyproj
import shapely

from radluecken import classify, oneway, rules
from radluecken.gaps import BARRIER, CONNECTION, MISSING_WAY, NAME
from radluecken.network import METRIC_CRS, Network

TO_DEGREES = pyproj.Transformer.from_crs(METRIC_CRS, 4326, always_xy=True)
TO_METRES = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True)

# Which kind names a finding with several causes: the first one that occurs. A gap between two
# ways comes late: beside a way without a bicycle tag it is mostly a shortcut of the search.
ORDER = (
    classify.BLOCKED,
    classify.OUTDATED,
    classify.ACCESS,
    classify.UNTAGGED,
    classify.SIDEPATH,
    classify.DIRECTION,
    classify.UNCONNECTED,
    classify.MISSING,
)

# Tags of an element that go with a finding: what a mapper gets to see, and what tasks.py needs.
KEPT_TAGS = (
    "highway",
    "footway",
    "crossing",
    "service",
    "construction",
    "barrier",
    "access",
    "vehicle",
    "motor_vehicle",
    "bicycle",
    "bicycle:forward",
    "bicycle:backward",
    "foot",
    "oneway",
    "oneway:bicycle",
    "cycleway",
    "cycleway:both",
    "traffic_sign",
    "check_date",
    "opening_date",
    "bridge",
    "tunnel",
    "maxspeed",
    "note",
    "fixme",
)

SIDEWALK_M = 60.0  # more sidewalk than this in one piece: people ride there, but the map is right


def _degrees(x, y):
    lon, lat = TO_DEGREES.transform(x, y)
    return [round(float(lon), 7), round(float(lat), 7)]


def _way_line(net: Network, way: int, around=None):
    """The way as a metric line; one of more than 60 m only as far as it lies in `around`."""
    s = net.segments(way)
    x = np.append(net.x[net.sa[s]], net.x[net.sb[s[-1]]])
    y = np.append(net.y[net.sa[s]], net.y[net.sb[s[-1]]])
    line = shapely.linestrings(np.stack([x, y], 1))
    if around is not None and line.length > 60:
        part = shapely.intersection(line, around)
        if part.length > 1:
            line = part
    return line


def _geojson(lines):
    """LineString or MultiLineString in degrees from metric lines."""
    parts = []
    for g in lines:
        for part in getattr(g, "geoms", [g]):
            if part.geom_type == "LineString" and part.length > 0.05:
                parts.append([_degrees(x, y) for x, y in shapely.get_coordinates(part)])
    if len(parts) == 1:
        return {"type": "LineString", "coordinates": parts[0]}
    return {"type": "MultiLineString", "coordinates": parts}


def _way_element(net: Network, way: int, kind: str, metres: float):
    tags = net.tags[way]
    return {
        "type": "way",
        "id": int(net.way_id[way]),
        "kind": kind,
        "metres": round(metres, 1),
        "name": tags.get("name"),
        "tags": {k: tags[k] for k in KEPT_TAGS if k in tags},
        "edited": datetime.fromtimestamp(int(net.edited[way])).date().isoformat(),
    }


def _routes(net: Network, ways, nodes=()) -> list[str]:
    """The cycle routes along these ways and through these nodes: the best sign that bicycles may pass."""
    ways = list(ways)
    for k in nodes:
        at = net.tree.query(shapely.points(net.x[k], net.y[k]), predicate="dwithin", distance=0.1)
        ways += np.unique(net.sw[at]).tolist()
    return list(dict.fromkeys(name for w in ways for name in net.routes.get(w, ())))[:3]


def _element(cause, net: Network, kind: str):
    """A cause as a mapper sees it: the OSM element, its tags, how much of it is in the way."""
    if cause.reason == MISSING_WAY:
        return None
    if cause.reason == BARRIER:
        tags = net.node_tags.get(cause.node, {})
        return {
            "type": "node",
            "id": int(net.node_id[cause.node]),
            "kind": kind,
            "metres": 0,
            "name": None,
            "tags": {k: tags[k] for k in KEPT_TAGS if k in tags},
        }
    element = _way_element(net, cause.way, kind, cause.metres)
    if cause.reason == CONNECTION:
        element["node"] = int(net.node_id[cause.node])
    return element


def from_gaps(groups, net: Network, as_of: date, min_rides: int = 50):
    """Records of the findings a mapper can do something about, and why the others are none.

    `min_rides` counts both directions on the weakest segment of the piece.
    """
    records, dropped = [], {}

    def drop(why):
        dropped[why] = dropped.get(why, 0) + 1

    for group in groups:
        if max(s.total for s in group) < min_rides:
            drop("too few rides")
            continue
        remaining, why = [], "mapped that way on purpose"
        for s in group:
            kinds = [classify.kind(u, net, as_of) for u in s.causes]
            if classify.works_beside(s, net, as_of):
                why = "works or closure, maintained"
            elif set(kinds) == {classify.DIRECTION}:
                why = "oneway only (campaign of its own)"
            elif _long_sidewalk(s, net):
                why = "long sidewalk beside a road"
            elif kinds == [classify.MISSING] and _ferry_beside(s, net):
                why = "ferry"
            elif classify.DELIBERATE not in kinds:
                remaining.append((s, kinds))
        if remaining:
            records.append(_record(remaining, net, as_of))
        else:
            drop(why)
    return records, dropped


def _long_sidewalk(s, net):
    return (
        sum(u.metres for u in s.causes if u.reason == rules.FOOTWAY and net.tags[u.way].get("footway") == "sidewalk")
        > SIDEWALK_M
    )


def _ferry_beside(s, net):
    near = net.tree.query(shapely.linestrings(s.line), predicate="dwithin", distance=200)
    return any(net.tags[w].get("_other") == "ferry" for w in np.unique(net.sw[near]))


def _record(remaining, net, as_of):
    main, _ = max(remaining, key=lambda p: (p[0].total, p[0].rides))
    per = {}
    for s, kinds in sorted(remaining, key=lambda p: p[0] is not main):
        for u, k in zip(s.causes, kinds):
            per.setdefault((u.reason, u.way, u.node), (u, k))
    causes = sorted(per.values(), key=lambda p: (ORDER.index(p[1]), -p[0].metres))
    kinds = sorted({k for _, k in causes}, key=ORDER.index)
    lead = causes[0][0]

    around = shapely.linestrings(main.line).buffer(30)
    if lead.reason in (BARRIER, MISSING_WAY):  # a missing way: no line, it would trace the rides
        geometry = {"type": "Point", "coordinates": _degrees(lead.x, lead.y)}
    else:
        lines = []
        for u, _ in causes:
            if u.reason == CONNECTION:
                lines.append(shapely.linestrings(u.line))
            elif u.way >= 0:
                lines.append(_way_line(net, u.way, around))
        geometry = _geojson(lines)

    lon, lat = _degrees(lead.x, lead.y)
    if lead.reason == MISSING_WAY:
        ident = f"{kinds[0]}@{lat:.4f},{lon:.4f}"
    elif lead.reason in (BARRIER, CONNECTION):
        ident = f"node/{net.node_id[lead.node]}@{kinds[0]}"
    else:
        ident = f"way/{net.way_id[lead.way]}@{kinds[0]}"
    x0, y0, x1, y1, ridden = main.wide
    return {
        "id": ident,
        "campaign": "gaps",
        "kinds": kinds,
        "lon": lon,
        "lat": lat,
        "geometry": geometry,
        "rides": main.total,
        "length": round(main.length),
        "detour": _number(main.detour),
        "pushing": _number(main.pushing),
        "blocked_m": round(sum(u.metres for u, _ in causes if u.reason not in (CONNECTION, MISSING_WAY)), 1),
        "route": {"start": _degrees(x0, y0), "end": _degrees(x1, y1), "ridden": round(ridden), "now": None},
        "elements": [e for e in (_element(u, net, k) for u, k in causes) if e],
        "routes": _routes(
            net,
            [u.way for u, _ in causes if u.way >= 0 and u.reason != CONNECTION],
            [u.node for u, _ in causes if u.reason == BARRIER],
        ),
        # What the map does have where a way is missing, to start from.
        "beside": [_way_element(net, w, "beside", m) for w, m in sorted(main.beside.items(), key=lambda p: -p[1])[:3]]
        if lead.reason == MISSING_WAY
        else [],
        "reasons": sorted({NAME[u.reason] for u, _ in causes}),
        "as_of": as_of.isoformat(),
    }


def _number(x):
    return None if x is None or not np.isfinite(x) else round(float(x))


def from_oneways(table, net: Network, as_of: date):
    """Records of the streets from oneway.find."""
    records = []
    for z in table.itertuples():
        lines = {w: _way_line(net, w) for w in z.ways}
        c = shapely.get_coordinates(lines[z.way])
        if net.fwd[z.way] == rules.OPEN:  # the detour is the one against the direction
            c = c[::-1]
        lon, lat = _degrees(z.x, z.y)
        records.append(
            {
                "id": f"way/{net.way_id[z.way]}@{classify.DIRECTION}",
                "campaign": "oneways",
                "kinds": [classify.DIRECTION],
                "lon": lon,
                "lat": lat,
                # Every line runs in the direction of the oneway street, also with oneway=-1.
                "geometry": _geojson(
                    line if net.fwd[w] == rules.OPEN else shapely.reverse(line) for w, line in lines.items()
                ),
                "rides": int(z.along + z.against),
                "along": int(z.along),
                "against": int(z.against),
                "share": round(float(z.share), 3),
                "near": list(z.near),  # of the oneway streets around it how many are open, and how many there are
                "length": round(float(z.length)),
                "route": {
                    "start": _degrees(*c[0]),
                    "end": _degrees(*c[-1]),
                    "ridden": round(float(lines[z.way].length)),
                    "now": None,
                },
                "elements": [
                    _way_element(net, w, classify.DIRECTION, float(net.sl[net.segments(w)].sum()))
                    for w in [z.way, *(w for w in z.ways if w != z.way)]
                ],
                "routes": _routes(net, z.ways),
                "reasons": ["oneway"],
                # Where one drives in and out: longitude, latitude and direction of travel there.
                "gates": {
                    side: [[*_degrees(x, y), round(travel)] for x, y, travel in found]
                    for side, found in oneway.gates(net, z.ways).items()
                },
                "as_of": as_of.isoformat(),
            }
        )
    return records


def name_places(records, places) -> None:
    """Where each finding is, by the nearest of regions.read_places: "Wedding, Berlin" or "Hiddensee"."""
    if not places:
        return
    names, kinds, people, x, y = zip(*places)
    x, y = np.array(x), np.array(y)
    towns = np.flatnonzero([k in ("city", "town") for k in kinds])
    reach = np.sqrt(np.maximum(np.array(people)[towns], 1))  # a suburb belongs to the big city, not the small town
    for r in records:
        rx, ry = TO_METRES.transform(r["lon"], r["lat"])
        away = np.hypot(x - rx, y - ry)
        i = int(np.argmin(away))
        r["place"] = names[i]
        if kinds[i] == "suburb" and len(towns):
            r["place"] += f", {names[towns[np.argmin(away[towns] / reach)]]}"


# Width a way is drawn with on the website, by its importance.
_WIDE = frozenset({"motorway", "trunk", "primary", "secondary", "tertiary"})
_NARROW = frozenset(
    {"footway", "steps", "path", "cycleway", "pedestrian", "track", "bridleway", "corridor", "platform"}
)


def _per_degree(lat: float) -> np.ndarray:
    """Metres per degree east and north."""
    return 111_320 * np.array([np.cos(np.radians(lat)), 1.0])


def window(geometry, spot, most_m: float = 300.0, wide: float = 1.0, whole: bool = False):
    """What the sketch of a finding shows, with north up: its middle in degrees, half its height in metres,
    and its metric outline, `wide` times as wide as high.

    `spot` is in the middle, or with `whole` the middle of the geometry if all of it fits in then.
    """
    middle, scale = np.array(spot, float), _per_degree(spot[1])
    points = (np.array(_points(geometry)) - middle) * scale
    low, high = points.min(0), points.max(0)
    reach = np.abs(points).max() + 50
    if whole and (needed := (high - low).max() / 2 + 50) <= most_m:
        middle, reach = middle + (low + high) / 2 / scale, needed
    half = float(np.clip(reach, 110, most_m))
    corners = middle + half * np.array([(-wide, -1), (wide, -1), (wide, 1), (-wide, 1)]) / scale
    return middle, half, shapely.Polygon(np.stack(TO_METRES.transform(*corners.T), 1))


def ways_of(net: Network):
    """The ways of a network for `surroundings`."""

    def near(area):
        for way in np.unique(net.sw[net.tree.query(area, predicate="intersects")]).tolist():
            yield _way_line(net, way), net.tags[way], rules.OPEN in (net.fwd[way], net.bwd[way])

    return near


def surroundings(shown, near) -> dict:
    """The ways for the sketch of a finding on the website, in whole metres from its middle ("at").

    `shown` is a `window`, `near(area)` gives (line, tags, whether a router may ride there) of the ways in
    a metric area. One list per piece of way: width (2 main road, 1 street, 0 path), 1 where a router may
    ride, then x, y, x, y, ...
    """
    middle, half, area = shown
    scale, ways = _per_degree(middle[1]), []
    for line, tags, opened in near(area):
        width = 2 if tags.get("highway") in _WIDE else 0 if tags.get("highway") in _NARROW else 1
        cut = shapely.intersection(line, area)
        for part in getattr(cut, "geoms", [cut]):
            if part.geom_type == "LineString" and not part.is_empty:
                degrees = np.stack(TO_DEGREES.transform(*shapely.get_coordinates(part).T), 1)
                metres = np.round((degrees - middle) * scale).astype(int)
                ways.append([width, int(opened), *metres.ravel().tolist()])
    return {"at": [round(v, 7) for v in middle.tolist()], "half": round(half), "ways": ways}


def motorways(record, net: Network, within_m: float = 60.0) -> list:
    """Motorways close to where a task needs an image, as lines in degrees.

    Many a gap is a bridge across one, and what a car films below shows nothing of it.
    """
    gates = [gate[:2] for side in (record.get("gates") or {}).values() for gate in side]
    xs, ys = TO_METRES.transform(*np.array([(record["lon"], record["lat"]), *gates]).T)
    near = shapely.multipoints(np.stack([xs, ys], 1)).buffer(within_m)
    lines = []
    for way in np.unique(net.sw[net.tree.query(near, predicate="intersects")]).tolist():
        if rules.MOTORWAY in (net.fwd[way], net.bwd[way]):
            cut = shapely.intersection(_way_line(net, way), near)
            parts = [p for p in getattr(cut, "geoms", [cut]) if p.geom_type == "LineString" and not p.is_empty]
            lines += [[_degrees(x, y) for x, y in shapely.get_coordinates(p)] for p in parts]
    return lines


def _points(geometry):
    c = geometry["coordinates"]
    return [c] if geometry["type"] == "Point" else c if geometry["type"] == "LineString" else [p for l in c for p in l]


def merge(records, apart_m: float = 150.0) -> list:
    """Records of all boxes as one list, each id once.

    Two records with one id close together are the same finding, seen from two boxes. Far apart
    they are two spots on one long way; the one with fewer rides gets a number.
    """
    kept = {}
    for r in sorted(records, key=lambda r: (-r["rides"], r["lat"], r["lon"])):
        same = kept.setdefault(r["id"], [])
        x, y = TO_METRES.transform(r["lon"], r["lat"])
        if all(np.hypot(x - a, y - b) > apart_m for a, b, _ in same):
            same.append((x, y, r))
    out = []
    for ident, same in kept.items():
        for n, (_, _, r) in enumerate(same, 1):
            out.append(r if n == 1 else r | {"id": f"{ident}-{n}"})
    return sorted(out, key=lambda r: (-r["rides"], r["id"]))
