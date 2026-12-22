"""Credentials: from the environment, else from config.json in the repository root.

    MAPROULETTE_API_KEY     or  "API_KEY_MAPROULETTE"  token for the MapRoulette API v3 (mrt_...)
    MAPILLARY_ACCESS_TOKEN  or  "ACCESS_TOKEN"         Mapillary, optional: newest image per task

The names are those of vizsim/mapillary_trafficsigns, so one config.json serves both. The key
for API v2 does not work with v3: make a token at https://maproulette.org/settings/tokens.
"""

from __future__ import annotations

import json
import os

from radluecken import paths

ENVIRONMENT = {"ACCESS_TOKEN": "MAPILLARY_ACCESS_TOKEN", "API_KEY_MAPROULETTE": "MAPROULETTE_API_KEY"}


def get(key: str, path=None) -> str | None:
    """The credential `key`, None when it is set nowhere."""
    if os.environ.get(ENVIRONMENT[key]):
        return os.environ[ENVIRONMENT[key]].strip()
    path = path or paths.CONFIG
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")).get(key)
    return None
