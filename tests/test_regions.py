import json
import shutil
from types import SimpleNamespace

import numpy as np
import pytest
from world import World

from radluecken import cli, findings, network, paths, regions, search
from radluecken.rides import RideFile

needs_osmium = pytest.mark.skipif(not shutil.which("osmium"), reason="needs osmium-tool")


def rides(n, west=6.0, south=47.5, east=14.5, north=54.5, visits=30, seed=1):
    r = np.random.default_rng(seed)
    return SimpleNamespace(
        lon=r.uniform(west, east, n).astype(np.float32),
        lat=r.uniform(south, north, n).astype(np.float32),
        visits=np.full(n, visits, np.int32),
    )


def test_every_ride_is_in_exactly_one_box():
    crowd = rides(20_000, 13.2, 52.4, 13.6, 52.6, seed=2)
    everywhere = rides(3_000)
    r = SimpleNamespace(
        **{k: np.concatenate([getattr(everywhere, k), getattr(crowd, k)]) for k in ("lon", "lat", "visits")}
    )
    boxes = regions.boxes(r, most=5_000)
    assert sum(b.size for b in boxes) == 23_000
    assert max(b.size for b in boxes) <= 5_000  # the crowded one was cut
    assert len({b.key for b in boxes}) == len(boxes)
    for lon, lat in zip(r.lon[:200].tolist(), r.lat[:200].tolist()):
        assert sum(b.holds(lon, lat) for b in boxes) == 1


def test_boxes_without_enough_riders_are_left_out():
    assert regions.boxes(rides(500, visits=24)) == []


def test_parts_are_all_boxes_once_with_about_the_same_work():
    boxes = regions.boxes(rides(30_000), most=2_000)
    parts = [regions.part(boxes, f"{i}/4") for i in range(1, 5)]
    assert [b for p in parts for b in p] == boxes
    sizes = [sum(b.size for b in p) for p in parts]
    assert max(sizes) < 1.5 * min(sizes)
    with pytest.raises(ValueError):
        regions.part(boxes, "5/4")


def test_the_same_finding_from_two_boxes_is_one():
    a = {"id": "way/1@untagged", "rides": 80, "lon": 13.0, "lat": 52.0}
    near, far = a | {"rides": 70, "lon": 13.0005}, a | {"rides": 60, "lon": 13.1}
    assert [(r["id"], r["rides"]) for r in findings.merge([near, far, a])] == [
        ("way/1@untagged", 80),
        ("way/1@untagged-2", 60),
    ]


@needs_osmium
def test_true_ids_come_back_after_renumbering(street, tmp_path):
    way = street.way([(480, 0), (520, 0)], highway="footway")
    node = street.node(240, 0, barrier="gate")
    osm = regions.prepare(street.osm(), tmp_path / "osm")
    [box] = regions.boxes(RideFile(street.rides_file()))
    [file] = regions.cut(osm, [box], tmp_path / "work")
    net = network.read_pbf(file, osm.ids)
    assert way in net.way_id.tolist()
    assert [net.node_id[k] for k in net.node_tags] == [node]
    assert osm.as_of.isoformat() == "2026-12-19"
    before = osm.file.stat().st_mtime_ns
    regions.prepare(street.osm(), tmp_path / "osm")  # the same file again: nothing to do
    assert osm.file.stat().st_mtime_ns == before


@needs_osmium
def test_from_map_and_rides_to_the_task_file(tmp_path, monkeypatch):
    """The commands as a user calls them, with the real Valhalla."""
    town = World(tmp_path)
    town.way([(0, 0), (480, 0)], highway="residential", name="Hauptstraße")
    town.way([(520, 0), (1000, 0)], highway="residential", name="Hauptstraße")
    town.way([(480, 0), (480, 800), (520, 800), (520, 0)], highway="residential", name="Umweg")
    footway = town.way([(480, 0), (520, 0)], highway="footway")
    town.ride([(0, 0), (1000, 0)], there=80, back=60)
    # A street people can push through: our search sees a gap, and so does Valhalla.
    town.way([(0, 0), (0, -400), (300, -400)], highway="residential", name="Querstraße")
    against = town.way([(300, -400), (600, -400)], highway="residential", oneway="yes", name="Marktgasse")
    town.way([(600, -400), (1000, -400), (1000, 0)], highway="residential", name="Querstraße")
    town.ride([(300, -400), (600, -400)], there=50, back=45)
    town.node(200, 900, place="town", name="Musterstadt", population="12.000")
    town.route([footway], type="route", route="bicycle", name="Musterradweg")

    monkeypatch.setattr(paths, "MOVEBIS", town.rides_file())
    monkeypatch.setattr(paths, "DATA", tmp_path / "data")
    monkeypatch.setattr(paths, "WORK", tmp_path / "work")
    monkeypatch.setattr(paths, "SIGNS", tmp_path / "signs")
    boxes, out = tmp_path / "boxes", tmp_path / "out"
    run = ["run", "--pbf", str(town.osm()), "--boundary", str(town.boundary()), "--out", str(boxes)]
    assert cli.main(run) == 0
    records, about = search.collect(boxes)
    assert {r["id"] for r in records} == {f"way/{footway}@untagged", f"way/{against}@oneway"}
    assert all(r["route"]["now"] > 1.25 * r["route"]["ridden"] + 100 for r in records)
    assert {r["place"] for r in records} == {"Musterstadt"}
    assert [r["routes"] for r in records if r["campaign"] == "gaps"] == [["Musterradweg"]]
    assert not (tmp_path / "work").exists()

    written = {f: f.stat().st_mtime_ns for f in boxes.iterdir()}
    assert cli.main(run) == 0  # nothing left to do
    assert {f: f.stat().st_mtime_ns for f in boxes.iterdir()} == written

    assert cli.main(["tasks", "--boxes", str(boxes), "--out", str(out), "--no-images"]) == 0
    [task] = [json.loads(line) for line in (out / "tasks_gaps.ndjson").read_text(encoding="utf-8").splitlines()]
    assert task["id"] == f"way/{footway}@untagged"
    assert task["properties"]["rides"] == 140


def test_a_box_that_fails_does_not_stop_the_others(capsys):
    class Future:
        def __init__(self, value):
            self.value = value

        def result(self):
            if isinstance(self.value, Exception):
                raise self.value
            return self.value

    bad, good = Future(ValueError("broken")), Future("b: 1 gaps")
    running = {bad: SimpleNamespace(key="a"), good: SimpleNamespace(key="b")}
    assert search._report(running, [bad, good]) == 1
    assert running == {}
    assert "a: FAILED\nb: 1 gaps" in capsys.readouterr().out
