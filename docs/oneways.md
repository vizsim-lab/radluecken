# Oneway streets: may bicycles go against the direction?

**Einbahnstraßen in Deutschland: Radverkehr in Gegenrichtung frei?** · [MapRoulette 57656](https://maproulette.org/challenge/57656) · 766 tasks · public since 22 December 2026 · `#missing-oneway-bicycle_ridden-routes`

Many people rode against the direction of these oneway streets, and OSM does not say whether they may: `oneway:bicycle=*` is missing. Mostly one look at the signs at the end of the street is enough.

![Four example sketches of oneway streets in Leipzig, Frankfurt, Berlin and Dorsten with the number of rides in both directions](images/oneways-examples.png)

## How a street is found

1. **Rides.** At least 20 rides against the direction, and at least a quarter of all.
2. **OSM.** `oneway=yes` without `oneway:bicycle=*`. Main roads are left out: there, rides against the direction are mostly rides on the wrong side.
3. **Signs.** The images of both ends are asked: “no entry” (267) hangs where one drives out, the oneway sign (220) where one drives in.

![Histogram of the share of riders who go against the direction](images/oneways-shares.png)

In 348 of the 766 streets more people rode against the direction than along it. In 73 of them all did. There the direction may have changed since 2020, or it is wrong in OSM.

## What the signs say

Mapillary seldom reads the plate below a sign, but it nearly always marks that there is one. So up to three images of a sign vote on it. “No entry” with nothing below it means that OSM is right, and there is no task, unless the image is older than three years or a sign for a cycleway stands close by. 71 streets were left out that way.

![Signs close up: six times “no entry” with a plate below it, six times without](images/oneways-signs.jpg)

*Images: © the Mapillary contributors named below them, CC BY-SA 4.0.*

| Looked at | Found |
| --- | --- |
| 165 signs with nothing below | none had a plate for bicycles after all |
| 85 signs with something below | 46 were clearly free for bicycles; the rest were plates for buses and trams, other signs, or too blurred to tell |

High priority goes to streets where something hangs below the sign. For 636 streets there is an image. The tasks of the others begin with “🚫 Kein Mapillary-Bild” (no image) and are for people who know the place.

## What to keep in mind

- Not every street is free. “Not an Issue” is a good answer, and the task keeps it in later rounds.
- The rides were recorded until 2020. They only say where to look and are no source for OSM.

[All challenges](../README.md) · Code: [`oneway`](../src/radluecken/oneway.py), [`images`](../src/radluecken/images.py) · Numbers and plots: OSM of 21 December 2026, rides: MOVEBIS, CC BY-NC
