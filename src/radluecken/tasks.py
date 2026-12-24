"""Findings as MapRoulette tasks: one GeoJSON Feature each, in the form API v3 takes.

The id decides what an upload does: a known id updates its task and keeps the status, an open
task whose id is missing gets closed. Ids name the OSM element and the kind of question, so
they stay the same from run to run.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from radluecken import classify, instructions, sidepaths
from radluecken.missing_cycleways import CLOSED, PATH

PRIORITIES = ("high", "medium", "low")

# --- Which findings are worth a task ----------------------------------------

# Streets are opened to bicycles from time to time. Since November 2021 those with 30 km/h or less should be,
# wherever there is room for it, before they only could (VwV-StVO, about sign 220).
ANSWERED_YEARS = 5
FAST_KMH = 50
TEMPORARY = re.compile(r"bau(stelle|arbeit)|umbau|sanierung|umleitung|sperrung|einbahn", re.I)
OPEN_AROUND = (0.3, 0.45, 0.6)  # shares of the streets around one, see clues()


def no_task(record) -> str | None:
    """Why nobody needs to look at a finding, None when it makes a task."""
    if record["campaign"] == "farm_tracks" and not _sign_known(record):
        return "no sign known"
    if record["campaign"] != "oneways" or _plate(record) or record.get("signs"):
        return None
    if signs_say(record) is False:
        return "“no entry” without a plate for bicycles"
    if any(TEMPORARY.search(e["tags"].get(k) or "") for e in record["elements"] for k in ("note", "fixme")):
        return "oneway for some time only, as a note says"
    return None if clues(record) > 0 else "nothing speaks for it"


def signs_say(record) -> bool | None:
    """Whether bicycles may go against the direction of a oneway street, as far as its signs are known: yes
    with a plate below one of them or one for bicycles close by, no with "no entry" and nothing below it, on
    an image that is not too old. None when nothing is known or one contradicts the other."""
    if _plate(record):
        return True
    since = f"{int(record['as_of'][:4]) - ANSWERED_YEARS}{record['as_of'][4:]}"
    closed = any(_no_entry_for_all(image) and image["date"] >= since for image in _images(record))
    return not closed if bool(record.get("signs")) != closed else None


def clues(record) -> int:
    """How much speaks for a oneway street being open to bicycles, as long as no sign is known: one point for
    each step of OPEN_AROUND that the share of open streets around it reaches and one for a cycle route, one
    less for a larger or faster road. Of the streets with a known sign 17 % were open without a point, 36 %
    with one, 46 % with two, 70 % with more (docs/oneways.md). The rides say nothing about it: people go
    against the direction where it is allowed and where it is not."""
    is_open, streets = record["near"]
    share = (is_open + 2) / (streets + 5)  # as if there were five more, two of them open
    tags = record["elements"][0]["tags"]
    speed = re.match(r"\d+", tags.get("maxspeed") or "")
    large = tags["highway"] in ("tertiary", "unclassified") or bool(speed and int(speed[0]) >= FAST_KMH)
    return sum(share >= step for step in OPEN_AROUND) + bool(record.get("routes")) - large


def _sign_known(record) -> bool:
    """Whether anything is known about the sign at a farm track, from Mapillary or in OSM. Without it there
    may be images all the same, but hardly any of them shows a sign (one of 48 looked at)."""
    return bool(record.get("signs") or record.get("look_at") or _signed(record))


def _images(record) -> list:
    return record.get("images") or []


def _plate(record) -> bool:
    """Whether a plate hangs below a sign at one end of the street."""
    return any(image.get("below") for image in _images(record))


def _no_entry_for_all(image) -> bool:
    return image["sign"] == "267" and image.get("below") is False


# --- What to do first -------------------------------------------------------


def priority(record) -> str:
    """high, medium or low: how likely there is something to fix, and how many riders it helps."""
    if record["campaign"] == "farm_tracks":
        return _of_farm_track(record)
    if record["campaign"] == "sidepaths":
        return _of_sidepath(record)
    if record["campaign"] == "missing_cycleways":
        return _of_missing_cycleway(record)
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
    """By what hangs at its ends, else by what speaks for it."""
    if _plate(record):
        return "high"
    if record.get("signs"):  # one for bicycles close by, maybe about another street
        return "medium" if any(map(_no_entry_for_all, _images(record))) else "high"
    return "medium" if clues(record) > 1 else "low"


def _of_farm_track(record) -> str:
    """High where the sign lets bicycles in, so the tags are wrong. Else it closes the way, but a plate for
    bicycles may hang below it."""
    return "high" if record.get("signs") or _signed(record) else "medium"


def _of_sidepath(record) -> str:
    """High where the cycleway is known to be compulsory. A cycleway of its own for each direction makes the
    route double, and not every mapper wants that. So these come last."""
    if len(record["cycleways"]) > 1:
        return "low"
    if record.get("signs") or sidepaths.signed(record):
        return "high"
    return "low" if record.get("images") == [] else "medium"


def _of_missing_cycleway(record) -> str:
    """High where there is most likely a cycleway, because it has a blue sign or goes on at both ends, and
    where bicycles do not get along at all as long as it is missing."""
    known = record.get("signs") or sidepaths.signed(record) or any(way["joins"] == 2 for way in record["cycleways"])
    if known or record["closed"]:
        return "high"
    return "low" if record.get("images") == [] else "medium"


def _signed(record) -> bool:
    """Whether traffic_sign=* on one of the ways says that bicycles may ride there."""
    return any(classify.sign_says(e["tags"]) for e in record["elements"])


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
        properties["signs"] = ",".join(dict.fromkeys(s["number"] for s in record["signs"]))
    if record["campaign"] == "farm_tracks":
        seen = dict.fromkeys(s["number"] for s in record.get("signs", []) + record.get("look_at", []))
        properties |= {"signs": ",".join(seen)} if seen else {}
        properties["covered"] = "pano" if record.get("pano") else "regular" if record.get("covered") else "no"
    if record["campaign"] == "sidepaths":
        ways = record["cycleways"]
        properties["cycleways"] = "two" if len(ways) > 1 else "one way" if ways[0]["towards"] is not None else "one"
    if record["campaign"] == "missing_cycleways":
        beside = {way["kind"] for way in record["cycleways"]}
        properties["beside"] = "path" if PATH in beside else "closed footway" if CLOSED in beside else "nothing"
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
