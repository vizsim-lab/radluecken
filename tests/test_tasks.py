import json

import pytest
from records import gap, street

from radluecken import classify, instructions, tasks
from radluecken.campaigns import CAMPAIGNS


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
    assert "→ `oneway:bicycle=no`" in text
    assert "`oneway:bicycle=yes` ist dann nicht nötig" in text and "statt zu raten" in text


def test_most_rides_against_the_direction_question_the_direction():
    assert "ob die Einbahnrichtung in OSM stimmt" in instructions.text(street(along=5, against=95, share=0.95))
    assert "ob die Einbahnrichtung in OSM stimmt" not in instructions.text(street())


def test_where_a_way_is_missing_the_text_names_what_is_there():
    beside = [gap()["elements"][0] | {"kind": "beside", "id": 77, "tags": {"highway": "track"}}]
    text = instructions.text(gap(kinds=["missing_way"], elements=[], beside=beside))
    assert (
        "**In OSM liegt dort nur:**\n\n- [**Weg 77**](https://www.openstreetmap.org/way/77): `highway=track`\n" in text
    )


def test_a_sign_on_the_way_that_contradicts_the_tags_is_named():
    e = gap()["elements"][0] | {
        "kind": "access",
        "tags": {"highway": "track", "vehicle": "agricultural", "traffic_sign": "DE:260,1026-36"},
    }
    assert "laut `traffic_sign` für Räder frei" in instructions.text(gap(kinds=["access"], elements=[e]))


def test_a_cycle_route_is_the_best_clue():
    record = gap(rides=60, blocked_m=250, pushing=600, routes=["Salier-Radweg", "D8"])
    assert "Hier verläuft die Radroute „Salier-Radweg“ und „D8“.** Das spricht dafür" in instructions.text(record)
    assert tasks.priority(record) == "high"
    assert tasks.feature(record)["properties"]["cycle_route"] == "Salier-Radweg; D8"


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


def seen(number, where, sign=None, **more):
    return {"id": number, "date": "2026-09-12", "sign": sign, "where": where} | more


def test_hard_line_breaks_survive():
    """Two spaces at the end of a line; without them the note runs on from the link."""
    lines = instructions.text(gap(images=[seen("123", "spot")])).splitlines()
    for link in ("Mapillary-Bild anzeigen", "TILDA ansehen", "Fahrrad-Route auf openstreetmap.org"):
        i = next(i for i, line in enumerate(lines) if link in line)
        assert lines[i].endswith("  ") and lines[i + 1].startswith("(")


def test_image_and_signs():
    with_image = gap(
        images=[seen("3201522749994681", "spot", "240")],
        signs=[{"number": "240", "metres": 8, "last_seen": "2026-09-12", "id": "1"}],
    )
    text = instructions.text(with_image)
    assert "pKey=3201522749994681" in text
    assert "(Hier wurde das Zeichen 240 erkannt. Aufgenommen am **12.09.2026**.)" in text
    assert "Mapillary-Karte öffnen" in instructions.text(gap())  # without a token: the map


def test_without_an_image_a_task_is_for_people_who_know_the_place():
    assert "Nur mit Ortskenntnis" in instructions.text(gap(images=[]))
    assert tasks.priority(gap(images=[])) == "low"
    assert "Nur mit Ortskenntnis" not in instructions.text(gap())  # nobody asked for an image


def test_the_images_of_a_oneway_street_say_which_end_they_show():
    record = street(images=[seen("1", "out", "267"), seen("2", "in")])
    text = instructions.text(record)
    assert "[**Mapillary-Bild vom Ende der Straße**](https://www.mapillary.com/app/?pKey=1&" in text
    assert (
        "„Verbot der Einfahrt“ (267) erkannt. Hängt „Radverkehr frei“ darunter? Aufgenommen am **12.09.2026**" in text
    )
    assert "[**Mapillary-Bild vom Anfang der Straße**](https://www.mapillary.com/app/?pKey=2&" in text
    assert tasks.feature(record)["properties"]["image_id"] == "1"


def test_what_hangs_at_its_ends_decides_about_a_oneway_street():
    bare, plate = seen("1", "out", "267", below=False), seen("1", "out", "267", below=True)
    of_the_other_end = seen("2", "in", "220-20", below=False)
    route = {"routes": ["D8"]}
    assert tasks.priority(street(images=[plate, of_the_other_end])) == "high"
    assert tasks.priority(street(images=[of_the_other_end], **route)) == "low"
    assert tasks.priority(street(images=[seen("1", "out")])) == "medium"
    assert tasks.priority(street(images=[seen("1", "out")], **route)) == "high"
    assert tasks.priority(street(images=[seen("1", "street")])) == "low"
    close_by = {"signs": [{"number": "1022-10", "metres": 5, "last_seen": "2026-01-01", "id": "1"}]}
    assert tasks.priority(street(images=[seen("1", "out")], **close_by)) == "high"
    assert tasks.priority(street(images=[bare], **close_by)) == "medium"

    assert tasks.answered(street(images=[bare])) and tasks.answered(street(images=[bare, of_the_other_end]))
    assert not tasks.answered(street(images=[plate]))
    assert not tasks.answered(street(images=[bare, seen("2", "in", "220-20", below=True)]))
    assert not tasks.answered(street(images=[of_the_other_end]))  # there the plate is missing now and then
    assert not tasks.answered(street(images=[bare | {"date": "2023-12-18"}]))  # may have been opened since
    assert not tasks.answered(street(images=[bare], **close_by))
    cycleway = street(images=[bare], cycleway_signs=["241"])
    assert not tasks.answered(cycleway) and tasks.priority(cycleway) == "medium"
    assert "ein Radweg-Schild (241). Führt ein Radweg gegen die Einbahnrichtung" in instructions.text(cycleway)
    assert not tasks.answered(street(images=[])) and not tasks.answered(street())
    assert not tasks.answered(gap(images=[seen("1", "spot", "239")]))


def test_the_text_says_whether_a_plate_was_seen():
    text = instructions.text(
        street(images=[seen("1", "out", "267", below=True), seen("2", "in", "220-20", below=False)])
    )
    assert "(Hier wurde „Verbot der Einfahrt“ (267) erkannt und darunter noch ein Schild. Ist es" in text
    assert "(Hier wurde das Einbahnstraßen-Schild (220) erkannt, ohne Schild darunter." in text


def test_each_campaign_has_its_own_hashtag():
    comments = [c.changeset_comment for c in CAMPAIGNS.values()]
    assert all(c.hashtag in c.changeset_comment and "#maproulette" in c.changeset_comment for c in CAMPAIGNS.values())
    assert len({c.hashtag for c in CAMPAIGNS.values()}) == len(comments) == 2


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
        (street(routes=["D8"]), "high"),
        (street(images=[]), "low"),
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
