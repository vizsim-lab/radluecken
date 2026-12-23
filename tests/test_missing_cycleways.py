"""Cycle routes on a road whose separate cycleway is not on the map: which stretches become a record."""

import json
import shutil

import pytest
from records import write_signs
from world import degrees

from radluecken import cli, paths, regions
from radluecken import missing_cycleways as missing
from radluecken.missing_cycleways import CLOSED, LEFT, NOTHING, PATH, RIGHT

pytestmark = pytest.mark.skipif(not shutil.which("osmium"), reason="needs osmium-tool")

NORTH = [(0, 0), (0, 400)]
EAST_SIDE, WEST_SIDE = [(8, 0), (8, 400)], [(-8, 0), (-8, 400)]
ON_THE_RIGHT = {"cycleway:right": "separate"}


def road(world, points=NORTH, **tags):
    tags = tags or ON_THE_RIGHT
    return world.way(points, **({"highway": "secondary", "name": "Weststraße"} | tags))


def cycleway(world, points, **tags):
    return world.way(points, **({"highway": "cycleway"} | tags))


def route(world, ways, **tags):
    world.route(ways, **({"type": "route", "route": "bicycle", "network": "rcn", "name": "Weserradweg"} | tags))


def find(world, known=frozenset()):
    osm = regions.prepare(world.osm(), world.folder / "osm")
    area = regions.boundary(world.boundary(), inside_m=0)
    return missing.search(osm, world.folder / "work", area, known)


def the_one(world):
    [record], dropped = find(world)
    assert not dropped
    return record


@pytest.mark.parametrize(
    ("tags", "sides", "either"),
    [
        ({"cycleway:right": "separate"}, {RIGHT}, False),
        ({"cycleway:left": "separate", "bicycle": "use_sidepath"}, {LEFT}, False),
        ({"cycleway:both": "separate"}, {LEFT, RIGHT}, False),
        ({"cycleway": "separate"}, {LEFT, RIGHT}, True),
        ({"bicycle": "use_sidepath"}, {LEFT, RIGHT}, True),
        ({"bicycle": "use_sidepath", "cycleway:right": "track"}, set(), False),  # contradicts itself, another matter
        ({"cycleway:right": "track"}, set(), False),
        ({}, set(), False),
    ],
)
def test_where_a_road_says_its_cycleway_is(tags, sides, either):
    assert missing.claimed({"highway": "secondary"} | tags) == (sides, either)


def test_nothing_is_there(world):
    street = road(world)
    cycleway(world, [(8, 400), (8, 700)])  # it goes on in the north
    route(world, [street])
    r = the_one(world)
    assert (r["id"], r["kinds"], r["closed"]) == (f"way/{street}@no_cycleway", [NOTHING], False)
    [way] = r["cycleways"]
    assert (way["towards"], way["side"], way["metres"], r["length"]) == (90, "right", 390, 390)  # in steps of 10 m
    assert (way["elements"], way["joins"], way["facing"], way["either"]) == ([], 1, False, False)
    lon, lat = degrees(7, 0)
    assert way["geometry"]["coordinates"][0] == pytest.approx([lon, lat], abs=1e-6)
    assert [(e["id"], e["tags"]["cycleway:right"]) for e in r["elements"]] == [(street, "separate")]
    assert r["routes"] == ["Weserradweg"]


def test_a_footway_without_bicycle_may_be_the_cycleway(world):
    street = road(world)
    first, second = world.way([(8, 0), (8, 250)], highway="path"), world.way([(8, 250), (8, 400)], highway="footway")
    route(world, [street])
    r = the_one(world)
    assert r["kinds"] == [PATH]
    assert [(e["id"], e["tags"]) for e in r["cycleways"][0]["elements"]] == [
        (first, {"highway": "path"}),
        (second, {"highway": "footway"}),
    ]


@pytest.mark.parametrize("tags", [{"bicycle": "no"}, {"traffic_sign": "DE:239"}])
def test_a_sidewalk_that_says_so_is_none(world, tags):
    route(world, [road(world)])
    sidewalk = world.way(EAST_SIDE, highway="footway", **tags)
    [way] = the_one(world)["cycleways"]
    assert way["kind"] == CLOSED and [e["id"] for e in way["elements"]] == [sidewalk]


@pytest.mark.parametrize(
    ("points", "tags", "why"),
    [
        (EAST_SIDE, {}, None),
        (EAST_SIDE, {"highway": "footway", "bicycle": "yes"}, None),
        (WEST_SIDE, {}, "a cycleway for both directions on the other side"),
        ([(45, 0), (45, 400)], {}, "a cycleway further away"),
        ([(20, -20), (75, 100), (75, 300), (20, 420)], {}, "a cycleway that swings away from the road"),
        (EAST_SIDE, {"highway": "track"}, "a side road or track beside it"),
        (EAST_SIDE, {"highway": "construction", "construction": "cycleway"}, "works"),
    ],
)
def test_no_question_when_there_is_one_after_all(world, points, tags, why):
    route(world, [road(world)])
    cycleway(world, points, **tags)
    assert find(world) == ([], {why: 1} if why else {})


def test_one_for_the_other_direction_only_does_not_help(world):
    route(world, [road(world)])
    cycleway(world, WEST_SIDE[::-1], oneway="yes")
    assert the_one(world)["cycleways"][0]["facing"]


def test_both_sides_at_the_same_place_are_one_task(world):
    route(world, [road(world, **{"cycleway:both": "separate"})])
    world.way(EAST_SIDE, highway="path")
    r = the_one(world)
    assert [(way["towards"], way["side"], way["kind"]) for way in r["cycleways"]] == [
        (270, "left", NOTHING),
        (90, "right", PATH),
    ]
    assert r["kinds"] == [NOTHING, PATH]


def test_one_side_is_enough_when_the_road_does_not_say_which(world):
    street = road(world, bicycle="use_sidepath")
    route(world, [street])
    r = the_one(world)
    assert r["closed"] and all(way["either"] for way in r["cycleways"]) and len(r["cycleways"]) == 2
    cycleway(world, WEST_SIDE)
    assert find(world) == ([], {})


def test_the_direction_in_which_a_road_is_drawn_turns_left_and_right(world):
    north = road(world, [(0, 0), (0, 300)])
    south = road(world, [(0, 400), (0, 300)], **{"cycleway:left": "separate"})
    route(world, [north, south])
    [way] = the_one(world)["cycleways"]
    assert (way["towards"], way["side"], way["metres"]) == (90, "right", 400)


def test_two_carriageways_that_meet_are_no_row(world):
    """At a traffic island: 30 m on either side of it are not 60 m."""
    there = road(world, [(3, 0), (3, 28), (0, 40)], oneway="yes", **ON_THE_RIGHT)
    back = road(world, [(0, 40), (-3, 28), (-3, 0)], oneway="yes", **ON_THE_RIGHT)
    route(world, [there, back])
    assert find(world) == ([], {})


def test_only_the_stretch_without_it(world):
    street = road(world, [(0, 0), (0, 1500)])
    for a, b in ((0, 300), (500, 900), (915, 1200)):  # 15 m are a crossing
        cycleway(world, [(8, a), (8, b)])
    route(world, [street])
    records, dropped = find(world)
    assert not dropped
    assert [(r["id"], r["length"]) for r in records] == [
        (f"way/{street}@no_cycleway", 290),  # one step less at each end where a cycleway goes on
        (f"way/{street}@no_cycleway-2", 180),
    ]
    assert [r["cycleways"][0]["joins"] for r in records] == [1, 2]
    [first, *_, last] = records[1]["geometry"]["coordinates"]
    assert first == pytest.approx(degrees(0, 310), abs=1e-6) and last == pytest.approx(degrees(0, 490), abs=1e-6)


def test_which_roads_are_looked_at(world):
    route(world, [road(world, [(0, 0), (0, 40)])])  # too short
    road(world, [(300, 0), (300, 400)])  # not on a route
    ring = [(600, 0), (700, 0), (700, 100), (600, 0)]
    route(world, [road(world, ring, junction="roundabout", **ON_THE_RIGHT)])
    assert find(world) == ([], {})
    street = road(world, [(900, 0), (900, 400)])
    world.route([street], type="route", route="bicycle", name="Tour d'Energie")  # a race
    assert find(world) == ([], {})
    route(world, [street])
    assert find(world, known={street}) == ([], {"in another campaign": 1})


def test_inside_a_hairpin_there_is_no_room(world):
    hairpin = [(0, 0), (0, 60), (4, 60), (4, 0)]
    route(world, [road(world, hairpin)])
    [way] = the_one(world)["cycleways"]
    line = way["geometry"]["coordinates"]
    assert len(line) == 4 and line[1] == pytest.approx(degrees(*hairpin[1]), abs=1e-6)  # so it is the road itself


def test_from_the_map_to_the_task_file(world, tmp_path, monkeypatch, capsys):
    """The commands as the workflow calls them."""
    streets = [road(world, [(x, 0), (x, 400)]) for x in (0, 1000)]
    route(world, streets)
    world.node(50, 50, place="village", name="Musterdorf")
    for name, path in (("OSM", "osm"), ("WORK", "work"), ("SIGNS", "signs")):
        monkeypatch.setattr(paths, name, tmp_path / path)
    monkeypatch.setattr(paths, "BOUNDARY", world.boundary())
    regions.prepare(world.osm(), paths.OSM)
    write_signs(paths.SIGNS, [(1, "regulatory--bicycles-only--g1", "2019-05-01", *degrees(9, 30))])
    found, out = tmp_path / "found.json", tmp_path / "out"
    assert cli.main(["missing-cycleways", "--out", str(found)]) == 0
    assert cli.main(["tasks", "--findings", str(found), "--out", str(out), "--no-images"]) == 0
    made = [json.loads(line) for line in (out / "tasks_missing_cycleways.ndjson").read_text().splitlines()]
    tasks = {task["id"]: task["properties"] for task in made}
    assert [tasks[f"way/{street}@no_cycleway"]["mr:priority"] for street in streets] == ["high", "medium"]
    assert tasks[f"way/{streets[0]}@no_cycleway"]["signs"] == "237"
    assert "a blue sign beside 1 of 2 roads without their cycleway" in capsys.readouterr().out
