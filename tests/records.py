"""Records as the search writes them, for the tests of texts and tasks."""


def gap(**changes):
    return {
        "id": "way/1229552100@untagged",
        "campaign": "gaps",
        "kinds": ["untagged"],
        "lon": 13.3353,
        "lat": 52.54103,
        "geometry": {"type": "LineString", "coordinates": [[13.3353, 52.54103], [13.33531, 52.54104]]},
        "rides": 696,
        "length": 154,
        "detour": 2541,
        "pushing": 160,
        "blocked_m": 1.0,
        "route": {"start": [13.333, 52.541], "end": [13.337, 52.542], "ridden": 469, "now": 3198},
        "elements": [
            {
                "type": "way",
                "id": 1229552100,
                "kind": "untagged",
                "metres": 1.0,
                "name": None,
                "tags": {"highway": "footway", "footway": "crossing"},
                "edited": "2026-12-16",
            }
        ],
        "reasons": ["footway"],
        "as_of": "2026-12-19",
    } | changes


def street(**changes):
    return {
        "id": "way/4381562@oneway",
        "campaign": "oneways",
        "kinds": ["oneway"],
        "lon": 13.325,
        "lat": 52.5087,
        "geometry": {"type": "LineString", "coordinates": [[13.325, 52.508], [13.326, 52.509]]},
        "rides": 100,
        "along": 62,
        "against": 38,
        "share": 0.38,
        "length": 120,
        "route": {"start": [13.326, 52.509], "end": [13.325, 52.508], "ridden": 120, "now": 700},
        "elements": [
            {
                "type": "way",
                "id": 4381562,
                "kind": "oneway",
                "metres": 120.0,
                "name": "Steinplatz",
                "tags": {"highway": "residential", "oneway": "yes"},
                "edited": "2025-01-01",
            }
        ],
        "reasons": ["oneway"],
        "as_of": "2026-12-19",
    } | changes
