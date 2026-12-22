import json

import pytest
from records import gap, street

from radluecken import classify, instructions, tasks


def test_text_says_what_is_wrong_and_where():
    text = instructions.text(gap())
    assert "**696 Radfahrten**" in text
    assert "**3,2 km statt 470 m**" in text
    assert (
        "[**Weg 1229552100**](https://www.openstreetmap.org/way/1229552100): `highway=footway` `footway=crossing`"
        in text
    )
    assert "Radfurt" in text  # the crossing gets a hint of its own
    assert "Stand der OSM-Daten: 19.12.2026" in text
    assert "engine=fossgis_valhalla_bicycle&route=52.54100%2C13.33300%3B52.54200%2C13.33700" in text


def test_text_of_a_oneway_street():
    text = instructions.text(street())
    assert "**38 von 100 Radfahrten (38 %)**" in text
    assert "`oneway:bicycle=no`" in text and "`oneway:bicycle=yes`" in text


def test_no_route_at_all():
    assert "**keine Route**" in instructions.text(gap(route=gap()["route"] | {"now": None}))


def test_every_kind_has_a_text():
    kinds = {
        classify.UNTAGGED,
        classify.ACCESS,
        classify.BLOCKED,
        classify.UNCONNECTED,
        classify.SIDEPATH,
        classify.OUTDATED,
        classify.MISSING,
        classify.DIRECTION,
    }
    assert set(instructions.TITLE) == set(instructions.CHECK) == set(instructions.LINKS) == kinds


def test_an_element_with_two_problems_is_listed_once():
    e = gap()["elements"][0]
    text = instructions.text(
        gap(kinds=["untagged", "connection"], elements=[e, e | {"kind": "connection", "metres": 3.7, "node": 77}])
    )
    assert text.count("[**Weg 1229552100**]") == 1
    assert "kein Anschluss an [Knoten 77](https://www.openstreetmap.org/node/77), 4 m daneben" in text
    assert "**Außerdem:** Zwei Wege treffen sich hier" in text


def test_hard_line_breaks_survive():
    """Two spaces at the end of a line; without them the note runs on from the link."""
    lines = instructions.text(gap(image={"id": "123", "date": "2026-09-12", "sign": None})).splitlines()
    for link in ("Mapillary-Bild anzeigen", "TILDA ansehen", "Fahrrad-Route auf openstreetmap.org"):
        i = next(i for i, line in enumerate(lines) if link in line)
        assert lines[i].endswith("  ") and lines[i + 1].startswith("(")


def test_image_and_signs():
    with_image = gap(
        image={"id": "3201522749994681", "date": "2026-09-12", "sign": "240"},
        signs=[{"number": "240", "metres": 8, "last_seen": "2026-09-12", "id": "1"}],
    )
    text = instructions.text(with_image)
    assert "pKey=3201522749994681" in text and "Zeichen 240 erkannt wurde: **12.09.2026**" in text
    assert "Mapillary-Karte öffnen" in instructions.text(gap())  # without a token: the map


@pytest.mark.parametrize(
    ("record", "priority"),
    [
        (gap(), "high"),  # many riders, one metre in the way
        (gap(rides=60, blocked_m=250, pushing=600), "low"),
        (
            gap(
                rides=60,
                blocked_m=250,
                signs=[{"number": "1022-10", "metres": 5, "last_seen": "2026-01-01", "id": "1"}],
            ),
            "high",
        ),
        (street(), "medium"),
        (street(against=45), "high"),
        (street(against=22, share=0.26), "low"),
    ],
)
def test_priority(record, priority):
    assert tasks.priority(record) == priority


def test_features_follow_the_rules_of_api_v3(tmp_path):
    features = [tasks.feature(r) for r in (gap(), street(), gap(id="missing_way@52.5393,13.3597", elements=[]))]
    assert tasks.check(features) == []
    tasks.write(features, tmp_path / "tasks.ndjson")
    lines = (tmp_path / "tasks.ndjson").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["type"] for line in lines] == ["Feature"] * 3  # no FeatureCollection
    assert tasks.read(tmp_path / "tasks.ndjson") == features


@pytest.mark.parametrize(
    "change",
    [
        {"id": "w123"},
        {"id": ""},
        {"id": 7},
        {"name": "x"},
        {"geometry": {"type": "Point", "coordinates": []}},
        {"properties": {"mr:priority": "hoch"}},
        {"properties": {"mr:priority": "low", "mr:status": 1}},
        {"properties": {"mr:priority": "low", "maproulette": 1}},
        {"properties": {"mr:priority": "low", "a": "x" * 70_000}},
    ],
)
def test_check_finds_what_the_server_would_refuse(change):
    assert len(tasks.check([tasks.feature(gap()) | change])) == 1


def test_check_finds_an_id_twice():
    f = tasks.feature(gap())
    assert "twice" in tasks.check([f, f])[0]
