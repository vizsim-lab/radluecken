"""The website: all spots on a map, each with a link to its MapRoulette task.

The page is in website/ and needs no build step. `build` copies it and writes its data: spots.json
for the map and the list, and the details in one file per degree, loaded when a spot is opened.
All challenges are on it. One that is not public on MapRoulette yet is marked as a preview.
"""

from __future__ import annotations

import gzip
import json
import math
import shutil
from datetime import date
from pathlib import Path

import requests
import shapely
from shapely.geometry import shape
from urllib3.util import Retry

from radluecken import instructions, paths, tasks
from radluecken.campaigns import CAMPAIGNS

SHOWN = tuple(CAMPAIGNS)  # a spot names its campaign by the place here, the page has them in the same order
API = "https://maproulette.org/api/v2"  # v3 does not list the tasks of a challenge yet
# The states of API v2 that settle a task. The others (created, skipped) leave it open.
SETTLED = {1: "fixed", 2: "not_an_issue", 5: "already_fixed", 6: "cant_complete"}


def ask_maproulette(challenge: int, per_page: int = 500) -> dict | None:
    """Whether a challenge is public, and number and state of every task, by the id of its spot. None if the
    challenge has been deleted. Needs no token."""
    session = requests.Session()
    retry = Retry(total=4, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504))
    session.mount("https://", requests.adapters.HTTPAdapter(max_retries=retry))

    def get(path, **params):
        r = session.get(f"{API}/challenge/{challenge}{path}", params=params, timeout=300)
        r.raise_for_status()
        return r.json()

    about = get("")
    if about["deleted"]:
        return None
    found, page = {}, 0
    while True:
        answer = get("/tasks", limit=per_page, page=page)
        found |= {t["name"]: {"task": t["id"], "state": SETTLED.get(t["status"], "open")} for t in answer}
        if len(answer) < per_page:
            return {"public": about["enabled"], "tasks": found}
        page += 1


def build(records, out: Path, answers: dict | None = None, asked: date | None = None) -> list[dict]:
    """Write the website to `out` and return its spots.

    With `answers` (what `ask_maproulette` says, by campaign) only spots that are on MapRoulette are shown: a
    search may have found others that nobody has uploaded yet. Without, all are shown and none links to a task.
    """
    states = {campaign: answer["tasks"] for campaign, answer in (answers or {}).items()}
    public = dict.fromkeys(SHOWN, True) if answers is None else {c: a["public"] for c, a in answers.items()}
    if answers is not None:
        records = [r for r in records if r["id"] in states.get(r["campaign"], {})]
    records = [r for r in records if not tasks.answered(r) and not tasks.unsigned(r)]
    if not records:
        raise ValueError("no spots to show")
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(paths.WEBSITE, out)
    spots, details = [], {}
    for r in records:
        spots.append(
            {
                "id": r["id"],
                "campaign": SHOWN.index(r["campaign"]),
                "kind": "farm_track" if r["campaign"] == "farm_tracks" else r["kinds"][0],
                "priority": tasks.PRIORITIES.index(tasks.priority(r)),
                "lon": r["lon"],
                "lat": r["lat"],
                "rides": r.get("rides"),
                "length": r["length"],
                "place": r.get("place"),
                "name": next((e["name"] for e in r["elements"] if e.get("name")), None),
                "route": next(iter(r.get("routes") or []), None),
                "image": bool(r.get("images")),
                "state": "open",
            }
            | states.get(r["campaign"], {}).get(r["id"], {})
        )
        details.setdefault(f"{math.floor(r['lon'])}_{math.floor(r['lat'])}", []).append(_detail(r))
    # Previews come last. Of the others those with rides come first: one can see how many people they are about.
    spots.sort(
        key=lambda s: (not public[SHOWN[s["campaign"]]], s["priority"], -(s["rides"] or 0), -s["length"], s["id"])
    )
    _write(
        out / "spots.json",
        {
            "osm": min(r["as_of"] for r in records),
            "asked": asked.isoformat() if asked else None,
            "challenges": [{"id": CAMPAIGNS[c].challenge, "public": public[c]} if c in public else None for c in SHOWN],
            "spots": spots,
        },
    )
    (out / "spots").mkdir()
    for degree, found in details.items():
        _write(out / "spots" / f"{degree}.json", found)
    _write(out / "germany.json", _germany())
    return spots


def _detail(record) -> dict:
    """What the page needs of a spot once it is opened: the text of the task and what its sketch shows."""
    detail = {"id": record["id"], "text": instructions.text(record)} | {k: record[k] for k in ("geometry", "around")}
    if "rides" in record:
        return detail | {"route": record["route"]}  # between these two points the router was asked
    if "entrances" in record:
        return detail | {"entrances": [[door["lon"], door["lat"]] for door in record["entrances"]]}
    return detail | {"beside": [way["geometry"] for way in record["cycleways"]]}


def _germany() -> list:
    """The outline for the overview, as rings in degrees. A kilometre more or less does not show."""
    with gzip.open(paths.BOUNDARY, "rt", encoding="utf-8") as f:
        outline = shapely.simplify(shape(json.load(f)["features"][0]["geometry"]), 0.008)
    parts = getattr(outline, "geoms", [outline])
    return [[[round(x, 3), round(y, 3)] for x, y in p.exterior.coords] for p in parts if p.area > 0.0008]


def _write(path: Path, content) -> None:
    path.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
