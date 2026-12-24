# radluecken

Finds places in Germany where OpenStreetMap does not fit how people ride their bicycles, and turns them into **MapRoulette tasks**. The aim: better signed cycle routes, and routers that no longer go round.

- **[All challenges on MapRoulette](https://maproulette.org/project/66827)**
- **[Map with every spot of all five challenges](https://vizsim-lab.github.io/radluecken/)**, and whether it is settled

![Five maps of Germany with a dot for every task: 525 gaps, 535 oneway streets, 142 closed farm tracks, 681 routes beside their cycleway, 321 missing cycleways](docs/images/overview.png)

## The challenges

The name of each one leads to its page: examples, how a spot is found, what was left out, and what the checks by eye showed.

| Challenge | Question | Tasks | On MapRoulette |
| --- | --- | ---: | --- |
| [**Gaps**](docs/gaps.md) | Many people rode here. Why do routers go round? | 525 | [57655](https://maproulette.org/challenge/57655) |
| [**Oneway streets**](docs/oneways.md) | May bicycles go against the direction? | 535 | [57656](https://maproulette.org/challenge/57656) |
| [**Closed farm tracks**](docs/farm-tracks.md) | Does the sign close them to bicycles, too? | 142 | [57661](https://maproulette.org/challenge/57661) |
| [**Route beside the cycleway**](docs/sidepaths.md) | Does the cycle route belong on the cycleway? | 681 | [57662](https://maproulette.org/challenge/57662) |
| [**Missing cycleway**](docs/missing-cycleways.md) | Is a cycleway missing beside the road? | 321 | [57667](https://maproulette.org/challenge/57667) |

The first two start from rides: STADTRADELN (project MOVEBIS, TU Dresden), counted per street segment and direction. The other three compare the signed cycle routes in OSM with the tags of their ways. All of them use a fresh Geofabrik extract, and the traffic signs and images of Mapillary as evidence. Every changeset carries the hashtag of its campaign, so one can see what came of it.

The idea is the same everywhere: a script only says **where to look**, and as few tasks as possible lead to nothing. What is mapped on purpose gives no task. A mapper decides with an image or from knowing the place. “Not an Issue” is a good answer, and the task keeps it in later rounds.

A count over all 52,578 cycle routes ([`summary.json`](../../blob/results/cycle_routes/summary.json)) found more that is no challenge yet, above all 2,070 stretches on footways without `bicycle=*`.

Built after the campaigns of [vizsim/mapillary_trafficsigns](https://github.com/vizsim/mapillary_trafficsigns). Numbers and plots are from the runs of 22 to 24 December 2026, with the OSM data of 21 December.

## Run it on GitHub

1. **Search:** Actions → *Search Germany* → Run workflow (about 90 minutes of runner time). After about half an hour the task files of the first two campaigns on the branch [`results`](../../tree/results) are new. Then *Cycle routes* does the same for the other three, in about six minutes. It uses the OSM data that the first one has prepared.
2. **Token:** make one for API v3 at [maproulette.org/settings/tokens](https://maproulette.org/settings/tokens) (it starts with `mrt_`; the key of API v2 does not work), with the scopes `challenges:read` and `challenges:write`, and store it as the repository secret `MAPROULETTE_API_KEY`.
3. **Upload:** Actions → *Upload to MapRoulette*. `show` says what would happen, `upload` creates the challenge or brings it up to date, `publish` lists it publicly. Until then the search does not find it, but the page of its project shows it.
4. **Website:** Actions → *Website* puts the findings on a map, each with a link to its task and whether it is settled. A challenge that is not public yet is marked as a preview. Runs every morning and after an upload. Needs Settings → Pages → Source: GitHub Actions.

Optional secret `MAPILLARY_ACCESS_TOKEN` (starts with `MLY|`): every task then links to images instead of the Mapillary map: the newest one on which a sign close by was detected that decides the question, else one that looks at the spot. `samples.jpg` and `signs.jpg` beside the task files show some of the choice, to judge it by eye. Every task begins with whether there is an image; those without one mostly come last. A plate below “no entry” that is not for bicycles, but was taken for one, can be added to [`other-plates.csv`](resources/other-plates.csv). To add images or new texts to the last findings, run *Search Germany* with `only_tasks`.

Names, texts and hashtags of the challenges are in [`campaigns.py`](src/radluecken/campaigns.py). MapRoulette creates a challenge in the home project of the token's owner. On the website it can be moved to another one, and later uploads still find it. The project name of the home project has to stay `Home_<OSM id>`. If it was changed, nothing new can be created until the next sign-in on the website, which makes a new home project. The display name is free.

## Run it locally

Needs [uv](https://docs.astral.sh/uv/) and `osmium-tool`, about 15 GB of disk and 8 GB of memory.

```bash
uv sync
uv run radluecken fetch --signs     # rides, OSM, traffic sign detections
uv run radluecken run --jobs 2      # 166 boxes; goes on where it stopped
uv run radluecken tasks             # data/out/tasks_gaps.ndjson, tasks_oneways.ndjson
uv run radluecken upload gaps       # shows what would happen, --yes does it
uv run radluecken publish gaps      # the same
uv run radluecken website           # data/website, for any web server

# The three campaigns about cycle routes, here farm-tracks, else sidepaths or missing-cycleways:
uv run radluecken farm-tracks --known data/out/findings.json
uv run radluecken tasks --findings data/out/farm_tracks.json --out data/out/cycle_routes/farm_tracks

uv run --script scripts/figures.py  # the plots in docs/images, from all five campaigns in data/out
```

The tokens come from the environment or from a git-ignored `config.json`, with the names used in mapillary_trafficsigns: `API_KEY_MAPROULETTE`, `ACCESS_TOKEN`.

A single state is enough to try something: `run --pbf berlin-latest.osm.pbf --boundary berlin.geojson`.

## The next round

Run the search and the upload again. MapRoulette matches tasks by id, which names the OSM element and the question (`way/123@untagged`):

- a spot that is still there keeps its task and its status, also "Not an issue"
- an open task whose spot is gone is closed
- a new spot becomes a new task

The upload stops when it would close more than half of the open tasks. The challenge of a campaign is found by its metadata. Its number in `campaigns.py` is for the website: with it the challenge is on the map.

## Licences

> [!IMPORTANT]
> MOVEBIS is **CC BY-NC**, which does not fit the ODbL of OpenStreetMap. So the rides only say *where to look*. A task shows OSM elements, never the line of the rides, and asks mappers to enter only what they see on images or know from being there.

| Part | Licence |
| --- | --- |
| Code | [MIT](LICENSE) |
| Numbers of rides, in the branch `results`, in the tasks, on the website and in `docs` | MOVEBIS, CC BY-NC: Grubitzsch P., Lißner S., Huber S., Springer T., [2021] Technische Universität Dresden, Professur für Rechnernetze und Professur für Verkehrsökologie |
| OSM elements, geometries and names, outline of Germany | © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL |
| Sign detections and images | © Mapillary, CC BY-SA 4.0. The photos in `docs/images` are © the contributors named below them |
| Fonts in `website/fonts` (Barlow) | [SIL Open Font License](website/fonts/OFL.txt) |

## Code

| Module | |
| --- | --- |
| `rules` | which way may a router use, and if not, why |
| `network`, `rides`, `routing` | OSM and MOVEBIS as arrays, shortest paths (numba) |
| `gaps`, `oneway`, `cycle_routes`, `sidepaths`, `missing_cycleways` | the five searches |
| `classify`, `findings` | question for a mapper or mapped on purpose; records |
| `verify`, `evidence`, `images` | Valhalla; traffic signs and coverage; Mapillary images |
| `instructions`, `tasks`, `campaigns` | task texts, GeoJSON for API v3, names of the challenges |
| `maproulette` | client for API v3 |
| `website` | the data of the page in `website/` |
| `regions`, `search`, `cli` | boxes, the run, the commands |

`uv run pytest` runs the tests on a small made-up town, including the whole chain with Valhalla.
