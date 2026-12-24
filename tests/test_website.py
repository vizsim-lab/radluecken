import json
import re
import shutil
import subprocess
from datetime import date

import pytest
from records import gap, road, street, stretch, track

from radluecken import cli, paths, website
from radluecken.campaigns import CAMPAIGNS

AROUND = {"around": {"half": 110, "ways": [[1, 1, 0, 0, 10, 10]]}}
RECORDS = [gap(**AROUND, place="Wedding, Berlin"), street(**AROUND)]
SEEN = {"look_at": [{"number": "250", "metres": 6, "last_seen": "2025-02-23", "entrance": 0}]}
ON_ROUTES = [track(**AROUND, **SEEN), road(**AROUND), stretch(**AROUND)]
ANSWERS = {
    "gaps": {"public": True, "tasks": {"way/1229552100@untagged": {"task": 7, "state": "not_an_issue"}}},
    "oneways": {"public": True, "tasks": {"way/4381562@oneway": {"task": 8, "state": "open"}}},
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_every_spot_links_to_its_task(tmp_path):
    website.build(RECORDS, tmp_path / "site", ANSWERS, date(2026, 12, 22))
    data = read(tmp_path / "site" / "spots.json")
    assert (data["osm"], data["asked"]) == ("2026-12-19", "2026-12-22")
    first, second = ({"id": CAMPAIGNS[c].challenge, "public": True} for c in ("gaps", "oneways"))
    assert data["challenges"] == [first, second, None, None, None]
    by_id = {s["id"]: s for s in data["spots"]}
    first, second = by_id["way/1229552100@untagged"], by_id["way/4381562@oneway"]
    assert (first["task"], first["state"], first["campaign"], first["place"]) == (
        7,
        "not_an_issue",
        0,
        "Wedding, Berlin",
    )
    assert (second["task"], second["state"], second["campaign"], second["name"]) == (8, "open", 1, "Steinplatz")
    details = {d["id"]: d for d in read(tmp_path / "site" / "spots" / "13_52.json")}
    assert set(details) == set(by_id)
    assert details["way/4381562@oneway"]["text"].startswith("### ")
    assert len(read(tmp_path / "site" / "germany.json")[0]) > 100


def test_a_spot_that_is_not_on_maproulette_is_left_out(tmp_path):
    answers = ANSWERS | {"gaps": {"public": True, "tasks": {}}}
    spots = website.build(RECORDS + ON_ROUTES, tmp_path / "site", answers, None)
    assert [s["id"] for s in spots] == ["way/4381562@oneway"]
    with pytest.raises(ValueError, match="no spots"):
        website.build(RECORDS, tmp_path / "site", {}, None)


def test_what_the_page_needs_of_a_spot_on_a_cycle_route(tmp_path):
    spots = website.build([*RECORDS, *ON_ROUTES, track(id="way/1@access", **AROUND)], tmp_path / "site")
    assert len(spots) == 5  # without the track where no sign is known: that is no task either
    by_kind = {s["kind"]: s for s in spots}
    assert by_kind["untagged"]["rides"] and by_kind["farm_track"]["rides"] is None
    assert (by_kind["farm_track"]["length"], by_kind["farm_track"]["route"]) == (515, "Rheinradweg")
    assert [by_kind[k]["campaign"] for k in ("farm_track", "on_road", "no_cycleway")] == [2, 3, 4]
    details = {d["id"]: d for f in (tmp_path / "site" / "spots").iterdir() for d in read(f)}
    doors, beside, missing = (details[r["id"]] for r in ON_ROUTES)
    assert doors["entrances"] == [[8.342, 48.9903], [8.3366, 48.9889]]
    assert [len(d["beside"]) for d in (beside, missing)] == [1, 1]
    # Only of a gap or a oneway street the page says that a router was asked between two points.
    assert sum("route" in d for d in details.values()) == 2


def test_a_challenge_that_is_not_public_yet_is_a_preview(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "OUT", tmp_path)
    monkeypatch.setattr(paths, "ROUTES", tmp_path / "cycle_routes")
    files = {"findings.json": RECORDS} | {f"cycle_routes/{r['campaign']}/findings.json": [r] for r in ON_ROUTES}
    for name, records in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(json.dumps({"records": records}), encoding="utf-8")
    answers = {
        CAMPAIGNS[r["campaign"]].challenge: {
            "public": r["campaign"] != "sidepaths",
            "tasks": {r["id"]: {"task": 9, "state": "open"}},
        }
        for r in RECORDS + ON_ROUTES
    }
    answers[CAMPAIGNS["farm_tracks"].challenge] = None  # deleted on MapRoulette
    monkeypatch.setattr(website, "ask_maproulette", answers.get)
    assert cli.main(["website", "--out", str(tmp_path / "site")]) == 0
    said = capsys.readouterr().out
    assert "farm_tracks: no challenge" in said and "sidepaths: not public yet" in said and "4 of 5 spots" in said
    data = read(tmp_path / "site" / "spots.json")
    assert [c and c["public"] for c in data["challenges"]] == [True, True, None, False, True]
    assert [s["campaign"] for s in data["spots"]][-1] == 3  # after all that one can work on


def test_an_answered_question_is_no_spot(tmp_path):
    bare = {"id": "1", "date": "2026-09-12", "sign": "267", "where": "out", "below": False}
    records = [r | {"images": [bare]} for r in RECORDS]
    spots = website.build(records, tmp_path / "site")
    assert [s["id"] for s in spots] == [gap()["id"]]  # the sign says no to the street only


def test_the_command_works_offline(tmp_path, capsys):
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps({"records": RECORDS}), encoding="utf-8")
    assert cli.main(["website", "--offline", "--findings", str(findings), "--out", str(tmp_path / "site")]) == 0
    assert "2 of 2 spots" in capsys.readouterr().out
    assert all("task" not in s for s in read(tmp_path / "site" / "spots.json")["spots"])


def test_all_pages_of_tasks_are_asked_for(monkeypatch):
    tasks = [{"id": 100 + n, "name": f"way/{n}@untagged", "status": n} for n in range(5)]

    challenge = {"id": 57, "enabled": True, "deleted": False}

    def get(session, url, params, timeout):
        if url.endswith("/challenge/57"):
            body = challenge
        else:
            assert url.endswith("/challenge/57/tasks")
            start = params["page"] * params["limit"]
            body = tasks[start : start + params["limit"]]
        return type("Response", (), {"raise_for_status": lambda _: None, "json": lambda _: body})()

    monkeypatch.setattr(website.requests.Session, "get", get)
    answer = website.ask_maproulette(57, per_page=2)
    found = answer["tasks"]
    assert answer["public"]
    assert [found[f"way/{n}@untagged"]["state"] for n in range(5)] == ["open", "fixed", "not_an_issue", "open", "open"]
    assert found["way/3@untagged"]["task"] == 103
    challenge["enabled"] = False
    assert not website.ask_maproulette(57)["public"]
    challenge["deleted"] = True
    assert website.ask_maproulette(57) is None


def test_the_page_asks_nobody_else():
    """Fonts, script and styles come from the site itself; other addresses are only links to click."""
    page = (paths.WEBSITE / "index.html").read_text(encoding="utf-8")
    style = (paths.WEBSITE / "style.css").read_text(encoding="utf-8")
    script = (paths.WEBSITE / "app.js").read_text(encoding="utf-8")
    loaded = re.findall(r'<(?:link|script|img)[^>]*(?:href|src)="([^"]+)"', page) + re.findall(r"url\(([^)]+)\)", style)
    for address in loaded:
        assert address.startswith("data:") or (paths.WEBSITE / address).is_file(), address
    assert not re.search(r"fetch\(\s*[\"'`]https?:", script)


def test_page_and_builder_know_the_same_states_kinds_and_campaigns():
    script = (paths.WEBSITE / "app.js").read_text(encoding="utf-8")
    from radluecken import instructions, missing_cycleways, sidepaths

    on_routes = "farm_track", sidepaths.KIND, *(getattr(missing_cycleways, k) for k in ("NOTHING", "PATH", "CLOSED"))
    for word in [*website.SETTLED.values(), *instructions.TITLE, *on_routes]:
        assert re.search(rf"^  {word}: ", script, re.M), word
    assert tuple(re.findall(r'^  \{ id: "(\w+)"', script, re.M)) == website.SHOWN
    page = (paths.WEBSITE / "index.html").read_text(encoding="utf-8")
    assert {c for names in re.findall(r'data-about="([^"]+)"', page) for c in names.split()} <= set(website.SHOWN)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_asterisks_in_code_are_no_emphasis():
    script = (paths.WEBSITE / "app.js").read_text(encoding="utf-8")
    part = script[script.index("// The part of Markdown") : script.index("// --- The ways around it")]
    text = "`vehicle=*` und `access=*` sperren, **nur** *hier* [nicht](https://example.org/a)"
    command = ["node", "-e", f"{part}\nconsole.log(markdown({json.dumps(text)}))"]
    assert subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip() == (
        "<p><code>vehicle=*</code> und <code>access=*</code> sperren, <b>nur</b> <i>hier</i> "
        '<a href="https://example.org/a" target="_blank" rel="noopener">nicht</a></p>'
    )
