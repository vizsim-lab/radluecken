"""Everything beside the roads on cycle routes whose separate cycleway is not there, as a small OSM file
with the true ids. Only to design the campaign with real data."""

from __future__ import annotations

import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import osmium
import osmium.osm.mutable as mutable
import pyarrow.parquet as pq
import shapely

sys.path.insert(0, str(Path(__file__).parent))
import count_cycle_routes as count  # noqa: E402

from radluecken import cycle_routes, evidence, paths, regions  # noqa: E402
from radluecken.findings import TO_DEGREES, TO_METRES  # noqa: E402

BESIDE_M, MISSING_M = 75.0, 40.0


def cut(osm, work, lines, name):
    """All highways within BESIDE_M of these lines, with the coordinates on the ways."""
    around = shapely.union_all(shapely.simplify(shapely.buffer(lines, BESIDE_M, quad_segs=2), 5))
    around = shapely.transform(shapely.segmentize(around, 500), TO_DEGREES.transform, interleaved=False)
    area = work / f"{name}.geojson"
    shape = {"type": "Feature", "properties": {}, "geometry": json.loads(shapely.to_geojson(around))}
    area.write_text(json.dumps(shape))
    plain, highways, located = (work / f"{name}-{k}.osm.pbf" for k in ("plain", "highways", "located"))
    regions._osmium("extract", "--overwrite", "-s", "complete_ways", "-p", area, "-o", plain, osm.file)
    regions._osmium("tags-filter", "--overwrite", "-o", highways, plain, "w/highway")
    regions._osmium("add-locations-to-ways", "--overwrite", "-f", "pbf,locations_on_ways=true", "-o", located, highways)
    return highways, located


def main(coverage_file, out):
    osm, out, work = regions.Osm(paths.OSM), Path(out), paths.WORK / "probe"
    out.mkdir(parents=True, exist_ok=True)
    file = cycle_routes.read_routes_file(osm, work)
    routes = cycle_routes.Routes(file)
    wanted = lambda t, ref: ref in routes.on and t.get("highway") in count.ROADS and count.claimed(t)  # noqa: E731
    roads = cycle_routes.read_ways(file, wanted)
    germany = regions.boundary(paths.BOUNDARY, inside_m=0)
    roads = count.pick(roads, np.flatnonzero(shapely.intersects(germany, roads.lines)))
    print(len(roads.ref), "roads,", round(float(roads.length.sum()) / 1000), "km", flush=True)

    _, located = cut(osm, work, roads.lines, "all")
    cycleways = cycle_routes.read_ways(located, count.is_cycleway)
    print(len(cycleways.ref), "cycleways near them", flush=True)
    _, left, right, either = count.Beside(cycleways).shares(roads, np.arange(len(roads.ref)))
    missing = np.array([count.missing_share(count.claimed(t), *v) for t, *v in zip(roads.tags, left, right, either)])
    chosen = np.flatnonzero(missing * roads.length >= MISSING_M)
    roads = count.pick(roads, chosen)
    print(len(roads.ref), "of them without it for", MISSING_M, "m or more", flush=True)

    highways, _ = cut(osm, work, roads.lines, "some")
    true = {k: np.memmap(osm.ids / f"{k}.idx", np.int64, "r") for k in ("node", "way", "relation")}
    kinds = {"n": "node", "w": "way", "r": "relation"}
    relations = {routes.relations[r][0] for ref in roads.ref.tolist() for r, _ in routes.on[ref]}
    things = []
    for o in osmium.FileProcessor(str(highways), osmium.osm.NODE | osmium.osm.WAY):
        if o.is_node():
            tags = {k.k: k.v for k in o.tags if k.k in ("highway", "crossing", "barrier", "traffic_sign")}
            things.append((0, int(true["node"][o.id - 1]), mutable.Node(location=(o.lon, o.lat), tags=tags, version=1)))
        else:
            tags = {k.k: k.v for k in o.tags if k.k in cycle_routes.KEEP or k.k.startswith(("cycleway", "sidewalk"))}
            nodes = [int(true["node"][n.ref - 1]) for n in o.nodes]
            way = mutable.Way(nodes=nodes, tags=tags, version=1, timestamp=o.timestamp)
            things.append((1, int(true["way"][o.id - 1]), way))
    keep = ("type", "route", "name", "ref", "network", "state", "proposed", "signed_direction", "roundtrip")
    for o in osmium.FileProcessor(str(file), osmium.osm.RELATION):
        if o.id in relations:
            members = [(m.type, int(true[kinds[m.type]][m.ref - 1]), m.role) for m in o.members]
            tags = {k.k: k.v for k in o.tags if k.k in keep}
            things.append((2, int(true["relation"][o.id - 1]), mutable.Relation(members=members, tags=tags, version=1)))
    header = osmium.io.Header()
    header.set("osmosis_replication_timestamp", f"{osm.as_of.isoformat()}T21:00:00Z")
    target = out / "missing.osm.pbf"
    target.unlink(missing_ok=True)
    with osmium.SimpleWriter(str(target), header=header) as w:
        for kind, number, thing in sorted(things, key=lambda t: t[:2]):
            thing.id = number
            (w.add_node, w.add_way, w.add_relation)[kind](thing)
    ids = {number for kind, number, _ in things if kind == 1}
    print(Counter(t[0] for t in things), f"{target.stat().st_size / 1e6:.1f} MB", flush=True)

    with gzip.open(out / "coverage.csv.gz", "wt") as f, open(coverage_file, newline="") as g:
        f.write("osm_id,mapillary_coverage\n")
        rows = csv.reader(g)
        next(rows)
        f.writelines(f"{row[0]},{row[1]}\n" for row in rows if int(row[0]) in ids)

    tree, found = shapely.STRtree(roads.lines), []
    for file in sorted(Path(paths.SIGNS).glob("mapillary_traffic-signs_*_latest.parquet")):
        t = pq.read_table(
            file,
            columns=["id", "value", "last_seen_at", "geometry"],
            filters=[("value", "in", list(evidence.NUMBER))],
        )
        lonlat = shapely.get_coordinates(shapely.from_wkb(np.array(t["geometry"].to_pylist(), object)))
        points = shapely.points(np.stack(TO_METRES.transform(*lonlat.T), 1))
        i, _ = tree.query(points, predicate="dwithin", distance=45.0)
        for k in np.unique(i).tolist():
            r = t.slice(k, 1).to_pylist()[0]
            found.append([str(r["id"]), r["value"], str(r["last_seen_at"])[:10], *lonlat[k].round(7).tolist()])
    print(len(found), "signs", Counter(f[1] for f in found).most_common())
    with gzip.open(out / "signs.ndjson.gz", "wt") as f:
        f.writelines(json.dumps(r) + "\n" for r in found)


if __name__ == "__main__":
    main(*sys.argv[1:])
