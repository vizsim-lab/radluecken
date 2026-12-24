# Gaps: many people rode here, routers go round

**Radlücken in Deutschland: Hier fahren Router Umwege** · [MapRoulette 57655](https://maproulette.org/challenge/57655) · 525 tasks · public since 22 December 2026 · `#missing-bike-link_ridden-routes`

People rode through, but a bicycle router on today's OpenStreetMap network cannot. Often it is only a detail: a crossing lacks its `bicycle=*`, two ways do not share a node, or a barrier is long gone. Half of the gaps cost a detour of more than 625 m, one in ten about 2 km and more.

![Six example sketches: footways without bicycle, a closed farm track, nothing drawn across a road, a path that does not touch the road, a barrier, an old building site](images/gaps-examples.png)

*“293 m, now 1,607 m” means: people rode 293 m from one circle to the other, Valhalla needs 1,607 m.*

## How a gap is found

1. **Paths.** The rides of STADTRADELN (project MOVEBIS, recorded until 2020) are counts per street segment and direction. They are put together again to paths people rode, at every node along the strongest flow.
2. **Test.** Can a bicycle router get along the path on today's network? Points every 60 m; a detour of more than 25 % + 150 m fails. The failing stretch is narrowed down.
3. **Way beside it?** With 60 m of reach and 150 m more on both ends the test is repeated. If it passes, there is a usable way on the other side of the road, and nothing to do.
4. **Cause.** A second search may use closed ways and jump up to 15 m. The rules it breaks along the ridden line are the cause: the OSM element a mapper has to look at.
5. **On purpose?** `bicycle=no`, steps, a sign DE:239 or DE:250 on the way, hours for bicycles (`bicycle:conditional`), works someone looked after within a year: the map is right, no task.
6. **Second opinion.** Valhalla, built from the same extract, has to take a detour as well. The task links to that route on openstreetmap.org.

Matching ways one to one does not work: the rides were snapped to an [OSM network of February 2019](https://gdk.gdi-de.org/geonetwork/srv/api/records/577101943837442048), and only a quarter of the ridden segments in Berlin still lies on identical nodes.

![Bars: 525 became a task, 2,127 had fewer than 50 rides, 648 are mapped that way on purpose, at 644 Valhalla takes no detour, 309 are oneway streets, 245 are works](images/gaps-left-out.png)

## What is in the way

![Bars: 267 footways without bicycle, 137 closed ways, 67 without a way or a connection, 45 barriers and old closures, 9 others](images/gaps-kinds.png)

![Three maps of Germany: paths without bicycle, closed ways, other gaps](images/gaps-map.png)

Closed ways are mostly farm tracks tagged `vehicle=agricultural`, and most of those are in the south-west. 84 of the 525 gaps are on a signed cycle route.

## What comes first

High priority goes to spots with a clue that bicycles may pass: a signed cycle route runs there, or Mapillary has seen a sign 237, 240, 241, 1022-10 or 1000-33. After that count the number of riders, and whether a short piece breaks the route. For 293 gaps there is a Mapillary image. The tasks of the others begin with “🚫 Kein Mapillary-Bild” (no image) and come last.

![Six images that tasks link to](images/gaps-photos.jpg)

*Images: © the Mapillary contributors named below them, CC BY-SA 4.0.*

## What to keep in mind

- A way that was never in OSM is not found, because the rides were snapped to the network of their time.
- People also ride where it is not allowed. “Not an Issue” is a good answer, and the task keeps it in later rounds.
- `traffic_sign=*` is believed. A wrong sign on a way hides a gap.
- The rides are CC BY-NC and no source for OSM. The sketches show OSM and the two ends that were asked, never the line of the rides.

[All challenges](../README.md) · Code: [`gaps`](../src/radluecken/gaps.py), [`classify`](../src/radluecken/classify.py), [`verify`](../src/radluecken/verify.py) · Numbers and plots: OSM of 21 December 2026
