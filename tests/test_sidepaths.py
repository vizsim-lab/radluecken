"""Cycle routes on a road beside its cycleway: which become a record, and what has to go into the route."""

import json
import shutil

import pytest
from records import write_signs
from world import degrees

from radluecken import cli, paths, regions, sidepaths

pytestmark = pytest.mark.skipif(not shutil.which("osmium"), reason="needs osmium-tool")

SHARED = {"highway": "path", "bicycle": "designated", "foot": "designated"}
NORTH, SOUTH = [(0, 0), (0, 400)], [(0, 400), (0, 0)]


def road(world, points=NORTH, **tags):
    return world.way(points, **({"highway": "secondary", "bicycle": "use_sidepath", "name": "Weststraße"} | tags))


def cycleway(world, points, **tags):
    return world.way(points, **(SHARED | tags))


def route(world, ways, **tags):
    world.route(ways, **({"type": "route", "route": "bicycle", "network": "rcn", "name": "Weserradweg"} | tags))


def find(world, known=frozenset()):
    osm = regions.prepare(world.osm(), world.folder / "osm")
    area = regions.boundary(world.boundary(), inside_m=0)
    return sidepaths.search(osm, world.folder / "work", area, known)


def the_one(world):
    [record], dropped = find(world)
    assert not dropped
    return record


def goes_in(record):
    """direction -> what goes into the route, as (way, role)."""
    return {way["towards"]: [(e["id"], e["role"]) for e in way["elements"]] for way in record["cycleways"]}


def test_one_cycleway_for_both_directions(world):
    street = road(world, [(0, 0), (0, 200), (0, 400)])
    beside = cycleway(world, [(10, -5), (10, 405)], traffic_sign="DE:240")
    world.way([(0, 200), (100, 200)], highway="residential")
    route(world, [street])
    route(world, [street], name="EuroVelo 3", network="icn")
    r = the_one(world)
    assert r["id"] == f"way/{street}@on_road" and r["length"] == 400
    assert goes_in(r) == {None: [(beside, None)]}  # no role, it is good for both
    assert r["cycleways"][0]["elements"][0]["tags"]["traffic_sign"] == "DE:240" and sidepaths.signed(r)
    assert [e["id"] for e in r["elements"]] == [street]
    assert [(x["name"], x["towards"], x["moved"]) for x in r["relations"]] == [
        ("EuroVelo 3", None, False),  # the long one first
        ("Weserradweg", None, False),
    ]
    assert r["routes"] == ["EuroVelo 3", "Weserradweg"] and r["goes_on"] == []


def test_a_cycleway_on_each_side(world):
    street = road(world)
    up = cycleway(world, [(10, 0), (10, 400)], oneway="yes")
    down = cycleway(world, [(-10, 0), (-10, 400)])  # open both ways, but drawn against the traffic
    route(world, [street])
    assert goes_in(the_one(world)) == {0: [(up, "forward")], 180: [(down, "backward")]}


def test_the_right_hand_side_comes_first_unless_it_is_none(world):
    street = road(world)
    right, left = cycleway(world, [(10, 0), (10, 400)]), cycleway(world, [(-10, 0), (-10, 400)])
    route(world, [street])
    assert goes_in(the_one(world)) == {0: [(right, "forward")], 180: [(left, "backward")]}
    world.ways[1][3].update(highway="footway", bicycle="yes")  # a pavement where one may ride is no cycleway
    assert goes_in(the_one(world)) == {None: [(left, None)]}


@pytest.mark.parametrize(
    "beside",
    [
        [],
        [([(10, 0), (10, 150)], {}), ([(10, 250), (10, 400)], {})],  # a gap in the middle
        [([(10, 0), (10, 400)], {"oneway": "yes"})],  # nothing for the way back
        [([(60, 0), (60, 400)], {})],  # too far away
        [([(10, 0), (10, 400)], {"bicycle": "yes"})],  # not made for bicycles
        [([(10, 0), (10, 400)], {"highway": "construction"})],
    ],
)
def test_no_cycleway_from_end_to_end(world, beside):
    route(world, [road(world)])
    for points, tags in beside:
        cycleway(world, points, **tags)
    assert find(world) == ([], {"no cycleway from end to end": 1})


def test_a_way_across_a_side_street_is_part_of_it(world):
    route(world, [road(world)])
    south, across, north = (
        cycleway(world, [(10, 0), (10, 190)]),
        world.way([(10, 190), (10, 210)], highway="footway", footway="crossing", bicycle="yes"),
        cycleway(world, [(10, 210), (10, 700)]),
    )
    r = the_one(world)
    assert goes_in(r) == {None: [(south, None), (across, None), (north, None)]}
    assert [e["longer"] for e in r["cycleways"][0]["elements"]] == [False, False, True]


def test_a_oneway_piece_at_the_end_keeps_its_role(world):
    route(world, [road(world)])
    both = cycleway(world, [(10, 10), (10, 370)])
    up = cycleway(world, [(10, 370), (10, 400)], oneway="yes")
    down = cycleway(world, [(-10, 400), (10, 370)], oneway="yes")
    assert goes_in(the_one(world)) == {None: [(both, None), (down, "forward"), (up, "forward")]}


@pytest.mark.parametrize(
    ("role", "into"), [("forward", {0: "forward"}), ("backward", {180: "backward"}), ("", {None: None})]
)
def test_only_the_direction_the_route_takes(world, role, into):
    street, beside = road(world), cycleway(world, [(10, 0), (10, 400)])
    route(world, [(street, role)])
    assert goes_in(the_one(world)) == {towards: [(beside, role)] for towards, role in into.items()}


def test_a_route_that_takes_one_direction_while_another_takes_both(world):
    street = road(world)
    cycleway(world, [(10, 0), (10, 400)])
    route(world, [street])
    route(world, [(street, "backward")], name="Einwegtour")
    assert {x["name"]: x["towards"] for x in the_one(world)["relations"]} == {"Einwegtour": 180, "Weserradweg": None}


@pytest.mark.parametrize(
    ("tags", "role", "found"),
    [
        ({"bicycle": "optional_sidepath"}, "", False),
        ({"bicycle": None}, "", False),
        ({"bicycle": None, "bicycle:forward": "use_sidepath"}, "", False),  # may ride on the road southwards
        ({"bicycle": None, "bicycle:forward": "use_sidepath"}, "forward", True),
        ({"bicycle": None, "bicycle:forward": "use_sidepath"}, "backward", False),
    ],
)
def test_the_road_has_to_be_closed_where_the_route_goes(world, tags, role, found):
    tags = {k: v for k, v in ({"highway": "secondary", "bicycle": "use_sidepath"} | tags).items() if v}
    street = world.way(NORTH, **tags)
    cycleway(world, [(10, 0), (10, 400)])
    route(world, [(street, role)])
    assert bool(find(world)[0]) is found


def test_races_are_no_signed_routes(world):
    street = road(world)
    cycleway(world, [(10, 0), (10, 400)])
    world.route([street], type="route", route="bicycle", name="Tour d'Energie")
    assert find(world) == ([], {})
    world.route([street], type="route", route="bicycle")  # a piece of the Radverkehrsnetz NRW
    assert [x["name"] for x in the_one(world)["relations"]] == [None]


def test_only_the_road_has_to_go_out(world):
    street, beside = road(world), cycleway(world, [(10, 0), (10, 400)])
    route(world, [street, beside])
    route(world, [street], name="Dorfrunde", network="lcn")
    r = the_one(world)
    assert {x["name"]: x["moved"] for x in r["relations"]} == {"Weserradweg": True, "Dorfrunde": False}
    [weser] = [x["id"] for x in r["relations"] if x["moved"]]
    assert r["cycleways"][0]["elements"][0]["on"] == [weser]


def test_other_routes_on_the_cycleway_are_a_hint(world):
    street, beside = road(world), cycleway(world, [(10, 0), (10, 400)])
    crossing = world.way([(0, 200), (10, 200), (100, 200)], highway="residential")
    route(world, [street])
    route(world, [beside], name="Radnetz", network="lcn")
    route(world, [crossing], name="Querweg", network="lcn")
    r = the_one(world)
    assert [x["name"] for x in r["others"]] == ["Radnetz"] and r["routes"] == ["Weserradweg"]
    assert not r["relations"][0]["moved"] and r["cycleways"][0]["elements"][0]["on"] == []


def test_a_road_ends_where_its_routes_change(world):
    first, second, third = (road(world, [(0, y), (0, y + 300)]) for y in (0, 300, 600))
    cycleway(world, [(10, 0), (10, 900)])
    route(world, [first, second, third])
    route(world, [third], name="Dorfrunde")
    records, dropped = find(world)
    assert sorted(sorted(e["id"] for e in r["elements"]) for r in records) == [[first, second], [third]]
    assert not dropped


def test_short_roads_rings_and_what_another_campaign_asks_about(world):
    ring = [(0, 0), (100, 0), (100, 100), (0, 0)]
    route(world, [road(world, [(500, 0), (500, 90)]), road(world, ring)])
    cycleway(world, [(510, 0), (510, 90)])
    assert find(world) == ([], {"ring": 1, "short": 1})
    street = road(world, [(900, 0), (900, 400)])
    cycleway(world, [(910, 0), (910, 400)])
    route(world, [street])
    assert find(world, known={street}) == ([], {"ring": 1, "short": 1, "in another campaign": 1})


@pytest.mark.parametrize(
    ("beyond", "beside", "goes_on"),
    [
        ({}, [(10, 0), (10, 900)], [0]),  # the cycleway goes on, only the tag of the road is missing
        ({}, [(10, 0), (10, 400)], []),
        ({"bicycle": "use_sidepath"}, [(10, 0), (10, 900)], []),  # then that is a part of it
        ({"highway": "track"}, [(10, 0), (10, 900)], []),
    ],
)
def test_the_route_goes_on_beside_a_cycleway(world, beyond, beside, goes_on):
    street = road(world)
    on = world.way([(0, 400), (0, 800)], **({"highway": "secondary"} | beyond))
    cycleway(world, beside)
    route(world, [street, on])
    assert the_one(world)["goes_on"] == goes_on


def test_from_the_map_to_the_task_file(world, tmp_path, monkeypatch, capsys):
    """The commands as the workflow calls them."""
    streets = [road(world, [(x, 0), (x, 400)]) for x in (0, 1000)]
    for x in (0, 1000):
        cycleway(world, [(x + 10, 0), (x + 10, 400)])
    route(world, streets)
    world.node(50, 50, place="village", name="Musterdorf")
    for name, path in (("OSM", "osm"), ("WORK", "work"), ("SIGNS", "signs")):
        monkeypatch.setattr(paths, name, tmp_path / path)
    monkeypatch.setattr(paths, "BOUNDARY", world.boundary())
    regions.prepare(world.osm(), paths.OSM)
    write_signs(paths.SIGNS, [(1, "regulatory--bicycles-only--g1", "2019-05-01", *degrees(12, 30))])
    found, out = tmp_path / "found.json", tmp_path / "out"
    assert cli.main(["sidepaths", "--out", str(found)]) == 0
    assert {r["place"] for r in json.loads(found.read_text())["records"]} == {"Musterdorf"}
    assert cli.main(["tasks", "--findings", str(found), "--out", str(out), "--no-images"]) == 0
    made = [json.loads(line) for line in (out / "tasks_sidepaths.ndjson").read_text().splitlines()]
    tasks = {task["id"]: task["properties"] for task in made}
    assert [tasks[f"way/{street}@on_road"]["mr:priority"] for street in streets] == ["high", "medium"]
    assert tasks[f"way/{streets[0]}@on_road"]["signs"] == "237" and "signs" not in tasks[f"way/{streets[1]}@on_road"]
    assert "a blue sign at the cycleways beside 1 of 2 roads" in capsys.readouterr().out
    assert all(r["around"]["ways"] for r in json.loads((out / "findings.json").read_text())["records"])
