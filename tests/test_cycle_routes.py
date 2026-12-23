"""Farm tracks on cycle routes: which become a record, and where one gets onto them."""

import json
import shutil

import pytest
from records import write_signs
from world import ORIGIN, World, degrees

from radluecken import cli, cycle_routes, findings, paths, regions

pytestmark = pytest.mark.skipif(not shutil.which("osmium"), reason="needs osmium-tool")


@pytest.fixture
def village(world):
    """Two streets that lead north, 400 m apart. Between them the tests put a track."""
    world.streets = [
        world.way([(x, -200), (x, 0), (x, 200)], highway="unclassified", name=name)
        for x, name in ((0, "Weststraße"), (400, "Oststraße"))
    ]
    return world


def track(world, points, **tags):
    return world.way(points, **({"highway": "track", "vehicle": "agricultural"} | tags))


def route(world, ways, **tags):
    world.route(ways, **({"type": "route", "route": "bicycle", "name": "Rheinradweg"} | tags))


def find(world, known=frozenset()):
    osm = regions.prepare(world.osm(), world.folder / "osm")
    area = regions.boundary(world.boundary(), inside_m=0)
    return cycle_routes.farm_tracks(osm, world.folder / "work", area, known)


def the_one(world):
    [record], dropped = find(world)
    assert not dropped
    return record


def doors(record):
    """Entrances as (metres east, north, degrees into the way)."""
    found = []
    for d in record["entrances"]:
        x, y = findings.TO_METRES.transform(d["lon"], d["lat"])
        found.append((round(x - ORIGIN[0]), round(y - ORIGIN[1]), d["into"]))
    return sorted(found)


def test_a_closed_track_between_two_streets(village):
    way = track(village, [(0, 0), (200, 0), (400, 0)], name="Feldweg")
    route(village, [*village.streets, way])
    route(village, [way], name="Dorfrunde", network="lcn")
    route(village, [way], name="EuroVelo 15", network="icn")
    r = the_one(village)
    assert r["id"] == f"way/{way}@access" and r["length"] == 400
    assert r["routes"] == ["EuroVelo 15", "Dorfrunde", "Rheinradweg"]  # the long one first
    assert r["elements"][0]["tags"] == {"highway": "track", "vehicle": "agricultural"}
    # The signs stand 10 m behind the middle of the street, and one looks at them on the way in.
    assert doors(r) == [(10, 0, 90), (390, 0, 270)]
    assert [d["from"] for d in r["entrances"]] == [[village.streets[0]], [village.streets[1]]]
    ends = [pytest.approx(degrees(x, 0), abs=2e-7) for x in (0, 400)]
    assert sorted([r["route"]["start"], r["route"]["end"]]) == ends


@pytest.mark.parametrize(
    ("tags", "why"),
    [
        ({"bicycle": "yes"}, None),
        ({"vehicle": "private"}, None),  # closed, but a different question
        ({"traffic_sign": "DE:250,1026-36"}, "a sign in OSM says so"),
        ({"note": "Verbotsschild widerspricht der Radroute"}, "a note explains it"),
    ],
)
def test_what_is_no_question(village, tags, why):
    route(village, [track(village, [(0, 0), (400, 0)], **tags)])
    assert find(village) == ([], {why: 1} if why else {})


def test_a_sign_that_lets_bicycles_in_is_one(village):
    route(village, [track(village, [(0, 0), (400, 0)], traffic_sign="DE:260,1026-36")])
    assert the_one(village)["elements"][0]["tags"]["traffic_sign"] == "DE:260,1026-36"


def test_only_signed_routes_count(village):
    way = track(village, [(0, 0), (400, 0)])
    route(village, [way], route="hiking")
    route(village, [way], state="proposed")
    assert find(village) == ([], {})


def test_what_another_campaign_asks_about_is_left_out(village):
    way = track(village, [(0, 0), (400, 0)])
    route(village, [way])
    assert find(village, known={way}) == ([], {"in another campaign": 1})


def test_ways_in_a_row_are_one_spot_with_a_street_across(village):
    west, east = track(village, [(0, 0), (100, 0)]), track(village, [(100, 0), (300, 0), (400, 0)])
    route(village, [west, east])
    village.way([(300, 0), (300, 150)], highway="track")  # another track, no sign is needed there
    village.way([(100, -100), (100, 0), (100, 100)], highway="residential")
    r = the_one(village)
    assert r["id"] == f"way/{east}@access" and [e["id"] for e in r["elements"]] == [east, west]
    # Where the street crosses, one gets in on both sides.
    assert doors(r) == [(10, 0, 90), (90, 0, 270), (110, 0, 90), (390, 0, 270)]


def test_no_entrance_where_only_closed_tracks_lead_on(village):
    way = track(village, [(0, 0), (300, 0)])
    track(village, [(300, 0), (400, 0)])  # closed as well, but the route is not on it
    route(village, [way])
    assert doors(the_one(village)) == [(10, 0, 90)]


def test_a_ring_and_a_very_short_way(village):
    ring = track(village, [(0, 100), (100, 100), (100, 200), (0, 100)])
    short = track(village, [(400, 0), (390, 0)])
    village.way([(390, 0), (300, 0)], highway="track")
    route(village, [ring, short])
    records, _ = find(village)
    by_id = {r["id"]: r for r in records}
    assert by_id[f"way/{ring}@access"]["route"] is None and by_id[f"way/{ring}@access"]["entrances"]
    assert doors(by_id[f"way/{short}@access"]) == [(395, 0, 90), (395, 0, 270)]  # half way, from both ends


def sketch(village, **sign):
    [record], _ = find(village)
    record |= sign
    cycle_routes.add_surroundings([record], regions.Osm(village.folder / "osm"), village.folder / "sketch")
    return record["around"]


def test_the_sketch_shows_the_ways_around_a_track(village):
    route(village, [track(village, [(0, 0), (300, 0)])])
    village.way([(-400, 380), (400, 380)], highway="primary")  # north of what the sketch shows
    around = sketch(village)
    assert around["at"] == pytest.approx(degrees(150, 0), abs=1e-5)  # the middle of the track, so all of it fits in
    assert around["half"] == pytest.approx(200, abs=2)
    way, west, east = sorted(around["ways"], key=lambda way: (way[0], way[2]))
    assert way[:2] == [0, 0] and west[:2] == east[:2] == [1, 1]  # a path that is closed, two open streets
    # In metres from the middle. This far east the grid leans by 3 degrees.
    assert way[2:] == pytest.approx([-150, 0, 150, 0], abs=12)
    assert west[2::2] == pytest.approx([-150] * 3, abs=12) and east[2::2] == pytest.approx([250] * 3, abs=12)


def test_a_track_too_long_for_the_sketch_is_shown_where_the_sign_hangs(village):
    route(village, [track(village, [(0, 0), (3000, 0)])])
    there = dict(zip(("lon", "lat"), degrees(2990, 5)))
    assert sketch(village)["at"] == pytest.approx(degrees(10, 0), abs=1e-5)  # nothing known: the first entrance
    around = sketch(village, look_at=[there])
    assert (around["at"], around["half"]) == (pytest.approx(degrees(2990, 5), abs=1e-6), 400)


TRACKS = {-500: {"traffic_sign": "DE:260,1026-36"}, 0: {}, 500: {}}


def test_from_the_map_to_the_task_file(tmp_path, monkeypatch, capsys):
    """The commands as the workflow calls them. Only where a sign is known there is a task."""
    village = World(tmp_path)
    village.way([(0, -500), (0, 0), (0, 500)], highway="unclassified")
    signed, seen, unknown = (track(village, [(0, y), (400, y)], **tags) for y, tags in TRACKS.items())
    route(village, [signed, seen, unknown])
    village.node(50, 50, place="village", name="Musterdorf")
    for name, path in (("OSM", "osm"), ("WORK", "work"), ("SIGNS", "signs"), ("COVERAGE", "coverage.csv")):
        monkeypatch.setattr(paths, name, tmp_path / path)
    monkeypatch.setattr(paths, "BOUNDARY", village.boundary())
    regions.prepare(village.osm(), paths.OSM)
    paths.COVERAGE.write_text(f"osm_id,mapillary_coverage\n{seen},pano\n{unknown},regular\n")
    write_signs(paths.SIGNS, [(1, "regulatory--road-closed-to-vehicles--g3", "2019-05-01", *degrees(12, 3))])
    found, out = tmp_path / "found.json", tmp_path / "out"
    assert cli.main(["farm-tracks", "--out", str(found)]) == 0
    assert {r["place"] for r in json.loads(found.read_text())["records"]} == {"Musterdorf"}
    assert cli.main(["tasks", "--findings", str(found), "--out", str(out), "--no-images"]) == 0
    made = [json.loads(line) for line in (out / "tasks_farm_tracks.ndjson").read_text().splitlines()]
    tasks = {task["id"]: task["properties"] for task in made}
    assert set(tasks) == {f"way/{signed}@access", f"way/{seen}@access"}
    assert tasks[f"way/{signed}@access"]["mr:priority"] == "high" and "signs" not in tasks[f"way/{signed}@access"]
    assert tasks[f"way/{seen}@access"]["mr:priority"] == "medium"
    assert (tasks[f"way/{seen}@access"]["signs"], tasks[f"way/{seen}@access"]["covered"]) == ("250", "pano")
    assert "no task for 1 more: no sign known" in capsys.readouterr().out
    kept = json.loads((out / "findings.json").read_text())["records"]
    assert {r["id"] for r in kept if r.get("around")} == set(tasks)  # for the website, only of what is a task
