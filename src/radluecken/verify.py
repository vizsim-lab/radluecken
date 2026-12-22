"""Ask an independent router whether it goes round, too.

Valhalla is built from the same OSM extract (pyvalhalla, no server). Only spots where it takes
a detour as well become tasks. The bicycle routing on openstreetmap.org runs Valhalla, too, so
a mapper can look at the very same detour there - and see it gone after the fix.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

DETOUR_SHARE = 0.25
DETOUR_M = 100.0


def is_detour(routed: float, ridden: float) -> bool:
    return routed > ridden * (1 + DETOUR_SHARE) + DETOUR_M


class Valhalla:
    """Bicycle distances from tiles built out of `pbf`, kept in `folder`."""

    def __init__(self, pbf: str | Path, folder: str | Path):
        import valhalla
        from valhalla.config import get_config

        folder = Path(folder)
        tiles, built = folder / "tiles", folder / "built"  # `built` says which extract the tiles are from
        source = f"{Path(pbf).resolve()} {Path(pbf).stat().st_mtime_ns}"
        fresh = built.exists() and built.read_text() == source
        if not fresh and tiles.exists():
            shutil.rmtree(tiles)
        tiles.mkdir(parents=True, exist_ok=True)
        config = get_config(tile_extract="", tile_dir=str(tiles))
        file = folder / "valhalla.json"
        file.write_text(json.dumps(config))
        if not fresh:
            # The console scripts of the venv must be on the PATH, whether it is activated or not.
            env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
            result = subprocess.run(
                ["valhalla_build_tiles", "-c", str(file), str(pbf)], env=env, capture_output=True, text=True
            )
            if result.returncode:
                raise RuntimeError(f"valhalla_build_tiles failed:\n{(result.stderr or result.stdout)[-2000:]}")
            built.write_text(source)
        self.actor = valhalla.Actor(str(file))

    def distance(self, start, end) -> float:
        """Metres by bicycle between two (lon, lat), inf when there is no route."""
        try:
            answer = self.actor.route(
                {
                    "locations": [{"lon": lon, "lat": lat} for lon, lat in (start, end)],
                    "costing": "bicycle",
                    "directions_type": "none",
                    "units": "kilometers",
                }
            )
        except RuntimeError:
            return float("inf")
        answer = json.loads(answer) if isinstance(answer, str) else answer
        return answer["trip"]["summary"]["length"] * 1000


def confirm(records, router) -> tuple[list, int]:
    """The records whose detour `router` takes as well, with its distance; and how many it does not."""
    kept = []
    for record in records:
        route = record["route"]
        now = router.distance(route["start"], route["end"])
        if is_detour(now, route["ridden"]):
            route["now"] = round(now) if now != float("inf") else None
            kept.append(record)
    return kept, len(records) - len(kept)
