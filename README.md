# radluecken

Finds places in Germany where many people rode a bicycle but routers on today's OpenStreetMap network have to go round, and turns them into **MapRoulette tasks**.

**[To the map of all spots →](https://vizsim-lab.github.io/radluecken/)**

The rides come from STADTRADELN (project MOVEBIS, TU Dresden), counted per street segment and direction. The network is a fresh Geofabrik extract. Built after the campaigns of [vizsim/mapillary_trafficsigns](https://github.com/vizsim/mapillary_trafficsigns).

| Campaign | A task is | Typical fix |
| --- | --- | --- |
| `gaps` | a spot with 50 rides or more where the route breaks today and Valhalla takes a detour, too | `bicycle=*` on a crossing, a shared node, a barrier that is gone |
| `oneways` | a oneway street with 20 rides or more against the direction, a quarter of all, and no `oneway:bicycle=*` | `oneway:bicycle=no`, if the signs say so |
| `farm_tracks` | a farm track that a signed cycle route follows and OSM closes to bicycles, where the sign is known ([more](#farm-tracks-on-cycle-routes)) | `motor_vehicle=agricultural` instead of `vehicle=agricultural` |
| `sidepaths` | a road that a signed cycle route follows and OSM closes to bicycles, because the cycleway beside it is compulsory ([more](#cycle-routes-beside-their-cycleway)) | take the road out of the route and put the cycleway in |

- **MapRoulette challenge for the gaps:** [57655](https://maproulette.org/challenge/57655), changeset hashtag `#missing-bike-link_ridden-routes`
- **MapRoulette challenge for the oneway streets:** [57656](https://maproulette.org/challenge/57656), changeset hashtag `#missing-oneway-bicycle_ridden-routes`
- **MapRoulette challenge for the farm tracks:** [57661](https://maproulette.org/challenge/57661), changeset hashtag `#closed-farm-track_cycle-routes`
- **MapRoulette challenge for the routes beside their cycleway:** [57662](https://maproulette.org/challenge/57662), changeset hashtag `#route-beside-cycleway_cycle-routes`

The first two are public since 22 December 2026, the other two are still unlisted.

The run of that day (OSM of the day before) tested 3 million points on ridden paths and left **525 gaps**: 267 footways without `bicycle=*`, 137 ways closed by `vehicle=*` or `access=*` (mostly farm tracks tagged `vehicle=agricultural`), 55 spots with no way at all, 45 barriers and old closures, 21 others. 84 of them are on a signed cycle route. Plus **766 oneway streets**; 71 more were left out because the signs already say that bicycles have to obey the direction. For 929 of the 1,291 spots there is a Mapillary image.

## How a gap is found

1. **Paths.** The segments are put together again to paths people rode, at every node along the strongest flow.
2. **Test.** Can a bicycle router get along the path on today's network? Points every 60 m; a detour of more than 25 % + 150 m fails. The failing stretch is narrowed down.
3. **Way beside it?** With 60 m of reach and 150 m more on both ends the test is repeated. If it passes, there is a usable way on the other side of the road, and nothing to do.
4. **Cause.** A second search may use closed ways and jump up to 15 m. The rules it breaks along the ridden line are the cause: the OSM element a mapper has to look at.
5. **On purpose?** `bicycle=no`, steps, a sign DE:239 or DE:250 on the way, hours for bicycles (`bicycle:conditional`), works someone looked after within a year: the map is right, no task.
6. **Second opinion.** Valhalla, built from the same extract, has to take a detour as well. The task links to that route on openstreetmap.org.

Matching ways one to one does not work: the rides were snapped to the OSM network of about 2020, and only a quarter of the ridden segments in Berlin still lies on identical nodes.

## Farm tracks on cycle routes

This campaign works without rides, only with OSM and Mapillary. A way cannot be signposted for bicycles and closed to them, so one of the two is wrong, or the sign is. What decides is whether “no vehicles” (250) or “no motor vehicles” (260) hangs at the entrance.

1. **Search.** All ways of the relations `route=bicycle` that `vehicle=*` or `access=*` closes for agriculture or forestry; ways in a row are one spot. Left out are those with a sign DE:250 in OSM, with a note that explains the closure, and those a gap asks about already.
2. **Entrances.** The ends of the spot and the places where a street meets it, each with the direction in which one looks at the sign.
3. **Evidence** from [data.vizsim.de](https://data.vizsim.de/): the traffic signs that Mapillary detected at an entrance or right beside the way, and whether it has images of the way itself.
4. **A task only where a sign is known**, from Mapillary or from `traffic_sign=*`. In the first run that was one out of seven. Images alone do not help: where no sign was detected, hardly any image shows one (one of 48 looked at). Of the 142 signs it did detect 140 were read right.

High priority goes to signs that let bicycles in, medium to “no vehicles”, where a plate for bicycles may hang below.

The workflow *Cycle routes* writes the result to `cycle_routes/farm_tracks/`. *Upload to MapRoulette* takes it from there.

## Cycle routes beside their cycleway

`bicycle=use_sidepath` on a road says that the cycleway beside it is compulsory. A signed cycle route cannot run on that road, but many relations still do, mostly because the cycleway was mapped later. This campaign needs only OSM and Mapillary, too.

1. **Search.** Roads in the relations `route=bicycle` that `use_sidepath` closes in every direction the route takes (its roles count). Roads in a row with the same routes are one spot. Left out are pieces of less than 100 m, roundabouts, and relations with a name but no `network=*`: those are races and private tours.
2. **The cycleway.** For each direction the best way from one end of the road to the other over everything that is open to bicycles within 40 m, on the right-hand side if there is one on both. It has to be a cycleway for 60 % at least and must not be much longer than the road. Without one there is no task.
3. **What goes into the route.** If both directions share the way, that is a plain swap. Otherwise each direction has ways of its own, and the task names the role of each (`forward`, `backward`).
4. **Evidence** from [data.vizsim.de](https://data.vizsim.de/): a blue sign (237, 240, 241) that Mapillary detected within 8 m of the cycleway. The task links to the newest image of it.

High priority goes to a cycleway for both directions with a blue sign, from Mapillary or from `traffic_sign=*`. Roads with a cycleway of their own for each direction come last: they make the route double, and not every mapper wants that.

The first run (OSM of 21 December 2026) found **681 roads**, 428 km together: 459 with one cycleway for both directions, 188 with one for each, 34 where the route takes only one direction. A blue sign is known for 516 of them, and on 180 of the cycleways there is already another cycle route. Of 160 detected signs looked at none was something else, only the number was wrong twice and three were too blurred to tell.

## Run it on GitHub

1. **Search:** Actions → *Search Germany* → Run workflow (about 90 minutes of runner time). After about half an hour the task files on the branch [`results`](../../tree/results) are new.
2. **Token:** make one for API v3 at [maproulette.org/settings/tokens](https://maproulette.org/settings/tokens) (it starts with `mrt_`; the key of API v2 does not work), with the scopes `challenges:read` and `challenges:write`, and store it as the repository secret `MAPROULETTE_API_KEY`.
3. **Upload:** Actions → *Upload to MapRoulette*. `show` says what would happen, `upload` creates the challenge or brings it up to date, `publish` lists it publicly. Until then only people with the link see it.

4. **Website:** Actions → *Website* puts the findings on a map, each with a link to its task and whether it is settled. Runs every morning and after an upload. Needs Settings → Pages → Source: GitHub Actions.

High priority goes to spots with a clue that bicycles may pass: a signed cycle route (`route=bicycle`) runs there, Mapillary has seen a sign 237, 240, 241, 1022-10 or 1000-33, or something hangs below the sign at the end of a oneway street.

Optional secret `MAPILLARY_ACCESS_TOKEN` (starts with `MLY|`): every task then links to images instead of the Mapillary map: the newest one on which a sign close by was detected that decides the question, else one that looks at the spot. For a oneway street that is one of each end, because there hang the signs: "no entry" (267) where one drives out, the oneway sign (220) where one drives in, both seen from their front. `samples.jpg` on the branch `results` shows some of the choice.

The images also sort out oneway streets. Mapillary seldom reads the plate below a sign, but it nearly always marks that there is one. So up to three images of a sign vote on it: "no entry" with nothing below it means that OSM is right, and there is no task (`tasks.answered`), unless the image is older than three years or a sign for a cycleway stands close by. Read by eye, none of the 165 signs without a plate had one for bicycles after all. `signs.jpg` shows both groups close up.

 Spots without an image are marked as "only with local knowledge" and come last. To add images or new texts to the last findings, run *Search Germany* with `only_tasks`.

The changesets of each campaign carry a hashtag of their own (`campaigns.py`). The challenges are created in the home project of the token's owner and can be moved to another one on the website; later uploads still find them.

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
```

The tokens come from the environment or from a git-ignored `config.json`, with the names used in mapillary_trafficsigns: `API_KEY_MAPROULETTE`, `ACCESS_TOKEN`.

A single state is enough to try something: `run --pbf berlin-latest.osm.pbf --boundary berlin.geojson`.

## The next round

Run the search and the upload again. MapRoulette matches tasks by id, which names the OSM element and the question (`way/123@untagged`):

- a spot that is still there keeps its task and its status, also "Not an issue"
- an open task whose spot is gone is closed
- a new spot becomes a new task

The upload stops when it would close more than half of the open tasks. The challenge of a campaign is found by its metadata. Its number in `campaigns.py` is only for the links on the website.

## Licences

> [!IMPORTANT]
> MOVEBIS is **CC BY-NC**, which does not fit the ODbL of OpenStreetMap. So the rides only say *where to look*. A task shows OSM elements, never the line of the rides, and asks mappers to enter only what they see on images or know from being there.

| Part | Licence |
| --- | --- |
| Code | [MIT](LICENSE) |
| Numbers of rides, in the branch `results`, in the tasks and on the website | MOVEBIS, CC BY-NC: Grubitzsch P., Lißner S., Huber S., Springer T., [2021] Technische Universität Dresden, Professur für Rechnernetze und Professur für Verkehrsökologie |
| OSM elements, geometries and names, outline of Germany | © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL |
| Sign detections and images | © Mapillary, CC BY-SA 4.0 |
| Fonts in `website/fonts` (Barlow) | [SIL Open Font License](website/fonts/OFL.txt) |

## What to keep in mind

- Rides were recorded until 2020 and snapped to the OSM network of that time. A way that was never in OSM is not found.
- People also ride where it is not allowed. “No” is a valid answer: “Not an Issue” is enough, the task keeps that status in later rounds.
- `traffic_sign=*` is believed. A wrong sign on a way hides a gap.
- A oneway street needs its rides on its own way. Main roads are left out, because there rides against the direction are mostly rides on the wrong side.

## Code

| Module | |
| --- | --- |
| `rules` | which way may a router use, and if not, why |
| `network`, `rides`, `routing` | OSM and MOVEBIS as arrays, shortest paths (numba) |
| `gaps`, `oneway`, `cycle_routes`, `sidepaths` | the four searches |
| `classify`, `findings` | question for a mapper or mapped on purpose; records |
| `verify`, `evidence`, `images` | Valhalla; traffic signs and coverage; Mapillary images |
| `instructions`, `tasks`, `campaigns` | task texts, GeoJSON for API v3, names of the challenges |
| `maproulette` | client for API v3 |
| `website` | the data of the page in `website/` |
| `regions`, `search`, `cli` | boxes, the run, the commands |

`uv run pytest` runs the tests on a small made-up town, including the whole chain with Valhalla.
