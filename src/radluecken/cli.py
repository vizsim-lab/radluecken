"""Command line: fetch, run, tasks, upload, publish, website."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from radluecken import credentials, paths
from radluecken.campaigns import CAMPAIGNS

MOVEBIS_URL = "https://tiles.vizsim.de/file/unfallkarte-data-v2/movebis/movebis_mlt.pmtiles"
# Geofabrik, and its mirror in Göttingen: from GitHub's runners the first one fails now and then.
OSM_URLS = (
    "https://download.geofabrik.de/europe/germany-latest.osm.pbf",
    "https://ftp5.gwdg.de/pub/misc/openstreetmap/download.geofabrik.de/germany-latest.osm.pbf",
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="radluecken", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("fetch", help="download and prepare rides, OSM and (with --signs) traffic signs")
    p.add_argument("--signs", action="store_true", help="also the detections of vizsim/mapillary_trafficsigns")
    p.set_defaults(run=fetch)

    p = commands.add_parser("run", help="search for gaps and oneway streets, box by box")
    p.add_argument("--pbf", type=Path, help="another OSM extract than the one from fetch, such as a single state")
    p.add_argument("--boundary", type=Path, default=paths.BOUNDARY, help="GeoJSON; findings outside are left out")
    p.add_argument("--bbox", help="only the boxes in west,south,east,north")
    p.add_argument("--part", default="1/1", help="2/8: the second of eight shares, to run on several machines")
    p.add_argument("--min-rides", type=int, default=50, help="rides through a gap, both directions together")
    p.add_argument("--jobs", type=int, default=1, help="boxes at the same time, 2 to 3 GB of memory each")
    p.add_argument("--out", type=Path, default=paths.OUT / "boxes")
    p.set_defaults(run=run)

    for name, what in (
        ("farm-tracks", "search for cycle routes on farm tracks that are closed to bicycles"),
        ("sidepaths", "search for cycle routes on roads that are closed because of the cycleway beside them"),
        ("missing-cycleways", "search for cycle routes on roads whose separate cycleway is not on the map"),
    ):
        p = commands.add_parser(name, help=what)
        p.add_argument("--known", type=Path, help="findings.json of the gaps: what they ask about is left out")
        p.add_argument("--out", type=Path, default=paths.OUT / f"{name.replace('-', '_')}.json", help="for tasks")
        p.set_defaults(run=on_routes)

    p = commands.add_parser("tasks", help="write the task files from what was found")
    p.add_argument("--boxes", type=Path, default=paths.OUT / "boxes")
    p.add_argument("--out", type=Path, default=paths.OUT)
    p.add_argument("--findings", type=Path, help="an earlier findings.json instead of the boxes: new texts and images")
    p.add_argument("--no-images", action="store_true", help="do not ask Mapillary for images even with a token")
    p.set_defaults(run=tasks_)

    for name, what in (
        ("upload", "bring a task file to MapRoulette (shows what would happen, --yes does it)"),
        ("publish", "list the challenge publicly (--yes does it)"),
    ):
        p = commands.add_parser(name, help=what)
        p.add_argument("campaign", choices=list(CAMPAIGNS))
        p.add_argument("--yes", action="store_true")
        p.add_argument("--api", help="another MapRoulette, for tests")
        if name == "upload":
            p.add_argument("--file", type=Path)
            p.add_argument("--force", action="store_true", help="also when most open tasks would be closed")
        p.set_defaults(run=upload if name == "upload" else publish)

    p = commands.add_parser("website", help="build the website from the findings and the tasks on MapRoulette")
    p.add_argument("--findings", type=Path, nargs="+", help="other files than those of all campaigns in data/out")
    p.add_argument("--out", type=Path, default=paths.DATA / "website")
    p.add_argument("--offline", action="store_true", help="do not ask MapRoulette, so no spot links to its task")
    p.set_defaults(run=website_)

    args = parser.parse_args(argv)
    return args.run(args) or 0


# --- fetch ------------------------------------------------------------------


def fetch(args):
    from radluecken import evidence, regions

    paths.RAW.mkdir(parents=True, exist_ok=True)
    if not paths.MOVEBIS.exists():
        if not paths.MOVEBIS_TILES.exists():
            _download(MOVEBIS_URL, paths.MOVEBIS_TILES)
        # The decoder of the tiles has Linux wheels for Python 3.10 only; the script brings its own environment.
        script = paths.ROOT / "scripts" / "convert_movebis.py"
        subprocess.run(["uv", "run", "--script", str(script), str(paths.MOVEBIS_TILES), str(paths.MOVEBIS)], check=True)
    for url in OSM_URLS:
        try:
            _download(url, paths.OSM_RAW, checksum=True)
            break
        except (subprocess.CalledProcessError, ValueError) as error:
            print(f"  failed: {error}", flush=True)
    else:
        raise RuntimeError("no OSM data: all downloads failed")
    print("osmium tags-filter, renumber", flush=True)
    osm = regions.prepare(paths.OSM_RAW, paths.OSM)
    print(f"OSM of {osm.as_of}, {osm.file.stat().st_size / 1e9:.1f} GB", flush=True)
    paths.OSM_RAW.unlink()  # several GB, and the next run wants a newer one
    if args.signs:
        evidence.fetch_signs(paths.SIGNS)


def _download(url: str, target: Path, checksum: bool = False) -> None:
    """Download with retries; with `checksum`, compare with the .md5 file beside it."""
    print(url, flush=True)
    curl = ["curl", "-fsSL", "--retry", "5", "--retry-all-errors", "--connect-timeout", "30"]
    expected = (
        subprocess.run([*curl, url + ".md5"], check=True, capture_output=True, text=True).stdout.split()[0:1]
        if checksum
        else None
    )
    part = target.with_name("part-" + target.name)
    # Give up on a connection that crawls, so the mirror gets its turn.
    subprocess.run([*curl, "--speed-limit", "200000", "--speed-time", "60", "-o", str(part), url], check=True)
    if expected:
        with open(part, "rb") as f:
            if hashlib.file_digest(f, "md5").hexdigest() != expected[0]:
                part.unlink()
                raise ValueError("the checksum does not match")
    part.replace(target)


# --- run --------------------------------------------------------------------


def run(args):
    from radluecken import regions, search
    from radluecken.rides import RideFile

    osm = regions.prepare(args.pbf, paths.DATA / "osm-other") if args.pbf else regions.Osm(paths.OSM)
    rides = RideFile(paths.MOVEBIS)
    within = regions.boundary(args.boundary)
    bbox = tuple(float(v) for v in args.bbox.split(",")) if args.bbox else _bounds(within)
    wanted = regions.part(regions.boxes(rides, bbox=bbox), args.part)
    good = search.run(osm, rides, within, args.out, paths.WORK, wanted, args.min_rides, args.jobs)
    return 0 if good else 1


def _bounds(area):
    from radluecken.findings import TO_DEGREES

    west, south, east, north = area.bounds
    lon, lat = TO_DEGREES.transform([west, east, west, east], [south, south, north, north])
    return min(lon), min(lat), max(lon), max(lat)


# --- farm-tracks, sidepaths and missing-cycleways ---------------------------


def on_routes(args):
    from radluecken import cycle_routes, findings, missing_cycleways, regions, sidepaths

    search = {
        "farm-tracks": cycle_routes.farm_tracks,
        "sidepaths": sidepaths.search,
        "missing-cycleways": missing_cycleways.search,
    }[args.command]
    osm, known, work = regions.Osm(paths.OSM), set(), paths.WORK / args.command
    if args.known:
        others = json.loads(args.known.read_text(encoding="utf-8"))["records"]
        known = {e["id"] for r in others if r["campaign"] == "gaps" for e in r["elements"] if e["type"] == "way"}
    records, dropped = search(osm, work, regions.boundary(paths.BOUNDARY, inside_m=0), known)
    findings.name_places(records, regions.read_places(osm, work))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"dropped": dropped, "records": records}, ensure_ascii=False), encoding="utf-8")
    print(f"{args.out}: {len(records)} {args.command}; no record for {dropped}")
    return 0


# --- tasks ------------------------------------------------------------------


def tasks_(args):
    from datetime import date

    from radluecken import cycle_routes, evidence, images, regions, search, tasks

    if args.findings:
        about = json.loads(args.findings.read_text(encoding="utf-8"))
        records = about.pop("records")
    else:
        records, about = search.collect(args.boxes)
    if not records:
        print(f"no findings in {args.boxes} (radluecken run)")
        return 1
    of_tracks = [r for r in records if r["campaign"] == "farm_tracks"]
    beside_roads = {
        "at the cycleways beside {} of {} roads": [r for r in records if r["campaign"] == "sidepaths"],
        "beside {} of {} roads without their cycleway": [r for r in records if r["campaign"] == "missing_cycleways"],
    }
    others = [r for r in records if r["campaign"] in ("gaps", "oneways")]
    if of_tracks and paths.COVERAGE.exists():
        n = evidence.add_coverage(of_tracks, paths.COVERAGE)
        print(f"Mapillary covers {n} of {len(of_tracks)} farm tracks or a road they begin at")
    if any(paths.SIGNS.glob("*.parquet")):
        today = date.fromisoformat(records[0]["as_of"])
        if others:
            n = evidence.add_signs(others, evidence.read_signs(paths.SIGNS, today))
            print(f"traffic signs for bicycles at {n} of {len(others)} findings")
        if of_tracks or any(beside_roads.values()):
            signs = evidence.read_signs(paths.SIGNS, today, evidence.ON_ROUTES_WITHIN_YEARS)
        if of_tracks:
            print(f"a sign that decides at {evidence.add_signs_to_tracks(of_tracks, signs)} of them")
        for where, some in beside_roads.items():
            if some:
                print("a blue sign", where.format(evidence.add_signs_to_cycleways(some, signs), len(some)))
    token = None if args.no_images else credentials.get("ACCESS_TOKEN")
    if token:
        try:
            print(f"images for {images.add_images(records, token)} of {len(records)} findings")
        except ValueError as error:  # a token for something else
            print(f"NO IMAGES: {error}")
    for r in others:
        if r["campaign"] == "oneways":
            r["open"] = tasks.signs_say(r)
    asked = [r for r in records if not tasks.no_task(r)]
    routed = [r for r in asked if r["campaign"] not in ("gaps", "oneways")]
    if routed and paths.OSM.exists():  # else they keep the ones they have
        cycle_routes.add_surroundings(routed, regions.Osm(paths.OSM), paths.WORK / "surroundings")
    of_campaign = {c: [r for r in records if r["campaign"] == c] for c in dict.fromkeys(r["campaign"] for r in records)}
    no_task = {c: Counter(filter(None, map(tasks.no_task, some))) for c, some in of_campaign.items()}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "findings.json").write_text(
        json.dumps(about | {"no_task": no_task, "records": records}, ensure_ascii=False), encoding="utf-8"
    )
    for campaign, wanted in of_campaign.items():
        features = [tasks.feature(r) for r in asked if r["campaign"] == campaign]
        errors = tasks.check(features)
        if errors:
            raise RuntimeError("\n".join(errors[:20]))
        file = args.out / f"tasks_{campaign}.ndjson"
        tasks.write(features, file)
        print(f"{file}: {_summary(features)}")
        for why, n in no_task[campaign].most_common():
            print(f"  no task for {n} more: {why}")
        if campaign == "oneways":
            print(f"  open to bicycles where the signs are known, by clues: {_open_by_clues(wanted)}")
    return 0


def _open_by_clues(records) -> str:
    """Whether tasks.clues still tells open streets from closed ones."""
    from radluecken import tasks

    known = [(min(max(tasks.clues(r), 0), 3), r["open"]) for r in records if r["open"] is not None]
    of = {n: [is_open for clues, is_open in known if clues == n] for n in range(4)}
    return ", ".join(f"{n}{'+' if n == 3 else ''}: {sum(some)} of {len(some)}" for n, some in of.items())


def _summary(features) -> str:
    kinds = Counter(f["properties"]["kind"] for f in features)
    priorities = Counter(f["properties"]["mr:priority"] for f in features)
    return (
        f"{len(features)} tasks ({', '.join(f'{n} {k}' for k, n in kinds.most_common())}; "
        f"priority {', '.join(f'{priorities[p]} {p}' for p in ('high', 'medium', 'low'))})"
    )


# --- upload and publish -----------------------------------------------------


def _client(args):
    from radluecken import maproulette

    token = credentials.get("API_KEY_MAPROULETTE")
    if not token:
        return None
    return maproulette.Client(token, args.api) if args.api else maproulette.Client(token)


NO_TOKEN = (
    "no token: set MAPROULETTE_API_KEY or API_KEY_MAPROULETTE in config.json "
    "(API v3, https://maproulette.org/settings/tokens)"
)


def upload(args):
    from radluecken import maproulette, tasks

    settings = CAMPAIGNS[args.campaign]
    folder = paths.ROUTES / args.campaign
    features = tasks.read(args.file or (folder if folder.is_dir() else paths.OUT) / f"tasks_{args.campaign}.ndjson")
    errors = tasks.check(features)
    if errors or not features:
        print("\n".join(errors[:20]) or "no tasks in the file")
        return 1
    print(f"{settings.name}\n  {_summary(features)}")
    client = _client(args)
    if client is None:
        print("  " + NO_TOKEN)
        return 1 if args.yes else 0
    challenge = client.find(args.campaign)
    if challenge:
        print(
            f"  challenge {challenge['id']}, {challenge['counts']['open']} open, "
            f"{challenge['counts']['resolved']} resolved, {challenge['visibility']}"
        )
    else:
        print(f"  a new, unlisted challenge for {client.me()['name']}")
    if maproulette.shrinks(challenge, features) and not args.force:
        print("  stopped: this would close more than half of the open tasks (--force if that is right)")
        return 1
    if not args.yes:
        print("  nothing uploaded yet, --yes does it")
        return 0
    challenge = client.update(challenge["id"], settings) if challenge else client.create(args.campaign, settings)
    if challenge["id"] != settings.challenge:
        print(f"  the website links to {settings.challenge}: put {challenge['id']} into campaigns.py")
    result = client.put_tasks(challenge["id"], features)
    print("  " + ", ".join(f"{n} {what}" for what, n in result.items()))
    print(f"  {maproulette.link(challenge['id'])}")
    return 0


def publish(args):
    from radluecken import maproulette

    client = _client(args)
    if client is None:
        print(NO_TOKEN)
        return 1
    challenge = client.find(args.campaign)
    if not challenge:
        print("there is no challenge yet (radluecken upload)")
        return 1
    print(f"{challenge['name']} ({challenge['visibility']}): {maproulette.link(challenge['id'])}")
    if args.yes:
        client.publish(challenge["id"])
        print("  public now")
    elif challenge["visibility"] != "public":
        print("  --yes makes it public")
    return 0


# --- website ----------------------------------------------------------------


def website_(args):
    from datetime import UTC, datetime

    from radluecken import website

    files = args.findings or [paths.OUT / "findings.json", *sorted(paths.ROUTES.glob("*/findings.json"))]
    records = [r for file in files for r in json.loads(file.read_text(encoding="utf-8"))["records"]]
    answers = None
    if not args.offline:
        answers = {}
        for campaign, settings in CAMPAIGNS.items():
            answer = website.ask_maproulette(settings.challenge) if settings.challenge else None
            if answer is None:
                print(f"{campaign}: no challenge, so not on the page")
                continue
            if not answer["public"]:
                print(f"{campaign}: not public yet, so marked as a preview")
            answers[campaign] = answer
    spots = website.build(records, args.out, answers, None if args.offline else datetime.now(UTC).date())
    settled = sum(s["state"] != "open" for s in spots)
    print(f"{args.out}: {len(spots)} of {len(records)} spots, {settled} of them settled")
    return 0


if __name__ == "__main__":
    sys.exit(main())
