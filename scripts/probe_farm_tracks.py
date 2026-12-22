"""A look at the data behind the farm tracks on cycle routes: what Mapillary covers and which signs stand there.

Writes a small OSM file with these ways, every way that touches them and their cycle routes, the rows of
the coverage table for all spots, and every sign close by. Only to design the campaign with real data.
"""

from __future__ import annotations

import csv
import gzip
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import osmium
import osmium.osm.mutable as mutable
import pyarrow.parquet as pq
import pyproj
import shapely

from radluecken import paths, regions

NEAR_M = 60.0


def osmium_(*args):
    r = subprocess.run(["osmium", *map(str, args)], capture_output=True, text=True)
    if r.returncode not in (0, 1):  # 1: some ids were not there
        raise RuntimeError(r.stderr[-1500:])


def main(osm_folder, spots_file, coverage_file, signs_folder, out):
    osm, out, work = regions.Osm(Path(osm_folder)), Path(out), paths.WORK / "probe"
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    spots = [json.loads(line) for line in gzip.open(spots_file, "rt")]
    farm = [s for s in spots if s["case"] == "closed" and s["kind"] == "farm track"]
    true = {k: np.memmap(osm.ids / f"{k}.idx", np.int64, "r") for k in ("node", "way", "relation")}

    # --- Coverage
    covered, rows = {}, 0
    with open(coverage_file, newline="") as f:
        reader = csv.reader(f)
        print("columns", next(reader))
        for row in reader:
            rows += 1
            covered[int(row[0])] = row[1]
            if rows <= 3:
                print(row)
    print(rows, "rows", Counter(covered.values()))
    table = defaultdict(Counter)
    for s in spots:
        k = s["kind"] if s["case"] == "closed" else "task" if s["task"] else "no task"
        share = sum(w in covered for w in s["ways"]) / len(s["ways"])
        t = table[(s["case"], k)]
        t["spots"] += 1
        t["some"] += share > 0
        t["half"] += share >= 0.5
        t["pano"] += any(covered.get(w) == "pano" for w in s["ways"])
    for k, t in sorted(table.items()):
        print(k, dict(t))

    # --- The ways of the farm tracks and all that touches them
    ids = np.array(sorted({w for s in farm for w in s["ways"]}))
    refs = np.flatnonzero(np.isin(np.asarray(true["way"]), ids)) + 1
    print(len(ids), "ways,", len(refs), "found")
    (work / "ways.txt").write_text("\n".join(f"w{r}" for r in refs))
    osmium_("getid", "-O", "-r", "-i", work / "ways.txt", "-o", work / "farm.osm.pbf", osm.file)
    nodes = {n.ref for o in osmium.FileProcessor(str(work / "farm.osm.pbf"), osmium.osm.WAY) for n in o.nodes}
    (work / "nodes.txt").write_text("\n".join([f"n{n}" for n in nodes] + [f"w{r}" for r in refs]))
    osmium_("getparents", "-O", "-i", work / "nodes.txt", "-o", work / "parents.osm.pbf", osm.file)
    around = [o.id for o in osmium.FileProcessor(str(work / "parents.osm.pbf"), osmium.osm.WAY)]
    (work / "around.txt").write_text("\n".join(f"w{r}" for r in around))
    osmium_("getid", "-O", "-r", "-i", work / "around.txt", "-o", work / "around.osm.pbf", osm.file)
    header = osmium.io.Header()
    header.set("timestamp", f"{osm.as_of.isoformat()}T21:00:00Z")
    header.set("generator", "radluecken probe")
    kinds = {"n": "node", "w": "way", "r": "relation"}
    target = out / "farm-tracks.osm.pbf"
    target.unlink(missing_ok=True)
    with osmium.SimpleWriter(str(target), header=header) as w:
        things = []
        for o in osmium.FileProcessor(str(work / "around.osm.pbf")):
            if o.is_node():
                things.append(
                    (0, int(true["node"][o.id - 1]), mutable.Node(o, tags=dict(o.tags), location=(o.lon, o.lat)))
                )
            elif o.is_way():
                things.append(
                    (
                        1,
                        int(true["way"][o.id - 1]),
                        mutable.Way(o, tags=dict(o.tags), nodes=[int(true["node"][n.ref - 1]) for n in o.nodes]),
                    )
                )
        for o in osmium.FileProcessor(str(work / "parents.osm.pbf"), osmium.osm.RELATION):
            members = [(m.type, int(true[kinds[m.type]][m.ref - 1]), m.role) for m in o.members]
            things.append((2, int(true["relation"][o.id - 1]), mutable.Relation(o, tags=dict(o.tags), members=members)))
        for kind, number, thing in sorted(things, key=lambda t: t[:2]):
            thing.id = number
            (w.add_node, w.add_way, w.add_relation)[kind](thing)
    print(Counter(t[0] for t in things), f"{target.stat().st_size / 1e6:.1f} MB")

    # --- The table for these ways and those of all spots
    wanted = {w for s in spots for w in s["ways"]} | {number for kind, number, _ in things if kind == 1}
    with gzip.open(out / "coverage.csv.gz", "wt") as f:
        f.write("osm_id,mapillary_coverage\n")
        f.writelines(f"{w},{covered[w]}\n" for w in sorted(wanted) if w in covered)

    # --- Every sign close to them
    to_metres = pyproj.Transformer.from_crs(4326, 25832, always_xy=True).transform
    lines = []
    for o in osmium.FileProcessor(str(work / "farm.osm.pbf"), osmium.osm.NODE | osmium.osm.WAY).with_locations():
        if o.is_way():
            points = [(n.lon, n.lat) for n in o.nodes]
            lines.append(shapely.linestrings(np.stack(to_metres(*np.array(points).T), 1)))
    tree, found = shapely.STRtree(lines), []
    for file in sorted(Path(signs_folder).glob("mapillary_traffic-signs_*_latest.parquet")):
        t = pq.read_table(file)
        if not found:
            print(t.schema)
        lonlat = shapely.get_coordinates(shapely.from_wkb(np.array(t["geometry"].to_pylist(), object)))
        points = shapely.points(np.stack(to_metres(*lonlat.T), 1))
        i, _ = tree.query(points, predicate="dwithin", distance=NEAR_M)
        for k in np.unique(i).tolist():
            r = t.slice(k, 1).to_pylist()[0]
            found.append(
                [
                    str(r["id"]),
                    r["value"],
                    str(r["first_seen_at"])[:10],
                    str(r["last_seen_at"])[:10],
                    *lonlat[k].round(7).tolist(),
                ]
            )
    print(len(found), "signs", Counter(f[1] for f in found).most_common(60))
    with gzip.open(out / "signs.ndjson.gz", "wt") as f:
        f.writelines(json.dumps(r) + "\n" for r in found)


if __name__ == "__main__":
    main(*sys.argv[1:])
