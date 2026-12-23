# /// script
# requires-python = ">=3.12"
# dependencies = ["mapbox-vector-tile>=2.1", "pillow>=11", "requests>=2.32"]
# ///
"""Some of the images the tasks link to on two sheets, to judge by eye.

    uv run --script scripts/contact_sheet.py data/out/findings.json data/out

samples.jpg shows a few of every sort: which end of a street, with which sign, or the spot of a gap.
signs.jpg shows signs close up: at the ends of the oneway streets, first those with a plate below, then
those without. There no plate for bicycles should be seen, because "no entry" without one means no task.
Or the signs at farm tracks and at cycleways, by number. Where a cycleway is missing on the map, the images
of the road say how often there is one.
Needs MAPILLARY_ACCESS_TOKEN. The images are © their Mapillary contributors, CC BY-SA 4.0, as each caption
says.
"""

import base64
import io
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import mapbox_vector_tile
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

OF_A_SORT = 6
WITHOUT_SIGN = 16  # these are the doubtful ones
OF_MISSING_CYCLEWAYS = 64
ON_ROUTES = 160  # signs at farm tracks or cycleways, close up
CLOSE_UP = (("267", True), ("220", True), ("267", False), ("220", False))  # sign, with a plate
CLASS = {
    "267": "regulatory--no-entry--",
    "220-10": "regulatory--one-way-left--",
    "220-20": "regulatory--one-way-right--",
    "237": "regulatory--bicycles-only--",
    "239": "regulatory--pedestrians-only--",
    "240": "regulatory--shared-path-pedestrians-and-bicycles--",
    "241": "regulatory--dual-path-",
    "250": "regulatory--road-closed-to-vehicles--",
    "251": "regulatory--no-motor-vehicles-except-motorcycles--",
    "254": "regulatory--no-bicycles--",
    "260": "regulatory--no-motor-vehicles--",
    "1022-10": "complementary--except-bicycles--",
}
PLATE = {True: "+plate ", False: "alone ", None: ""}
PLAIN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})  # not in the font


def main(findings, folder):
    records = json.loads(Path(findings).read_text(encoding="utf-8"))["records"]
    found = [(record, image) for record in records for image in record.get("images") or []]
    random.seed(1)
    session = requests.Session()
    session.headers["Authorization"] = f"OAuth {os.environ['MAPILLARY_ACCESS_TOKEN'].strip()}"

    sorts = {}
    for record, image in found:
        sorts.setdefault((record["campaign"], image["where"], image["sign"] or "-"), []).append((record, image))
    chosen = []
    for sort, some in sorted(sorts.items()):
        print(*sort, len(some))
        without = OF_MISSING_CYCLEWAYS if sort[0] == "missing_cycleways" else WITHOUT_SIGN
        chosen += random.sample(some, min(len(some), OF_A_SORT if sort[2] != "-" else without))
    _sheet(chosen, lambda image: _whole(session, image), 4, (560, 340)).save(f"{folder}/samples.jpg", quality=82)

    chosen = []
    for number, plate in CLOSE_UP:
        some = [(r, i) for r, i in found if (i["sign"] or "").startswith(number) and i.get("below") is plate]
        print("plate below" if plate else "nothing below", number, len(some))
        chosen += some
    some = [(r, i) for r, i in found if i["sign"] and i["where"] in ("entrance", "way", "cycleway")]
    some = [some[k] for k in sorted(random.sample(range(len(some)), min(len(some), ON_ROUTES)))]
    chosen += sorted(some, key=lambda f: f[1]["sign"])
    _sheet(chosen, lambda image: _close_up(session, image), 8, (280, 420)).save(f"{folder}/signs.jpg", quality=80)


def _ask(session, what, fields):
    r = session.get(f"https://graph.mapillary.com/{what}", params={"fields": fields}, timeout=60)
    r.raise_for_status()
    return r.json()


def _picture(url):
    return Image.open(io.BytesIO(requests.get(url, timeout=120).content)).convert("RGB")


def _whole(session, image):
    answer = _ask(session, image["id"], "thumb_1024_url,creator{username}")
    return _picture(answer["thumb_1024_url"]), answer


def _close_up(session, image):
    """The largest sign of this kind in the image and what hangs below it."""
    answer = _ask(session, image["id"], "thumb_original_url,creator{username}")
    left, top, right, bottom = _sign(session, image)
    picture = _picture(answer["thumb_original_url"])
    wide = max((right - left) * picture.width, (bottom - top) * picture.height)
    middle, top = (left + right) / 2 * picture.width, top * picture.height
    top -= 1.2 * wide if image["sign"].startswith("1") else 0  # a plate hangs below its sign
    cut = (middle - 1.1 * wide, top - 0.4 * wide, middle + 1.1 * wide, top + 2.9 * wide)
    return picture.crop([round(v) for v in cut]), answer


def _sign(session, image):
    """Where the largest sign of this kind is in the image, as shares of its sides."""
    boxes = []
    for detection in _ask(session, f"{image['id']}/detections", "value,geometry")["data"]:
        if detection["value"].startswith(CLASS[image["sign"]]):
            tile = base64.b64decode(detection["geometry"])
            for layer in mapbox_vector_tile.decode(tile, default_options={"y_coord_down": True}).values():
                for feature in layer["features"]:
                    xs, ys = zip(*feature["geometry"]["coordinates"][0])
                    boxes.append([v / layer["extent"] for v in (min(xs), min(ys), max(xs), max(ys))])
    return max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))


def _sheet(chosen, load, across, size):
    """The chosen images with their captions, `across` in a row."""
    (width, height), caption = size, 62
    sheet = Image.new("RGB", (across * width, -(-len(chosen) // across) * (height + caption)), "white")
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(15 if width > 400 else 12)

    def try_to(one):
        try:
            return load(one[1])
        except (requests.RequestException, OSError, KeyError, ValueError) as e:
            return None, {"error": type(e).__name__}

    with ThreadPoolExecutor(8) as pool:
        for n, ((record, image), (picture, answer)) in enumerate(zip(chosen, pool.map(try_to, chosen))):
            x, y = n % across * width, n // across * (height + caption)
            if picture:
                picture = ImageOps.contain(picture, (width - 6, height))
                sheet.paste(picture, (x + (width - picture.width) // 2, y + (height - picture.height) // 2))
            else:
                draw.text((x + 10, y + height // 2), f"no picture: {answer['error']}", "red", font)
            name = (answer.get("creator") or {}).get("username", "?")
            lines = (
                f"{n + 1} | {image['where']} {image['sign'] or '-'} {PLATE[image.get('below')]}| {image['date']} | "
                f"{record.get('place') or ''}",
                f"{record['id']}  {image['id']}",
                f"© {name}, Mapillary, CC BY-SA 4.0",
            )
            for i, line in enumerate(lines):
                draw.text((x + 6, y + height + 2 + 19 * i), line.translate(PLAIN)[: width // 7], "black", font)
    print(f"{len(chosen)} images on a sheet")
    return sheet


if __name__ == "__main__":
    main(*sys.argv[1:])
