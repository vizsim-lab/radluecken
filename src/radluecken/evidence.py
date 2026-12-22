"""What street-level imagery knows about a spot: detected traffic signs and the newest image.

Both are optional. Signs come from the weekly files of vizsim/mapillary_trafficsigns, images
from the Mapillary API (needs a token). With neither, a task links to the Mapillary map.
"""

from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pyproj
import requests
import shapely
from shapely.geometry import shape

from radluecken.network import METRIC_CRS

GRAPH_URL = "https://graph.mapillary.com/"
SIGNS_URL = "https://data.vizsim.de/mapillary_trafficsigns/"
MANIFEST = "ml-ts_metadata.json"

# Signs that say bicycles may ride here. The classes are Mapillary's.
SIGNS = {
    "regulatory--bicycles-only--g1": "237",
    "regulatory--shared-path-pedestrians-and-bicycles--g1": "240",
    "regulatory--dual-path-bicycles-and-pedestrians--g1": "241",
    "regulatory--dual-path-pedestrians-and-bicycles--g1": "241",
    "complementary--except-bicycles--g1": "1022-10",
    "complementary--bike-route--g1": "1000-33",
}
# For a oneway street only the two signs that open it against the direction count.
ONEWAY_SIGNS = frozenset({"1022-10", "1000-33"})
SIGN_REACH_M = 25.0
SEEN_WITHIN_YEARS = 3


# --- Traffic signs ----------------------------------------------------------


def fetch_signs(folder: str | Path) -> None:
    """Mirror the sign files of all states, only what is newer on the server."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    manifest = requests.get(SIGNS_URL + MANIFEST, timeout=60)
    manifest.raise_for_status()
    for state in sorted(manifest.json()["bundeslaender"]):
        file = folder / f"mapillary_traffic-signs_{state}_latest.parquet"
        headers = {"If-Modified-Since": _http_date(file.stat().st_mtime)} if file.exists() else {}
        with requests.get(SIGNS_URL + file.name, headers=headers, stream=True, timeout=120) as r:
            if r.status_code == 304:
                continue
            r.raise_for_status()
            part = file.with_suffix(".tmp")
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            part.replace(file)
            print(f"{file.name}: {file.stat().st_size / 1e6:.0f} MB")


def _http_date(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")


def read_signs(folder: str | Path, today: date):
    """The signs of SIGNS seen lately, as (metric points, numbers, last seen, feature ids)."""
    since = today.replace(year=today.year - SEEN_WITHIN_YEARS, day=min(today.day, 28)).isoformat()
    points, numbers, seen, ids = [], [], [], []
    files = sorted(Path(folder).glob("mapillary_traffic-signs_*_latest.parquet"))
    if not files:
        raise FileNotFoundError(f"no mapillary_traffic-signs_*_latest.parquet in {folder} (radluecken fetch --signs)")
    for file in files:
        t = pq.read_table(
            file, columns=["id", "value", "last_seen_at", "geometry"], filters=[("value", "in", list(SIGNS))]
        )
        last = [str(d)[:10] for d in t["last_seen_at"].to_pylist()]
        keep = [i for i, d in enumerate(last) if d >= since]
        wkb = t["geometry"].to_pylist()
        value, feature = t["value"].to_pylist(), t["id"].to_pylist()
        points += [wkb[i] for i in keep]
        numbers += [SIGNS[value[i]] for i in keep]
        seen += [last[i] for i in keep]
        ids += [str(feature[i]) for i in keep]
    lonlat = shapely.get_coordinates(shapely.from_wkb(np.array(points, object))) if points else np.empty((0, 2))
    x, y = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform(lonlat[:, 0], lonlat[:, 1])
    return shapely.points(x, y), np.array(numbers), np.array(seen), np.array(ids)


def add_signs(records, signs) -> int:
    """Put the signs close to each finding into record["signs"], the nearest of every number."""
    points, numbers, seen, ids = signs
    transform = pyproj.Transformer.from_crs(4326, METRIC_CRS, always_xy=True).transform
    shapes = [shapely.transform(shape(r["geometry"]), transform, interleaved=False) for r in records]
    i, j = shapely.STRtree(points).query(shapes, predicate="dwithin", distance=SIGN_REACH_M)
    found = {}
    for a, b in zip(i.tolist(), j.tolist()):
        if records[a]["campaign"] == "oneways" and numbers[b] not in ONEWAY_SIGNS:
            continue
        found.setdefault(a, []).append((float(shapely.distance(shapes[a], points[b])), b))
    for a, record in enumerate(records):
        best = {}
        for distance, b in sorted(found.get(a, [])):
            best.setdefault(
                numbers[b],
                {"number": str(numbers[b]), "metres": round(distance), "last_seen": str(seen[b]), "id": str(ids[b])},
            )
        record["signs"] = list(best.values())
    return sum(bool(r["signs"]) for r in records)


# --- Images -----------------------------------------------------------------


def add_images(records, token: str, workers: int = 8) -> int:
    """Put the best image of each spot into record["image"]: one that shows a detected sign,
    else the newest that looks at the spot. None where there is no image."""
    if not token.startswith("MLY|"):  # never send a token meant for someone else
        raise ValueError("MAPILLARY_ACCESS_TOKEN is no Mapillary token: those start with MLY|")
    session = requests.Session()
    session.headers["Authorization"] = f"OAuth {token}"
    session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=workers))
    with ThreadPoolExecutor(workers) as pool:
        for record, image in zip(records, pool.map(lambda r: _image(session, r), records)):
            record["image"] = image
    return sum(bool(r["image"]) for r in records)


def _image(session, record):
    for sign in record.get("signs") or []:
        answer = _get(session, sign["id"], {"fields": "images{id,captured_at}"})
        images = (answer.get("images") or {}).get("data") or []
        if images:
            newest = max(images, key=lambda i: (i["captured_at"], str(i["id"])))
            return {"id": str(newest["id"]), "date": _day(newest["captured_at"]), "sign": sign["number"]}
    lon, lat = record["lon"], record["lat"]
    dy, dx = 35 / 111_200, 35 / (111_200 * math.cos(math.radians(lat)))
    answer = _get(
        session,
        "images",
        {
            "fields": "id,captured_at,computed_geometry,geometry,compass_angle,is_pano",
            "limit": 500,
            "bbox": f"{lon - dx:.6f},{lat - dy:.6f},{lon + dx:.6f},{lat + dy:.6f}",
        },
    )
    image = newest_looking_at(answer.get("data") or [], lon, lat)
    return image and {"id": str(image["id"]), "date": _day(image["captured_at"]), "sign": None}


def newest_looking_at(images, lon: float, lat: float):
    """The newest image that has the spot in view: a panorama, one within 6 m, or one that
    looks within 60 degrees of it. None when there is none."""
    seeing = []
    for image in images:
        place = image.get("computed_geometry") or image.get("geometry")
        if not place:
            continue
        x, y = place["coordinates"]
        east, north = (lon - x) * 111_200 * math.cos(math.radians(lat)), (lat - y) * 111_200
        turn = abs((math.degrees(math.atan2(east, north)) - (image.get("compass_angle") or 0) + 180) % 360 - 180)
        if image.get("is_pano") or math.hypot(east, north) <= 6 or turn <= 60:
            seeing.append(image)
    return max(seeing, key=lambda i: (i["captured_at"], str(i["id"])), default=None)


def _get(session, what, params, tries=4):
    """One request, repeated when the server is busy. A refused token ends the run."""
    for attempt in range(tries):
        try:
            r = session.get(GRAPH_URL + what, params=params, timeout=60)
            if r.status_code < 500 and r.status_code != 429:
                if r.status_code == 404 or (r.status_code == 400 and "does not exist" in r.text):
                    return {}  # a detection that is gone
                r.raise_for_status()
                return r.json()
            error = f"HTTP {r.status_code}"
        except requests.ConnectionError as e:
            error = str(e)
        if attempt < tries - 1:
            time.sleep(2**attempt)
    raise RuntimeError(f"Mapillary does not answer: {error}")


def _day(milliseconds) -> str:
    return datetime.fromtimestamp(milliseconds / 1000, UTC).date().isoformat()
