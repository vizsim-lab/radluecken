import json
import re
import shutil
import subprocess
from datetime import date

import pytest
from records import gap, street

from radluecken import cli, paths, website
from radluecken.campaigns import CAMPAIGNS

AROUND = {"around": {"half": 110, "ways": [[1, 1, 0, 0, 10, 10]]}}
RECORDS = [gap(**AROUND, place="Wedding, Berlin"), street(**AROUND)]
STATES = {
    "way/1229552100@untagged": {"task": 7, "state": "not_an_issue"},
    "way/4381562@oneway": {"task": 8, "state": "open"},
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_every_spot_links_to_its_task(tmp_path):
    website.build(RECORDS, tmp_path / "site", STATES, date(2026, 12, 22))
    data = read(tmp_path / "site" / "spots.json")
    assert (data["osm"], data["asked"]) == ("2026-12-19", "2026-12-22")
    assert data["challenges"] == [CAMPAIGNS["gaps"].challenge, CAMPAIGNS["oneways"].challenge]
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
    spots = website.build(RECORDS, tmp_path / "site", {"way/4381562@oneway": {"task": 8, "state": "open"}}, None)
    assert [s["id"] for s in spots] == ["way/4381562@oneway"]
    with pytest.raises(ValueError, match="no spots"):
        website.build(RECORDS, tmp_path / "site", {}, None)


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

    def get(session, url, params, timeout):
        start = params["page"] * params["limit"]
        body = tasks[start : start + params["limit"]]
        assert url.endswith("/challenge/57/tasks")
        return type("Response", (), {"raise_for_status": lambda _: None, "json": lambda _: body})()

    monkeypatch.setattr(website.requests.Session, "get", get)
    found = website.ask_maproulette(57, per_page=2)
    assert [found[f"way/{n}@untagged"]["state"] for n in range(5)] == ["open", "fixed", "not_an_issue", "open", "open"]
    assert found["way/3@untagged"]["task"] == 103


def test_the_page_asks_nobody_else():
    """Fonts, script and styles come from the site itself; other addresses are only links to click."""
    page = (paths.WEBSITE / "index.html").read_text(encoding="utf-8")
    style = (paths.WEBSITE / "style.css").read_text(encoding="utf-8")
    script = (paths.WEBSITE / "app.js").read_text(encoding="utf-8")
    loaded = re.findall(r'<(?:link|script|img)[^>]*(?:href|src)="([^"]+)"', page) + re.findall(r"url\(([^)]+)\)", style)
    for address in loaded:
        assert address.startswith("data:") or (paths.WEBSITE / address).is_file(), address
    assert not re.search(r"fetch\(\s*[\"'`]https?:", script)


def test_page_and_builder_know_the_same_states_and_kinds():
    script = (paths.WEBSITE / "app.js").read_text(encoding="utf-8")
    from radluecken import instructions

    for word in [*website.SETTLED.values(), *instructions.TITLE]:
        assert re.search(rf"^  {word}: ", script, re.M), word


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
