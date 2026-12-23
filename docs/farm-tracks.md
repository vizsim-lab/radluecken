# Closed farm tracks: does the sign close them to bicycles, too?

**Radrouten in Deutschland: Sperrt das Schild am Feldweg auch Fahrräder?** · [MapRoulette 57661](https://maproulette.org/challenge/57661) · 142 tasks · public since 23 December 2026 · `#closed-farm-track_cycle-routes`

A signed cycle route follows a farm track, but in OSM the track is closed to all vehicles, for example with `vehicle=agricultural`. That cannot both be right. What decides is the sign at the entrance: “no vehicles” (250) closes the way to bicycles, too, “no motor vehicles” (260) does not. In the second case `motor_vehicle=agricultural` is the right tag, and routers can follow the route again.

![Four example sketches: a track with sign 260, one with 250 and a plate for bicycles, one with 240, one with 250 alone](images/farm-tracks-examples.png)

## How a track is found

This challenge works without rides, only with OSM and Mapillary.

1. **Search.** All ways of the relations `route=bicycle` that `vehicle=*` or `access=*` closes for agriculture or forestry. Ways in a row are one spot. Left out are those with a sign DE:250 in OSM, those with a note that explains the closure, and those a [gap](gaps.md) asks about already.
2. **Entrances.** The ends of the spot and the places where a street meets it, each with the direction in which one looks at the sign.
3. **Evidence** from [data.vizsim.de](https://data.vizsim.de/): the traffic signs that Mapillary detected at an entrance or right beside the way, and whether it has images of the way itself.
4. **A task only where a sign is known**, from Mapillary or from `traffic_sign=*`. That is one track out of seven.

![Bars: 142 became a task, 846 have no known sign, 245 have a sign in OSM that closes them, 50 are asked about already](images/farm-tracks-left-out.png)

![Two maps of Germany: tracks whose sign lets bicycles in, tracks with “no vehicles”](images/farm-tracks-map.png)

Five out of six are in the south. High priority goes to the 80 tracks whose sign lets bicycles in, medium to the 62 with “no vehicles”, where a plate for bicycles may hang below.

## What the checks showed

![Signs close up: six that let bicycles in, six that close the way to all vehicles](images/farm-tracks-signs.jpg)

*Images: © the Mapillary contributors named below them, CC BY-SA 4.0.*

| Looked at | Found |
| --- | --- |
| 142 detected signs | 140 were read right |
| 48 images where no sign was detected | only one showed a sign after all |

So images alone do not help, and the 846 tracks without a known sign stay out until somebody maps or photographs one.

## What to keep in mind

- That a cycle route follows a track is a hint, no proof. Some signs really close the way, and then the route is wrong.
- “Not an Issue” is a good answer where the sign is 250 and nothing hangs below it.

[All challenges](../README.md) · Code: [`cycle_routes`](../src/radluecken/cycle_routes.py), [`evidence`](../src/radluecken/evidence.py) · Numbers and plots: OSM of 21 December 2026
