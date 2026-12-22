# /// script
# requires-python = ">=3.12"
# dependencies = ["mapbox-vector-tile>=2.1", "pillow>=11", "requests>=2.32"]
# ///
"""Some of the images the tasks link to on two sheets, to judge by eye.

    uv run --script scripts/contact_sheet.py data/out/findings.json data/out

samples.jpg shows a few of every sort: which end of a street, with which sign, or the spot of a gap.
signs.jpg shows signs of oneway streets close up. What hangs below them says how many of the tasks
will end with an edit. Needs MAPILLARY_ACCESS_TOKEN. The images are © their Mapillary contributors,
CC BY-SA 4.0, as each caption says.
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
CLOSE_UP = {"267": 64, "220-10": 16, "220-20": 16}
CLASS = {
    "267": "regulatory--no-entry--",
    "220-10": "regulatory--one-way-left--",
    "220-20": "regulatory--one-way-right--",
}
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
        chosen += random.sample(some, min(len(some), OF_A_SORT if sort[2] != "-" else WITHOUT_SIGN))
    _sheet(chosen, lambda image: _whole(session, image), 4, (560, 340)).save(f"{folder}/samples.jpg", quality=82)

    chosen, all_signs = [], []
    for number, wanted in CLOSE_UP.items():
        some = [(r, i) for r, i in found if r["campaign"] == "oneways" and i["sign"] == number]
        chosen += random.sample(some, min(len(some), wanted))
        all_signs += some
    places = {image["id"]: n for n, (_, image) in enumerate(chosen, 1)}
    with ThreadPoolExecutor(8) as pool:
        for (record, image), (box, below) in zip(all_signs, pool.map(lambda f: _sign(session, f[1]), all_signs)):
            size = f"{box[2] - box[0]:.4f}x{box[3] - box[1]:.4f}" if box else "gone"
            print("below", places.get(image["id"], "-"), image["sign"], record["id"], image["id"], size, *below)
    _sheet(chosen, lambda image: _close_up(session, image), 8, (280, 420)).save(f"{folder}/signs.jpg", quality=85)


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
    (left, top, right, bottom), _ = _sign(session, image)
    picture = _picture(answer["thumb_original_url"])
    wide = max((right - left) * picture.width, (bottom - top) * picture.height)
    middle, top = (left + right) / 2 * picture.width, top * picture.height
    cut = (middle - 1.1 * wide, top - 0.4 * wide, middle + 1.1 * wide, top + 2.9 * wide)
    return picture.crop([round(v) for v in cut]), answer


def _sign(session, image):
    """Where the largest sign of this kind is in the image, as shares of its sides, and what was detected below it."""
    boxes = []
    for detection in _ask(session, f"{image['id']}/detections", "value,geometry")["data"]:
        tile = base64.b64decode(detection["geometry"])
        for layer in mapbox_vector_tile.decode(tile, default_options={"y_coord_down": True}).values():
            for feature in layer["features"]:
                xs, ys = zip(*feature["geometry"]["coordinates"][0])
                box = [v / layer["extent"] for v in (min(xs), min(ys), max(xs), max(ys))]
                boxes.append((detection["value"], box))
    signs = [box for value, box in boxes if value.startswith(CLASS[image["sign"]])]
    if not signs:
        return None, []
    left, top, right, bottom = max(signs, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    wide, high = right - left, bottom - top
    below = [
        value
        for value, (x0, y0, x1, y1) in boxes
        if abs(x0 + x1 - left - right) < 1.6 * wide and top + 0.7 * high < (y0 + y1) / 2 < bottom + 3 * high
    ]
    return (left, top, right, bottom), below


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
                f"{n + 1} | {image['where']} {image['sign'] or '-'} | {image['date']} | {record.get('place') or ''}",
                f"{record['id']}  {image['id']}",
                f"© {name}, Mapillary, CC BY-SA 4.0",
            )
            for i, line in enumerate(lines):
                draw.text((x + 6, y + height + 2 + 19 * i), line.translate(PLAIN)[: width // 7], "black", font)
    print(f"{len(chosen)} images on a sheet")
    return sheet


if __name__ == "__main__":
    main(*sys.argv[1:])
