"""Which way may a bicycle router use, in which direction - and if not, why not.

The rules follow what the common bicycle routers agree on (GraphHopper, OSRM, BRouter,
Valhalla). They answer two questions per way and direction:

    OPEN       a router rides here without hesitation
    otherwise  the tag that keeps it out, as one of the reasons below

The reason is what a mapper has to check later, so it is as important as the yes or no.
PUSHABLE reasons are soft: some routers push the bicycle there (slowly), others do not go
there at all.
"""

from __future__ import annotations

from functools import cache

OPEN = 0
FOOTWAY = 1  # footway, pedestrian area, platform ... without a bicycle tag
STEPS = 2  # steps
DISMOUNT = 3  # bicycle=dismount
FORBIDDEN = 4  # bicycle=no and the like, said explicitly
USE_SIDEPATH = 5  # bicycle=use_sidepath: the road is closed because a cycleway runs beside it
ACCESS = 6  # access/vehicle closed, nothing said about bicycles
ONEWAY = 7  # against the oneway direction
CONSTRUCTION = 8  # highway=construction or planned
MOTORWAY = 9  # motorway, motorroad
NO_WAY = 10  # razed, abandoned, raceway ... not a way to ride on

REASON = {
    OPEN: "open",
    FOOTWAY: "footway",
    STEPS: "steps",
    DISMOUNT: "dismount",
    FORBIDDEN: "forbidden",
    USE_SIDEPATH: "use_sidepath",
    ACCESS: "access",
    ONEWAY: "oneway",
    CONSTRUCTION: "construction",
    MOTORWAY: "motorway",
    NO_WAY: "no_way",
}

# Reasons under which a cyclist can still get through on foot.
PUSHABLE = frozenset({FOOTWAY, STEPS, DISMOUNT, ONEWAY})

YES = frozenset({"yes", "designated", "permissive", "official", "destination", "optional_sidepath", "allowed", "lane"})
NO = frozenset(
    {
        "no",
        "private",
        "permit",
        "restricted",
        "military",
        "emergency",
        "delivery",
        "customers",
        "agricultural",
        "forestry",
        "agricultural;forestry",
        "forestry;agricultural",
        "residents",
        "employees",
        "staff",
        "authorized",
        "psv",
        "bus",
        "unknown",
    }
)

_FOOT = frozenset({"footway", "pedestrian", "platform", "corridor", "bridleway", "pier", "elevator"})
_ROADS = frozenset(
    {
        "primary",
        "primary_link",
        "secondary",
        "secondary_link",
        "tertiary",
        "tertiary_link",
        "unclassified",
        "residential",
        "living_street",
        "service",
        "track",
        "path",
        "cycleway",
        "road",
        "trunk",
        "trunk_link",
        "ferry",
    }
)
_WORKS = frozenset({"construction", "proposed", "planned"})

# Every tag the rules look at; ways that agree on them share one verdict (and one cache entry).
KEYS = (
    "highway",
    "bicycle",
    "vehicle",
    "access",
    "oneway",
    "oneway:bicycle",
    "junction",
    "motorroad",
    "cycleway",
    "cycleway:left",
    "cycleway:right",
    "cycleway:both",
    "cycleway:left:oneway",
    "cycleway:right:oneway",
    "cycleway:both:oneway",
    "bicycle:forward",
    "bicycle:backward",
    "bicycle_road",
    "cyclestreet",
    "ramp:bicycle",
    "sidewalk:both:bicycle",
    "sidewalk:left:bicycle",
    "sidewalk:right:bicycle",
    "busway",
    "bus:lanes",
    "_other",
)


def verdict(tags) -> tuple[int, int]:
    """(reason forward, reason backward) of a way, OPEN where a router may ride."""
    return _verdict(tuple(tags.get(k) for k in KEYS))


def _value(value):
    """Yes, no or nothing said, from an access value (the first of a list counts)."""
    if value is None:
        return None
    if value in YES:
        return True
    if value in NO:
        return False
    first = value.split(";")[0].strip()
    return True if first in YES else False if first in NO else None


@cache
def _verdict(values):
    t = dict(zip(KEYS, values))
    highway = t["highway"] or t["_other"]
    if highway in _WORKS:
        return CONSTRUCTION, CONSTRUCTION

    rad = t["bicycle"]
    if rad == "dismount":
        reason = DISMOUNT
    elif rad == "use_sidepath":
        reason = USE_SIDEPATH
    elif _value(rad) is False:
        reason = FORBIDDEN
    elif _value(rad) or t["bicycle_road"] == "yes" or t["cyclestreet"] == "yes":
        reason = OPEN
    elif highway in ("motorway", "motorway_link") or t["motorroad"] == "yes":
        reason = MOTORWAY
    elif (_value(t["vehicle"]) is False) or (t["vehicle"] is None and _value(t["access"]) is False):
        reason = ACCESS
    elif highway == "steps":
        reason = OPEN if t["ramp:bicycle"] == "yes" else STEPS
    elif highway in _FOOT:
        reason = FOOTWAY
    elif highway in _ROADS:
        reason = OPEN
    elif highway == "busway":
        reason = FORBIDDEN
    else:
        reason = NO_WAY
    if highway == "steps" and reason == OPEN and t["ramp:bicycle"] != "yes":
        reason = STEPS

    fwd = bwd = reason
    if _value(t["bicycle:forward"]) is False:
        fwd = USE_SIDEPATH if t["bicycle:forward"] == "use_sidepath" else FORBIDDEN
    elif t["bicycle:forward"] == "use_sidepath":
        fwd = USE_SIDEPATH
    elif _value(t["bicycle:forward"]):
        fwd = OPEN
    if t["bicycle:backward"] == "use_sidepath":
        bwd = USE_SIDEPATH
    elif _value(t["bicycle:backward"]) is False:
        bwd = FORBIDDEN
    elif _value(t["bicycle:backward"]):
        bwd = OPEN

    # A cycle lane or a sidewalk open to bicycles belongs to the road's own way.
    if reason in (USE_SIDEPATH,) and any(
        t[k] in ("lane", "track") for k in ("cycleway", "cycleway:left", "cycleway:right", "cycleway:both")
    ):
        fwd = bwd = OPEN

    direction = oneway(t, highway)
    if direction == 1 and bwd == OPEN:
        bwd = ONEWAY
    elif direction == -1 and fwd == OPEN:
        fwd = ONEWAY
    return fwd, bwd


def oneway(t, highway):
    """1 or -1 when bicycles may ride one way only, 0 when both ways are open."""
    own = t["oneway:bicycle"]
    if own in ("no", "false", "0"):
        return 0
    if own in ("yes", "true", "1"):
        return -1 if t["oneway"] == "-1" else 1
    if own in ("-1", "reverse"):
        return -1
    value = t["oneway"]
    if value in ("yes", "true", "1"):
        direction = 1
    elif value in ("-1", "reverse"):
        direction = -1
    elif value is None and (t["junction"] in ("roundabout", "circular") or highway in ("motorway", "motorway_link")):
        direction = 1
    else:
        return 0
    if any(
        (t[k] or "").startswith("opposite") for k in ("cycleway", "cycleway:left", "cycleway:right", "cycleway:both")
    ):
        return 0
    if any(t[k] in ("no", "-1") for k in ("cycleway:left:oneway", "cycleway:right:oneway", "cycleway:both:oneway")):
        return 0
    if _value(t["bicycle:backward"]) and direction == 1:
        return 0
    return direction


# --- Barriers on a node -----------------------------------------------------

# Bicycles cannot pass these unless a tag says so. Gates, bollards, blocks and cycle
# barriers let a bicycle through by default, as they do in the routers.
_STOPS = frozenset(
    {
        "fence",
        "wall",
        "hedge",
        "turnstile",
        "full-height_turnstile",
        "stile",
        "kissing_gate",
        "retaining_wall",
        "guard_rail",
        "debris",
        "jersey_barrier",
        "city_wall",
        "barrier_board",
    }
)


def barrier_blocks(tags) -> bool:
    """Whether a node with these tags stops a bicycle router."""
    if "barrier" not in tags:
        return False
    for key in ("bicycle", "vehicle", "access"):
        value = _value(tags.get(key))
        if value is not None:
            return not value
        if tags.get(key) == "dismount":
            return False
    return tags["barrier"] in _STOPS
