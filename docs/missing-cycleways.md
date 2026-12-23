# Is a cycleway missing beside the road?

**Radrouten in Deutschland: Fehlt hier der Radweg neben der Straße?** · [MapRoulette 57667](https://maproulette.org/challenge/57667) · 321 tasks · public since 23 December 2026 · `#missing-cycleway_cycle-routes`

`cycleway:right=separate` on a road says that its cycleway is mapped beside it as a way of its own, and so does `bicycle=use_sidepath`. Along these signed cycle routes nothing is there, or only a path that is not open to bicycles. So one of three things is the case: the cycleway is missing on the map, the tags of the path beside the road are wrong, or the tag of the road is.

![Six example sketches: signs at both ends but nothing drawn, cycleways that go on at both ends, a path without bicycle, paths on both sides, a footway closed to bicycles with a blue sign, missing on both sides](images/missing-cycleways-examples.png)

## How a stretch is found

This challenge needs only OSM and Mapillary, no rides.

1. **Search.** Roads on signed cycle routes that say their cycleway is mapped beside them. Those are 16,425 roads, 1,830 km together. `bicycle=use_sidepath` counts only where the road has no `cycleway=*` that says otherwise.
2. **Look to the side.** Every 10 m: which way runs along the road within 30 m, on the side that the tag names? If a road does not name one, a cycleway on either side will do. A stretch without one has to be 50 m long, shorter ones are mostly crossings.
3. **What is there instead?** A path without `bicycle=*`, a footway closed to bicycles (`bicycle=no` or DE:239), or nothing.
4. **No question after all?** There is no task where a cycleway on the other side leads in both directions, where one swings away from the road and comes back, or where a side road or a track runs along it.
5. **Evidence** from [data.vizsim.de](https://data.vizsim.de/): the signs that Mapillary detected within 8 m of where the cycleway should be.

![Bars: 321 are a task, 170 have a cycleway for both directions on the other side, 36 a side road or track, at 18 it swings away, at 7 it is further away](images/missing-cycleways-left-out.png)

![Three maps of Germany: a path without bicycle beside the road, nothing at all, a footway closed to bicycles](images/missing-cycleways-map.png)

The 321 stretches are 82 km together, half of them longer than 170 m. In 81 the cycleway is missing on both sides of the road.

## What comes first

High priority goes to stretches where there most likely is a cycleway: with a blue sign from Mapillary (55) or in OSM, or where a cycleway goes on at both ends (71). And to the 28 roads that are closed to bicycles themselves, because there a router cannot get through at all. For 273 stretches there is an image.

## What the checks showed

Is the cycleway really there? Of 64 images without a detected sign that were looked at, 23 show a way beside the road that may well be one, 23 show none or only an ordinary sidewalk, and 18 do not tell. So the question is an open one, and one image is not always enough. The aerial imagery of the editor helps, too.

![Images of roads: four with a cycleway beside them, four without, two that are hard to tell](images/missing-cycleways-photos.jpg)

![Signs close up: six at cycleways that are not on the map, three with “Ende” below them, three at sidewalks](images/missing-cycleways-signs.jpg)

*Images: © the Mapillary contributors named below them, CC BY-SA 4.0.*

| Looked at | Found |
| --- | --- |
| 59 detected blue signs | 56 were right, 2 had the wrong number (240 read as 237), 1 was too blurred to tell |
| the plates below them | 9 say “Ende”: the cycleway ends there, which the detection does not know. The task says so. |
| about 170 sketches like those above | in none of them the cycleway was on the map after all |

## What to keep in mind

- A cycleway directly behind the kerb does not have to be a way of its own. There `cycleway:right=track` is the right tag.
- The route itself stays as it is. Whether it belongs on the cycleway is a [question of its own](sidepaths.md).

[All challenges](../README.md) · Code: [`missing_cycleways`](../src/radluecken/missing_cycleways.py) · Numbers and plots: OSM of 21 December 2026
