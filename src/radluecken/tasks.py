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

# --- What to do first -------------------------------------------------------


def priority(record) -> str:
    """high, medium or low: how likely there is something to fix, and how many riders it helps."""
    images = record.get("images")
    if images == []:
        return "low"  # only for people who know the place
    out = _urgency(record)
    if out == "high" and record["campaign"] == "oneways" and images and not any(map(_shows_an_end, images)):
        return "medium"  # nothing to decide it by yet, the signs hang at the ends
    return out


def _shows_an_end(image) -> bool:
    return image["where"] != "street" or image["sign"] is not None


def _urgency(record) -> str:
    if record.get("signs"):
        return "high"  # a sign says bicycles may ride here
    if record["campaign"] == "oneways":
        many, clear = record["against"] >= 40, record["share"] >= 0.35
        return "high" if many and clear else "medium" if many or clear else "low"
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


# --- Features ---------------------------------------------------------------


def feature(record) -> dict:
    """The task of one finding. The properties beside the text are for filtering in MapRoulette."""
    properties = {
        "instruction": instructions.text(record),
        "mr:priority": priority(record),
        "kind": record["kinds"][0],
        "rides": record["rides"],
        "ridden_m": record["route"]["ridden"],
        "routed_m": record["route"]["now"],
        "osm_date": record["as_of"],
    }
    if record.get("place"):
        properties["place"] = record["place"]
    if record["campaign"] == "oneways":
        properties |= {"rides_against": record["against"], "share_against": record["share"]}
    if record.get("routes"):
        properties["cycle_route"] = "; ".join(record["routes"])
    if record.get("signs"):
        properties["signs"] = ",".join(s["number"] for s in record["signs"])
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
