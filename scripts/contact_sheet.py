# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11", "requests>=2.32"]
# ///
"""Some of the images the tasks link to on one sheet, to judge the choice by eye.

    uv run --script scripts/contact_sheet.py data/out/findings.json samples.jpg

Takes a few of every sort: which end of a street, with which sign, or the spot of a gap. Needs
MAPILLARY_ACCESS_TOKEN. The images are © their Mapillary contributors, CC BY-SA 4.0, as each caption says.
"""

import io
import json
import os
import random
import sys

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

PER_SORT = 6
WITHOUT_SIGN = 16  # these are the doubtful ones
ACROSS = 4
WIDTH, HEIGHT, CAPTION = 560, 340, 62
PLAIN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})  # not in the font


def main(findings, target):
    records = json.load(open(findings, encoding="utf-8"))["records"]
    sorts = {}
    for record in records:
        for image in record.get("images") or []:
            sorts.setdefault((record["campaign"], image["where"], image["sign"] or "-"), []).append((record, image))
    for sort, found in sorted(sorts.items()):
        print(*sort, len(found))
    random.seed(1)
    chosen = []
    for sort, found in sorted(sorts.items()):
        wanted = WITHOUT_SIGN if sort[2] == "-" else PER_SORT
        chosen += [(sort, *one) for one in random.sample(found, min(wanted, len(found)))]

    session = requests.Session()
    session.headers["Authorization"] = f"OAuth {os.environ['MAPILLARY_ACCESS_TOKEN'].strip()}"
    rows = -(-len(chosen) // ACROSS)
    sheet = Image.new("RGB", (ACROSS * WIDTH, rows * (HEIGHT + CAPTION)), "white")
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(15)
    for n, (sort, record, image) in enumerate(chosen):
        x, y = n % ACROSS * WIDTH, n // ACROSS * (HEIGHT + CAPTION)
        answer = session.get(
            f"https://graph.mapillary.com/{image['id']}",
            params={"fields": "thumb_1024_url,creator{username}"},
            timeout=60,
        ).json()
        url, name = answer.get("thumb_1024_url"), (answer.get("creator") or {}).get("username", "?")
        if url:
            picture = Image.open(io.BytesIO(requests.get(url, timeout=60).content)).convert("RGB")
            picture = ImageOps.contain(picture, (WIDTH - 6, HEIGHT))
            sheet.paste(picture, (x + (WIDTH - picture.width) // 2, y + (HEIGHT - picture.height) // 2))
        else:
            draw.text((x + 10, y + 150), "no picture from the API", "red", font)
        lines = (
            f"{' '.join(sort[1:])} | {image['date']} | {record.get('place') or ''}",
            f"{record['id']}  image {image['id']}",
            f"© {name}, Mapillary, CC BY-SA 4.0",
        )
        for i, line in enumerate(lines):
            draw.text((x + 6, y + HEIGHT + 2 + 19 * i), line.translate(PLAIN)[:74], "black", font)
    sheet.save(target, quality=82)
    print(f"{target}: {len(chosen)} images")


if __name__ == "__main__":
    main(*sys.argv[1:])
