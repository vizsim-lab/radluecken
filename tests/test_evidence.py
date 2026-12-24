from datetime import date

import pytest
from records import cycleway, gap, road, street, stretch, track, write_signs

from radluecken import evidence

FREE = "complementary--except-bicycles--g1"
SHARED = "regulatory--shared-path-pedestrians-and-bicycles--g1"


@pytest.fixture
def signs(tmp_path):
    rows = [
        (1, FREE, "2026-06-01", 13.32505, 52.50805),  # at the oneway street
        (2, SHARED, "2026-06-01", 13.32505, 52.50805),  # there too, but says nothing about the direction
        (3, SHARED, "2026-08-01", 13.33540, 52.54103),  # 7 m from the gap
        (4, SHARED, "2026-09-01", 13.33560, 52.54103),  # the same sign again, further away
        (5, "regulatory--maximum-speed-limit-30--g1", "2026-08-01", 13.3353, 52.54103),
        (6, FREE, "2021-01-01", 13.3353, 52.54103),  # not seen for years
        (7, FREE, "2026-01-01", 13.3400, 52.54103),  # 300 m away
        (8, "regulatory--no-motor-vehicles--g1", "2022-01-01", 13.33540, 52.54103),
        (9, "regulatory--no-motor-vehicles--g1", "2026-01-01", 13.33560, 52.54103),
        (10, "regulatory--no-entry--g1", "2023-01-01", 13.3263, 52.5094),  # 40 m beyond the stretch
        (11, "regulatory--bicycles-only--g1", "2026-01-01", 13.3263, 52.5093),  # there, too
    ]
    write_signs(tmp_path, rows)
    return evidence.read_signs(tmp_path, date(2026, 12, 19))


def test_signs_near_a_finding(signs):
    records = [gap(), street()]
    assert evidence.add_signs(records, signs) == 2
    assert [(s["number"], s["id"]) for s in records[0]["signs"]] == [("240", "3")]
    assert [(s["number"], s["id"]) for s in records[1]["signs"]] == [("1022-10", "1")]


def test_signs_that_answer_the_question_either_way(signs):
    near, far = gap(), street(gates={"in": [[13.325, 52.508, 34]], "out": [[13.3262, 52.5093, 34]]})
    evidence.add_signs([near, far], signs)
    # "No motor vehicles" 7 m from the gap, not the one 20 m away; "no entry" where the street really ends.
    assert [(s["number"], s["id"]) for s in near["look_at"]] == [("260", "8")]
    assert [(s["number"], s["id"]) for s in far["look_at"]] == [("267", "10")]
    assert (far["look_at"][0]["lon"], far["look_at"][0]["lat"]) == (13.3263, 52.5094)
    assert far["cycleway_signs"] == ["237"]  # not the 240 where the street begins
    assert "cycleway_signs" not in near


def test_a_ring_of_oneway_streets_has_no_ends(signs):
    ring = street(gates={"in": [], "out": []})
    assert evidence.add_signs([ring], signs) == 1 and ring["cycleway_signs"] == []


def test_missing_sign_files_are_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        evidence.read_signs(tmp_path, date(2026, 12, 19))


CLOSED, NO_MOTOR = "regulatory--road-closed-to-vehicles--g3", "regulatory--no-motor-vehicles--g1"


def test_the_signs_of_a_farm_track(tmp_path):
    gate, inside, behind = (8.3420, 48.9903), (8.3393, 48.98965), (8.3366, 48.9889)
    rows = [
        (1, CLOSED, "2018-05-01", gate[0] + 0.0001, gate[1]),  # 7 m from the entrance; how old does not matter there
        (2, CLOSED, "2026-05-01", gate[0] + 0.0002, gate[1]),  # the same number again, further off
        (3, FREE, "2026-05-01", gate[0] + 0.0001, gate[1]),
        (4, NO_MOTOR, "2026-05-01", *inside),  # 200 m from both entrances, but right beside the way
        (5, SHARED, "2026-05-01", inside[0], inside[1] + 0.00015),  # 16 m off, about another way
        (6, "regulatory--no-entry--g1", "2026-05-01", *behind),  # says nothing here
        (7, NO_MOTOR, "2015-05-01", *behind),  # too old
    ]
    write_signs(tmp_path, rows)
    line = {"type": "LineString", "coordinates": [[9.0, 49.0], [9.01, 49.0]]}
    near, far = track(), track(geometry=line, entrances=[{"lon": 9.0, "lat": 49.0, "into": 90, "from": []}])
    signs = evidence.read_signs(tmp_path, date(2026, 12, 21), evidence.ON_ROUTES_WITHIN_YEARS)
    assert evidence.add_signs_to_tracks([near, far], signs) == 1
    assert [(s["number"], s["id"], s["entrance"]) for s in near["signs"]] == [("1022-10", "3", 0), ("260", "4", None)]
    assert [(s["number"], s["id"], s["entrance"]) for s in near["look_at"]] == [("250", "1", 0)]
    assert far["signs"] == far["look_at"] == []


def test_the_signs_of_the_cycleways_beside_a_road(tmp_path):
    ONLY, ON_FOOT = "regulatory--bicycles-only--g1", "regulatory--pedestrians-only--g1"
    rows = [
        (1, SHARED, "2019-05-01", 8.0001, 52.001),
        (2, ONLY, "2026-05-01", 8.0002, 52.004),  # 7 m from the first one, and newer
        (3, ONLY, "2026-06-01", 8.0003, 52.002),  # 14 m, that is another way
        (4, ON_FOOT, "2026-06-01", 8.0001, 52.003),  # beside a blue sign it does not count
        (5, SHARED, "2015-05-01", 7.9999, 52.001),  # too old
        (6, ON_FOOT, "2026-06-01", 9.0001, 52.003),
        (7, FREE, "2026-06-01", 9.0001, 52.003),  # belongs to some side street
    ]
    write_signs(tmp_path, rows)

    def at(lon):
        line = {"type": "LineString", "coordinates": [[lon, 52.0], [lon, 52.0046]]}
        return {"towards": 0, "elements": [cycleway()], "geometry": line}

    two, on_foot, none = road(cycleways=[at(8.0001), at(7.9999)]), road(cycleways=[at(9.0001)]), road(cycleways=[at(7)])
    signs = evidence.read_signs(tmp_path, date(2026, 12, 21), evidence.ON_ROUTES_WITHIN_YEARS)
    assert evidence.add_signs_to_cycleways([two, on_foot, none], signs) == 1
    assert [(s["number"], s["id"], s["cycleway"], s["metres"]) for s in two["signs"]] == [
        ("237", "2", 0, 7),
        ("240", "1", 0, 0),
    ]
    assert two["look_at"] == [] and on_foot["signs"] == [] and none["signs"] == none["look_at"] == []
    assert [(s["number"], s["id"]) for s in on_foot["look_at"]] == [("239", "6")]
    # Where the cycleway is missing on the map, "except bicycles" says what the footway there is.
    missing = stretch(cycleways=[at(9.0001)])
    assert evidence.add_signs_to_cycleways([missing], signs) == 0
    assert [s["number"] for s in missing["look_at"]] == ["1022-10", "239"]


def test_coverage_of_a_farm_track(tmp_path):
    file = tmp_path / "coverage.csv"
    file.write_text("osm_id,mapillary_coverage\n7,regular\n592722236,pano\n1,pano\n")
    [e] = track()["elements"]
    whole, part, none = track(), track(elements=[e | {"metres": 100.0}, e | {"id": 7, "metres": 300.0}]), track()
    none["entrances"] = [door | {"from": [5]} for door in none["entrances"]]
    assert evidence.add_coverage([whole, part, none], file) == 2
    assert (whole["covered"], part["covered"], none["covered"]) == (0, 0.75, 0) and not part["pano"]
    # The entrance from a road with images comes first, and the maps open there.
    assert [door["covered"] for door in whole["entrances"]] == ["pano", None]
    assert (whole["lon"], whole["lat"]) == (8.3366, 48.9889)
