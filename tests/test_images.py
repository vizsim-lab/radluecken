"""A street that leads north, seen from everywhere around it."""

import base64
import math

import mapbox_vector_tile
import pytest
from records import cycleway, gap, road, street, track

from radluecken import images

LON, LAT = 13.4, 52.5
DAY = 86_400_000
YEAR = 365 * DAY


def at(east=0.0, north=0.0):
    return [LON + east / (111_320 * math.cos(math.radians(LAT))), LAT + north / 111_320]


def image(number, east=0.0, north=0.0, heading=0.0, captured=10 * YEAR, pano=False):
    return {
        "id": number,
        "captured_at": captured,
        "compass_angle": 77.0,  # only the computed one counts when there is one
        "computed_compass_angle": heading,
        "is_pano": pano,
        "computed_geometry": {"type": "Point", "coordinates": at(east, north)},
    }


def sign(number, ident, east=0.0, north=0.0):
    lon, lat = at(east, north)
    return {"number": number, "metres": 3, "last_seen": "2026-06-01", "id": ident, "lon": lon, "lat": lat}


def picked(*seen, look=None, detected=False):
    found = images.best(seen, LON, LAT, look, detected=detected)
    return found and found["id"]


def test_the_newest_image_that_looks_at_the_spot():
    south = {"north": -10}
    away, panorama = image("looks away", **south, heading=180), image("panorama", **south, heading=180, pano=True)
    assert picked() is None
    assert picked(image("old", **south, captured=YEAR), image("new", **south)) == "new"
    assert picked(away) is None
    assert picked(away, panorama) == "panorama"
    assert picked(image("too far", north=-40)) is None


def test_a_good_distance_makes_up_for_some_age():
    near, far = image("near", north=-10, captured=9 * YEAR), image("far", north=-25)
    assert picked(near, far) == "near"
    assert picked(near | {"captured_at": 7 * YEAR}, far) == "far"
    # Of one drive the image at a good distance to read the sign.
    drive = [image(f"{m} m", north=-m, captured=10 * YEAR + 60_000 * (20 - m)) for m in (20, 15, 10, 5)]
    assert picked(*drive) == "10 m"


def test_the_front_of_a_sign_is_seen_from_one_side_only():
    from_south, from_north = image("from south", north=-10), image("from north", north=10, heading=180)
    assert picked(from_south, from_north, look=[180], detected=True) == "from north"
    assert picked(from_south, look=[180], detected=True) is None


@pytest.mark.parametrize(
    ("side", "number", "east", "north"),
    [
        ("out", "267", 0, 10),  # the street leads north, so its end is read coming from the north
        ("in", "220-20", 10, 0),  # an arrow to the right leads north for someone who looks west
        ("in", "220-10", -10, 0),  # one to the left for someone who looks east
    ],
)
def test_from_where_the_signs_of_a_street_are_read(side, number, east, north):
    [look] = images.looks(side, number, 0)
    towards = math.degrees(math.atan2(-east, -north))
    assert (look - towards) % 360 == pytest.approx(0)


def oneway(**changes):
    """100 m to the north, from the origin."""
    middle = at(0, 50)
    return street(lon=middle[0], lat=middle[1], gates={"in": [[*at(), 0]], "out": [[*at(0, 100), 0]]}, **changes)


def nothing(lon, lat):
    return []


def unknown(image, number):
    """What hangs below a sign when Mapillary does not find it in the image."""
    return None


def test_one_image_of_each_end():
    record = oneway(look_at=[sign("267", "end", 4, 98), sign("220-20", "begin", 5, 3), sign("267", "other", 6, 103)])
    of_sign = {
        "end": [image("shows no entry", 0, 110, 170), image("its back", 0, 90)],
        "begin": [image("shows the arrow", 15, 0, 275)],
        "other": [image("the street across", -8, 104, 95)],
    }
    assert images._of_oneway(record, of_sign, nothing, unknown) == [
        {"id": "shows no entry", "date": "1979-12-30", "sign": "267", "where": "out"},
        {"id": "shows the arrow", "date": "1979-12-30", "sign": "220-20", "where": "in"},
    ]


def test_a_plate_for_bicycles_comes_first():
    no_entry = {"end": [image("no entry", 0, 110, 170)]}
    record = oneway(signs=[sign("1000-33", "plate", 5, 3)], look_at=[sign("267", "end", 4, 98)])
    found = images._of_oneway(record, no_entry | {"plate": [image("plate", 15, 0, 275)]}, nothing, unknown)
    assert [(i["id"], i["where"]) for i in found] == [("plate", "in"), ("no entry", "out")]
    # One in the middle of the street is worth a look, even if it may be about something else.
    record = oneway(signs=[sign("1022-10", "plate", 5, 50)], look_at=[sign("267", "end", 4, 98)])
    found = images._of_oneway(record, no_entry | {"plate": [image("plate", 0, 40)]}, nothing, unknown)
    assert [(i["id"], i["where"]) for i in found] == [("plate", "street"), ("no entry", "out")]


def test_most_images_of_a_sign_decide_whether_a_plate_hangs_below_it(monkeypatch):
    left, right = sign("267", "left", -4, 98), sign("267", "right", 4, 98)
    of_sign = {
        "left": [
            image(f"left {n}", 0, 100 + m, 180, captured=n * YEAR) for n, m in ((9, 10), (8, 11), (7, 12), (6, 13))
        ],
        "right": [image("right 5", 0, 110, 180, captured=5 * YEAR)],
    }

    def end(*with_plate, not_there=()):
        def plate_below(image, number):
            return None if image["id"] in not_there else image["id"] in with_plate

        [found] = images._of_oneway(oneway(look_at=[left, right]), of_sign, nothing, plate_below)
        return found["id"], found.get("below")

    assert end() == ("left 9", False)
    assert end("left 8") == ("left 9", False)  # one out of three may be wrong
    assert end("left 8", "left 7") == ("left 8", True)
    assert end("left 6") == ("left 9", False)  # older ones are not asked
    assert end("right 5") == ("right 5", True)  # it hangs on one side of the street only
    assert end(not_there=("left 9", "left 8", "left 7", "right 5")) == ("left 9", None)
    monkeypatch.setattr(images, "other_plates", lambda: {"left 6": "Linienverkehr frei"})  # what someone has read
    assert end("left 9", "left 8", "left 7") == ("left 9", False)
    assert end("right 5") == ("right 5", False)


def test_without_a_detected_sign_the_view_into_the_street():
    asked = []

    def around(lon, lat):
        asked.append((lon, lat))
        return [image("into the street", 0, 112, 180), image("out of it", 0, 92, 0), image("in the middle", 0, 45)]

    [found] = images._of_oneway(oneway(), {}, around, unknown)
    assert (found["id"], found["sign"], found["where"]) == ("into the street", None, "out")
    assert asked == [tuple(at(0, 100)), tuple(at())]
    [found] = images._of_oneway(oneway(), {}, lambda lon, lat: [image("in the middle", 0, 45)], unknown)
    assert (found["id"], found["where"]) == ("in the middle", "street")
    assert images._of_oneway(oneway(), {}, nothing, unknown) == []


def test_without_a_detected_sign_the_camera_looks_into_the_street():
    # Right in front of it one can film sideways, or drive past.
    def seen(heading):
        return images._of_oneway(oneway(), {}, lambda lon, lat: [image("in front", 0, 104, heading)], unknown)

    assert [i["where"] for i in seen(190)] == ["out"]
    assert "out" not in [i["where"] for i in seen(100)]


def test_nothing_is_seen_from_the_motorway_below(monkeypatch):
    below, on_the_bridge = image("below", 0, -5, 185), image("on the bridge", -9, 0, 90, captured=YEAR)
    beside = image("beside", 25, 0, 0)  # a street along the motorway
    monkeypatch.setattr(images.Mapillary, "around", lambda self, lon, lat: [below, on_the_bridge, beside])
    monkeypatch.setattr(images.Mapillary, "of_signs", lambda self, ids: {"s": [below]} if ids else {})
    record = gap(lon=LON, lat=LAT, signs=[], look_at=[sign("250", "s", 2, 2)])
    images.add_images([record], "MLY|1|a", workers=1)
    assert [i["id"] for i in record["images"]] == ["below"]
    record["motorways"] = [[at(0, -60), at(0, 60)]]
    images.add_images([record], "MLY|1|a", workers=1)
    assert [(i["id"], i["sign"]) for i in record["images"]] == [("on the bridge", None)]


def test_a_gap_shows_the_sign_beside_it():
    record = gap(lon=LON, lat=LAT, signs=[], look_at=[sign("239", "s", 2, 2)])
    [found] = images._of_gap(record, {"s": [image("with the sign", 0, -8)]}, lambda lon, lat: [image("newer", 0, -9)])
    assert (found["id"], found["sign"], found["where"]) == ("with the sign", "239", "spot")
    [found] = images._of_gap(record, {}, lambda lon, lat: [image("of the spot", 0, -9)])
    assert (found["id"], found["sign"]) == ("of the spot", None)


def farm_track(**changes):
    """From the origin 200 m to the north, with an entrance at both ends."""
    south, north = at(0, 10), at(0, 190)
    doors = [{"lon": south[0], "lat": south[1], "into": 0}, {"lon": north[0], "lat": north[1], "into": 180}]
    return track(entrances=doors, **changes)


def test_one_image_of_each_entrance_and_one_of_a_sign_further_in():
    record = farm_track(
        signs=[sign("260", "inside", 3, 100) | {"entrance": None}],
        look_at=[sign("250", "north", 3, 188) | {"entrance": 1}],
    )
    of_sign = {"north": [image("no vehicles", 0, 200, 180, captured=5 * YEAR)], "inside": [image("no cars", 0, 90)]}
    asked = []

    def around(lon, lat):
        asked.append((lon, lat))
        return [image("looks in", 0, 1), image("looks out", 0, 20, 180), image("drives past", 0, 0, 90)]

    found = images._of_track(record, of_sign, around)
    assert asked == [tuple(at(0, 10))]  # where a sign was detected, its image is enough
    assert [(i["id"], i["sign"], i["where"], i.get("entrance")) for i in found] == [
        ("no cars", "260", "way", None),
        ("no vehicles", "250", "entrance", 1),
        ("looks in", None, "entrance", 0),
    ]


def test_an_image_that_shows_two_signs_is_linked_once():
    signs = [sign("1022-10", "plate", 3, 12) | {"entrance": 0}]
    record = farm_track(signs=signs, look_at=[sign("250", "above", 3, 30) | {"entrance": None}])
    both = [image("both", 0, 0)]
    found = images._of_track(record, {"plate": both, "above": both}, nothing)
    assert [(i["id"], i["sign"]) for i in found] == [("both", "1022-10")]


def beside(**changes):
    """A road that leads 200 m to the north, with a cycleway 5 m east of it and one 5 m west."""
    lines = [{"type": "LineString", "coordinates": [at(east, 0), at(east, 200)]} for east in (5, -5)]
    ways = [{"towards": 180 * k, "elements": [cycleway()], "geometry": line} for k, line in enumerate(lines)]
    return road(cycleways=ways, **changes)


def test_one_image_of_a_sign_at_each_cycleway():
    signs = [sign("240", "gone", 5, 50) | {"cycleway": 0}, sign("240", "right", 5, 100) | {"cycleway": 0}]
    signs.append(sign("241", "left", -5, 150) | {"cycleway": 1})
    of_sign = {"gone": [], "right": [image("to the north", 0, 90)], "left": [image("to the south", 0, 160, 180)]}
    found = images._of_cycleways(beside(signs=signs), of_sign, None)
    assert [(i["id"], i["sign"], i["where"], i["cycleway"]) for i in found] == [
        ("to the north", "240", "cycleway", 0),
        ("to the south", "241", "cycleway", 1),
    ]
    # One image may show both.
    both = images._of_cycleways(beside(signs=signs), dict.fromkeys(of_sign, [image("both", 0, 90)]), None)
    assert [(i["id"], i["cycleway"]) for i in both] == [("both", 0)]


def test_without_a_sign_one_image_looks_at_the_road():
    asked = []

    def around(lon, lat):
        asked.append(round((lat - LAT) * 111_320))
        return [image("of the start", 0, -9)] if lat < at(0, 50)[1] else []

    [found] = images._of_cycleways(beside(signs=[], look_at=[]), {}, around)
    assert (found["id"], found["sign"], found["where"]) == ("of the start", None, "road") and asked == [100, 0]
    assert images._of_cycleways(beside(), {}, nothing) == []


def test_images_of_a_farm_track_come_from_mapillary(monkeypatch):
    monkeypatch.setattr(images.Mapillary, "around", nothing_from)
    monkeypatch.setattr(images.Mapillary, "of_signs", lambda self, ids: {"s": [image("a", 0, 0)]} if ids else {})
    records = [farm_track(signs=[sign("260", "s", 3, 12) | {"entrance": 0}], look_at=[]), farm_track()]
    records.append(beside(signs=[sign("240", "s", 5, 9) | {"cycleway": 1}]))
    assert images.add_images(records, "MLY|1|a", workers=1) == 2
    assert [[i["id"] for i in r["images"]] for r in records] == [["a"], [], ["a"]]


def nothing_from(self, lon, lat):
    return []


class Session:
    """Mapillary with prepared answers."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def get(self, url, params, timeout):
        self.calls.append((url, params))
        status, body = self.answers.pop(0)

        def refuse(_):
            raise RuntimeError(f"HTTP {status}")

        members = {"status_code": status, "ok": status < 400, "text": str(body)}
        return type("Response", (), members | {"json": lambda _: body, "raise_for_status": refuse})()


def mapillary(*answers):
    client = images.Mapillary("MLY|1|a", workers=1)
    client.session = Session(list(answers))
    return client


def error(status, message):
    return status, {"error": {"message": message}}


def test_a_sign_that_is_gone_does_not_spoil_the_others():
    client = mapillary(
        error(400, "Some of the aliases you requested do not exist: 2"),
        (200, {"images": {"data": [image("a")]}}),
        error(400, "Object with ID '2' does not exist"),
    )
    found = client.of_signs(["1", "2"])
    assert [i["id"] for i in found["1"]] == ["a"] and found["2"] == []
    assert client.session.calls[0][1]["ids"] == "1,2"


def detection(value, left, top, right, bottom, corners=4):
    """What was detected in this box, the way the API sends it: on a grid of 4096 x 4096. With more than four
    corners it is round."""
    ring = [(left, top), (right, top), (right, bottom), (left, bottom), (left, top)]
    if corners > 4:
        turns = [2 * math.pi * k / corners for k in (*range(corners), 0)]
        x, y, across, down = (left + right) / 2, (top + bottom) / 2, (right - left) / 2, (bottom - top) / 2
        ring = [(round(x + across * math.cos(t)), round(y + down * math.sin(t))) for t in turns]
    layer = {"name": "mpy-or", "features": [{"geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": {}}]}
    tile = mapbox_vector_tile.encode([layer], default_options={"y_coord_down": True})
    return {"value": value, "geometry": base64.b64encode(tile).decode()}


SIGN, NO_STOPPING = "object--traffic-sign--front", "regulatory--no-stopping--g1"


@pytest.mark.parametrize(
    ("others", "found"),
    [
        ([(SIGN, 1010, 1110, 1090, 1160)], True),
        ([(SIGN, 1010, 1110, 1090, 1190, 24)], False),  # round, so it is a sign of its own
        ([(SIGN, 1035, 1110, 1065, 1140)], False),  # small, about a hydrant
        ([("regulatory--bicycles-only--g1", 1000, 1110, 1100, 1210, 24)], True),  # no plate, but as good
        ([("regulatory--no-bicycles--g1", 1000, 1110, 1100, 1210, 24)], False),
        ([(SIGN, 1010, 1110, 1090, 1160), ("complementary--except-trams--g1", 1010, 1110, 1090, 1160)], False),
        ([(SIGN, 1000, 1000, 1100, 1100)], False),  # the sign itself
        ([(SIGN, 1010, 840, 1090, 890)], False),  # above it
        ([(SIGN, 1090, 1110, 1170, 1160)], False),  # at the next pole
        ([(SIGN, 1010, 1200, 1090, 1250)], False),  # too far down
        ([("object--traffic-light--pedestrians-front", 1010, 1110, 1090, 1260)], False),
        ([(SIGN, 1000, 1110, 1100, 1210), (NO_STOPPING, 1002, 1112, 1098, 1208)], False),
        # A plate, and below it a sign about something else.
        ([(SIGN, 1010, 1105, 1090, 1155), (SIGN, 1000, 1160, 1100, 1260), (NO_STOPPING, 1000, 1160, 1100, 1260)], True),
    ],
)
def test_a_plate_hangs_right_below_its_sign(others, found):
    small = ("regulatory--no-entry--g1", 1300, 1070, 1330, 1100)
    large = ("regulatory--no-entry--g1", 1000, 1000, 1100, 1100)
    client = mapillary((200, {"data": [detection(*d) for d in (small, large, *others)]}))
    assert client.plate_below({"id": "7"}, "267") is found
    assert client.session.calls[0][0] == "https://graph.mapillary.com/7/detections"
    assert mapillary((200, {"data": [detection(*d) for d in others]})).plate_below({"id": "7"}, "267") is None


@pytest.mark.parametrize(
    ("below", "found"),
    [
        ((SIGN, 1040, 1065, 1120, 1130), True),
        ((SIGN, 1040, 1065, 1120, 1145, 24), False),  # "no stopping" hangs there most of the time
        ((SIGN, 1040, 1100, 1120, 1165), False),  # too far down
        (("complementary--bike-route--g1", 1040, 1065, 1120, 1130), True),
        (("regulatory--bicycles-only--g1", 1040, 1065, 1120, 1145, 24), False),  # leads the way of the arrow, too
    ],
)
def test_the_plate_below_a_oneway_sign_is_higher_than_the_sign(below, found):
    client = mapillary((200, {"data": [detection("regulatory--one-way-right--g1", 1000, 1000, 1160, 1060)]}))
    client.session.answers[0][1]["data"].append(detection(*below))
    assert client.plate_below({"id": "7"}, "220-20") is found


def test_an_outline_has_the_shape_it_has_in_the_image():
    """The API lays a square grid over every image, so what looks upright there may be flat."""
    outline = images._outline(detection(SIGN, 1000, 1110, 1100, 1210)["geometry"], {"width": 4000, "height": 2000})
    left, top, right, bottom = outline.bounds
    assert (right - left) / (bottom - top) == pytest.approx(2)


def test_a_busy_server_is_asked_again(monkeypatch):
    monkeypatch.setattr(images.time, "sleep", lambda s: None)
    client = mapillary((429, {}), error(403, "Application request limit reached"), (200, {"data": []}))
    assert client.around(LON, LAT) == []
    url, params = client.session.calls[2]
    west, south, east, north = (float(v) for v in params["bbox"].split(","))
    assert url == "https://graph.mapillary.com/images"
    assert west < LON < east and south < LAT < north
    with pytest.raises(RuntimeError, match="401"):
        mapillary(error(401, "Invalid token")).around(LON, LAT)


def test_a_token_for_something_else_is_never_sent():
    with pytest.raises(ValueError, match="no Mapillary token"):
        images.add_images([gap()], "mrt_test")
