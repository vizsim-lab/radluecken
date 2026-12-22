"""Which findings are a question for a mapper, and which are mapped that way on purpose.

A detour is not yet a mistake on the map. A road closed for works, a path signed "no
bicycles", a flight of steps: the router is right to go round. What stays are the spots
where the map says too little or contradicts itself.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import numpy as np
import shapely

from radluecken import rules
from radluecken.gaps import BARRIER, CONNECTION, MISSING_WAY

# Kinds of task, in the order in which one names a finding with several causes.
UNTAGGED = "untagged"  # a way without a bicycle tag in between
ACCESS = "access"  # access closed, nothing said about bicycles
BLOCKED = "barrier"  # a node bicycles cannot pass
UNCONNECTED = "connection"  # two ways that do not meet
DIRECTION = "oneway"  # one direction missing
SIDEPATH = "sidepath"  # road closed by use_sidepath, but no way beside it that connects
OUTDATED = "closure"  # works or closure nobody has touched for long
MISSING = "missing_way"  # nothing there

DELIBERATE = "deliberate"  # mapped that way on purpose - no task

_NOTE = re.compile(r"bau(stelle|arbeit|zaun)|gesperrt|sperrung|geschlossen|verbot|umleitung|abriss|neubau", re.I)


def _last_day(value):
    """A date from a tag (2026, 2026-05, 2026-05-29), the last day it can mean."""
    m = re.match(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", value or "")
    if not m:
        return None
    year, month, day = int(m[1]), int(m[2] or 12), int(m[3] or 0)
    try:
        if day:
            return date(year, month, day)
        return (date(year, month, 28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    except ValueError:
        return None


def maintained(tags, edited: int, as_of: date, months: int = 12) -> bool:
    """Whether someone has confirmed the state of this element lately, or it says it lasts."""
    limit = as_of - timedelta(days=30 * months)
    for key in ("opening_date", "check_date", "check_date:construction", "end_date"):
        day = _last_day(tags.get(key))
        if day and (day >= as_of if key in ("opening_date", "end_date") else day >= limit):
            return True
    return datetime.fromtimestamp(edited).date() >= limit


# Traffic signs that open or close a way to bicycles, by their numbers in traffic_sign=*. Those
# that close it to motor vehicles only (251, 255, 260) leave it open to bicycles.
SIGNS_YES = frozenset({"237", "240", "241", "241-30", "241-31", "244", "244.1", "1022-10", "251", "255", "260"})
SIGNS_NO = frozenset({"239", "242", "242.1", "250", "254"})


def sign_says(tags) -> bool | None:
    """What traffic_sign=* on the element says about bicycles: open, closed or nothing.

    "DE:239,1022-10" is open: the supplementary sign counts more than the one above it.
    """
    numbers = set(re.findall(r"(?<![\d.\-\[])\d{3,4}(?:\.\d+)?(?:-\d+)?(?![\d\]])", tags.get("traffic_sign") or ""))
    return True if numbers & SIGNS_YES else False if numbers & SIGNS_NO else None


def explained(tags) -> bool:
    """Whether a mapper left a note that explains the closure."""
    return any(_NOTE.search(tags.get(k) or "") for k in ("note", "fixme", "description"))


def works_beside(piece, net, as_of: date) -> bool:
    """Whether a closure or works that someone looks after run along the ridden line."""
    for w in piece.beside:
        tags = net.tags[w]
        closed = tags.get("highway") in ("construction", "proposed") or (
            tags.get("access") == "no" and rules._value(tags.get("bicycle")) is not True
        )
        if closed and (maintained(tags, int(net.edited[w]), as_of) or explained(tags)):
            return True
    return False


def dual_carriageway(way: int, net, x: float, y: float, reach: float = 70.0) -> bool:
    """Whether a oneway road has its other direction on a way of its own beside it.

    Then rides against it are rides on the wrong side of the road, not a missing tag.
    """
    tags = net.tags[way]
    name, ref = tags.get("name"), tags.get("ref")
    if tags.get("highway") in ("primary", "trunk", "primary_link", "trunk_link", "secondary_link", "tertiary_link"):
        return True
    if not name and not ref:
        return False
    s = net.segments(way)
    s = s[np.argmin(np.hypot(net.x[net.sa[s]] - x, net.y[net.sa[s]] - y))]
    dx, dy = net.x[net.sb[s]] - net.x[net.sa[s]], net.y[net.sb[s]] - net.y[net.sa[s]]
    if net.fwd[way] != rules.OPEN:
        dx, dy = -dx, -dy
    near = net.tree.query(shapely.box(x - reach - 60, y - reach - 60, x + reach + 60, y + reach + 60))
    for q in near.tolist():
        w = int(net.sw[q])
        t = net.tags[w]
        if (
            w == way
            or t.get("highway") not in _STREET
            or not ((name and t.get("name") == name) or (ref and t.get("ref") == ref))
        ):
            continue
        ex, ey = net.x[net.sb[q]] - net.x[net.sa[q]], net.y[net.sb[q]] - net.y[net.sa[q]]
        if net.fwd[w] != rules.OPEN:
            ex, ey = -ex, -ey
        single = (net.fwd[w] == rules.OPEN) != (net.bwd[w] == rules.OPEN)
        norm = max(np.hypot(dx, dy) * np.hypot(ex, ey), 1e-6)
        if single and (dx * ex + dy * ey) / norm < -0.8:
            across = abs((net.x[net.sa[q]] - x) * dy - (net.y[net.sa[q]] - y) * dx) / max(np.hypot(dx, dy), 1e-6)
            if 4 < across < reach:
                return True
    return False


_STREET = frozenset({"primary", "secondary", "tertiary", "unclassified", "residential", "living_street", "trunk"})


def kind(cause, net, as_of: date) -> str:
    """The kind of task one cause makes, or DELIBERATE."""
    g = cause.reason
    if g == MISSING_WAY:
        return MISSING
    if g == BARRIER:
        tags = net.node_tags.get(cause.node, {})
        return DELIBERATE if rules._value(tags.get("bicycle")) is False or explained(tags) else BLOCKED
    tags = net.tags[cause.way]
    if g == CONNECTION:
        verdict = rules.verdict(tags)
        if rules.CONSTRUCTION in verdict or (rules.FORBIDDEN in verdict and rules.OPEN not in verdict):
            return DELIBERATE
        return UNCONNECTED
    if g in (rules.STEPS, rules.DISMOUNT, rules.MOTORWAY, rules.NO_WAY) or explained(tags):
        return DELIBERATE
    closed = tags.get("access") == "no" or (tags.get("vehicle") == "no" and tags.get("highway") in _STREET)
    if g == rules.CONSTRUCTION or (g in (rules.FORBIDDEN, rules.ACCESS) and closed):
        return DELIBERATE if maintained(tags, int(net.edited[cause.way]), as_of) else OUTDATED
    if g == rules.FORBIDDEN:
        return DELIBERATE
    if g in (rules.FOOTWAY, rules.ACCESS) and (sign_says(tags) is False or tags.get("bicycle:conditional")):
        return DELIBERATE
    if g == rules.ONEWAY and (
        tags.get("oneway:bicycle") is not None
        or tags.get("highway") not in _STREET | {"service", "pedestrian"}
        or dual_carriageway(cause.way, net, cause.x, cause.y)
    ):
        return DELIBERATE  # said for bicycles, a oneway cycleway, or a dual carriageway
    return {rules.FOOTWAY: UNTAGGED, rules.ACCESS: ACCESS, rules.ONEWAY: DIRECTION, rules.USE_SIDEPATH: SIDEPATH}[g]
