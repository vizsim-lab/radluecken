"""The client against a small stand-in for API v3 that answers like the real one."""

import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from records import gap, street

from radluecken import cli, tasks
from radluecken.campaigns import CAMPAIGNS
from radluecken.maproulette import MARK, ApiError, Client, shrinks

TOKEN = "mrt_0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefg27X3i3"  # from the tests of the server


class Server(BaseHTTPRequestHandler):
    def _answer(self, status, body, **headers):
        data = json.dumps(body).encode()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        state, path = self.server.state, self.path.removeprefix("/api/v3")
        state["calls"].append((self.command, path.split("?")[0]))
        if self.headers["Authorization"] != f"Bearer {TOKEN}":
            return self._answer(401, {"title": "Unauthorized", "status": 401})
        if state["busy"] and self.command == "PUT":
            state["busy"] -= 1
            return self._answer(503, {"title": "Service Unavailable"}, Retry_After="0")
        if path == "/me":
            return self._answer(200, {"id": 1, "name": "mapper"})
        if path.startswith("/challenges?"):  # one challenge per page
            page = int(path.split("cursor=")[1]) if "cursor=" in path else 0
            more = page + 1 < len(state["challenges"])
            link = {"Link": f'<{self.server.base}/challenges?role=write&cursor={page + 1}>; rel="next"'} if more else {}
            return self._answer(200, state["challenges"][page : page + 1], **link)
        if self.command == "POST":
            if not state["home"]:
                return self._answer(500, {"title": "Internal Server Error"})
            c = json.loads(body) | {
                "id": len(state["challenges"]) + 1,
                "visibility": "unlisted",
                "counts": {"open": 0, "resolved": 0},
            }
            state["challenges"].append(c)
            return self._answer(201, c)
        challenge = state["challenges"][int(path.split("/")[2]) - 1]
        if self.command == "PATCH":
            challenge.update(json.loads(body))
            return self._answer(200, challenge)
        assert self.headers["Content-Type"] == "application/x-ndjson" and self.headers["Content-Encoding"] == "gzip"
        features = [json.loads(line) for line in gzip.decompress(body).splitlines()]
        if any(f["id"].startswith("w1") for f in features):
            return self._answer(422, {"title": "Unprocessable Entity", "errors": [{"line": 1, "message": "use way/1"}]})
        state["tasks"] = {f["id"] for f in features}
        challenge["counts"]["open"] = len(features)
        return self._answer(200, {"created": len(features), "closed": 0, "open_tasks": len(features)})

    do_GET = do_POST = do_PATCH = do_PUT = _handle

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    httpd.base = f"http://127.0.0.1:{httpd.server_port}/api/v3"
    httpd.state = {"challenges": [], "calls": [], "tasks": set(), "busy": 0, "home": True}
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()


FEATURES = [tasks.feature(gap()), tasks.feature(gap(id="way/2@untagged"))]


def test_a_later_run_finds_the_challenge_of_its_campaign(server):
    client = Client(TOKEN, server.base)
    assert client.find("gaps") is None
    other = client.create("oneways", CAMPAIGNS["oneways"])
    made = client.create("gaps", CAMPAIGNS["gaps"])
    assert made["metadata"] == {MARK: "gaps"} and made["instruction"] == "{{instruction}}"
    assert client.find("gaps")["id"] == made["id"] != other["id"]  # on the second page


def test_upload_waits_while_the_server_is_busy(server):
    client = Client(TOKEN, server.base)
    client.create("gaps", CAMPAIGNS["gaps"])
    server.state["busy"] = 2
    assert client.put_tasks(1, FEATURES)["created"] == 2
    assert server.state["tasks"] == {"way/1229552100@untagged", "way/2@untagged"}


def test_errors_say_what_the_server_says(server):
    client = Client(TOKEN, server.base)
    client.create("gaps", CAMPAIGNS["gaps"])
    with pytest.raises(ApiError, match="use way/1"):
        client.put_tasks(1, [FEATURES[0] | {"id": "w1"}])
    with pytest.raises(ApiError, match="settings/tokens"):
        client.session.headers["Authorization"] = "Bearer revoked"
        client.me()
    with pytest.raises(ValueError, match="not copied completely"):
        Client(TOKEN[:-1], server.base)
    with pytest.raises(ValueError, match="no token for API v3"):
        Client("MLY|1|a", server.base)


def test_without_the_home_project_the_error_says_so(server):
    server.state["home"] = False
    with pytest.raises(ApiError, match="Internal Server Error") as error:
        Client(TOKEN, server.base).create("gaps", CAMPAIGNS["gaps"])
    assert "Home_<OSM id>" in error.value.__notes__[0]


def test_a_file_that_shrinks_is_suspicious():
    challenge = {"counts": {"open": 10}}
    assert shrinks(challenge, range(4)) and not shrinks(challenge, range(5)) and not shrinks(None, [])


def test_the_command_uploads_only_with_yes(server, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MAPROULETTE_API_KEY", TOKEN)
    file = tmp_path / "tasks.ndjson"
    tasks.write([tasks.feature(street())], file)
    args = ["upload", "oneways", "--file", str(file), "--api", server.base]

    assert cli.main(args) == 0
    assert "nothing uploaded yet" in capsys.readouterr().out
    assert {method for method, _ in server.state["calls"]} == {"GET"}

    assert cli.main([*args, "--yes"]) == 0
    assert server.state["tasks"] == {"way/4381562@oneway"}
    assert server.state["challenges"][0]["visibility"] == "unlisted"

    # The next run goes to the same challenge, and refuses to empty it.
    server.state["challenges"][0]["counts"]["open"] = 50
    assert cli.main([*args, "--yes"]) == 1
    assert "more than half" in capsys.readouterr().out
    assert cli.main([*args, "--yes", "--force"]) == 0
    assert len(server.state["challenges"]) == 1

    assert cli.main(["publish", "oneways", "--yes", "--api", server.base]) == 0
    assert server.state["challenges"][0]["visibility"] == "public"


def test_without_a_token_nothing_is_sent(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("MAPROULETTE_API_KEY", raising=False)
    monkeypatch.setattr("radluecken.paths.CONFIG", tmp_path / "config.json")
    file = tmp_path / "tasks.ndjson"
    tasks.write(FEATURES, file)
    assert cli.main(["upload", "gaps", "--file", str(file)]) == 0
    assert cli.main(["upload", "gaps", "--file", str(file), "--yes"]) == 1
    assert "no token" in capsys.readouterr().out
