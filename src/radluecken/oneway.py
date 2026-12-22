"""Oneway streets on which many people rode against the direction.

The rides are counted per direction, so a oneway street open to bicycles both ways shows
as one with rides both ways. Where OSM has neither oneway:bicycle nor a contraflow lane,
that is a question for a mapper: is there a sign "Radverkehr frei"?

A street where only a few ride the wrong way is not a hint - some always do. What counts
is the share against the direction.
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


@dataclass(frozen=True)
class Settings:
    reach_m: float = 8.0
    angle_deg: float = 20.0
    min_against: int = 20  # rides against the direction
    min_share: float = 0.25
    min_length_m: float = 30.0
    min_coverage: float = 0.6  # share of the way with rides against the direction


def candidates(net: Network) -> np.ndarray:
    """Ways one may ride one way only, with nothing said about bicycles."""
    out = []
    for w, t in enumerate(net.tags):
        if t.get("highway") not in STREETS or t.get("junction") in ("roundabout", "circular"):
            continue
        if {int(net.fwd[w]), int(net.bwd[w])} != {rules.OPEN, rules.ONEWAY}:
            continue
        if any(t.get(k) for k in SAID):
            continue
        out.append(w)
    return np.array(out, int)


def find(net: Network, rides: Rides, in_area=None, e: Settings = Settings()) -> pd.DataFrame:
    """One row per street stretch: way indices, rides with and against, share, length."""
    f = rides
    ways = candidates(net)
    is_candidate = np.zeros(len(net.way_id), bool)
    is_candidate[ways] = True

    ax, ay, bx, by = f.x[f.src], f.y[f.src], f.x[f.dst], f.y[f.dst]
    good = f.length >= 5
    if in_area is not None:
        good &= in_area[f.src]
    q = np.flatnonzero(good)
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
    m = is_candidate[net.sw[s]]
    i, s, c = i[m], s[m], c[m]
    w = net.sw[s]
    if not len(w):
        return pd.DataFrame(columns=COLUMNS)
    along = np.where(net.fwd[w] == rules.OPEN, c > 0, c < 0)
    part = pd.DataFrame({"way": w, "along": along, "m": f.length[q[i]], "fm": f.length[q[i]] * f.count[q[i]]})
    per = part.groupby(["way", "along"])[["m", "fm"]].sum().unstack(fill_value=0.0)
    length = np.bincount(net.sw, net.sl, len(net.way_id))
    t = pd.DataFrame({"way": per.index, "length": length[per.index]})
    for name, side in (("along", True), ("against", False)):
        metres = per["m"].get(side, 0.0).to_numpy()
        t[f"m_{name}"] = metres
        t[name] = (
            (per["fm"].get(side, 0.0).to_numpy() / np.maximum(np.maximum(metres, 0.8 * t["length"]), 1))
            .round()
            .astype(int)
        )
    return _merge_streets(t, net, e)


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
