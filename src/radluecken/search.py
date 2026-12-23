"""The search over all boxes: network, gaps, oneway streets, check by Valhalla, one file per box."""

from __future__ import annotations

import json
import multiprocessing
import shutil
import time
import traceback
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from datetime import date
from pathlib import Path

import shapely

from radluecken import findings, gaps, network, oneway, regions, verify

RIDES_AROUND_M = 3000.0  # rides go on beyond the box, else paths would end at its edge
AT_ONCE = 40  # boxes osmium cuts in one pass


def run(osm: regions.Osm, rides, within, out: Path, work: Path, wanted, min_rides: int = 50, jobs: int = 1) -> bool:
    """Search `wanted` boxes; one whose file is there already, from the same data, is skipped.

    Every box gets a process of its own, so its memory is free again afterwards. A box that fails
    does not stop the others. Returns whether all of them went well.
    """
    as_of = osm.as_of
    out.mkdir(parents=True, exist_ok=True)
    todo = [box for box in wanted if not _done(out / f"{box.key}.json", as_of, min_rides)]
    print(f"{len(wanted)} boxes, {len(todo)} to do, OSM of {as_of}", flush=True)
    places = regions.read_places(osm, work) if todo else []
    spawn = multiprocessing.get_context("spawn")
    failed = 0
    with ProcessPoolExecutor(jobs, mp_context=spawn, max_tasks_per_child=1) as pool:
        for i in range(0, len(todo), AT_ONCE):
            batch = todo[i : i + AT_ONCE]
            running = {}
            for box, file in zip(batch, regions.cut(osm, batch, work)):
                if len(running) == jobs:
                    failed += _report(running, wait(running, return_when=FIRST_COMPLETED).done)
                part = rides.cut(box.around(RIDES_AROUND_M))
                area = regions.area_of(box, within)
                running[pool.submit(_search, box, file, osm.ids, part, area, places, as_of, min_rides, out)] = box
            failed += _report(running, wait(running).done)
    shutil.rmtree(work, ignore_errors=True)
    if failed:
        print(f"{failed} boxes failed", flush=True)
    return not failed


def _report(running, futures) -> int:
    """Print what came of these boxes and forget them; the number of failed ones."""
    failed = 0
    for future in futures:
        box = running.pop(future)
        try:
            print(future.result(), flush=True)
        except BrokenProcessPool:
            raise  # out of memory, most likely: nothing more can run
        except Exception as error:
            failed += 1
            print(f"{box.key}: FAILED", flush=True)
            traceback.print_exception(error)
    return failed


def _done(file: Path, as_of: date, min_rides: int) -> bool:
    if not file.exists():
        return False
    result = json.loads(file.read_text(encoding="utf-8"))
    return (result["as_of"], result["min_rides"]) == (as_of.isoformat(), min_rides)


def _search(box, pbf, ids, rides, area, places, as_of, min_rides, out) -> str:
    started = time.time()
    result = search_box(box, pbf, ids, rides, area, places, as_of, min_rides)
    part = out / f"{box.key}.tmp"
    part.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    part.replace(out / f"{box.key}.json")
    pbf.unlink()
    n = Counter(r["campaign"] for r in result["records"])
    return f"{box.key}: {n['gaps']} gaps, {n['oneways']} oneway streets, {time.time() - started:.0f} s"


def search_box(box, pbf: Path, ids, rides, area, places, as_of: date, min_rides: int) -> dict:
    net = network.read_pbf(pbf, ids)
    groups, stats = gaps.find(net, rides, area)
    records, dropped = findings.from_gaps(groups, net, as_of, min_rides)
    records += findings.from_oneways(oneway.find(net, rides, shapely.contains_xy(area, rides.x, rides.y)), net, as_of)
    records = [r for r in records if box.holds(r["lon"], r["lat"])]
    if records:
        tiles = pbf.with_name(f"{box.key}-valhalla")
        records, dropped["no detour in Valhalla"] = verify.confirm(records, verify.Valhalla(pbf, tiles))
        shutil.rmtree(tiles, ignore_errors=True)
    findings.name_places(records, places)
    near = findings.ways_of(net)
    for record in records:
        shown = findings.window(record["geometry"], (record["lon"], record["lat"]))
        record["around"] = findings.surroundings(shown, near)
        record["motorways"] = findings.motorways(record, net)
    return {
        "box": box.key,
        "as_of": as_of.isoformat(),
        "min_rides": min_rides,
        "stats": stats,
        "dropped": dropped,
        "records": records,
    }


def collect(out: Path) -> tuple[list, dict]:
    """The records of all boxes as one list, and the sums of what was looked at and dropped."""
    records, stats, dropped = [], Counter(), Counter()
    files = sorted(out.glob("*.json"))
    dates = set()
    for file in files:
        result = json.loads(file.read_text(encoding="utf-8"))
        records += result["records"]
        stats.update(result["stats"])
        dropped.update(result["dropped"])
        dates.add(result["as_of"])
    if len(dates) > 1:
        raise RuntimeError(f"the boxes in {out} are from different OSM data ({sorted(dates)}) - run the search again")
    return findings.merge(records), {"boxes": len(files), "searched": dict(stats), "dropped": dict(dropped)}
