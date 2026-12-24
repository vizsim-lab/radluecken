"""Study, not part of the search: what tells oneway streets that bicycles may use both ways from the others?

    uv run python scripts/oneway_study.py boxes 1/8 OUT   # all with rides against the direction, tagged or not
    uv run python scripts/oneway_study.py old 210101 OUT  # what these streets were in an older extract
    uv run python scripts/oneway_study.py signs OUT       # and what signs and images say about them
"""

import gzip
import json
import multiprocessing
import random
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np
import osmium
import pandas as pd
import pyproj
import shapely
import shapely.geometry

from radluecken import cli, credentials, evidence, findings, images, network, oneway, paths, regions, rules, search
from radluecken.rides import RideFile

MORE = (
    "maxspeed", "maxspeed:type", "source:maxspeed", "zone:maxspeed", "zone:traffic", "lanes", "width",
    "width:carriageway", "est_width", "sidewalk:both", "sidewalk:left", "sidewalk:right", "sidewalk:both:bicycle",
    "sidewalk:left:bicycle", "sidewalk:right:bicycle", "parking:both", "parking:left", "parking:right",
    "parking:lane:both", "bicycle_road", "oneway:bicycle", "cycleway:left:oneway", "cycleway:right:oneway",
    "check_date:cycleway", "check_date", "source:oneway:bicycle", "bus", "psv", "oneway:bus", "lit",
)  # fmt: skip
network.TAGS = tuple(dict.fromkeys(network.TAGS + MORE))
network._TAGS = frozenset(network.TAGS)
LABELS = ("open", "closed", "none", "other")
OPPOSITE = ("cycleway", "cycleway:left", "cycleway:right", "cycleway:both")


def labels(net):
    """What OSM says about bicycles against the direction of every oneway street."""
    out, forward = {}, np.ones(len(net.way_id), bool)
    for w, t in enumerate(net.tags):
        if t.get("highway") not in oneway.STREETS or t.get("junction") in ("roundabout", "circular"):
            continue
        if t.get("oneway") not in ("yes", "true", "1", "-1", "reverse"):
            continue
        forward[w] = t["oneway"] not in ("-1", "reverse")
        said = t.get("oneway:bicycle")
        if oneway.is_oneway(net, w) and not any(t.get(k) for k in oneway.SAID):
            out[w] = "none"
        elif said == "no" or any(str(t.get(k) or "").startswith("opposite") for k in OPPOSITE):
            out[w] = "open"
        elif said == "yes":
            out[w] = "closed"
        else:
            out[w] = "other"
    return out, forward


def matched(net, f, in_area, e, is_street, forward):
    """The rides on these streets, as in oneway.find."""
    ax, ay, bx, by = f.x[f.src], f.y[f.src], f.x[f.dst], f.y[f.dst]
    q = np.flatnonzero((f.length >= 5) & in_area[f.src])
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
    m = is_street[net.sw[s]]
    i, s, c = i[m], s[m], c[m]
    w = net.sw[s]
    along = np.where(forward[w], c > 0, c < 0)
    ways, at = np.unique(w, return_inverse=True)
    length = np.bincount(net.sw, net.sl, len(net.way_id))[ways]
    t = pd.DataFrame({"way": ways, "length": length})
    for name, side in (("along", along), ("against", ~along)):
        metres = np.bincount(at[side], f.length[q[i]][side], len(ways))
        rides_m = np.bincount(at[side], (f.length[q[i]] * f.count[q[i]])[side], len(ways))
        t[f"m_{name}"] = metres
        t[name] = np.round(rides_m / np.maximum(np.maximum(metres, 0.8 * length), 1)).astype(int)
    return t


def beside(net, ways, x, y):
    """What runs along the street within 25 m: the nearest cycleway and the nearest sidewalk."""
    s = net.segments(max(ways, key=lambda w: net.sl[net.segments(w)].sum()))
    k = s[np.argmin(np.hypot(net.x[net.sa[s]] - x, net.y[net.sa[s]] - y))]
    dx, dy = net.x[net.sb[k]] - net.x[net.sa[k]], net.y[net.sb[k]] - net.y[net.sa[k]]
    out = {}
    for q in net.tree.query(shapely.Point(x, y), predicate="dwithin", distance=25.0).tolist():
        w = int(net.sw[q])
        if w in ways:
            continue
        ex, ey = net.x[net.sb[q]] - net.x[net.sa[q]], net.y[net.sb[q]] - net.y[net.sa[q]]
        if abs(dx * ex + dy * ey) < 0.9 * max(np.hypot(dx, dy) * np.hypot(ex, ey), 1e-6):
            continue
        t, metres = net.tags[w], round(float(shapely.distance(shapely.Point(x, y), net.lines[q])), 1)
        cycle = t.get("highway") == "cycleway" or t.get("bicycle") in ("designated", "yes")
        kind = "cycleway" if cycle and t.get("highway") in ("cycleway", "path", "footway", "pedestrian", "track") else (
            "sidewalk" if t.get("highway") in ("footway", "path") else "street" if t.get("highway") in oneway.JOINS else None)
        if kind and metres < out.get(kind, [99])[0]:
            out[kind] = [metres, t.get("highway"), t.get("bicycle"), t.get("oneway"), t.get("oneway:bicycle")]
    return out


def one_box(box, pbf, ids, rides, area, places, as_of, out):
    started = time.time()
    net = network.read_pbf(pbf, ids)
    label, forward = labels(net)
    for w, name in label.items():
        if name != "none":  # for gates() and dual_carriageway() a oneway street like any other
            net.fwd[w], net.bwd[w] = (rules.OPEN, rules.ONEWAY) if forward[w] else (rules.ONEWAY, rules.OPEN)
    is_street = np.zeros(len(net.way_id), bool)
    is_street[list(label)] = True
    e = oneway.Settings()
    t = matched(net, rides, shapely.contains_xy(area, rides.x, rides.y), e, is_street, forward)
    of = np.array([label[w] for w in t["way"]])

    # How the tags are spread around: middle and label of every oneway street, ridden or not.
    all_ways = np.array(sorted(label))
    middle = np.array([net.segments(w)[len(net.segments(w)) // 2] for w in all_ways])
    mx, my = (net.x[net.sa[middle]] + net.x[net.sb[middle]]) / 2, (net.y[net.sa[middle]] + net.y[net.sb[middle]]) / 2
    kind = np.array([LABELS.index(label[w]) for w in all_ways])
    metres = np.bincount(net.sw, net.sl, len(net.way_id))[all_ways]
    ridden = dict(zip(t["way"].tolist(), zip(t["along"].tolist(), t["against"].tolist())))
    against = np.array([ridden.get(w, (0, 0))[1] for w in all_ways])
    tree = shapely.STRtree(shapely.points(mx, my))

    records = []
    for name in LABELS:
        table = oneway._merge_streets(t[of == name], net, e)
        found = findings.from_oneways(table, net, as_of)
        for r, z in zip(found, table.itertuples()):
            if not box.holds(r["lon"], r["lat"]):
                continue
            around = {}
            for reach in (500, 1500, 4000):
                near = tree.query(shapely.Point(z.x, z.y), predicate="dwithin", distance=reach)
                near = near[metres[near] >= 30]
                around[reach] = np.bincount(kind[near], minlength=4).tolist()
                busy = near[against[near] >= 20]
                around[f"{reach} ridden"] = np.bincount(kind[busy], minlength=4).tolist()
            records.append(
                {k: r[k] for k in ("id", "campaign", "lon", "lat", "geometry", "gates", "along", "against", "share",
                                   "rides", "length", "routes", "as_of")}
                | {"label": name, "tags": net.tags[z.way], "ways": len(z.ways), "around": around,
                   "edited": time.strftime("%Y", time.gmtime(int(net.edited[z.way]))), "version": int(net.version[z.way]),
                   "beside": beside(net, set(z.ways), z.x, z.y)}
            )  # fmt: skip
    findings.name_places(records, places)
    lines = []
    for row, name in zip(t.itertuples(), of):
        if row.along + row.against < 20 or row.length < 30:
            continue
        s = net.segments(row.way)
        k = s[len(s) // 2]
        lon, lat = findings._degrees(float(net.x[net.sa[k]]), float(net.y[net.sa[k]]))
        if box.holds(lon, lat):
            tags = net.tags[row.way]
            lines.append([int(net.way_id[row.way]), lon, lat, name, int(row.along), int(row.against), round(row.length),
                          tags.get("highway"), tags.get("maxspeed"), tags.get("surface")])  # fmt: skip
    (out / f"{box.key}.json").write_text(json.dumps({"streets": records, "ways": lines}, ensure_ascii=False))
    pbf.unlink()
    return f"{box.key}: {len(records)} streets, {len(lines)} ways, {time.time() - started:.0f} s"


def boxes(which, out):
    out.mkdir(parents=True, exist_ok=True)
    osm, rides, within = regions.Osm(paths.OSM), RideFile(paths.MOVEBIS), regions.boundary(paths.BOUNDARY)
    wanted = regions.part(regions.boxes(rides, bbox=cli._bounds(within)), which)
    places = regions.read_places(osm, paths.WORK)
    print(len(wanted), "boxes", flush=True)
    with ProcessPoolExecutor(2, mp_context=multiprocessing.get_context("spawn"), max_tasks_per_child=1) as pool:
        for i in range(0, len(wanted), search.AT_ONCE):
            batch = wanted[i : i + search.AT_ONCE]
            jobs = [
                pool.submit(one_box, box, file, osm.ids, rides.cut(box.around(search.RIDES_AROUND_M)),
                            regions.area_of(box, within), places, osm.as_of, out)
                for box, file in zip(batch, regions.cut(osm, batch, paths.WORK))
            ]  # fmt: skip
            for job in jobs:
                print(job.result(), flush=True)
    shutil.rmtree(paths.WORK, ignore_errors=True)


def collected(out):
    streets, ways = [], []
    for file in sorted(out.glob("*_*_*.json")):
        part = json.loads(file.read_text())
        streets += part["streets"]
        ways += part["ways"]
    return list({(r["id"], r["label"]): r for r in streets}.values()), ways


ROADS = ("residential,living_street,unclassified,pedestrian,tertiary,secondary,primary,tertiary_link,secondary_link,"
         "primary_link,service,road,construction,busway")  # fmt: skip
CELL = 0.01


def old(day, out):
    """Of every street the share that was oneway in the same direction, the other way round, two-way or not there."""
    url = f"https://download.geofabrik.de/europe/germany/germany-{day}.osm.pbf"
    raw, few = paths.DATA / f"{day}.osm.pbf", paths.DATA / f"{day}-roads.osm.pbf"
    if not raw.exists():
        subprocess.run(["curl", "-fsSL", "--retry", "5", "--retry-all-errors", "-o", str(raw), url], check=True)
    subprocess.run(["osmium", "tags-filter", "--overwrite", "-o", str(few), str(raw), f"w/highway={ROADS}"], check=True)
    raw.unlink()
    print(f"{few.stat().st_size / 1e6:.0f} MB of roads, state of {regions.osm_date(few)}", flush=True)
    streets, _ = collected(out)
    cells = set()
    for r in streets:
        for lon, lat in shapely.get_coordinates(shapely.geometry.shape(r["geometry"])):
            i, j = int(lon // CELL), int(lat // CELL)
            cells |= {(i + a, j + b) for a in (-1, 0, 1) for b in (-1, 0, 1)}
    a, b, direction, bicycles, ways = [], [], [], [], []
    reader = osmium.FileProcessor(str(few), osmium.osm.NODE | osmium.osm.WAY).with_locations("flex_mem")
    for o in reader.with_filter(osmium.filter.KeyFilter("highway")):
        if o.is_node():
            continue
        nodes = [(n.lon, n.lat) for n in o.nodes if n.location.valid()]
        if not any((int(lon // CELL), int(lat // CELL)) in cells for lon, lat in (nodes[:1] + nodes[-1:])):
            continue
        t = o.tags
        way = 1 if t.get("oneway") in ("yes", "true", "1") else -1 if t.get("oneway") in ("-1", "reverse") else 0
        if t.get("junction") in ("roundabout", "circular") and "oneway" not in t:
            way = 1
        opens = t.get("oneway:bicycle") == "no" or any((t.get(k) or "").startswith("opposite") for k in OPPOSITE)
        shut = t.get("oneway:bicycle") == "yes"
        for p, q in zip(nodes[:-1], nodes[1:]):
            a.append(p), b.append(q), direction.append(way), bicycles.append(1 if opens else -1 if shut else 0)
            ways.append(o.id)
    metric = pyproj.Transformer.from_crs(4326, network.METRIC_CRS, always_xy=True)
    a = np.stack(metric.transform(*np.array(a).T), 1)
    b = np.stack(metric.transform(*np.array(b).T), 1)
    tree, direction, bicycles = shapely.STRtree(shapely.linestrings(np.stack([a, b], 1))), np.array(direction), np.array(bicycles)
    print(len(a), "old segments", flush=True)
    result = {}
    for r in streets:
        counts = {"same": 0, "reversed": 0, "both": 0, "none": 0, "open": 0, "shut": 0}
        for line in shapely.get_parts(shapely.geometry.shape(r["geometry"])):
            xy = np.stack(metric.transform(*shapely.get_coordinates(line).T), 1)
            line = shapely.linestrings(xy)
            for at in np.arange(2.5, max(line.length, 3), 5.0):
                here = shapely.get_coordinates(shapely.line_interpolate_point(line, [at, max(at - 1, 0), at + 1]))
                dx, dy = here[2] - here[1]
                spot, found = shapely.Point(here[0]), None
                for k in tree.query(spot, predicate="dwithin", distance=8.0).tolist():
                    ex, ey = b[k] - a[k]
                    cos = (dx * ex + dy * ey) / max(np.hypot(dx, dy) * np.hypot(ex, ey), 1e-9)
                    if abs(cos) >= np.cos(np.radians(25)):
                        metres = shapely.distance(spot, tree.geometries[k])
                        if found is None or metres < found[0]:
                            found = (metres, k, cos)
                if found is None:
                    counts["none"] += 1
                    continue
                _, k, cos = found
                way = direction[k] * (1 if cos > 0 else -1)
                counts["both" if way == 0 else "same" if way > 0 else "reversed"] += 1
                counts["open"] += int(bicycles[k] > 0)
                counts["shut"] += int(bicycles[k] < 0)
        n = sum(counts[k] for k in ("same", "reversed", "both", "none")) or 1
        result[f"{r['id']} {r['label']}"] = {k: round(v / n, 2) for k, v in counts.items() if v}
    (out / f"old-{day}.json").write_text(json.dumps(result))
    print(len(result), "streets", flush=True)


def signs(out, sample=800):
    streets, ways = collected(out)
    for file in sorted(out.glob("old-*.json")):
        then = json.loads(file.read_text())
        for r in streets:
            r.setdefault("old", {})[file.stem[4:]] = then.get(f"{r['id']} {r['label']}")
    today = date.fromisoformat(streets[0]["as_of"])
    evidence.add_signs(streets, evidence.read_signs(paths.SIGNS, today))
    random.seed(1)
    asked = []
    for name in ("open", "closed"):
        some = [r for r in streets if r["label"] == name]
        asked += random.sample(some, min(sample, len(some)))
    print(len(streets), "streets,", len(asked), "asked for images", flush=True)
    images.add_images(asked, credentials.get("ACCESS_TOKEN"))
    with gzip.open(out / "streets.ndjson.gz", "wt", encoding="utf-8") as f:
        for r in streets:
            r.pop("geometry")
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with gzip.open(out / "ways.ndjson.gz", "wt", encoding="utf-8") as f:
        for r in ways:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    if sys.argv[1] == "boxes":
        boxes(sys.argv[2], Path(sys.argv[3]))
    elif sys.argv[1] == "old":
        old(sys.argv[2], Path(sys.argv[3]))
    else:
        signs(Path(sys.argv[2]))
