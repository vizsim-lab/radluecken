"""The current OSM network as flat arrays, ready for routing.

Every way with a highway tag is kept, also those a bicycle may not use: they explain
later why a router gets stuck.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np
import osmium
import pyproj
import shapely

from radluecken import rules

METRIC_CRS = 25832  # UTM 32N for all of Germany; off by at most 0.2 % in the far east

# Kept per way: what the rules read plus what a task text shows.
TAGS = tuple(k for k in rules.KEYS if not k.startswith("_")) + (
    "name",
    "ref",
    "surface",
    "tracktype",
    "segregated",
    "foot",
    "motor_vehicle",
    "footway",
    "path",
    "service",
    "construction",
    "opening_date",
    "check_date",
    "crossing",
    "layer",
    "level",
    "bridge",
    "tunnel",
    "indoor",
    "traffic_sign",
    "bicycle:conditional",
    "access:conditional",
    "vehicle:conditional",
    "note",
    "fixme",
    "ramp",
    "incline",
    "area",
    "cycleway:surface",
    "sidewalk",
    "smoothness",
    "maxspeed",
    "wheelchair",
    "opening_hours",
)


@dataclass
class Network:
    way_id: np.ndarray
    version: np.ndarray
    edited: np.ndarray  # unix time of the last edit
    tags: list
    fwd: np.ndarray  # reason forward per way, see regeln
    bwd: np.ndarray
    node_id: np.ndarray
    x: np.ndarray
    y: np.ndarray
    sa: np.ndarray  # segments: from node, to node, way, length in metres
    sb: np.ndarray
    sw: np.ndarray
    sl: np.ndarray
    node_tags: dict = field(default_factory=dict)  # node index -> tags of barriers
    blocked: np.ndarray = None  # node index -> stops a bicycle
    as_of: str = ""
    routes: dict = field(default_factory=dict)  # way index -> names of the cycle routes along it

    @cached_property
    def _way_offs(self):
        return np.searchsorted(self.sw, np.arange(len(self.way_id) + 1))

    def segments(self, way: int) -> np.ndarray:
        """The segments of a way, in its direction."""
        return np.arange(self._way_offs[way], self._way_offs[way + 1])

    @cached_property
    def _node_offs(self):
        ends = np.concatenate([self.sa, self.sb])
        offs = np.concatenate([[0], np.cumsum(np.bincount(ends, minlength=len(self.x)))])
        return offs, np.argsort(ends, kind="stable") % max(len(self.sa), 1)

    def segments_at(self, node: int) -> np.ndarray:
        """The segments that begin or end at a node, of all ways."""
        offs, segments = self._node_offs
        return segments[offs[node] : offs[node + 1]]

    @cached_property
    def lines(self) -> np.ndarray:
        """Every segment as a line."""
        a, b = np.stack([self.x[self.sa], self.y[self.sa]], 1), np.stack([self.x[self.sb], self.y[self.sb]], 1)
        return shapely.linestrings(np.stack([a, b], 1))

    @cached_property
    def tree(self) -> shapely.STRtree:
        return shapely.STRtree(self.lines)


def read_pbf(path: str | Path, ids: str | Path | None = None) -> Network:
    """Read all ways a person can move on from an OSM extract.

    `ids` is the folder with the true ids when the file was renumbered (regions.prepare).
    """
    path = str(path)
    reader = osmium.io.Reader(path)
    as_of = reader.header().get("osmosis_replication_timestamp") or ""
    reader.close()

    way_ids, versions, times, tags, offs = array("q"), array("i"), array("q"), [], array("q", [0])
    refs, lon, lat = array("q"), array("d"), array("d")
    nodes, strings = {}, {}  # every string once: most values occur thousands of times
    once = strings.setdefault
    to_metres = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True)
    objects = (
        osmium.FileProcessor(path, osmium.osm.NODE | osmium.osm.WAY)
        .with_locations("flex_mem")
        .with_filter(osmium.filter.KeyFilter(*_KEYS))
    )
    for o in objects:
        t = o.tags
        if o.is_node():
            if "barrier" in t:
                nodes[o.id] = {once(k.k, k.k): once(k.v, k.v) for k in t}
            continue
        other = None
        if "highway" not in t:
            other = (
                "ferry"
                if t.get("route") == "ferry"
                else "pier"
                if t.get("man_made") == "pier"
                else "platform"
                if "platform" in (t.get("railway"), t.get("public_transport"))
                else None
            )
            if other is None:
                continue
        points = [(n.ref, n.lon, n.lat) for n in o.nodes if n.location.valid()]
        if len(points) < 2:
            continue
        d = {once(k.k, k.k): once(k.v, k.v) for k in t if k.k in _TAGS}
        if other:
            d["_other"] = other
        way_ids.append(o.id)
        versions.append(o.version)
        times.append(int(o.timestamp.timestamp()))
        tags.append(d)
        for r, lo, la in points:
            refs.append(r)
            lon.append(lo)
            lat.append(la)
        offs.append(len(refs))

    node_id, first, index = np.unique(np.frombuffer(refs, np.int64), return_index=True, return_inverse=True)
    x, y = to_metres.transform(np.frombuffer(lon)[first], np.frombuffer(lat)[first])
    way = np.repeat(np.arange(len(way_ids)), np.diff(np.frombuffer(offs, np.int64)))
    s = np.flatnonzero(way[:-1] == way[1:])
    sa, sb = index[s].astype(np.int32), index[s + 1].astype(np.int32)
    keep = sa != sb
    s, sa, sb = s[keep], sa[keep], sb[keep]
    reasons = np.array([rules.verdict(t) for t in tags], np.uint8).reshape(-1, 2)

    blocked = np.zeros(len(node_id), bool)
    node_tags = {}
    kids = np.fromiter(nodes, np.int64, len(nodes))
    pos = np.searchsorted(node_id, kids)
    pos[pos == len(node_id)] = 0
    for k, p in zip(kids[node_id[pos] == kids].tolist(), pos[node_id[pos] == kids].tolist()):
        node_tags[p] = nodes[k]
        blocked[p] = rules.barrier_blocks(nodes[k])

    index_of, routes = {w: i for i, w in enumerate(way_ids)}, {}
    for o in osmium.FileProcessor(path, osmium.osm.RELATION).with_filter(osmium.filter.KeyFilter("route")):
        name = o.tags.get("name") or o.tags.get("ref")
        if o.tags.get("route") == "bicycle" and name:
            for m in o.members:
                if m.type == "w" and m.ref in index_of:
                    names = routes.setdefault(index_of[m.ref], [])
                    if name not in names:
                        names.append(name)

    way_id = np.array(way_ids, np.int64)
    if ids is not None:
        way_id = np.memmap(Path(ids) / "way.idx", np.int64, "r")[way_id - 1]
        node_id = np.memmap(Path(ids) / "node.idx", np.int64, "r")[node_id - 1]
    return Network(
        way_id=np.array(way_id),
        version=np.array(versions, np.int32),
        edited=np.array(times, np.int64),
        tags=tags,
        fwd=reasons[:, 0],
        bwd=reasons[:, 1],
        node_id=np.array(node_id),
        x=x,
        y=y,
        sa=sa,
        sb=sb,
        sw=way[s].astype(np.int32),
        sl=np.hypot(x[sa] - x[sb], y[sa] - y[sb]).astype(np.float32),
        node_tags=node_tags,
        blocked=blocked,
        as_of=as_of,
        routes=routes,
    )


_TAGS = frozenset(TAGS)
_KEYS = ("highway", "barrier", "route", "man_made", "railway", "public_transport")


@dataclass
class Graph:
    """Directed arcs in CSR form: arcs of node n are ab[n]:ab[n+1]."""

    offs: np.ndarray
    target: np.ndarray
    length: np.ndarray
    reason: np.ndarray
    segment: np.ndarray


def graph(net: Network) -> Graph:
    s = np.arange(len(net.sa), dtype=np.int32)
    src = np.concatenate([net.sa, net.sb])
    dst = np.concatenate([net.sb, net.sa])
    reason = np.concatenate([net.fwd[net.sw], net.bwd[net.sw]])
    order = np.argsort(src, kind="stable")
    offs = np.concatenate([[0], np.cumsum(np.bincount(src, minlength=len(net.x)))]).astype(np.int64)
    return Graph(
        offs=offs,
        target=dst[order],
        length=np.concatenate([net.sl, net.sl])[order],
        reason=reason[order],
        segment=np.concatenate([s, s])[order],
    )
