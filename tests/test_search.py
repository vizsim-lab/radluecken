"""The search on a small town: what is found, what it is called, and what is no finding."""

from datetime import UTC, date, datetime

import pytest
import shapely
from world import AS_OF, degrees

from radluecken import findings, gaps, oneway

TODAY = date(2026, 12, 19)


def find(world, min_rides=50):
    net = world.net()
    groups, _ = gaps.find(net, world.rides())
    return findings.from_gaps(groups, net, TODAY, min_rides)


def the_one(world):
    records, dropped = find(world)
    assert len(records) == 1, (records, dropped)
    return records[0]


def test_a_complete_street_is_no_finding(street):
    street.way([(480, 0), (520, 0)], highway="residential")
    assert find(street) == ([], {})


def test_footway_without_bicycle_tag(street):
    way = street.way([(480, 0), (500, 0), (520, 0)], highway="footway", footway="crossing")
    r = the_one(street)
    assert r["id"] == f"way/{way}@untagged"
    assert r["rides"] == 140  # both directions
    assert r["blocked_m"] == pytest.approx(40, abs=1)
    assert r["elements"][0]["tags"] == {"highway": "footway", "footway": "crossing"}
    assert r["route"]["ridden"] == pytest.approx(350, abs=60)  # 150 m more on both sides


def test_the_task_shows_the_osm_way_and_not_the_ride(street):
    street.way([(480, 0), (500, 6), (520, 0)], highway="footway")
    geometry = the_one(street)["geometry"]
    assert geometry["type"] == "LineString"
    assert geometry["coordinates"] == [pytest.approx(degrees(*p), abs=2e-7) for p in ((480, 0), (500, 6), (520, 0))]


def test_a_cycle_route_is_named(street):
    way = street.way([(480, 0), (520, 0)], highway="track", vehicle="agricultural")
    street.route([way], type="route", route="bicycle", name="Salier-Radweg")
    street.route([way], type="route", route="bicycle", ref="D8")
    street.route([way], type="route", route="hiking", name="Wanderweg")
    assert the_one(street)["routes"] == ["Salier-Radweg", "D8"]


def test_a_cycle_route_through_a_barrier_is_named(street):
    way = street.way([(480, 0), (500, 0), (520, 0)], highway="residential")
    street.node(500, 0, barrier="jersey_barrier")
    street.route([way], type="route", route="bicycle", name="Rheinradweg")
    assert the_one(street)["routes"] == ["Rheinradweg"]


def test_explicit_no_is_respected(street):
    street.way([(480, 0), (520, 0)], highway="footway", bicycle="no")
    assert find(street) == ([], {"mapped that way on purpose": 1})


@pytest.mark.parametrize(("sign", "found"), [("DE:239", 0), ("DE:239,1022-10", 1), ("none", 1)])
def test_the_sign_on_the_way_decides(street, sign, found):
    street.way([(480, 0), (520, 0)], highway="footway", traffic_sign=sign)
    assert len(find(street)[0]) == found


def test_opening_hours_for_bicycles_answer_the_question(street):
    street.way([(480, 0), (520, 0)], highway="pedestrian", **{"bicycle:conditional": "yes @ (19:00-09:00)"})
    assert find(street)[0] == []


def test_a_way_beside_it_is_enough(street):
    street.way([(480, 0), (520, 0)], highway="footway")
    street.way([(400, 0), (400, 30), (600, 30), (600, 0)], highway="cycleway")
    # The cycleway needs its junctions with the street.
    street.ways[0][1][:] = [street.node(*p) for p in ((0, 0), (400, 0), (480, 0))]
    street.ways[1][1][:] = [street.node(*p) for p in ((520, 0), (600, 0), (1000, 0))]
    assert find(street) == ([], {})


def test_barrier_on_the_way(street):
    street.way([(480, 0), (500, 0), (520, 0)], highway="residential")
    node = street.node(500, 0, barrier="jersey_barrier")
    r = the_one(street)
    assert (r["id"], r["geometry"]["type"]) == (f"node/{node}@barrier", "Point")


def test_ways_that_do_not_meet(street):
    street.way([(480, 0), (508, 0)], highway="residential")
    r = the_one(street)
    assert r["kinds"] == ["connection"]
    assert r["elements"][0]["metres"] == pytest.approx(12, abs=1)


def test_a_jump_does_not_hide_the_closed_way_behind_it(world):
    """Farm tracks have long straight segments. The jump next to the junction must not look
    cheaper than the closed track it leads to."""
    world.way([(0, 0), (400, 0)], highway="unclassified")
    track = world.way([(400, 0), (800, 0)], highway="track", vehicle="agricultural")
    world.way([(800, 0), (1200, 0)], highway="unclassified")
    world.way([(400, 0), (400, 900), (800, 900), (800, 0)], highway="unclassified")
    world.ride([(0, 0), (1200, 0)], there=80, back=60)
    r = the_one(world)
    assert (r["id"], r["kinds"]) == (f"way/{track}@access", ["access"])


def test_a_closed_way_that_is_not_connected_either(world):
    world.way([(0, 0), (400, 0)], highway="unclassified")
    track = world.way([(410, 0), (800, 0)], highway="track", vehicle="agricultural")
    world.way([(800, 0), (1200, 0)], highway="unclassified")
    world.way([(400, 0), (400, 900), (800, 900), (800, 0)], highway="unclassified")
    world.ride([(0, 0), (1200, 0)], there=80, back=60)
    r = the_one(world)
    assert (r["id"], r["kinds"]) == (f"way/{track}@access", ["access", "connection"])


def test_a_road_closed_to_bicycles_is_not_a_missing_way(street):
    street.way([(480, 0), (520, 0)], highway="trunk", motorroad="yes")
    assert find(street) == ([], {"mapped that way on purpose": 1})


def test_a_ferry_is_not_a_missing_way(world):
    world.way([(0, 0), (450, 0)], highway="residential")
    world.way([(860, 0), (1200, 0)], highway="residential")
    world.way([(450, 90), (860, 90)], route="ferry")
    world.ride([(0, 0), (1200, 0)], there=80, back=60)
    assert find(world) == ([], {"ferry": 1})


def test_nothing_on_the_map(world):
    world.way([(0, 0), (450, 0)], highway="residential")
    world.way([(560, 0), (1000, 0)], highway="residential")
    world.ride([(0, 0), (1000, 0)], there=80, back=60)
    r = the_one(world)
    assert r["kinds"] == ["missing_way"]
    assert r["id"].startswith("missing_way@")
    assert r["geometry"]["type"] == "Point"  # a line would trace the rides
    assert r["elements"] == [] == r["beside"]


@pytest.mark.parametrize(
    ("edited", "found"), [(datetime(2023, 1, 1, tzinfo=UTC), 1), (datetime(2026, 10, 1, tzinfo=UTC), 0)]
)
def test_only_an_old_closure_is_a_question(street, edited, found):
    street.way([(480, 0), (520, 0)], edited=edited, highway="construction", construction="residential")
    records, _ = find(street)
    assert [r["kinds"] for r in records] == [["closure"]] * found


def test_few_rides_are_no_finding(street):
    street.way([(480, 0), (520, 0)], highway="footway")
    assert find(street, min_rides=200) == ([], {"too few rides": 1})


# --- Oneway streets ---------------------------------------------------------


def oneways(world):
    net = world.net()
    return findings.from_oneways(oneway.find(net, world.rides()), net, TODAY)


def test_rides_against_a_oneway_street(world):
    way = world.way([(0, 0), (150, 0), (300, 0)], highway="residential", oneway="yes", name="Marktgasse")
    world.ride([(0, 0), (300, 0)], there=60, back=40)
    [r] = oneways(world)
    assert (r["id"], r["along"], r["against"], r["share"]) == (f"way/{way}@oneway", 60, 40, 0.4)
    # The route to look at is the one against the direction.
    assert r["route"]["start"] == pytest.approx(degrees(300, 0), abs=2e-6)


@pytest.mark.parametrize(("oneway_tag", "first"), [("yes", (0, 0)), ("-1", (300, 0))])
def test_the_line_runs_in_the_direction_of_the_street(world, oneway_tag, first):
    world.way([(0, 0), (300, 0)], highway="residential", oneway=oneway_tag)
    world.ride([(0, 0), (300, 0)], there=60, back=60)
    [r] = oneways(world)
    assert r["geometry"]["coordinates"][0] == pytest.approx(degrees(*first), abs=2e-6)


@pytest.mark.parametrize("oneway_tag", ["yes", "-1"])
def test_the_signs_of_a_street_hang_where_another_one_meets_it(world, oneway_tag):
    """OSM splits it at 40 and 200 m, but one drives in at 0 and out at 240 m."""
    for part in ([(0, 0), (40, 0)], [(40, 0), (120, 0), (200, 0)], [(200, 0), (240, 0), (300, 0)]):
        world.way(part if oneway_tag == "yes" else part[::-1], highway="residential", oneway=oneway_tag)
    world.way([(0, -50), (0, 0), (0, 50)], highway="residential")
    world.way([(240, 0), (240, 80)], highway="residential")
    world.way([(200, 0), (200, 20)], highway="footway")  # nobody turns in from here
    world.way([(120, 0), (120, 20)], highway="service", service="driveway")
    world.ride([(40, 0), (200, 0)], there=60, back=60)
    [r] = oneways(world)
    [[*begin, east]], [[*end, also_east]] = r["gates"]["in"], r["gates"]["out"]
    assert begin == pytest.approx(degrees(0, 0), abs=2e-6) and end == pytest.approx(degrees(240, 0), abs=2e-6)
    assert east == also_east == pytest.approx(90, abs=1)


@pytest.mark.parametrize("tags", [{"oneway__bicycle": "no"}, {"oneway__bicycle": "yes"}, {"cycleway": "opposite"}])
def test_nothing_to_ask_when_it_is_mapped(world, tags):
    world.way([(0, 0), (300, 0)], highway="residential", oneway="yes", **tags)
    world.ride([(0, 0), (300, 0)], there=60, back=40)
    assert oneways(world) == []


def test_nobody_rides_against_any_oneway_street(world):
    world.way([(0, 0), (300, 0)], highway="residential", oneway="yes")
    world.ride([(0, 0), (300, 0)], there=60)
    assert oneways(world) == []


def test_the_other_carriageway_explains_the_rides(world):
    world.way([(0, 0), (300, 0)], highway="tertiary", oneway="yes", name="Allee")
    world.way([(300, 15), (0, 15)], highway="tertiary", oneway="yes", name="Allee")
    world.ride([(0, 0), (300, 0)], there=60, back=40)
    assert oneways(world) == []


def test_two_ways_of_one_street_are_one_finding(world):
    world.way([(0, 0), (150, 0)], highway="residential", oneway="yes", name="Marktgasse")
    world.way([(150, 0), (320, 0)], highway="residential", oneway="yes", name="Marktgasse")
    world.ride([(0, 0), (320, 0)], there=60, back=40)
    [r] = oneways(world)
    assert len(r["elements"]) == 2


def test_how_many_streets_around_are_open_to_bicycles(world):
    """Only those that many rode against count, up to 4 km away."""

    def street(y, back=40, **tags):
        world.way([(0, y), (300, y)], highway="residential", oneway="yes", **tags)
        world.ride([(0, y), (300, y)], there=60, back=back)

    street(0)
    street(200, oneway__bicycle="no")
    street(400, cycleway="opposite")
    street(600, oneway__bicycle="yes")
    street(800, oneway__bicycle="no", back=5)
    street(4500, oneway__bicycle="no")
    [r] = oneways(world)
    assert r["near"] == [2, 4]


def test_only_streets_within_the_area(world):
    world.way([(0, 0), (300, 0)], highway="residential", oneway="yes")
    world.ride([(0, 0), (300, 0)], there=60, back=40)
    net = world.net()
    x, y = net.x.mean(), net.y.mean()
    assert len(oneway.find(net, world.rides(), shapely.box(x - 100, y - 100, x + 100, y + 100))) == 1
    assert oneway.find(net, world.rides(), shapely.box(x + 200, y, x + 900, y + 100)).empty


def test_the_file_says_how_old_it_is(world):
    world.way([(0, 0), (10, 0)], highway="residential")
    assert world.net().as_of == AS_OF.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_findings_are_named_after_the_nearest_place():
    x, y = findings.TO_METRES.transform(13.0, 52.0)
    places = [
        ("Westend", "suburb", 0, x + 200, y),
        ("Kleinstadt", "town", 9_000, x + 2_000, y),
        ("Großstadt", "city", 600_000, x + 9_000, y),
        ("Dorf", "village", 300, x - 50_000, y),
    ]
    near, far = {"lon": 13.0, "lat": 52.0}, {"lon": 12.3, "lat": 52.0}
    findings.name_places([near, far], places)
    assert near["place"] == "Westend, Großstadt"  # the big city reaches further than the small town
    assert far["place"] == "Dorf"


def test_the_surroundings_say_where_a_router_may_ride(street):
    street.way([(480, 0), (520, 0)], highway="footway")
    net = street.net()
    [record] = findings.from_gaps(gaps.find(net, street.rides())[0], net, TODAY)[0]
    shown = findings.window(record["geometry"], (record["lon"], record["lat"]))
    around = findings.surroundings(shown, findings.ways_of(net))
    assert around["half"] == 110
    footways = [w for w in around["ways"] if w[0] == 0]
    assert len(footways) == 1 and footways[0][1] == 0  # narrow and closed
    assert abs(abs(footways[0][4] - footways[0][2]) - 40) <= 1  # 40 m long
    assert all(w[1] == 1 for w in around["ways"] if w[0] == 1)


def test_a_motorway_below_a_finding_is_noted(street):
    street.way([(480, 0), (520, 0)], highway="track", vehicle="agricultural", bridge="yes")
    street.way([(500, -400), (500, 400)], highway="motorway")
    street.way([(530, -400), (530, 400)], highway="primary")
    net = street.net()
    [record] = findings.from_gaps(gaps.find(net, street.rides())[0], net, TODAY)[0]
    [line] = findings.motorways(record, net)  # and no more of it than needed
    south, north = sorted(line, key=lambda p: p[1])
    assert south == pytest.approx(degrees(500, -60), abs=1e-5)
    assert north == pytest.approx(degrees(500, 60), abs=1e-5)
