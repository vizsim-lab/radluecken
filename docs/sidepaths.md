# Cycle routes beside their cycleway

**Radrouten in Deutschland: Gehört die Route auf den Radweg daneben?** · [MapRoulette 57662](https://maproulette.org/challenge/57662) · 681 tasks · public since 23 December 2026 · `#route-beside-cycleway_cycle-routes`

`bicycle=use_sidepath` on a road says that the cycleway beside it is compulsory. A signed cycle route cannot run on that road, but many relations still do, mostly because the cycleway was mapped later. A router that follows the relation gets stuck there.

![Four example sketches: two with one cycleway for both directions, one with a cycleway for each, one where the route leads in one direction only](images/sidepaths-examples.png)

## How a road is found

This challenge needs only OSM and Mapillary, no rides.

1. **Search.** Roads in the relations `route=bicycle` that `use_sidepath` closes in every direction the route takes (its roles count). Roads in a row with the same routes are one spot. Left out are pieces of less than 100 m, roundabouts, and relations with a name but no `network=*`: those are races and private tours.
2. **The cycleway.** For each direction the best way from one end of the road to the other over everything that is open to bicycles within 40 m, on the right-hand side if there is one on both. It has to be a cycleway for 60 % at least and must not be much longer than the road. Without one there is no task.
3. **What goes into the route.** If both directions share the way, that is a plain swap. Otherwise each direction has ways of its own, and the task names the role of each (`forward`, `backward`).
4. **Evidence** from [data.vizsim.de](https://data.vizsim.de/): a blue sign (237, 240, 241) that Mapillary detected within 8 m of the cycleway. The task links to the newest image of it.

![Bars: 681 became a task, 616 are shorter than 100 m, 76 have no cycleway from end to end, 18 are roundabouts](images/sidepaths-left-out.png)

![Three maps of Germany: one cycleway for both directions, one for each, route in one direction only](images/sidepaths-map.png)

The 681 roads are 428 km together. Most of them are in the north-west, with a cluster in East Westphalia. On 180 of the cycleways there is already another cycle route.

## What comes first

High priority goes to a cycleway for both directions with a blue sign, from Mapillary or from `traffic_sign=*`. A blue sign is known for 516 roads. Roads with a cycleway of their own for each direction come last: they make the route double, and not every mapper wants that.

## What the checks showed

![Signs close up: six blue signs, two with the wrong number, three too blurred to tell](images/sidepaths-signs.jpg)

*Images: © the Mapillary contributors named below them, CC BY-SA 4.0.*

| Looked at | Found |
| --- | --- |
| 160 detected signs | 155 were right, 2 had the wrong number, 3 were too blurred to tell |
| about 100 sketches like those above | the way beside the road was the right one |

## What to keep in mind

- One needs to know how to edit a relation. The challenge is rated “expert” for that.
- The proposal comes from OSM alone. If the blue sign is gone, the cycleway is no longer compulsory: then the tag of the road is wrong, not the route.

[All challenges](../README.md) · Code: [`sidepaths`](../src/radluecken/sidepaths.py) · Numbers and plots: OSM of 21 December 2026
