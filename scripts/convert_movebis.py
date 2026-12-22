# /// script
# requires-python = "==3.10.*"
# dependencies = ["maplibre-tiles==0.5.3", "pmtiles>=3.4", "numpy", "pyarrow"]
# ///
"""Turn the MOVEBIS tiles (PMTiles, MLT) into one Parquet file. Needed once.

    uv run --script scripts/convert_movebis.py data/raw/movebis_mlt.pmtiles data/movebis.parquet

A script with an environment of its own, because the MLT decoder has Linux wheels for Python
3.10 and 3.15 only. `radluecken fetch` calls it.

Reads zoom 14. A line has the same id in every tile it touches; one that crosses the edge of a
tile is put together again here. Coordinates stay whole numbers on the grid of 2**26 (Web
Mercator, about 0.36 m in Berlin), so lines that meet share the very same point.
"""

import gzip
import multiprocessing as mp
import struct
import sys

import maplibre_tiles as mt
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pmtiles.reader import MmapSource, Reader, all_tiles

ZOOM = 14
EXTENT = 4096


def points(wkb):
    kind, n = struct.unpack_from("<II", wkb, 1)
    if kind != 2:
        raise ValueError(f"unexpected WKB type {kind}")
    return np.frombuffer(wkb, dtype="<f8", count=2 * n, offset=9).reshape(n, 2).astype(np.int32)


def decode(tile):
    """One tile as flat arrays: ids, rides, points per line, all points."""
    x, y, data = tile
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    ids, visits, parts = [], [], []
    for layer in mt.decode_mlt(data):
        assert layer.extent == EXTENT
        for f in layer.features:
            ids.append(f.id)
            visits.append(f.properties["visits"])
            parts.append(points(f.wkb))
    if not ids:
        return None
    return (
        x,
        y,
        np.array(ids, np.int64),
        np.array(visits, np.int32),
        np.array([len(p) for p in parts], np.int32),
        np.concatenate(parts).astype(np.int16),
    )


def tiles(path):
    with open(path, "rb") as f:
        for (z, x, y), data in all_tiles(MmapSource(f)):
            if z == ZOOM:
                yield x, y, bytes(data)


def join(parts):
    """The parts of one line from several tiles, [(starts at an edge, ends at an edge, points)].

    The points where it was cut go away, the rest is strung together in riding direction.
    """
    heads = [p for start, _, p in parts if not start]
    tails = [p for _, end, p in parts if not end]
    if not heads or not tails:
        return None
    head, tail = heads[0], tails[0]
    direction = (tail[-1] - head[0]).astype(float)
    line = {tuple(q): None for q in head[:-1].tolist()}
    middle = [tuple(q) for start, end, p in parts if start and end for q in p[1:-1].tolist()]
    middle.sort(key=lambda q: float((np.array(q) - head[0]) @ direction))
    for q in middle + [tuple(q) for q in tail[1:].tolist()]:
        line.setdefault(q)
    return np.array(list(line), np.int32)


def main(source, target):
    """Everything in flat arrays: 10 million lines take about 2 GB that way."""
    with open(source, "rb") as f:
        header = Reader(MmapSource(f)).header()
    if header["max_zoom"] != ZOOM:
        raise ValueError(f"expected zoom {ZOOM}, the tiles go up to {header['max_zoom']}")
    xs, ys, ids, visits, sizes, blocks = [], [], [], [], [], []
    with mp.Pool() as pool:
        for tile in pool.imap_unordered(decode, tiles(source), chunksize=64):
            if tile is None:
                continue
            x, y, i, v, n, p = tile
            xs.append(np.full(len(i), x, np.int32))
            ys.append(np.full(len(i), y, np.int32))
            ids.append(i), visits.append(v), sizes.append(n), blocks.append(p)
    tx, ty, ids, visits, sizes = (np.concatenate(a) for a in (xs, ys, ids, visits, sizes))
    p = np.concatenate(blocks)
    del xs, ys, blocks
    offs = np.concatenate([[0], np.cumsum(sizes, dtype=np.int64)])
    buffer = -int(p.min())

    # A line whose first or last point lies on the edge of the tile buffer is cut there.
    def at_edge(i):
        q = p[i]
        return ((q <= -buffer) | (q >= EXTENT + buffer)).any(axis=1)

    cut_start, cut_end = at_edge(offs[:-1]), at_edge(offs[1:] - 1)
    whole = ~cut_start & ~cut_end
    # Per id one whole copy, else put it together from its parts.
    order = np.lexsort((~whole, ids))
    first = np.ones(len(order), bool)
    first[1:] = ids[order][1:] != ids[order][:-1]
    head = order[first]
    limits = np.append(np.flatnonzero(first), len(order))
    done = head[whole[head]]

    def world(i):
        return p[offs[i] : offs[i + 1]].astype(np.int32) + np.array([tx[i], ty[i]], np.int32) * EXTENT

    joined, lost = [], 0
    for u in np.flatnonzero(~whole[head]):
        parts = order[limits[u] : limits[u + 1]]
        line = join([(bool(cut_start[i]), bool(cut_end[i]), world(i)) for i in parts])
        if line is None or len(line) < 2:
            lost += 1
        else:
            joined.append((int(parts[0]), line))
    print(f"{len(head)} lines: {len(done)} whole in one tile, {len(joined)} put together, {lost} lost")
    if lost > len(head) / 1000:
        raise RuntimeError("too many lines lost")

    n = sizes[done].astype(np.int64)
    source_points = np.repeat(offs[done], n) + (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n))
    xy = p[source_points].astype(np.int32)
    xy[:, 0] += np.repeat(tx[done], n) * EXTENT
    xy[:, 1] += np.repeat(ty[done], n) * EXTENT
    every = np.concatenate([done, np.array([i for i, _ in joined], np.int64)])
    xy = np.concatenate([xy] + [line for _, line in joined])
    n = np.concatenate([n, np.array([len(line) for _, line in joined], np.int64)])
    offsets = pa.array(np.concatenate([[0], np.cumsum(n)]).astype(np.int32))
    pq.write_table(
        pa.table(
            {
                "visits": visits[every],
                "x": pa.ListArray.from_arrays(offsets, pa.array(xy[:, 0])),
                "y": pa.ListArray.from_arrays(offsets, pa.array(xy[:, 1])),
            }
        ),
        target,
        compression="zstd",
        row_group_size=500_000,
    )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
