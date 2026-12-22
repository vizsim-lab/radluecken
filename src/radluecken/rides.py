"""The MOVEBIS rides as a directed graph, and the paths people really rode on it.

MOVEBIS gives a number of rides per short segment and direction, not whole trips. The
paths are put together again from the numbers: at every node the strongest continuation
that fits both ways. How many riders surely went from one segment to the next follows
from the numbers, too: those who cannot have turned off.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numba as nb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pyproj

from radluecken.network import METRIC_CRS

GRID = 2**26  # grid of the tiles at zoom 14, extent 4096


@dataclass
class Rides:
    src: np.ndarray  # node index
    dst: np.ndarray
    count: np.ndarray
    length: np.ndarray
    x: np.ndarray  # nodes, metric
    y: np.ndarray
    lon: np.ndarray
    lat: np.ndarray


def to_degrees(gx, gy):
    lon = np.asarray(gx) / GRID * 360 - 180
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * np.asarray(gy) / GRID))))
    return lon, lat


class RideFile:
    """All rides in memory (about 300 MB for Germany), to cut out one box after the other."""

    def __init__(self, path: str | Path):
        t = pq.read_table(path, columns=["visits", "x", "y"])
        xs, ys = t["x"].combine_chunks(), t["y"].combine_chunks()
        offs, gx, gy = xs.offsets.to_numpy(), xs.values.to_numpy(), ys.values.to_numpy()
        # A few lines have inner points; their shape does not matter here.
        a, b = offs[:-1], offs[1:] - 1
        self.ax, self.ay, self.bx, self.by = gx[a], gy[a], gx[b], gy[b]
        self.visits = t["visits"].to_numpy().astype(np.int32)
        del t, xs, ys, offs, gx, gy, a, b
        pa.default_memory_pool().release_unused()
        lon, lat = to_degrees(self.ax, self.ay)
        self.lon, self.lat = lon.astype(np.float32), lat.astype(np.float32)

    def cut(self, bbox) -> Rides:
        """Rides whose start lies in bbox = (west, south, east, north)."""
        west, south, east, north = bbox
        m = np.flatnonzero((self.lon >= west) & (self.lon <= east) & (self.lat >= south) & (self.lat <= north))
        keys = np.concatenate(
            [(self.ax[m].astype(np.int64) << 32) | self.ay[m], (self.bx[m].astype(np.int64) << 32) | self.by[m]]
        )
        nodes, index = np.unique(keys, return_inverse=True)
        lon, lat = to_degrees(nodes >> 32, nodes & 0xFFFFFFFF)
        x, y = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform(lon, lat)
        src, dst = index[: len(m)].astype(np.int32), index[len(m) :].astype(np.int32)
        good = src != dst
        src, dst, count = src[good], dst[good], self.visits[m][good]
        length = np.hypot(x[src] - x[dst], y[src] - y[dst]).astype(np.float32)
        return Rides(src=src, dst=dst, count=count, length=length, x=x, y=y, lon=lon, lat=lat)


@nb.njit(cache=True)
def _link(src, dst, count, x, y, out_offs, out_seg, in_offs, in_seg):
    """Per segment its successor (or -1) and how many riders surely went on into it."""
    m = len(src)
    best_next = np.full(m, -1, np.int32)
    back = np.full(m, -1, np.int32)
    value_out = np.zeros(m, np.float32)
    value_in = np.zeros(m, np.float32)
    for e in range(m):
        a, b = src[e], dst[e]
        ex, ey = x[b] - x[a], y[b] - y[a]
        el = max(np.hypot(ex, ey), 0.01)
        for j in range(out_offs[b], out_offs[b + 1]):
            f = out_seg[j]
            c = dst[f]
            if c == a:
                continue
            fx, fy = x[c] - x[b], y[c] - y[b]
            straight = (ex * fx + ey * fy) / (el * max(np.hypot(fx, fy), 0.01))
            w = min(count[e], count[f]) * (0.55 + 0.45 * straight)
            if w > value_out[e]:
                value_out[e] = w
                best_next[e] = f
            if w > value_in[f]:
                value_in[f] = w
                back[f] = e
    successor = np.full(m, -1, np.int32)
    sure = np.zeros(m, np.int32)
    for e in range(m):
        f = best_next[e]
        if f < 0 or back[f] != e:
            continue
        successor[e] = f
        a, b, c = src[e], dst[e], dst[f]
        leaving = entering = 0
        for j in range(out_offs[b], out_offs[b + 1]):
            z = dst[out_seg[j]]
            if z != a and z != c:
                leaving += count[out_seg[j]]
        for j in range(in_offs[b], in_offs[b + 1]):
            z = src[in_seg[j]]
            if z != a and z != c:
                entering += count[in_seg[j]]
        sure[e] = max(0, max(count[e] - leaving, count[f] - entering))
        sure[e] = min(sure[e], min(count[e], count[f]))
    return successor, sure


def paths(f: Rides):
    """Paths as (offsets, segments) plus, per segment, the sure flow into its successor."""
    n = len(f.x)
    out_seg = np.argsort(f.src, kind="stable").astype(np.int32)
    out_offs = np.concatenate([[0], np.cumsum(np.bincount(f.src, minlength=n))])
    in_seg = np.argsort(f.dst, kind="stable").astype(np.int32)
    in_offs = np.concatenate([[0], np.cumsum(np.bincount(f.dst, minlength=n))])
    successor, sure = _link(f.src, f.dst, f.count, f.x, f.y, out_offs, out_seg, in_offs, in_seg)
    return (*_unroll(successor), sure)


@nb.njit(cache=True)
def _unroll(successor):
    m = len(successor)
    has_before = np.zeros(m, np.bool_)
    for e in range(m):
        if successor[e] >= 0:
            has_before[successor[e]] = True
    done = np.zeros(m, np.bool_)
    out = np.empty(m, np.int32)
    offs = [0]
    k = 0
    for loops in (False, True):
        for s in range(m):
            if done[s] or (has_before[s] and not loops):
                continue
            e = s
            while e >= 0 and not done[e]:
                done[e] = True
                out[k] = e
                k += 1
                e = successor[e]
            offs.append(k)
    return np.array(offs), out
