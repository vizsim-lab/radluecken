"""Client for the MapRoulette API v3: create a challenge, replace its tasks, publish it.

An upload carries the complete set of tasks. Tasks are matched by id: known ones are updated
and keep their status, open ones missing from the file are closed, closed ones that are back
are opened again. The server applies all of it or nothing.

The challenge of a campaign carries the campaign's name in its metadata. That is how a later
run finds it again, wherever it runs.

API v3 is young and may still change; its description is at /api/v3/openapi.json.
"""

from __future__ import annotations

import gzip
import json
import time
import zlib

import requests

from radluecken.campaigns import Campaign

BASE = "https://maproulette.org/api/v3"
MARK = "radluecken/campaign"  # metadata key


class ApiError(RuntimeError):
    """An answer that says no, with what the server says about it."""

    def __init__(self, response: requests.Response):
        self.status = response.status_code
        try:
            problem = response.json()
        except ValueError:
            problem = {}
        text = f"HTTP {self.status}: {problem.get('detail') or problem.get('title') or response.text[:300]}"
        for e in (problem.get("errors") or [])[:10]:
            text += f"\n  {json.dumps(e, ensure_ascii=False)}"
        if self.status == 401:
            text += "\n  The token is complete, but revoked or expired: https://maproulette.org/settings/tokens"
        super().__init__(text)


def complete(token: str) -> bool:
    """Whether the checksum at the end of a token fits: CRC32 of the rest, in base 62."""
    digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    rest, number, checksum = token[:-6], zlib.crc32(token[:-6].encode()), ""
    for _ in range(6):
        number, digit = divmod(number, 62)
        checksum = digits[digit] + checksum
    return len(token) == 53 and rest + checksum == token


class Client:
    def __init__(self, token: str, base: str = BASE):
        if not token.startswith("mrt_"):  # never send a token meant for someone else
            raise ValueError("MAPROULETTE_API_KEY is no token for API v3: those start with mrt_")
        if not complete(token):
            raise ValueError(f"MAPROULETTE_API_KEY was not copied completely ({len(token)} characters, it needs 53)")
        self.base = base.rstrip("/")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {token}"

    def _call(self, method: str, path: str, tries: int = 1, **kwargs) -> requests.Response:
        """One request. `tries` only for requests that may be sent twice: the server asks for a
        retry when it is busy (408, 503)."""
        for attempt in range(1, tries + 1):
            r = self.session.request(method, self.base + path, timeout=600, **kwargs)
            if r.status_code in (408, 503) and attempt < tries:
                time.sleep(min(float(r.headers.get("Retry-After", 5)), 60))
                continue
            if not r.ok:
                raise ApiError(r)
            return r

    def me(self) -> dict:
        return self._call("GET", "/me", tries=4).json()

    def challenge(self, number: int) -> dict:
        return self._call("GET", f"/challenges/{number}", tries=4).json()

    def find(self, campaign: str) -> dict | None:
        """The unarchived challenge of a campaign, None before the first upload."""
        params, found = {"role": "write", "archived": "false", "limit": 100}, []
        path = "/challenges"
        while path:
            r = self._call("GET", path, tries=4, params=params)
            found += [c for c in r.json() if (c.get("metadata") or {}).get(MARK) == campaign]
            following = r.links.get("next", {}).get("url")
            path, params = (following.split("/api/v3", 1)[1], None) if following else (None, None)
        if len(found) > 1:
            raise RuntimeError(
                f"{len(found)} challenges are marked as {campaign}: {[c['id'] for c in found]} - archive all but one"
            )
        return found[0] if found else None

    def create(self, campaign: str, settings: Campaign) -> dict:
        """A new challenge in the user's home project. It starts unlisted."""
        try:
            return self._call("POST", "/challenges", json=_body(settings) | {"metadata": {MARK: campaign}}).json()
        except ApiError as e:
            if e.status == 500:
                e.add_note("No project named Home_<OSM id>? Signing in to the website once more makes a new one.")
            raise

    def update(self, number: int, settings: Campaign) -> dict:
        return self._call("PATCH", f"/challenges/{number}", tries=4, json=_body(settings)).json()

    def put_tasks(self, number: int, features) -> dict:
        """Replace the tasks. Returns how many were created, updated, unchanged, reopened, closed."""
        body = gzip.compress("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in features).encode())
        headers = {"Content-Type": "application/x-ndjson", "Content-Encoding": "gzip"}
        return self._call("PUT", f"/challenges/{number}/tasks", tries=4, data=body, headers=headers).json()

    def publish(self, number: int) -> dict:
        """Show the challenge in the search. Before that it is there for everyone with the link."""
        return self._call("PATCH", f"/challenges/{number}", tries=4, json={"visibility": "public"}).json()


def _body(settings: Campaign) -> dict:
    return {
        "name": settings.name,
        "description": settings.description,
        "instruction": "{{instruction}}",
        "difficulty": settings.difficulty,
        "changeset_comment": settings.changeset_comment,
        "changeset_source": settings.changeset_source,
        "info_url": settings.info_url,
    }


def shrinks(challenge: dict | None, features, share: float = 0.5) -> bool:
    """Whether the file holds so few tasks that the upload would close most open ones -
    more likely a broken run than that many repairs."""
    return bool(challenge) and len(features) < share * challenge["counts"]["open"]


def link(number: int) -> str:
    return f"https://maproulette.org/browse/challenges/{number}"
