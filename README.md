# Results of the last searches

Gaps and oneway streets are written by the workflow *Search Germany*, the three campaigns about cycle routes in `cycle_routes/` by the workflow *Cycle routes*. Every run replaces its own files, and the branch has no history. How they come about: [README on `main`](../../tree/main).

- `findings.json`: every spot with the OSM elements in question, the ways around it and what is known about it
- `tasks_<campaign>.ndjson`: those that are a question, as MapRoulette tasks, one GeoJSON feature per line
- `samples.jpg`: some of the images the tasks link to, to judge the choice by eye
- `signs.jpg`: signs close up, to see what they say about bicycles
- `log.txt`: how many spots were found, and why others are none

`cycle_routes/summary.json` is no campaign: it counts every spot in Germany where a signed cycle route does not fit the tags of its way, with the OSM data of 21 December 2026. `cycle_routes/spots.ndjson.gz` lists them (`scripts/count_cycle_routes.py`).

## Licences

| Part | Licence |
| --- | --- |
| OSM elements, tags, geometries, place names | © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL 1.0 |
| At gaps and oneway streets the numbers of rides (`rides`, `along`, `against`, `share`) and the two ends of `route` | MOVEBIS, CC BY-NC: Grubitzsch P., Lißner S., Huber S., Springer T., [2021] Technische Universität Dresden, Professur für Rechnernetze und Professur für Verkehrsökologie |
| `signs`, `look_at` and `images` | © Mapillary, CC BY-SA 4.0 |
| Pictures in `samples.jpg` and `signs.jpg` | © the Mapillary contributors named below them, CC BY-SA 4.0 |

The rides are a hint where to look and **no source for OpenStreetMap**: CC BY-NC does not fit the ODbL.
