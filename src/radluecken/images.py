"""The Mapillary images a task links to: the newest ones that show what decides it.

That is a sign most of the time. So an image on which the right sign was detected comes first, taken
from its front and from close by. For a oneway street those are "no entry" where one drives out of it
and the oneway sign where one drives in; what counts is whether a plate hangs below them. Without a
detected sign it is an image from where that sign could be read, else one that looks at the spot.
"""

from __future__ import annotations

import base64
import csv
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from itertools import pairwise

import mapbox_vector_tile
import requests
import shapely
from shapely import affinity
from shapely.geometry import shape

from radluecken import paths

GRAPH_URL = "https://graph.mapillary.com/"
FIELDS = "id,captured_at,computed_geometry,geometry,computed_compass_angle,compass_angle,is_pano,width,height"
AROUND_M = 35.0  # half the side of the box in which images are looked for

FAR_M = 30.0  # nothing on a sign can be read from further away
GOOD_M = (3.0, 16.0)  # here it can, and the sign is not above the picture yet
BEST_M = 9.0
WORTH_DAYS = 730  # a good distance makes up for this much age
SIGN_AT_GATE_M = 25.0
VOTES = 3  # images of a sign that are asked whether a plate hangs below it
MOTORWAY_M = 15.0  # from the middle of a carriageway, with some metres the position is off
ENTRANCES, SHOWN = 6, 3  # so many entrances of a farm track are looked at, so many images shown

DAY = 86_400_000  # captured_at is in milliseconds


def add_images(records, token: str, workers: int = 8) -> int:
    """Put the images of each finding into record["images"], best first; empty where there is none."""
    mapillary = Mapillary(token, workers)
    signs = [s["id"] for r in records for s in _signs(r)]
    of_sign = mapillary.of_signs(dict.fromkeys(signs))

    def choose(record):
        motorways = record.get("motorways") or []

        def usable(found):
            return [i for i in found or [] if not (motorways and _from_motorway(i, motorways))]

        of_one = {s["id"]: usable(of_sign.get(s["id"])) for s in _signs(record)}

        def around(lon, lat):
            return usable(mapillary.around(lon, lat))

        if record.get("gates"):
            return _of_oneway(record, of_one, around, mapillary.plate_below)
        if record.get("entrances"):
            return _of_track(record, of_one, around)
        if record.get("cycleways"):
            return _of_cycleways(record, of_one, around)
        return _of_gap(record, of_one, around)

    with ThreadPoolExecutor(workers) as pool:
        for record, images in zip(records, pool.map(choose, records)):
            record["images"] = images
            record.pop("image", None)  # as it was called before
    return sum(bool(r["images"]) for r in records)


def _signs(record) -> list:
    """Signs that say yes, then those that answer the question either way."""
    return (record.get("signs") or []) + (record.get("look_at") or [])


def _of_gap(record, of_sign, around) -> list:
    for sign in _signs(record):
        images = of_sign.get(sign["id"]) or []
        image = best(images, sign["lon"], sign["lat"]) or max(images, key=_age, default=None)
        if image:
            return [_entry(image, "spot", sign["number"])]
    image = best(around(record["lon"], record["lat"]), record["lon"], record["lat"], detected=False)
    return [_entry(image, "spot")] if image else []


def _of_oneway(record, of_sign, around, plate_below) -> list:
    """One image of where the street ends and one of where it begins, else one from the street."""
    out = [image for side in ("out", "in") if (image := _of_gate(record, side, of_sign, around, plate_below))]
    if not any(i["sign"] in PLATES for i in out):
        # A plate for bicycles close by that does not hang at one of the gates: worth a look, too.
        for sign in record.get("signs") or []:
            image = best(of_sign.get(sign["id"]) or [], sign["lon"], sign["lat"])
            if image:
                out.append(_entry(image, "street", sign["number"]))
                break
    if not out:
        image = best(around(record["lon"], record["lat"]), record["lon"], record["lat"], detected=False)
        return [_entry(image, "street")] if image else []
    # A plate for bicycles says it all, a sign with some plate comes next.
    return sorted(out, key=lambda i: (i["sign"] not in PLATES, not i.get("below"), i["sign"] is None))


def _of_track(record, of_sign, around) -> list:
    """Of every entrance one image: of a sign that was detected there, else one that looks in. And one
    of a sign further in."""

    def of_signs_at(entrance):
        for sign in _signs(record):
            images = of_sign.get(sign["id"]) or [] if sign["entrance"] == entrance else []
            image = best(images, sign["lon"], sign["lat"]) or max(images, key=_age, default=None)
            if image:
                return image, sign["number"]
        return None, None

    out = []
    for k, door in enumerate(record["entrances"][:ENTRANCES]):
        image, sign = of_signs_at(k)
        lon, lat = door["lon"], door["lat"]
        image = image or best(around(lon, lat), lon, lat, [door["into"]], within=40, detected=False)
        if image:
            out.append(_entry(image, "entrance", sign) | {"entrance": k})
    image, sign = of_signs_at(None)
    if image:
        out.append(_entry(image, "way", sign))
    # The newest first, and before those the ones with a sign. One image may show the signs of both.
    out.sort(key=lambda i: i["date"], reverse=True)
    out.sort(key=lambda i: i["sign"] is None)
    once = {}
    for image in out:
        once.setdefault(image["id"], image)
    return list(once.values())[:SHOWN]


def _of_cycleways(record, of_sign, around) -> list:
    """Of every cycleway beside a road, or of the place where it is missing, one image of a sign there.
    Without any, one that looks at the first."""
    out = {}
    for k in range(len(record["cycleways"])):
        for sign in _signs(record):
            images = of_sign.get(sign["id"]) or [] if sign["cycleway"] == k else []
            image = best(images, sign["lon"], sign["lat"]) or max(images, key=_age, default=None)
            if image:
                out.setdefault(image["id"], _entry(image, "cycleway", sign["number"]) | {"cycleway": k})
                break
    line = shape(record["cycleways"][0]["geometry"])
    for share in () if out else (0.5, 0.0, 1.0):
        lon, lat = line.interpolate(share, normalized=True).coords[0]
        image = best(around(lon, lat), lon, lat, detected=False)
        if image:
            return [_entry(image, "road")]
    return list(out.values())


# Below "no entry" and the oneway sign: open to bicycles.
PLATES = ("1022-10", "1000-33")
# The signs that can carry one, as Mapillary calls them. It seldom reads which plate hangs below, but
# nearly always marks that something does.
CLASS = {
    "267": "regulatory--no-entry--",
    "220-10": "regulatory--one-way-left--",
    "220-20": "regulatory--one-way-right--",
}
SOME_SIGN = "object--traffic-sign--front"
OTHER_SIGNS = ("regulatory--", "warning--", "information--", "complementary--")


@dataclass(frozen=True)
class Plate:
    """What a plate looks like against the sign above it. Below two of three oneway signs hangs something else,
    mostly "no stopping", which is round, or the small signs of hydrants and pipes."""

    flat: float  # how much wider than high the sign is
    wide: tuple[float, float]  # the plate as shares of the width of the sign
    high: tuple[float, float]  # and of its height
    below: float  # how far below the sign it may begin
    full: float  # how much of the smallest rectangle around it it fills, a circle 0.79
    bicycles: re.Pattern  # what Mapillary may have read that lets bicycles in


PLATE_BELOW = {
    # The sign of a cycleway right below "no entry" is as good as a plate.
    "267": Plate(1, (0.48, 1.2), (0.33, 1.3), 0.15, 0.77, re.compile("^(?!.*no-bicycles).*(bicycl|bike)")),
    "220": Plate(8 / 3, (0.47, 1.1), (0.8, 1.75), 0.35, 0.85, re.compile("^complementary--.*(bicycl|bike)")),
}
OVERLAP, ASIDE = 0.25, 0.4  # how far it may reach into the sign, and hang beside its middle
AS_A_CIRCLE, FULL = 0.9, 0.88  # what is that high for its width has to be a clear rectangle
# What can hang where one drives out of a oneway street and where one drives in, the best first.
AT_GATE = {"out": (("1022-10",), ("267",)), "in": (("1000-33", "1022-10"), ("220-10", "220-20"))}


def looks(side: str, number: str | None, travel: float) -> list[float]:
    """In which direction one looks at the front of a sign of this street, given its direction of travel.

    "No entry" faces those who come against the direction. The oneway sign stands along the street, so
    one reads it from the side, with the arrow pointing where the street leads.
    """
    if side == "out":
        return [travel + 180]
    if number == "220-10":  # arrow to the left
        return [travel + 90]
    if number == "220-20":  # arrow to the right
        return [travel - 90]
    return [travel + 90, travel - 90]


def _of_gate(record, side, of_sign, around, plate_below):
    gates = record["gates"][side]
    for numbers in AT_GATE[side]:
        found, for_others = [], False
        for sign in _signs(record):
            number, lon, lat = sign["number"], sign["lon"], sign["lat"]
            seen = []
            for x, y, travel in gates if number in numbers else ():
                if _distance(x, y, lon, lat) <= SIGN_AT_GATE_M:
                    seen += _seen(of_sign.get(sign["id"]) or [], lon, lat, looks(side, number, travel))
            if seen:
                seen.sort(key=lambda s: s[0], reverse=True)
                for_others |= any(str(image["id"]) in other_plates() for _, image in seen)
                below, merit, image = _vote(seen, number, plate_below) if number in CLASS else (None, *seen[0])
                found.append((below is True, merit, image, number, below))
        if found:  # of several signs one with a plate
            _, _, image, number, below = max(found, key=lambda f: f[:2])
            # Often one sign hangs on each side, with the same plate, so what was read on one holds for both.
            return _entry(image, side, number, below and not for_others)
    found = []
    for lon, lat, travel in gates:
        found += _seen(around(lon, lat), lon, lat, looks(side, None, travel), within=40, detected=False)
    return _entry(max(found, key=lambda f: f[0])[1], side) if found else None


def _vote(seen, number, plate_below) -> tuple:
    """Whether a plate hangs below a sign, by most of its best images, and the best that shows it so."""
    votes = [(plate_below(image, number), merit, image) for merit, image in seen[:VOTES]]
    yes, no = ([v for v in votes if v[0] is answer] for answer in (True, False))
    return ((no if len(no) > len(yes) else yes) or votes)[0]


@cache
def other_plates() -> dict[str, str]:
    """Image -> what hangs below "no entry" there, as far as someone has seen that it is not for bicycles."""
    with open(paths.OTHER_PLATES, encoding="utf-8", newline="") as f:
        return {row["image"]: row["below"] for row in csv.DictReader(f)}


def best(images, lon: float, lat: float, look=None, within: float = 60, detected: bool = True):
    """The image that shows this place best, None when none does."""
    return max(_seen(images, lon, lat, look, within, detected), key=lambda f: f[0], default=(None, None))[1]


def _seen(images, lon, lat, look=None, within=60, detected=True) -> list:
    """The images that show a place, each with how good it is for that: (merit, image).

    `look` are the directions one may look in to see the front, `within` how far off that may be. When
    nothing was `detected` in the image, the camera has to point there, too.
    """
    out = []
    for image in images:
        x, y, heading = _camera(image)
        if x is None:
            continue
        metres = _distance(x, y, lon, lat)
        if metres > FAR_M:
            continue
        pano = bool(image.get("is_pano"))
        # Closer than two metres the direction to the place means nothing any more.
        towards = _bearing(x, y, lon, lat) if metres >= 2 else None if pano else heading
        if look and towards is not None and min(_apart(towards, d) for d in look) > within:
            continue
        if not detected and not pano:
            if metres > 6 and (heading is None or _apart(heading, towards) > 40):
                continue
            if look and (heading is None or min(_apart(heading, d) for d in look) > 60):
                continue
        good = GOOD_M[0] <= metres <= GOOD_M[1]
        day = image["captured_at"] // DAY - (0 if good else WORTH_DAYS)
        out.append(((day, -abs(metres - BEST_M), str(image["id"])), image))
    return out


def _camera(image) -> tuple:
    """Where an image was taken and in which direction: (lon, lat, degrees), None for what is not known."""
    place = image.get("computed_geometry") or image.get("geometry")
    heading = image.get("computed_compass_angle")
    heading = image.get("compass_angle") if heading is None else heading
    return (*(place["coordinates"][:2] if place else (None, None)), heading)


def _from_motorway(image, motorways) -> bool:
    """Taken on a motorway and along it. Someone on a bridge across it looks another way."""
    lon, lat, heading = _camera(image)
    if lon is None:
        return False
    for line in motorways:
        for a, b in pairwise(line):
            along = _bearing(*a, *b)
            if _aside(lon, lat, a, b) <= MOTORWAY_M and (
                heading is None or min(_apart(heading, along), _apart(heading, along + 180)) <= 30
            ):
                return True
    return False


def _age(image):
    return image["captured_at"], str(image["id"])


def _entry(image, where, sign=None, below=None) -> dict:
    day = datetime.fromtimestamp(image["captured_at"] / 1000, UTC).date().isoformat()
    entry = {"id": str(image["id"]), "date": day, "sign": sign, "where": where}
    return entry if below is None else entry | {"below": below}


def _distance(lon, lat, to_lon, to_lat) -> float:
    east = (to_lon - lon) * 111_320 * math.cos(math.radians(lat))
    return math.hypot(east, (to_lat - lat) * 111_320)


def _aside(lon, lat, a, b) -> float:
    """Metres from a place to the line from a to b."""
    wide = 111_320 * math.cos(math.radians(lat))
    ax, ay, bx, by = (a[0] - lon) * wide, (a[1] - lat) * 111_320, (b[0] - lon) * wide, (b[1] - lat) * 111_320
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    part = min(1.0, max(0.0, -(ax * dx + ay * dy) / length)) if length else 0.0
    return math.hypot(ax + part * dx, ay + part * dy)


def _bearing(lon, lat, to_lon, to_lat) -> float:
    """Degrees clockwise from north."""
    east = (to_lon - lon) * math.cos(math.radians(lat))
    return math.degrees(math.atan2(east, to_lat - lat)) % 360


def _apart(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


class Mapillary:
    """The questions to the Graph API, asked in parallel."""

    def __init__(self, token: str, workers: int = 8):
        if not token.startswith("MLY|"):  # never send a token meant for someone else
            raise ValueError("MAPILLARY_ACCESS_TOKEN is no Mapillary token: those start with MLY|")
        self.workers = workers
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"OAuth {token}"
        self.session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=workers))

    def of_signs(self, ids, at_once: int = 20) -> dict[str, list]:
        """The images on which each sign was detected."""
        ids = [str(i) for i in ids]
        fields = {"fields": f"images{{{FIELDS}}}"}

        def ask(some):
            answer = self._get("", {"ids": ",".join(some)} | fields)
            if answer is None:  # one of them is gone, and then the answer is an error for all
                answer = {i: self._get(i, fields) for i in some}
            return {i: ((a or {}).get("images") or {}).get("data") or [] for i, a in answer.items()}

        found = {}
        with ThreadPoolExecutor(self.workers) as pool:
            for some in pool.map(ask, [ids[i : i + at_once] for i in range(0, len(ids), at_once)]):
                found |= some
        return found

    def around(self, lon: float, lat: float) -> list:
        dy, dx = AROUND_M / 111_320, AROUND_M / (111_320 * math.cos(math.radians(lat)))
        box = f"{lon - dx:.6f},{lat - dy:.6f},{lon + dx:.6f},{lat + dy:.6f}"
        return (self._get("images", {"fields": FIELDS, "limit": 1000, "bbox": box}) or {}).get("data") or []

    def plate_below(self, image, number: str) -> bool | None:
        """Whether a plate hangs right below the largest sign of this number, one that may be for bicycles.
        None: that sign is not there."""
        answer = self._get(f"{image['id']}/detections", {"fields": "value,geometry"}) or {}
        shapes = [(d["value"], _outline(d["geometry"], image)) for d in answer.get("data") or []]
        signs = [shape for value, shape in shapes if value.startswith(CLASS[number])]
        if not signs:
            return None
        left, top, right, bottom = max(signs, key=lambda s: shapely.box(*s.bounds).area).bounds
        plate, wide, high = PLATE_BELOW[number[:3]], right - left, bottom - top
        others = [s for value, s in shapes if value.startswith(OTHER_SIGNS) and not plate.bicycles.search(value)]

        def fits(value, shape) -> bool:
            west, begins, east, ends = shape.bounds
            if not (-OVERLAP <= (begins - bottom) / high <= plate.below):
                return False
            if abs((west + east) / 2 - (left + right) / 2) > ASIDE * wide:
                return False
            if plate.bicycles.search(value):
                return True
            across, down = (east - west) / wide, (ends - begins) / high
            # Seen from the side a circle gets narrower, too, but as much as the sign above it.
            full = plate.full if down / across <= AS_A_CIRCLE * plate.flat else FULL
            return (
                value.startswith(SOME_SIGN)
                and plate.wide[0] <= across <= plate.wide[1]
                and plate.high[0] <= down <= plate.high[1]
                and shape.area >= full * shape.minimum_rotated_rectangle.area
                and not any(_covers(other, shape) for other in others)
            )

        return any(fits(value, shape) for value, shape in shapes if not shape.is_empty)

    def _get(self, what, params, tries=5):
        """The answer; None when what was asked for does not exist. A refused token ends the run."""
        for attempt in range(tries):
            try:
                r = self.session.get(GRAPH_URL + what, params=params, timeout=120)
                if r.ok:
                    return r.json()
                if r.status_code in (400, 404) and re.search("do(es)? not exist", r.text):
                    return None
                if r.status_code < 500 and r.status_code != 429 and "request limit" not in r.text:
                    r.raise_for_status()
                error = f"HTTP {r.status_code}"
            except (requests.ConnectionError, requests.Timeout) as e:
                error = type(e).__name__
            if attempt < tries - 1:
                time.sleep(2**attempt)
        raise RuntimeError(f"Mapillary does not answer: {error}")


def _outline(geometry: str, image):
    """The outline of a detection. It comes as a square vector tile laid over the image, whatever shape that has."""
    layers = mapbox_vector_tile.decode(base64.b64decode(geometry), default_options={"y_coord_down": True})
    outline = shapely.union_all(
        [shapely.make_valid(shape(f["geometry"])) for layer in layers.values() for f in layer["features"]]
    )
    return affinity.scale(outline, image.get("width") or 1, image.get("height") or 1, origin=(0, 0))


def _covers(shape, other) -> bool:
    """Whether the middle of the other shape lies in the box around this one."""
    return shapely.box(*shape.bounds).contains(shapely.box(*other.bounds).centroid)
