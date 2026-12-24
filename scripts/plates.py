# /// script
# requires-python = ">=3.12"
# dependencies = ["mapbox-vector-tile>=2.1", "pillow>=11", "requests>=2.32"]
# ///
"""Study: what hangs below the signs of the oneway streets, and what Berlin looks like."""

import json
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
import contact_sheet as cs

records = [r for r in json.loads(Path(sys.argv[1]).read_text())["records"] if r["campaign"] == "oneways"]
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
session = requests.Session()
session.headers["Authorization"] = f"OAuth {os.environ['MAPILLARY_ACCESS_TOKEN'].strip()}"


def close(session, image):
    """Like _close_up, with more of what is below."""
    answer = cs._ask(session, image["id"], "thumb_original_url,creator{username}")
    left, top, right, bottom = cs._sign(session, image)
    picture = cs._picture(answer["thumb_original_url"])
    wide = max((right - left) * picture.width, (bottom - top) * picture.height)
    if image["sign"].startswith("220"):
        wide = (right - left) * picture.width
    middle, top = (left + right) / 2 * picture.width, top * picture.height
    cut = (middle - 1.2 * wide, top - 0.4 * wide, middle + 1.2 * wide, top + 3.0 * wide)
    return picture.crop([round(v) for v in cut]), answer


below = [(r, i) for r in records for i in r["images"] if i.get("below") is True]
below.sort(key=lambda f: (f[1]["sign"][:3], f[0]["id"]))
print(len(below), "signs with something below")
for n in range(0, len(below), 24):
    cs._sheet(below[n : n + 24], lambda image: close(session, image), 6, (330, 470)).save(out / f"below-{n // 24 + 1}.jpg", quality=80)
(out / "below.json").write_text(json.dumps([[r["id"], i["id"], i["sign"], i["date"]] for r, i in below]))

berlin = [(r, i) for r in records if "Berlin" in (r.get("place") or "") for i in r["images"]]
berlin.sort(key=lambda f: f[0]["id"])
print(len(berlin), "images of Berlin")
for n in range(0, len(berlin), 24):
    cs._sheet(berlin[n : n + 24], lambda image: cs._whole(session, image), 4, (560, 340)).save(out / f"berlin-{n // 24 + 1}.jpg", quality=80)
