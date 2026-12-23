"""Everything beside the roads on cycle routes that are closed to bicycles by use_sidepath, as a small
OSM file with the true ids. Only to design the campaign with real data."""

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

from radluecken import cycle_routes, paths, regions, rules
from radluecken.findings import TO_DEGREES, TO_METRES

BESIDE_M = 45.0


def main(coverage_file, out):
    osm, out, work = regions.Osm(paths.OSM), Path(out), paths.WORK / "probe"
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    plain, file = work / "routes-plain.osm.pbf", work / "routes.osm.pbf"
    regions._osmium("tags-filter", "--overwrite", "-o", plain, osm.file, "r/route=bicycle")
    regions._osmium("add-locations-to-ways", "--overwrite", "-f", "pbf,locations_on_ways=true", "-o", file, plain)
    routes = cycle_routes.Routes(file)
    ways = cycle_routes.read_ways(file, lambda t, ref: "highway" in t and ref in routes.on)
    germany = regions.boundary(paths.BOUNDARY, inside_m=0)
    count, roads = Counter(), []
    for i in range(len(ways.ref)):
        roles = {role for _, role in routes.on[int(ways.ref[i])]}
        fwd, bwd = cycle_routes.verdict(ways.tags[i])
        used = [fwd] if roles == {"forward"} else [bwd] if roles == {"backward"} else [fwd, bwd]
        if rules.USE_SIDEPATH in used:
            whole = rules.OPEN not in used
            count["closed both ways" if whole else "closed one way"] += 1
            roads.append(i)
    inside = shapely.intersects(germany, ways.lines[roads])
    roads = np.array(roads)[inside]
    print(count, len(roads), "in Germany", round(float(ways.length[roads].sum()) / 1000), "km", flush=True)

    around = shapely.union_all(shapely.simplify(shapely.buffer(ways.lines[roads], BESIDE_M, quad_segs=2), 5))
    around = shapely.transform(around, TO_DEGREES.transform, interleaved=False)
    area = work / "area.geojson"
    area.write_text(
        json.dumps({"type": "Feature", "properties": {}, "geometry": json.loads(shapely.to_geojson(around))})
    )
    cut, highways = work / "cut.osm.pbf", work / "highways.osm.pbf"
    regions._osmium("extract", "--overwrite", "-s", "complete_ways", "-p", area, "-o", cut, osm.file)
    regions._osmium("tags-filter", "--overwrite", "-o", highways, cut, "w/highway")

    true = {k: np.memmap(osm.ids / f"{k}.idx", np.int64, "r") for k in ("node", "way", "relation")}
    kinds, chosen = {"n": "node", "w": "way", "r": "relation"}, {int(ways.ref[i]) for i in roads}
    wanted = {routes.relations[r][0] for ref in chosen for r, _ in routes.on[ref]}
    things = []
    for o in osmium.FileProcessor(str(highways), osmium.osm.NODE | osmium.osm.WAY):
        if o.is_node():
            tags = {k.k: k.v for k in o.tags if k.k in ("highway", "crossing", "barrier", "traffic_sign")}
            things.append((0, int(true["node"][o.id - 1]), mutable.Node(location=(o.lon, o.lat), tags=tags, version=1)))
        else:
            tags = {k.k: k.v for k in o.tags if k.k in cycle_routes.KEEP}
            nodes = [int(true["node"][n.ref - 1]) for n in o.nodes]
            things.append(
                (1, int(true["way"][o.id - 1]), mutable.Way(nodes=nodes, tags=tags, version=1, timestamp=o.timestamp))
            )
    for o in osmium.FileProcessor(str(file), osmium.osm.RELATION):
        if o.id in wanted:
            members = [(m.type, int(true[kinds[m.type]][m.ref - 1]), m.role) for m in o.members]
            tags = {
                k.k: k.v
                for k in o.tags
                if k.k
                in ("type", "route", "name", "ref", "network", "state", "proposed", "signed_direction", "roundtrip")
            }
            things.append((2, int(true["relation"][o.id - 1]), mutable.Relation(members=members, tags=tags, version=1)))
    header = osmium.io.Header()
    header.set("osmosis_replication_timestamp", f"{osm.as_of.isoformat()}T21:00:00Z")
    target = out / "on-roads.osm.pbf"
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

    tree, found = shapely.STRtree(ways.lines[roads]), []
    numbers = (
        "bicycles-only",
        "shared-path",
        "dual-path",
        "except-bicycles",
        "bike-route",
        "pedestrians-only",
        "no-bicycles",
    )
    for file in sorted(Path(paths.SIGNS).glob("mapillary_traffic-signs_*_latest.parquet")):
        t = pq.read_table(file, columns=["id", "value", "last_seen_at", "geometry"])
        t = t.filter([any(n in v for n in numbers) for v in t["value"].to_pylist()])
        lonlat = shapely.get_coordinates(shapely.from_wkb(np.array(t["geometry"].to_pylist(), object)))
        points = shapely.points(np.stack(TO_METRES.transform(*lonlat.T), 1))
        i, _ = tree.query(points, predicate="dwithin", distance=BESIDE_M)
        for k in np.unique(i).tolist():
            r = t.slice(k, 1).to_pylist()[0]
            found.append([str(r["id"]), r["value"], str(r["last_seen_at"])[:10], *lonlat[k].round(7).tolist()])
    print(len(found), "signs", Counter(f[1] for f in found).most_common())
    with gzip.open(out / "signs.ndjson.gz", "wt") as f:
        f.writelines(json.dumps(r) + "\n" for r in found)


if __name__ == "__main__":
    main(*sys.argv[1:])
