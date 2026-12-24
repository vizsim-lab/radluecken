"""Oneway streets on which many people rode against the direction.

The rides are counted per direction, so a oneway street open to bicycles both ways shows
as one with rides both ways. Where OSM has neither oneway:bicycle nor a contraflow lane,
that is a question for a mapper: is there a sign "Radverkehr frei"?

A street where only a few ride the wrong way is not a hint - some always do. What counts
is the share against the direction. But many rides against it are no proof either: people do
that where it is forbidden as well, and whether on the road or on the sidewalk the data do not
say. A better clue is how many of the streets around are open (near, used by tasks.clues).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pandas as pd
import shapely

from radluecken import rules
from radluecken.classify import dual_carriageway
from radluecken.network import Network
from radluecken.rides import Rides

# No main roads: their oneway ways are mostly carriageways, and rides against them are rides
# on the wrong side. No service roads either, those are parking aisles and yards.
STREETS = frozenset({"residential", "living_street", "unclassified", "pedestrian", "tertiary"})
BACKWARD = ("-1", "reverse")  # values of oneway=*
# Any of these says something about bicycles against the direction already.
SAID = (
    "oneway:bicycle",
    "cycleway:left:oneway",
    "cycleway:right:oneway",
    "cycleway:both:oneway",
    "bicycle:backward",
    "bicycle:forward",
)

COLUMNS = ("way", "ways", "length", "along", "against", "share", "x", "y")

# From these someone can turn into the street, so there are signs where one meets it. Not from a
# crossing or a sidewalk, and private driveways have none.
JOINS = (
    STREETS
    | {"primary", "secondary", "trunk", "primary_link", "secondary_link", "tertiary_link", "cycleway"}
    | {
        "service",
        "track",
        "road",
        "busway",
    }
)
PRIVATE = frozenset({"driveway", "parking_aisle", "drive-through", "emergency_access"})
GATE_WITHIN_M = 300.0


@dataclass(frozen=True)
class Settings:
    reach_m: float = 8.0
    angle_deg: float = 20.0
    min_against: int = 20  # rides against the direction
    min_share: float = 0.25
    min_length_m: float = 30.0
    min_coverage: float = 0.6  # share of the way with rides against the direction
    near_m: float = 4000.0  # the streets around it


# What OSM says about bicycles against the direction of a oneway street.
NOTHING, OPEN, CLOSED = 1, 2, 3


def streets(net: Network) -> np.ndarray:
    """Per way NOTHING, OPEN or CLOSED, 0 when it is no oneway street or has rules of its own."""
    out = np.zeros(len(net.way_id), np.int8)
    for w, t in enumerate(net.tags):
        if t.get("highway") not in STREETS or t.get("junction") in ("roundabout", "circular"):
            continue
        if is_oneway(net, w):
            said = any(t.get(k) for k in SAID)
            out[w] = NOTHING if not said else CLOSED if t.get("oneway:bicycle") == "yes" else 0
        elif t.get("oneway") in ("yes", "true", "1", *BACKWARD) and net.fwd[w] == net.bwd[w] == rules.OPEN:
            out[w] = OPEN
    return out


def find(net: Network, rides: Rides, area=None, e: Settings = Settings()) -> pd.DataFrame:
    """One row per stretch of street about which OSM says nothing: way indices, rides with and against,
    share, length. And "near": of the oneway streets around it that many rode against, how many are open
    to bicycles in OSM, and how many there are."""
    said = streets(net)
    t = _count(net, rides, said > 0, e)
    found = _merge_streets(t[said[t["way"]] == NOTHING], net, e)
    x, y = found["x"].to_numpy(float), found["y"].to_numpy(float)
    if area is not None:
        inside = shapely.contains_xy(area, x, y)
        found, x, y = found[inside], x[inside], y[inside]
    busy = t.loc[(t["against"] >= e.min_against) & (t["length"] >= e.min_length_m), "way"].to_numpy(int)
    middle = np.array([net.segments(w)[len(net.segments(w)) // 2] for w in busy], int)
    tree, is_open = shapely.STRtree(net.lines[middle]), said[busy] == OPEN
    around = [tree.query(spot, "dwithin", distance=e.near_m) for spot in shapely.points(x, y)]
    return found.assign(near=[(int(is_open[k].sum()), len(k)) for k in around])


def _count(net: Network, rides: Rides, wanted: np.ndarray, e: Settings) -> pd.DataFrame:
    """The rides with and against the direction of the wanted ways."""
    f = rides
    ax, ay, bx, by = f.x[f.src], f.y[f.src], f.x[f.dst], f.y[f.dst]
    q = np.flatnonzero(f.length >= 5)
    mid = shapely.points((ax[q] + bx[q]) / 2, (ay[q] + by[q]) / 2)
    i, s = net.tree.query(mid, predicate="dwithin", distance=e.reach_m)
    dx, dy = net.x[net.sb[s]] - net.x[net.sa[s]], net.y[net.sb[s]] - net.y[net.sa[s]]
    ex, ey = (bx - ax)[q[i]], (by - ay)[q[i]]
    c = (dx * ex + dy * ey) / np.maximum(np.hypot(dx, dy) * np.hypot(ex, ey), 1e-6)
    m = np.abs(c) >= np.cos(np.radians(e.angle_deg))
    i, s, c = i[m], s[m], c[m]
    d = shapely.distance(mid[i], net.lines[s])
    o = np.lexsort((d, i))
    i, s, c = i[o], s[o], c[o]
    first = np.ones(len(i), bool)
    first[1:] = i[1:] != i[:-1]
    i, s, c = i[first], s[first], c[first]
    m = wanted[net.sw[s]]
    i, s, c = i[m], s[m], c[m]
    w = net.sw[s]
    backward = np.array([t.get("oneway") in BACKWARD for t in net.tags], bool)
    along = np.where(backward[w], c < 0, c > 0)
    ways, at = np.unique(w, return_inverse=True)
    length = np.bincount(net.sw, net.sl, len(net.way_id))[ways]
    t = pd.DataFrame({"way": ways, "length": length})
    for name, side in (("along", along), ("against", ~along)):
        metres = np.bincount(at[side], f.length[q[i]][side], len(ways))
        rides_m = np.bincount(at[side], (f.length[q[i]] * f.count[q[i]])[side], len(ways))
        t[f"m_{name}"] = metres
        t[name] = np.round(rides_m / np.maximum(np.maximum(metres, 0.8 * length), 1)).astype(int)
    return t


def gates(net: Network, ways) -> dict[str, list]:
    """Where one drives into a oneway stretch ("in") and out of it ("out"): there hang the signs.

    OSM splits streets for many reasons, so from the ends of the stretch it goes on along the street
    until another one joins or the oneway street is over. Each gate is x, y and the direction of
    travel there, in degrees clockwise from north.
    """
    steps = {}  # node -> next node, in the direction of travel
    for w in ways:
        for a, b in _travel(net, w):
            steps[a] = b
    back = {b: a for a, b in steps.items()}
    out = {"in": [], "out": []}
    for side, begins, onward, inward in (
        ("out", sorted(set(back) - set(steps)), True, back),
        ("in", sorted(set(steps) - set(back)), False, steps),
    ):
        for node in begins:
            path = [node]  # from the gate back into the street
            while path[-1] in inward and _long(net, path) < 15 and len(path) < 200:
                path.append(inward[path[-1]])
            seen, gone = set(ways), 0.0
            while gone < GATE_WITHIN_M:
                here = path[0]
                around = {int(net.sw[s]) for s in net.segments_at(here).tolist()}
                following = [
                    (w, b if onward else a)
                    for w in sorted(around)
                    if is_oneway(net, w)
                    for a, b in _travel(net, w)
                    if (a if onward else b) == here and (b if onward else a) not in path
                ]
                others = around - seen - {w for w, _ in following[:1]}
                if len(following) != 1 or any(_joins(net.tags[w]) for w in others):
                    break
                way, node = following[0]
                seen.add(way)
                gone += float(np.hypot(net.x[node] - net.x[here], net.y[node] - net.y[here]))
                path.insert(0, node)
            # Towards the gate for "out", away from it for "in": always the direction of travel.
            far = path[1]
            for node in path[1:]:
                far = node
                if np.hypot(net.x[node] - net.x[path[0]], net.y[node] - net.y[path[0]]) >= 12:
                    break
            dx, dy = net.x[path[0]] - net.x[far], net.y[path[0]] - net.y[far]
            if side == "in":
                dx, dy = -dx, -dy
            out[side].append(
                (float(net.x[path[0]]), float(net.y[path[0]]), float(np.degrees(np.arctan2(dx, dy)) % 360))
            )
    return out


def is_oneway(net: Network, way: int) -> bool:
    return {int(net.fwd[way]), int(net.bwd[way])} == {rules.OPEN, rules.ONEWAY}


def _travel(net, way):
    """The segments of a oneway street as (from node, to node) in the direction of travel."""
    s = net.segments(way)
    a, b = net.sa[s].tolist(), net.sb[s].tolist()
    return list(zip(a, b)) if net.fwd[way] == rules.OPEN else list(zip(b, a))


def _joins(tags) -> bool:
    return tags.get("highway") in JOINS and tags.get("service") not in PRIVATE


def _long(net, path) -> float:
    x, y = net.x[path], net.y[path]
    return float(np.hypot(np.diff(x), np.diff(y)).sum())


def _merge_streets(t, net, e):
    """Neighbouring ways of one street become one stretch."""
    t = t[(t["against"] >= e.min_against * 0.7) & (t["m_against"] >= e.min_coverage * t["length"])].copy()
    if t.empty:
        return pd.DataFrame(columns=COLUMNS)
    nodes_of, at = {}, defaultdict(list)
    for w in t["way"].tolist():
        s = net.segments(w)
        nodes_of[w] = set(net.sa[s].tolist()) | set(net.sb[s].tolist())
        for k in nodes_of[w]:
            at[k].append(w)
    done, groups = set(), []
    for w in sorted(nodes_of, key=lambda k: net.way_id[k]):
        if w in done:
            continue
        group, rand = {w}, [w]
        while rand:
            a = rand.pop()
            for b in {b for k in nodes_of[a] for b in at[k]} - group:
                if net.tags[b].get("name") == net.tags[a].get("name"):
                    group.add(b), rand.append(b)
        done |= group
        groups.append(sorted(group, key=lambda k: net.way_id[k]))
    rows = []
    t = t.set_index("way")
    for group in groups:
        g = t.loc[group]
        l = g["length"].sum()
        along, against = (float((g[k] * g["length"]).sum() / l) for k in ("along", "against"))
        if (
            l < e.min_length_m
            or against < e.min_against
            or against < e.min_share * (along + against)
            or along + against <= 0
        ):
            continue
        main = max(group, key=lambda k: g.loc[k, "length"])
        s = net.segments(main)
        p = s[len(s) // 2]
        x, y = float(net.x[net.sa[p]] + net.x[net.sb[p]]) / 2, float(net.y[net.sa[p]] + net.y[net.sb[p]]) / 2
        if dual_carriageway(main, net, x, y):
            continue
        rows.append(
            {
                "way": main,
                "ways": group,
                "length": l,
                "along": round(along),
                "against": round(against),
                "share": against / (along + against),
                "x": x,
                "y": y,
            }
        )
    return pd.DataFrame(rows, columns=COLUMNS)
