# /// script
# requires-python = ">=3.12"
# dependencies = ["mapbox-vector-tile>=2.1", "pillow>=11", "requests>=2.32"]
# ///
"""Study: some images as a whole."""

import json
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
import contact_sheet as cs

out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
session = requests.Session()
session.headers["Authorization"] = f"OAuth {os.environ['MAPILLARY_ACCESS_TOKEN'].strip()}"
about = {}
for image in ("1153063540406350", "1168136502558936", "1395085319133025", "1658769444561626"):
    a = session.get(f"https://graph.mapillary.com/{image}", params={"fields": "thumb_2048_url,computed_geometry,computed_compass_angle,captured_at,creator{username}"}, timeout=60).json()
    cs._picture(a.pop("thumb_2048_url")).save(out / f"ganz-{image}.jpg", quality=85)
    about[image] = a
(out / "ganz.json").write_text(json.dumps(about))
