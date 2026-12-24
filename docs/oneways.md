# Oneway streets: may bicycles go against the direction?

**Einbahnstraßen in Deutschland: Radverkehr in Gegenrichtung frei?** · [MapRoulette 57656](https://maproulette.org/challenge/57656) · 535 tasks · public since 22 December 2026 · `#missing-oneway-bicycle_ridden-routes`

Many people rode against the direction of these oneway streets, and OSM does not say whether they may: `oneway:bicycle=*` is missing. Mostly one look at the signs at the end of the street is enough.

![Four example sketches of oneway streets in Leipzig, Frankfurt, Berlin and Dorsten with the number of rides in both directions](images/oneways-examples.png)

## How a street is found

1. **Rides.** At least 20 rides against the direction, and at least a quarter of all.
2. **OSM.** `oneway=yes` without `oneway:bicycle=*`. Main roads are left out: there, rides against the direction are mostly rides on the wrong side.
3. **Signs.** The images of both ends are asked: “no entry” (267) hangs where one drives out, the oneway sign (220) where one drives in.
4. **Clues.** Where no sign is known, something else has to speak for the street.

![Bars: 535 became a task, at 155 “no entry” has no plate for bicycles, for 139 nothing speaks, 8 are oneway for some time only](images/oneways-left-out.png)

## What the rides cannot tell

People go against the direction where they may and where they may not. The data only know the street and the direction, so someone on the sidewalk counts like someone on the road. Of the 263 streets whose signs are known, 41 % are open to bicycles, and that hardly depends on how many rode against the direction. In Berlin it is 24 %, elsewhere 45 %.

![Three bar charts of the share of open streets: it hardly changes with the share of wrong-way rides, but rises from 23 % to 60 % with the share of open streets around, and from 22 % to 65 % with the clues together](images/oneways-clues.png)

The place tells more. So one clue each counts

- for 30 %, 45 % and 60 % of the streets around that are open in OSM (within 4 km, only those that many rode against),
- for a cycle route along the street.

A larger road takes one away (`tertiary`, `unclassified`, or 50 km/h). Without a sign and without a clue there is no task. That costs something: about 30 of the 139 streets left out this way should be open, too. Every run prints whether the clues still work.

## What the signs say

Mapillary seldom reads the plate below a sign, but it marks that something hangs there. Below “no entry” that is mostly a plate, below the oneway sign mostly “no stopping”. So only what has the shape of a plate counts: a rectangle right below the sign and about as wide. Up to three images of a sign vote on it.

![Signs close up: six with a plate for bicycles, six with something else: no stopping, a taxi stand, hydrants, trams, buses, no bicycles](images/oneways-signs.jpg)

*Images: © the Mapillary contributors named below them, CC BY-SA 4.0.*

124 signs with something below were looked at:

| What it is | Signs | Taken for a plate |
| --- | ---: | ---: |
| plate for bicycles | 57 | 55 |
| plate for buses or trams | 11 | 9 |
| no stopping, hydrants, parking and others | 42 | 0 |
| too blurred to tell | 11 | 10 |
| sign of a cycleway | 3 | 1 |

Plates for buses and trams look the same. Those that someone has read are in [`other-plates.csv`](../resources/other-plates.csv) and do not count.

“No entry” without a plate for bicycles means that OSM is right, and there is no task. Of 165 such signs none had one after all. The image may be five years old at most: since November 2021 streets with 30 km/h should be opened wherever there is room.

High priority goes to streets with a plate or with a sign for bicycles close by. Then come those with two clues and more. For 438 streets there is an image. The tasks of the others begin with “🚫 Kein Mapillary-Bild” (no image) and come last.

## What to keep in mind

- At 108 streets a plate or a sign for bicycles speaks for it. Of the other 427 about half should be open, judging by the streets whose signs are known. “Not an Issue” is a good answer, and the task keeps it in later rounds.
- The rides were recorded until 2020. Since then a street may have become a oneway street. They only say where to look and are no source for OSM.
- A street whose note speaks of works or a detour gives no task.

[All challenges](../README.md) · Code: [`oneway`](../src/radluecken/oneway.py), [`images`](../src/radluecken/images.py), [`tasks`](../src/radluecken/tasks.py) · Numbers and plots: OSM of 21 December 2026, rides: MOVEBIS, CC BY-NC
