import json

import pytest
from records import beside, cycleway, gap, road, street, stretch, track

from radluecken import classify, cli, instructions, tasks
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
    text = instructions.text(gap(images=[]))
    assert text.startswith("### 🚫 Kein Mapillary-Bild\n\n**Nur mit Ortskenntnis lösbar.** Kennst du die Stelle nicht")
    assert "**Mapillary-Karte öffnen**" in text and "(Vielleicht gibt es inzwischen ein Bild.)" in text
    assert tasks.priority(gap(images=[])) == "low"
    assert instructions.text(gap()).startswith("### 🚧 Aufgabe")  # nobody asked for an image


@pytest.mark.parametrize(
    ("record", "place"),
    [
        (gap, {"where": "spot"}),
        (street, {"where": "out"}),
        (track, {"where": "entrance", "entrance": 0}),
        (road, {"where": "cycleway", "cycleway": 0}),
        (stretch, {"where": "cycleway", "cycleway": 0}),
    ],
)
def test_every_text_begins_with_whether_there_is_an_image(record, place):
    with_sign, without = seen("7", sign="240", **place), seen("8", **place)
    first = instructions.text(record(images=[with_sign, without])).splitlines()[0]
    assert first.startswith("📷 **Mapillary-Bild vorhanden, mit erkanntem Schild:** [**Bild vom 12.09.2026**](https://")
    assert "?pKey=7&focus=photo&trafficSign[]=" in first
    first = instructions.text(record(images=[without])).splitlines()[0]
    assert first.startswith("📷 **Mapillary-Bild vorhanden, aber ohne erkanntes Schild:** [**Bild vom 12.09.2026**](")
    nothing = instructions.text(record(images=[]))
    assert nothing.startswith("### 🚫 Kein Mapillary-Bild\n\n") and nothing.count("### 🚧 Aufgabe") == 1


def test_where_a_sign_does_not_matter_or_is_known_the_first_line_says_so():
    barrier = instructions.text(gap(kinds=["barrier"], images=[seen("7", "spot")]))
    assert barrier.startswith("📷 **Mapillary-Bild vorhanden:** [**Bild vom 12.09.2026**]")
    assert "Vielleicht zeigt das Luftbild" in instructions.text(gap(kinds=["missing_way"], images=[]))[:120]
    e = track()["elements"][0]
    signed = track(images=[], elements=[e | {"tags": e["tags"] | {"traffic_sign": "DE:260"}}])
    assert "**Lösbar ist die Aufgabe trotzdem:** Das Schild steht schon in OSM." in instructions.text(signed)[:140]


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
    plate_there = seen("2", "in", "220-20", below=True)
    close_by = {"signs": [{"number": "1022-10", "metres": 5, "last_seen": "2026-01-01", "id": "1"}]}
    unlikely = {"near": [0, 20]}  # does not matter where a sign speaks for it
    for record, first in (
        (street(images=[plate, of_the_other_end], **unlikely), "high"),
        (street(images=[bare, plate_there], **unlikely), "high"),
        (street(images=[seen("1", "out")], **close_by, **unlikely), "high"),
        (street(images=[bare], **close_by, **unlikely), "medium"),  # the plate may be about another street
    ):
        assert tasks.no_task(record) is None and tasks.priority(record) == first
    closed = "“no entry” without a plate for bicycles"
    assert tasks.no_task(street(images=[bare])) == tasks.no_task(street(images=[bare, of_the_other_end])) == closed
    assert tasks.no_task(street(images=[bare | {"date": "2020-12-18"}])) is None  # may have been opened since
    assert tasks.no_task(street(images=[of_the_other_end])) is None  # there the plate is missing now and then
    assert tasks.no_task(gap(images=[seen("1", "spot", "239")])) is None


def test_what_the_signs_say_about_a_oneway_street():
    bare, plate = seen("1", "out", "267", below=False), seen("2", "in", "220-20", below=True)
    close_by = {"signs": [{"number": "1022-10", "metres": 5, "last_seen": "2026-01-01", "id": "1"}]}
    assert tasks.signs_say(street(images=[bare, plate])) is True
    assert tasks.signs_say(street(images=[], **close_by)) is True
    assert tasks.signs_say(street(images=[bare])) is False
    assert tasks.signs_say(street(images=[bare], **close_by)) is None  # one of them may be about another street
    assert tasks.signs_say(street(images=[seen("1", "out")])) is None and tasks.signs_say(street()) is None


def test_a_run_checks_whether_the_clues_still_tell_open_streets(tmp_path, capsys):
    bare, plate = seen("1", "out", "267", below=False), seen("1", "out", "267", below=True)
    kinds = [([plate], [18, 20]), ([bare], [18, 20]), ([bare], [0, 20]), ([seen("1", "out")], [0, 20])]
    records = [street(id=f"way/{n}@oneway", images=im, near=near, signs=[]) for n, (im, near) in enumerate(kinds)]
    findings, out = tmp_path / "findings.json", tmp_path / "out"
    findings.write_text(json.dumps({"stats": {}, "records": records}), encoding="utf-8")
    assert cli.main(["tasks", "--findings", str(findings), "--out", str(out), "--no-images"]) == 0
    said = capsys.readouterr().out
    assert "1 tasks (1 oneway; priority 1 high" in said
    assert "0: 0 of 1, 1: 0 of 0, 2: 0 of 0, 3+: 1 of 2" in said
    written = json.loads((out / "findings.json").read_text(encoding="utf-8"))
    assert [r["open"] for r in written["records"]] == [True, False, False, None]
    assert written["no_task"] == {"oneways": {"“no entry” without a plate for bicycles": 2, "nothing speaks for it": 1}}


@pytest.mark.parametrize(
    ("near", "tags", "routes", "clues"),
    [
        ([0, 0], {}, [], 1),  # nothing known around it: as in the middle of Germany
        ([2, 20], {}, [], 0),
        ([2, 20], {}, ["D8"], 1),
        ([10, 20], {}, [], 2),
        ([16, 20], {}, ["D8"], 4),
        ([16, 20], {"maxspeed": "50"}, [], 2),
        ([5, 15], {"highway": "tertiary"}, [], 0),
        ([2, 20], {"maxspeed": "DE:urban"}, [], 0),
    ],
)
def test_without_a_sign_it_depends_on_the_streets_around(near, tags, routes, clues):
    [e] = street()["elements"]
    record = street(near=near, routes=routes, elements=[e | {"tags": e["tags"] | tags}], images=[seen("1", "out")])
    assert tasks.clues(record) == clues
    assert tasks.no_task(record) == (None if clues else "nothing speaks for it")
    assert tasks.priority(record) == ("medium" if clues > 1 else "low")
    assert tasks.priority(record | {"images": []}) == "low"  # only for people who know the place


def test_the_rides_say_nothing_about_a_street_that_is_oneway_for_some_time():
    [e] = street()["elements"]
    works = street(elements=[e | {"tags": e["tags"] | {"note": "Einbahnstraße bis Juni 2025"}}])
    assert tasks.no_task(works) == "oneway for some time only, as a note says"
    assert tasks.no_task(works | {"images": [seen("1", "out", "267", below=True)]}) is None
    other = street(elements=[e | {"tags": e["tags"] | {"note": "Ergänzungsstraße mit besonderer Bedeutung"}}])
    assert tasks.no_task(other) is None


def test_the_text_says_whether_a_plate_was_seen():
    text = instructions.text(
        street(images=[seen("1", "out", "267", below=True), seen("2", "in", "220-20", below=False)])
    )
    assert "(Hier wurde „Verbot der Einfahrt“ (267) erkannt und darunter noch ein Schild. Ist es" in text
    assert "(Hier wurde das Einbahnstraßen-Schild (220) erkannt, ohne Zusatzschild für Räder." in text


def at_track(number, entrance=0, **more):
    return {"number": number, "metres": 5, "last_seen": "2026-05-01", "id": number, "entrance": entrance} | more


def test_text_of_a_farm_track():
    text = instructions.text(track(covered=1.0, pano=True))
    assert "Die Radroute [**„Rheinradweg“**](https://www.openstreetmap.org/relation/33) führt hier **520 m**" in text
    assert "(260) → `motor_vehicle=agricultural` statt `vehicle=agricultural`" in text
    assert "nur `traffic_sign=DE:250,1026-36` ergänzen.\n" in text and "Zu Fuß" not in text
    assert "Radfahrten" not in text and "MOVEBIS" not in text  # no rides are behind this one
    assert "Mapillary-Bilder in 360°" in text and "engine=fossgis_valhalla_bicycle" in text


def test_access_also_closes_a_farm_track_to_people_on_foot():
    [e] = track()["elements"]
    forest = track(elements=[e | {"tags": {"highway": "track", "access": "forestry"}}], route=None)
    text = instructions.text(forest)
    assert "`motor_vehicle=forestry` statt `access=forestry`" in text and "DE:250,1026-37" in text
    assert "250, ersetze auch `access=forestry` durch `vehicle=forestry`: Zu Fuß darf man durch." in text
    assert "fossgis_valhalla_bicycle" not in text  # a ring has no ends


@pytest.mark.parametrize(
    ("relations", "words"),
    [
        ([[1, None]], "[**Eine Radroute**](https://www.openstreetmap.org/relation/1) führt hier"),
        ([[1, "A"], [2, None], [3, "B"]], "Die Radrouten [**„A“**]"),
        ([[1, "A"], [2, "B"], [3, "C"], [4, "D"]], "/relation/3) und eine weitere führen hier"),
        ([[1, "A"], [2, "B"], [3, "C"], [4, "D"], [5, "E"]], "/relation/3) und 2 weitere führen hier"),
    ],
)
def test_the_routes_of_a_farm_track_are_named(relations, words):
    assert words in instructions.text(track(relations=relations))


def test_the_images_of_a_farm_track_say_what_they_show():
    images = [seen("1", "entrance", "250", entrance=0), seen("2", "way", "260"), seen("3", "entrance", entrance=1)]
    record = track(images=images, look_at=[at_track("250")], signs=[at_track("260", None), at_track("1022-10")])
    text = instructions.text(record)
    assert "[**Mapillary-Bild von der Einfahrt im Osten**](https://www.mapillary.com/app/?pKey=1&" in text
    assert "(250) erkannt. Hängt „Radverkehr frei“ darunter? Aufgenommen am **12.09.2026**" in text
    assert "[**Mapillary-Bild vom Schild am Weg**](https://www.mapillary.com/app/?pKey=2&" in text
    assert "Einfahrt im Südwesten" in text and "Steht dort ein Schild?" in text
    # Only what no image shows is named once more.
    [also] = [line for line in text.splitlines() if "Außerdem hat Mapillary hier erkannt" in line]
    assert "1022-10" in also and "DE:250" not in also and "DE:260" not in also


def test_the_sign_decides_about_a_farm_track():
    [e] = track()["elements"]
    signed = track(elements=[e | {"tags": e["tags"] | {"traffic_sign": "DE:260,1026-36"}}])
    opens, closes = track(signs=[at_track("260")], look_at=[]), track(signs=[], look_at=[at_track("250")])
    assert [tasks.priority(r) for r in (signed, opens, closes)] == ["high", "high", "medium"]
    assert not any(map(tasks.no_task, (signed, opens, closes)))
    assert tasks.no_task(track(signs=[], look_at=[], images=[seen("1", "entrance", entrance=0)])) == "no sign known"
    assert "Das Schild steht schon in OSM und lässt Fahrräder durch." in instructions.text(signed)
    assert "laut `traffic_sign` für Räder frei" in instructions.text(signed)


def test_the_task_of_a_farm_track():
    record = track(signs=[at_track("260")], look_at=[at_track("250"), at_track("250", 1)], covered=0.4, pano=False)
    task = tasks.feature(record)
    assert tasks.check([task]) == []
    p = task["properties"]
    assert (p["signs"], p["covered"], p["length_m"], p["cycle_route"]) == ("260,250", "regular", 515, "Rheinradweg")
    assert "rides" not in p


def blue(number="240", where=0):
    seen_there = {"last_seen": "2026-05-01", "id": "9", "lon": 8.0, "lat": 52.0, "metres": 1}
    return {"number": number, "cycleway": where} | seen_there


def test_text_of_a_route_beside_its_cycleway():
    text = instructions.text(road())
    assert (
        "Die Radroute [**„Weserradweg“**](https://www.openstreetmap.org/relation/33) führt hier **510 m** auf" in text
    )
    assert "der Straße **„Weststraße“**. Die ist in OSM für Fahrräder gesperrt: `bicycle=use_sidepath`" in text
    assert "führt durch, in beiden Richtungen derselbe. Stimmt das, gehört auch die Route dorthin.\n" in text
    out, into = text.split("**Das gehört hinein:**")
    assert "- [**Weg 123**](https://www.openstreetmap.org/way/123) „Weststraße“: `highway=secondary`" in out
    assert "- [**Weg 456**](https://www.openstreetmap.org/way/456): `highway=path` `bicycle=designated`\n" in into
    assert "Hänge die Route auf den Radweg um. `bicycle=use_sidepath` bleibt an der Straße." in into
    assert "→ Dann muss man den Radweg nicht benutzen. Setze an der Straße `bicycle=optional_sidepath`" in into
    assert "route?id=33&map=16/52.00230/8.00000" in text and "analyzeRelation?relationId=33" in text
    for word in ("Rolle `", "Radrouten um", "Schau auch weiter", "Radfahrten", "fossgis", "schon in OSM", "None"):
        assert word not in text


def test_a_cycleway_for_each_direction_has_a_role():
    [way] = road()["cycleways"]
    up = way | {"towards": 10, "elements": [cycleway(1, "forward", longer=True), cycleway(2, "forward", on=[33])]}
    down = way | {"towards": 190, "elements": [cycleway(3, "backward", tags={"highway": "cycleway", "oneway": "no"})]}
    images = [seen("1", "cycleway", "241", cycleway=1)]
    text = instructions.text(road(cycleways=[up, down], goes_on=[10, 190], images=images))
    assert "Für jede Richtung ist daneben ein eigener Radweg eingetragen, und beide führen durch." in text
    north, south = text.split("**Das gehört hinein, Richtung Norden:**")[1].split("hinein, Richtung Süden:**")
    assert "/way/1) mit Rolle `forward`: `highway=path` `bicycle=designated` – reicht weiter als die Straße\n" in north
    assert "/way/2) mit Rolle `forward`: `highway=path` `bicycle=designated` – schon in der Route\n" in north
    assert "/way/3) mit Rolle `backward`: `highway=cycleway` `oneway=no`\n" in south
    assert "Die Rolle `forward` heißt: in Zeichenrichtung des Wegs." in text
    assert "**Schau auch weiter im Norden und im Süden:**" in text
    assert "[**Mapillary-Bild vom Schild am Radweg Richtung Süden**](https://www.mapillary.com/app/?pKey=1&" in text
    one = instructions.text(road(cycleways=[up]))
    assert "Die Route führt hier nur Richtung Norden." in one and "**Das gehört hinein, Richtung Norden:**" in one


def test_all_routes_on_the_road_are_named():
    relations = [
        {"id": 1, "name": "Weserradweg", "towards": None, "moved": False},
        {"id": 2, "name": None, "towards": 180, "moved": False},
        {"id": 3, "name": "Dorfrunde", "towards": None, "moved": True},
    ]
    [way] = road()["cycleways"]
    ways = [way | {"elements": [cycleway(7, on=[3]), cycleway(8, on=[1, 2, 3], longer=True)]}]
    [e] = road()["elements"]
    text = instructions.text(road(relations=relations, cycleways=ways, elements=[e, e | {"id": 9, "name": "Am Markt"}]))
    assert "**3 Radrouten** führen hier **510 m** auf den Straßen **„Weststraße“** und **„Am Markt“**. Die sind" in text
    assert "gehören auch die Routen dorthin" in text and "Bitte hänge alle 3 Radrouten um" in text
    assert "- [**Relation 2, ohne Namen**](https://www.openstreetmap.org/relation/2) – nur Richtung Süden\n" in text
    assert "/relation/3) – liegt schon auf dem Radweg, nur die Straße muss heraus\n" in text
    assert "`bicycle=designated` – schon in einer der Routen\n" in text
    assert "`bicycle=designated` – schon in der Route, reicht weiter als die Straße\n" in text
    assert "beide Radrouten um" in instructions.text(road(relations=relations[:2]))
    assert "[**Eine Radroute**](https://www.openstreetmap.org/relation/2) führt hier" in instructions.text(
        road(relations=relations[1:2])
    )


def test_another_route_on_the_cycleway_is_named():
    others = [{"id": 5, "name": None}, {"id": 6, "name": "Radnetz"}]
    text = instructions.text(road(others=others))
    assert "Die Radroute [**„Radnetz“**](https://www.openstreetmap.org/relation/6) liegt hier schon auf dem" in text
    assert "Eine andere Radroute liegt hier schon auf dem Radweg." in instructions.text(road(others=others[:1]))


def test_sometimes_only_the_road_has_to_go_out():
    [relation] = road()["relations"]
    text = instructions.text(road(relations=[relation | {"moved": True}]))
    assert "Auf dem Radweg liegt die Route schon, nur die Straße ist noch nicht heraus." in text
    assert "**Auf diesem Radweg liegt sie schon:**" in text and "Nimm die Straße aus der Route." in text
    assert "hinein" not in text and "umhängst" not in text and "hängst du" not in text


def test_a_road_closed_in_one_direction_names_that_tag():
    [e] = road()["elements"]
    one = road(elements=[e | {"tags": {"highway": "secondary", "bicycle:forward": "use_sidepath"}}])
    assert "gesperrt: `bicycle:forward=use_sidepath` heißt" in instructions.text(one)


def test_the_images_of_a_cycleway_say_what_they_show():
    signs = [blue("240"), blue("241"), blue("240")]
    text = instructions.text(road(images=[seen("1", "cycleway", "240", cycleway=0)], signs=signs))
    assert "(Hier wurde das blaue Schild „Gemeinsamer Geh- und Radweg“ (240) erkannt. Aufgenommen am **12.09" in text
    [also] = [line for line in text.splitlines() if "Außerdem hat Mapillary hier erkannt" in line]
    assert "DE:241" in also and "DE:240" not in also
    text = instructions.text(road(images=[seen("2", "road")], look_at=[blue("239")], signs=[]))
    assert "(Blick auf die Straße. Hängt am Radweg daneben ein blaues Schild? Aufgenommen am" in text
    assert "- 🛑 Mapillary hat hier erkannt: [**239**]" in text
    nothing = instructions.text(road(images=[], signs=[]))
    assert "Nur mit Ortskenntnis" in nothing[:80] and "Mapillary-Karte öffnen" in nothing


def test_the_blue_sign_decides_which_route_comes_first():
    [way] = road()["cycleways"]
    tags = {"highway": "path", "bicycle": "designated", "traffic_sign": "DE:240"}
    signed = road(cycleways=[way | {"elements": [cycleway(tags=tags)]}], signs=[], images=[])
    detected, unknown = road(signs=[blue()]), road(signs=[], images=[seen("1", "road")])
    unseen, two = road(signs=[], images=[]), road(signs=[blue()], cycleways=[way, way])
    order = [tasks.priority(r) for r in (signed, detected, unknown, unseen, two)]
    assert order == ["high", "high", "medium", "low", "low"]
    text = instructions.text(signed)
    assert "Das blaue Schild steht schon in OSM.\n" in text and "Nur mit Ortskenntnis" not in text
    assert "Das Schild steht schon in OSM." in instructions.text(signed | {"images": []})[:140]


def test_the_task_of_a_route_beside_its_cycleway():
    record = road(signs=[blue("240"), blue("237"), blue("240")])
    task = tasks.feature(record)
    assert tasks.check([task]) == [] and task["id"] == "way/123@on_road"
    p = task["properties"]
    assert (p["signs"], p["cycleways"], p["length_m"], p["cycle_route"]) == ("240,237", "one", 512, "Weserradweg")
    [way] = record["cycleways"]
    kinds = [tasks.feature(road(cycleways=ways, signs=[])) for ways in ([way, way], [way | {"towards": 90}])]
    assert [k["properties"]["cycleways"] for k in kinds] == ["two", "one way"]
    assert "signs" not in kinds[0]["properties"]


def test_text_of_a_missing_cycleway():
    text = instructions.text(stretch())
    assert "### 🚧 Aufgabe: Fehlt hier der Radweg?" in text
    assert "[**„Weserradweg“**](https://www.openstreetmap.org/relation/33) führt hier an der Straße **„West" in text
    assert "auf der Ostseite als eigener Weg eingetragen. Dort ist aber auf **260 m** keiner.\n" in text
    assert "/way/123) „Weststraße“: `highway=secondary` `cycleway:right=separate`\n" in text
    assert "→ Zeichne ihn als eigenen Weg ein" in text and "an der Straße `no` statt `separate`" in text
    for word in ("bicycle=*", "Radverkehr frei", "geht es mit einem Radweg", "use_sidepath", "both", "fossgis", "None"):
        assert word not in text


def test_text_of_a_footway_that_may_be_the_cycleway():
    [way] = stretch()["cycleways"]
    text = instructions.text(stretch(cycleways=[way | beside() | {"joins": 2, "facing": True}]))
    assert "### 🚧 Aufgabe: Ist der Weg neben der Straße ein Radweg?" in text
    assert "Dort liegt aber auf **260 m** nur ein Weg, an dem `bicycle=*` fehlt. An beiden Enden geht es mit" in text
    assert "Auf der anderen Seite gibt es einen Radweg, aber nur für die Gegenrichtung." in text
    beside_it = text.split("**Und so der Weg daneben:**\n\n")[1]
    assert beside_it.startswith("- [**Weg 789**](https://www.openstreetmap.org/way/789): `highway=path`\n")
    assert "→ Setze am Weg `bicycle=designated`" in text and "Zeichne ihn" not in text


def test_text_of_a_footway_that_may_be_closed_by_mistake():
    [way] = stretch()["cycleways"]
    closed = way | beside(bicycle="no", traffic_sign="DE:240") | {"kind": "footway_closed_to_bicycles"}
    record = stretch(cycleways=[closed], closed=True)
    text = instructions.text(record)
    assert "### 🚧 Aufgabe: Ist der Weg neben der Straße ein Radweg?" in text
    assert "liegt aber auf **260 m** nur ein Gehweg, der in OSM für Fahrräder gesperrt ist. " in text
    assert "`highway=path` `bicycle=no` `traffic_sign=DE:240`\n" in text and "kommt hier also nicht durch" in text
    assert "→ Setze am Weg `bicycle=designated`" in text and "`bicycle=*` fehlt" not in text
    assert tasks.feature(record)["properties"]["beside"] == "closed footway"


def test_text_of_a_road_that_does_not_say_on_which_side():
    [way] = stretch()["cycleways"]
    [e] = stretch()["elements"]
    ways = [way | {"either": True}, way | {"either": True, "towards": 270, "side": "left"}]
    only = [e | {"tags": {"highway": "secondary", "bicycle": "use_sidepath"}}]
    text = instructions.text(stretch(cycleways=ways, elements=only, closed=True))
    assert "Laut OSM muss man den Radweg daneben benutzen (`bicycle=use_sidepath`). Daneben ist auf **260 m**" in text
    assert "ein Fahrrad-Router kommt hier also nicht durch.\n" in text and "fossgis_valhalla_bicycle" in text
    assert "`bicycle=use_sidepath` an der Straße entfernen" in text and "separate`" not in text
    known = instructions.text(stretch(cycleways=[ways[0], ways[1] | beside()]))
    assert "aber die Seite steht nicht dabei. Auf der Westseite liegt auf **260 m** nur ein Weg" in known
    assert "Zeichne ihn" not in known


def test_text_of_both_sides():
    [way] = stretch()["cycleways"]
    [e] = stretch()["elements"]
    tags = {"highway": "secondary", "cycleway:both": "separate", "bicycle": "use_sidepath"}
    ways = [way, way | beside() | {"towards": None, "side": "left", "metres": 90}]
    text = instructions.text(stretch(cycleways=ways, elements=[e | {"tags": tags}]))
    assert "\n- auf der Ostseite ist auf **260 m** keiner\n- links (in Zeichenrichtung der Straße) liegt auf" in text
    assert "**Und der Weg, der dort schon eingetragen ist?**" in text
    assert "trage beide einzeln ein: `cycleway:left=*`" in text and "Sonst entferne es." in text


def test_the_images_where_a_cycleway_is_missing():
    signs = [blue("240"), blue("237")]
    text = instructions.text(stretch(images=[seen("1", "cycleway", "240", cycleway=0)], signs=signs))
    assert "[**Mapillary-Bild vom Schild auf der Ostseite**](https://www.mapillary.com/app/?pKey=1&" in text
    assert "(240) erkannt. Steht „Ende“ darunter, hört er dort auf. Aufgenommen am" in text and "DE:237)" in text
    text = instructions.text(stretch(images=[seen("2", "road")]))
    assert "(Blick auf die Straße. Liegt daneben ein Radweg? Aufgenommen am" in text
    assert "Kein Mapillary-Bild\n\nOb dort ein Radweg liegt" in instructions.text(stretch(images=[]))


def test_a_missing_cycleway_that_is_most_likely_there_comes_first():
    [way] = stretch()["cycleways"]
    some = [
        stretch(signs=[blue()]),
        stretch(cycleways=[way | beside(traffic_sign="DE:240")]),
        stretch(cycleways=[way | {"joins": 2}], images=[]),
        stretch(closed=True, images=[]),
        stretch(images=[seen("1", "road")]),
        stretch(images=[]),
    ]
    assert [tasks.priority(r) for r in some] == ["high"] * 4 + ["medium", "low"]
    task = tasks.feature(some[1])
    assert tasks.check([task]) == [] and task["properties"]["beside"] == "path"
    assert tasks.feature(some[0])["properties"]["beside"] == "nothing"


def test_each_campaign_has_its_own_hashtag():
    comments = [c.changeset_comment for c in CAMPAIGNS.values()]
    assert all(c.hashtag in c.changeset_comment and "#maproulette" in c.changeset_comment for c in CAMPAIGNS.values())
    assert len({c.hashtag for c in CAMPAIGNS.values()}) == len(comments) == 5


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
        (street(), "low"),
        (street(routes=["D8"]), "medium"),
        (street(routes=["D8"], images=[]), "low"),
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
