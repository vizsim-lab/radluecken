"""Study: the outlines of everything around the signs, to find a rule for plates."""

import base64
import gzip
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import mapbox_vector_tile
from shapely.geometry import shape

from radluecken import credentials, images

streets = [json.loads(line) for line in gzip.open(sys.argv[1], "rt")]
records = [r for r in json.loads(Path(sys.argv[2]).read_text())["records"] if r["campaign"] == "oneways"]
wanted = {(i["id"], i["sign"]) for r in records + streets for i in r.get("images") or [] if "below" in i}
mapillary = images.Mapillary(credentials.get("ACCESS_TOKEN"))
print(len(wanted), "images", flush=True)


def outlines(geometry):
    layers = mapbox_vector_tile.decode(base64.b64decode(geometry), default_options={"y_coord_down": True})
    return [[round(v) for v in p] for layer in layers.values() for f in layer["features"] for p in shape(f["geometry"]).exterior.coords]


def look(one):
    image, number = one
    about = mapillary._get(image, {"fields": "width,height,is_pano"}) or {}
    found = (mapillary._get(f"{image}/detections", {"fields": "value,geometry"}) or {}).get("data") or []
    keep = [(d["value"], outlines(d["geometry"])) for d in found if d["value"].startswith(("regulatory", "warning", "information", "complementary", "object--traffic-sign", "object--sign"))]
    return image, {"sign": number, "size": [about.get("width"), about.get("height"), about.get("is_pano")], "found": keep}


with ThreadPoolExecutor(8) as pool:
    result = dict(pool.map(look, sorted(wanted)))
with gzip.open(Path(sys.argv[3]) / "outlines.json.gz", "wt") as f:
    json.dump(result, f)
