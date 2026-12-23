"""A small town in metres, written as a real OSM file, and rides through it."""

import json
from datetime import UTC, datetime

import numpy as np
import osmium
import osmium.osm.mutable as mutable
import pyarrow as pa
import pyarrow.parquet as pq
import pyproj

from radluecken.network import METRIC_CRS, read_pbf
from radluecken.rides import GRID, RideFile

ORIGIN = (800_000.0, 5_822_000.0)  # somewhere in Brandenburg
TO_DEGREES = pyproj.Transformer.from_crs(METRIC_CRS, 4326, always_xy=True)
TO_GRID = pyproj.Transformer.from_crs(METRIC_CRS, 3857, always_xy=True)
HALF = 20037508.342789244
AS_OF = datetime(2026, 12, 19, 21, 0, tzinfo=UTC)
LONG_AGO = datetime(2023, 5, 1, tzinfo=UTC)


def degrees(x, y):
    return TO_DEGREES.transform(ORIGIN[0] + x, ORIGIN[1] + y)


class World:
    def __init__(self, folder):
        self.folder = folder
        self.nodes, self.ways, self.lines, self.routes = {}, [], [], []

    def node(self, x, y, **tags):
        """The node at this place, made when there is none; ways that name the place share it."""
        known = self.nodes.setdefault((x, y), [9_000_000_000 + len(self.nodes), {}])
        known[1].update({k.replace("__", ":"): v for k, v in tags.items()})
        return known[0]

    def way(self, points, edited=LONG_AGO, **tags):
        number = 500_000_000 + len(self.ways)
        self.ways.append(
            (number, [self.node(*p) for p in points], edited, {k.replace("__", ":"): v for k, v in tags.items()})
        )
        return number

    def route(self, ways, **tags):
        """A relation along these ways, each alone or as (way, role)."""
        self.routes.append((700_000_000 + len(self.routes), ways, tags))

    def ride(self, points, there, back=0, step=25.0):
        """People riding along `points`, as segments of about 25 m like in MOVEBIS."""
        line = [np.array(points[0], float)]
        for a, b in zip(points, points[1:]):
            a, b = np.array(a, float), np.array(b, float)
            n = max(1, round(np.hypot(*(b - a)) / step))
            line += [a + (b - a) * i / n for i in range(1, n + 1)]
        x, y = TO_GRID.transform(*(np.array(line) + ORIGIN).T)
        grid = np.stack([np.round((x + HALF) / (2 * HALF) * GRID), np.round((HALF - y) / (2 * HALF) * GRID)], 1).astype(
            int
        )
        for a, b in zip(grid, grid[1:]):
            self.lines += [(there, a, b)] + ([(back, b, a)] if back else [])

    # --- as files ---

    def osm(self, name="town.osm.pbf"):
        path = self.folder / name
        header = osmium.io.Header()
        header.set("osmosis_replication_timestamp", AS_OF.strftime("%Y-%m-%dT%H:%M:%SZ"))
        with osmium.SimpleWriter(str(path), header=header, overwrite=True) as out:
            for (x, y), (number, tags) in sorted(self.nodes.items(), key=lambda n: n[1][0]):
                out.add_node(
                    mutable.Node(
                        id=number, version=1, visible=True, timestamp=LONG_AGO, location=degrees(x, y), tags=tags
                    )
                )
            for number, nodes, edited, tags in self.ways:
                out.add_way(mutable.Way(id=number, version=2, visible=True, timestamp=edited, nodes=nodes, tags=tags))
            for number, ways, tags in self.routes:
                members = [("w", *(way if isinstance(way, tuple) else (way, ""))) for way in ways]
                out.add_relation(
                    mutable.Relation(id=number, version=1, visible=True, timestamp=LONG_AGO, members=members, tags=tags)
                )
        return path

    def rides_file(self, name="rides.parquet"):
        path = self.folder / name
        pq.write_table(
            pa.table(
                {
                    "visits": pa.array([v for v, _, _ in self.lines], pa.int32()),
                    "x": pa.array([[a[0], b[0]] for _, a, b in self.lines], pa.list_(pa.int32())),
                    "y": pa.array([[a[1], b[1]] for _, a, b in self.lines], pa.list_(pa.int32())),
                }
            ),
            path,
        )
        return path

    def boundary(self, size=20_000, name="land.geojson"):
        path = self.folder / name
        ring = [degrees(*p) for p in ((-size, -size), (size, -size), (size, size), (-size, size), (-size, -size))]
        path.write_text(json.dumps({"type": "Polygon", "coordinates": [ring]}))
        return path

    # --- as the search sees them ---

    def net(self):
        return read_pbf(self.osm())

    def rides(self):
        return RideFile(self.rides_file()).cut((-180, -90, 180, 90))
