"""Where the repository keeps what. Everything in data/ is made or downloaded, never tracked."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Germany as one polygon, from vizsim/mapillary_trafficsigns (OSM, ODbL).
BOUNDARY = ROOT / "resources" / "OSMB-germany.geojson.gz"
# What hangs below "no entry" and is not for bicycles though it looks like a plate, by image, as someone has seen it.
OTHER_PLATES = ROOT / "resources" / "other-plates.csv"

WEBSITE = ROOT / "website"  # the page without its data (website.py)

DATA = ROOT / "data"
RAW = DATA / "raw"
MOVEBIS_TILES = RAW / "movebis_mlt.pmtiles"
MOVEBIS = DATA / "movebis.parquet"  # scripts/convert_movebis.py
OSM_RAW = RAW / "germany-latest.osm.pbf"
OSM = DATA / "osm"  # the same, prepared for the search (regions.prepare)
SIGNS = DATA / "mapillary_trafficsigns"  # as on data.vizsim.de
COVERAGE = DATA / "mapillary_coverage.csv"  # from there, too
WORK = DATA / "work"  # extracts and Valhalla tiles while a run lasts
OUT = DATA / "out"  # findings.json and tasks_<campaign>.ndjson, as on the branch "results"
ROUTES = OUT / "cycle_routes"  # the same for each campaign about cycle routes, in a folder of its own

# Credentials, git-ignored (credentials.py).
CONFIG = ROOT / "config.json"
