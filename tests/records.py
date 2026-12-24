"""Records as the search writes them and signs as on data.vizsim.de, for the tests of texts and tasks."""

import pyarrow as pa
import pyarrow.parquet as pq
import shapely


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
        "near": [5, 15],
        "length": 120,
        "route": {"start": [13.326, 52.509], "end": [13.325, 52.508], "ridden": 120, "now": 700},
        "elements": [
            {
                "type": "way",
                "id": 4381562,
                "kind": "oneway",
                "metres": 120.0,
                "name": "Steinplatz",
                "tags": {"highway": "residential", "oneway": "yes", "maxspeed": "30"},
                "edited": "2025-01-01",
            }
        ],
        "reasons": ["oneway"],
        "as_of": "2026-12-19",
    } | changes


def track(**changes):
    return {
        "id": "way/4002642@access",
        "campaign": "farm_tracks",
        "kinds": ["access"],
        "lon": 8.342,
        "lat": 48.9903,
        "geometry": {"type": "LineString", "coordinates": [[8.3421, 48.9904], [8.3365, 48.9889]]},
        "length": 515,
        "route": {"start": [8.3421, 48.9904], "end": [8.3365, 48.9889]},
        "elements": [
            {
                "type": "way",
                "id": 4002642,
                "kind": "access",
                "metres": 515.1,
                "name": None,
                "tags": {"highway": "track", "vehicle": "agricultural"},
            }
        ],
        "routes": ["Rheinradweg"],
        "relations": [[33, "Rheinradweg"]],
        "networks": ["icn"],
        "entrances": [
            {"lon": 8.342, "lat": 48.9903, "into": 222, "from": [78394340]},
            {"lon": 8.3366, "lat": 48.9889, "into": 40, "from": [592722236]},
        ],
        "as_of": "2026-12-21",
    } | changes


def cycleway(number=456, role=None, **changes):
    tags = {"highway": "path", "bicycle": "designated"}
    kind = {"type": "way", "id": number, "kind": "on_road", "metres": 510.0, "name": None, "tags": tags}
    return kind | {"role": role, "longer": False, "on": []} | changes


def road(**changes):
    """Weststraße, 510 m to the north, with a cycleway for both directions beside it."""
    return {
        "id": "way/123@on_road",
        "campaign": "sidepaths",
        "kinds": ["on_road"],
        "lon": 8.0,
        "lat": 52.0023,
        "geometry": {"type": "LineString", "coordinates": [[8.0, 52.0], [8.0, 52.0046]]},
        "length": 512,
        "route": {"start": [8.0, 52.0], "end": [8.0, 52.0046]},
        "elements": [
            {
                "type": "way",
                "id": 123,
                "kind": "on_road",
                "metres": 512.0,
                "name": "Weststraße",
                "tags": {"highway": "secondary", "bicycle": "use_sidepath"},
            }
        ],
        "cycleways": [
            {
                "towards": None,
                "elements": [cycleway()],
                "geometry": {"type": "LineString", "coordinates": [[8.0001, 52.0], [8.0001, 52.0046]]},
            }
        ],
        "goes_on": [],
        "routes": ["Weserradweg"],
        "relations": [{"id": 33, "name": "Weserradweg", "towards": None, "moved": False}],
        "others": [],
        "networks": ["ncn"],
        "as_of": "2026-12-21",
    } | changes


def beside(number=789, **tags):
    """What to change in the cycleway of `stretch` when a path is there."""
    path = {"type": "way", "id": number, "kind": "path_without_bicycle", "metres": 260.0, "name": None}
    return {"kind": path["kind"], "elements": [path | {"tags": {"highway": "path"} | tags}]}


def stretch(**changes):
    """Weststraße, 260 m to the north, whose cycleway in the east is not on the map."""
    return {
        "id": "way/123@no_cycleway",
        "campaign": "missing_cycleways",
        "kinds": ["no_cycleway"],
        "lon": 8.0,
        "lat": 52.0012,
        "geometry": {"type": "LineString", "coordinates": [[8.0, 52.0], [8.0, 52.00234]]},
        "length": 260,
        "route": {"start": [8.0, 52.0], "end": [8.0, 52.00234]},
        "elements": [
            {
                "type": "way",
                "id": 123,
                "kind": "no_cycleway",
                "metres": 260.0,
                "name": "Weststraße",
                "tags": {"highway": "secondary", "cycleway:right": "separate"},
            }
        ],
        "cycleways": [
            {
                "kind": "no_cycleway",
                "towards": 90,
                "side": "right",
                "either": False,
                "metres": 260,
                "elements": [],
                "facing": False,
                "joins": 0,
                "geometry": {"type": "LineString", "coordinates": [[8.0001, 52.0], [8.0001, 52.00234]]},
            }
        ],
        "closed": False,
        "routes": ["Weserradweg"],
        "relations": [[33, "Weserradweg"]],
        "networks": ["ncn"],
        "as_of": "2026-12-21",
    } | changes


def write_signs(folder, rows):
    """A file of detections: (id, class, last seen, longitude, latitude)."""
    ids, values, seen, lon, lat = zip(*rows)
    folder.mkdir(exist_ok=True)
    table = {
        "id": pa.array(ids, pa.int64()),
        "value": values,
        "last_seen_at": seen,
        "geometry": pa.array(shapely.to_wkb(shapely.points(lon, lat)).tolist(), pa.binary()),
    }
    pq.write_table(pa.table(table), folder / "mapillary_traffic-signs_DE-BE_latest.parquet")
