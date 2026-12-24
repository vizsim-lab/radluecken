"""Study: how common are bicycle plates in the town, and what do the things below a sign look like?

    uv run --with pillow python scripts/study3.py data/study/streets.ndjson.gz data/last/findings.json OUT
"""

import base64
import gzip
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import mapbox_vector_tile
import numpy as np
import pyproj
import requests
import shapely
from PIL import Image
from shapely.geometry import shape

from radluecken import credentials, evidence, images, network, paths

streets = [json.loads(line) for line in gzip.open(sys.argv[1], "rt")]
records = [r for r in json.loads(Path(sys.argv[2]).read_text())["records"] if r["campaign"] == "oneways"]
out = Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)

# --- The town --------------------------------------------------------------------------------------------
points, lonlat, numbers, seen, ids = evidence.read_signs(paths.SIGNS, date(2026, 12, 21), 6)
xy = shapely.get_coordinates(points)
of = {n: np.flatnonzero(np.isin(numbers, n)) for n in (("267",), ("220-10", "220-20"), ("1022-10",), ("1000-33",))}
trees = {n: shapely.STRtree(points[i]) for n, i in of.items()}
bikes = np.r_[of[("1022-10",)], of[("1000-33",)]]
bike_tree = shapely.STRtree(points[bikes])


def with_plate(n, reach):
    """Whether a bicycle plate was detected right at each of these signs."""
    i = of[n]
    a, _ = bike_tree.query(points[i], predicate="dwithin", distance=reach)
    has = np.zeros(len(i), bool)
    has[a] = True
    return has


plated = {(n, reach): with_plate(n, reach) for n in (("267",), ("220-10", "220-20")) for reach in (4.0, 8.0)}
to_metres = pyproj.Transformer.from_crs(4326, network.METRIC_CRS, always_xy=True)
town = {}
for r in streets:
    spot = shapely.Point(*to_metres.transform(r["lon"], r["lat"]))
    own = shapely.multipoints([to_metres.transform(*g[:2]) for side in r["gates"].values() for g in side] or [spot.coords[0]])
    row = {}
    for reach in (1000, 2000, 4000, 8000):
        for n, tree in trees.items():
            near = tree.query(spot, predicate="dwithin", distance=reach)
            near = near[shapely.distance(own, points[of[n][near]]) > 40] if len(near) else near
            name = n[0][:4]
            row[f"{name} {reach}"] = len(near)
            for gap in (4.0, 8.0):
                if (n, gap) in plated:
                    row[f"{name} mit{gap:.0f} {reach}"] = int(plated[n, gap][near].sum()) if len(near) else 0
    town[f"{r['id']} {r['label']}"] = row
(out / "town.json").write_text(json.dumps(town))
print(len(town), "streets", flush=True)

# --- What is below a sign ---------------------------------------------------------------------------------
mapillary = images.Mapillary(credentials.get("ACCESS_TOKEN"))
wanted = list({(i["id"], i["sign"]) for r in records for i in r["images"] if "below" in i})
print(len(wanted), "signs", flush=True)


def polygon(geometry):
    layers = mapbox_vector_tile.decode(base64.b64decode(geometry), default_options={"y_coord_down": True})
    shapes = [shape(f["geometry"]) for layer in layers.values() for f in layer["features"]]
    return shapely.union_all(shapes), next(iter(layers.values()))["extent"]


def look(one):
    image, number = one
    try:
        answer = mapillary._get(image, {"fields": "thumb_original_url,width,height"}) or {}
        found = mapillary._get(f"{image}/detections", {"fields": "value,geometry"}) or {}
        boxes = [(d["value"], *polygon(d["geometry"])) for d in found.get("data") or []]
        signs = [(p, e) for value, p, e in boxes if value.startswith(images.CLASS[number])]
        if not signs:
            return image, None
        sign, extent = max(signs, key=lambda s: s[0].envelope.area)
        left, top, right, bottom = sign.bounds
        size = (bottom - top) * (1 if number == "267" else 2.5)
        picture = Image.open(io.BytesIO(requests.get(answer["thumb_original_url"], timeout=120).content)).convert("RGB")
        w, h = picture.size
        result = {"sign": number, "size": [w, h], "px": round((right - left) / extent * w), "below": []}
        for value, p, _ in boxes:
            l, t, r, b = p.bounds
            if abs((l + r) / 2 - (left + right) / 2) < 0.6 * (right - left) and t < bottom + 0.8 * size and b > bottom + 0.25 * size:
                crop = picture.crop([round(l / extent * w), round(t / extent * h), round(r / extent * w) + 1, round(b / extent * h) + 1])
                a = np.asarray(crop.convert("HSV"), float) / 255
                rgb = np.asarray(crop, float) / 255
                hue, sat, val = a[..., 0], a[..., 1], a[..., 2]
                inner = np.s_[a.shape[0] // 5 : max(a.shape[0] * 4 // 5, 1), a.shape[1] // 5 : max(a.shape[1] * 4 // 5, 1)]
                strong = (sat > 0.35) & (val > 0.12)
                red = strong & ((hue < 0.05) | (hue > 0.9))
                blue = strong & (hue > 0.52) & (hue < 0.72)
                pale = (sat < 0.25) & (val > 0.45 * np.quantile(val, 0.95))
                corners = np.concatenate([rgb[c].reshape(-1, 3) for c in (np.s_[:2, :2], np.s_[:2, -2:], np.s_[-2:, :2], np.s_[-2:, -2:])])
                result["below"].append({
                    "value": value, "fill": round(p.area / max(p.envelope.area, 1e-9), 3), "points": len(shapely.get_coordinates(p)),
                    "wide": round((r - l) / extent * w), "high": round((b - t) / extent * h),
                    "red": round(float(red.mean()), 3), "blue": round(float(blue.mean()), 3), "pale": round(float(pale.mean()), 3),
                    "red_in": round(float(red[inner].mean()), 3), "blue_in": round(float(blue[inner].mean()), 3),
                    "sat": round(float(np.median(sat)), 3), "val": round(float(np.median(val)), 3),
                    "corner": [round(float(v), 3) for v in corners.mean(0)], "gap": round((t - bottom) / (bottom - top), 2),
                    "rel": [round((r - l) / (right - left), 2), round((b - t) / (bottom - top), 2)],
                })  # fmt: skip
        return image, result
    except Exception as error:
        return image, {"error": f"{type(error).__name__}: {error}"[:200]}


with ThreadPoolExecutor(8) as pool:
    looked = dict(pool.map(look, wanted))
(out / "below.json").write_text(json.dumps(looked))
print(sum(bool(v and v.get("below")) for v in looked.values()), "with something below", flush=True)
