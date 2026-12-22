"""Findings as MapRoulette tasks: one GeoJSON Feature each, in the form API v3 takes.

The id decides what an upload does: a known id updates its task and keeps the status, an open
task whose id is missing gets closed. Ids name the OSM element and the kind of question, so
they stay the same from run to run.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from radluecken import classify, instructions

PRIORITIES = ("high", "medium", "low")
ANSWERED_YEARS = 3  # streets are opened to bicycles from time to time

# --- What to do first -------------------------------------------------------


def priority(record) -> str:
    """high, medium or low: how likely there is something to fix, and how many riders it helps."""
    if record["campaign"] == "farm_tracks":
        return _of_farm_track(record)
    if record.get("images") == []:
        return "low"  # only for people who know the place
    if record["campaign"] == "oneways":
        return _of_oneway(record)
    if record.get("signs"):
        return "high"  # a sign says bicycles may ride here
    if record.get("routes"):
        return "high"  # a signed cycle route that a router cannot follow
    lead = record["kinds"][0]
    points = (record["rides"] >= 100) + (record["rides"] >= 200)
    # Not even pushing the bicycle helps.
    points += record["pushing"] is None or record["pushing"] > record["length"] * 2.75 + 150
    points += any(classify.sign_says(e["tags"]) for e in record["elements"])
    if lead in (classify.UNTAGGED, classify.ACCESS):
        points += record["blocked_m"] <= 30  # a small piece breaks the route
    if lead == classify.UNTAGGED:
        points -= record["blocked_m"] > 150  # people cutting through a park: often really not allowed
    return "high" if points >= 2 else "medium" if points == 1 else "low"


def _of_oneway(record) -> str:
    """By what hangs at its ends. How many rode against the direction says nothing about it: people do
    that where it is allowed and where it is not."""
    images = record.get("images") or []
    plates = [i["below"] for i in images if "below" in i]
    if any(plates):
        return "high"  # there is a plate, though not every one is for bicycles
    if record.get("signs"):  # one for bicycles close by, maybe about another street
        return "medium" if any(_no_entry_for_all(i) for i in images) else "high"
    if record.get("cycleway_signs"):
        return "medium"  # perhaps a cycleway leads against the direction
    if plates:
        return "low"  # a sign without one, but the image is old or shows the wrong end
    if record.get("routes"):
        return "high"
    an_end = "images" not in record or any(i["where"] != "street" for i in images)
    return "medium" if an_end else "low"  # nothing to decide it by yet, the signs hang at the ends


def _of_farm_track(record) -> str:
    """By the sign at the entrance. Where Mapillary has read one, it lets bicycles in at two out of three
    farm tracks with access=*, but only at one out of three with vehicle=*."""
    if record.get("signs") or any(classify.sign_says(e["tags"]) for e in record["elements"]):
        return "high"  # it lets bicycles in, so the tags are wrong
    if record.get("look_at"):
        return "medium"  # "no vehicles", but a plate for bicycles may hang below it
    if not record.get("images"):
        return "low"  # somewhere along the way there are images, just not of an entrance
    return "low" if "vehicle" in record["elements"][0]["tags"] else "medium"


def unseen(record) -> bool:
    """Whether nobody can answer the question of a farm track from home: there is neither an image of an
    entrance nor one of the way itself. That is most of them, and no task then."""
    if record["campaign"] != "farm_tracks" or record.get("images") or record.get("covered"):
        return False
    if "images" in record:
        return True
    return not (record.get("signs") or record.get("look_at") or any(d.get("covered") for d in record["entrances"]))


def _no_entry_for_all(image) -> bool:
    return image["sign"] == "267" and image.get("below") is False


def answered(record) -> bool:
    """Whether the signs already say that OSM is right: "no entry" at the end of a oneway street with
    nothing below it, on images that are not too old, no plate for bicycles close by and no cycleway
    that could lead against the direction. No task then."""
    if record["campaign"] != "oneways" or record.get("signs") or record.get("cycleway_signs"):
        return False
    images = record.get("images") or []
    since = f"{int(record['as_of'][:4]) - ANSWERED_YEARS}{record['as_of'][4:]}"
    closed = any(_no_entry_for_all(i) and i["date"] >= since for i in images)
    return closed and not any(i.get("below") for i in images)


# --- Features ---------------------------------------------------------------


def feature(record) -> dict:
    """The task of one finding. The properties beside the text are for filtering in MapRoulette."""
    properties = {
        "instruction": instructions.text(record),
        "mr:priority": priority(record),
        "kind": record["kinds"][0],
        "osm_date": record["as_of"],
    }
    if "rides" in record:
        properties |= {
            "rides": record["rides"],
            "ridden_m": record["route"]["ridden"],
            "routed_m": record["route"]["now"],
        }
    else:
        properties["length_m"] = record["length"]
    if record.get("place"):
        properties["place"] = record["place"]
    if record["campaign"] == "oneways":
        properties |= {"rides_against": record["against"], "share_against": record["share"]}
    if record.get("routes"):
        properties["cycle_route"] = "; ".join(record["routes"])
    if record.get("signs"):
        properties["signs"] = ",".join(s["number"] for s in record["signs"])
    if record["campaign"] == "farm_tracks":
        seen = dict.fromkeys(s["number"] for s in record.get("signs", []) + record.get("look_at", []))
        properties |= {"signs": ",".join(seen)} if seen else {}
        properties["covered"] = "pano" if record.get("pano") else "regular" if record.get("covered") else "no"
    if record.get("images"):
        properties["image_id"] = record["images"][0]["id"]
    return {"type": "Feature", "id": record["id"], "geometry": record["geometry"], "properties": properties}


def check(features) -> list[str]:
    """What API v3 would refuse, found before the upload. The server has the last word."""
    errors, seen = [], set()
    for n, f in enumerate(features, 1):
        where = f"line {n} ({f.get('id')})"
        if set(f) - {"type", "id", "geometry", "properties", "bbox", "cooperativeWork"}:
            errors.append(f"{where}: unknown members {sorted(set(f))}")
        if not isinstance(f.get("id"), str) or not 1 <= len(f["id"]) <= 255:
            errors.append(f"{where}: the id must be a string of 1 to 255 characters")
        elif f["id"] in seen:
            errors.append(f"{where}: this id occurs twice")
        elif re.fullmatch(r"[nwr]\d+(@.*)?", f["id"]):
            errors.append(f"{where}: write way/123 instead of w123")
        seen.add(f.get("id"))
        geometry = f.get("geometry") or {}
        if set(geometry) != {"type", "coordinates"} or not geometry["coordinates"]:
            errors.append(f"{where}: empty geometry or extra members")
        p = f.get("properties") or {}
        if p.get("mr:priority") not in PRIORITIES or any(k.startswith("mr:") and k != "mr:priority" for k in p):
            errors.append(f"{where}: mr:priority must be one of {PRIORITIES}, and no other mr: key is allowed")
        if "maproulette" in p:
            errors.append(f"{where}: the key maproulette is reserved")
        if len(json.dumps(p, ensure_ascii=False).encode()) > 64 * 1024:
            errors.append(f"{where}: more than 64 KiB of properties")
    return errors


def write(features, path: str | Path) -> None:
    """NDJSON: one feature per line, nothing around them."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".tmp")
    part.write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in features), encoding="utf-8")
    part.replace(path)


def read(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
