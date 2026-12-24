# /// script
# requires-python = ">=3.12"
# dependencies = ["brotli>=1.1", "fonttools>=4.50", "matplotlib>=3.9", "numpy>=2", "pillow>=11", "shapely>=2.1"]
# ///
"""The plots in docs/images: maps, bars and example sketches.

    uv run --script scripts/figures.py [FOLDER]

FOLDER holds the files of the branch "results", without it that is data/out.
The numbers come from the findings of the five campaigns, the sketches from docs/images/examples.json. There
every example has its surroundings with it, in metres from its middle, so no OSM extract is needed.
The sheets of photos (*-photos.jpg, *-signs.jpg) are cut from those of scripts/contact_sheet.py.
"""

import gzip
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as effects
import matplotlib.pyplot as plt
import numpy as np
import shapely
from fontTools.ttLib import TTFont
from matplotlib.font_manager import FontProperties
from PIL import Image
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "images"
RED, BLUE, AMBER = "#d0021b", "#00589c", "#c98500"  # the first two as on the website
INK, SOFT, PANEL, CASING, PATH, QUIET = "#12202b", "#52626f", "#eef2f4", "#b4c0c9", "#8d9ba6", "#c3ccd3"
WIDE, DPI = 10.0, 120  # inches; 1,200 pixels are enough for any phone
OSM, RIDES = "© OpenStreetMap contributors, ODbL", "Rides: MOVEBIS, TU Dresden, CC BY-NC"
STREET_M = {2: 9.5, 1: 6.5}  # how wide a main road and a street are drawn


def fonts() -> dict[str, FontProperties]:
    """The fonts of the website, unpacked for matplotlib."""
    folder, out = Path(tempfile.mkdtemp()), {}
    names = {"text": "barlow-latin-400", "bold": "barlow-latin-600", "head": "barlow-semi-condensed-latin-700"}
    for use, name in names.items():
        font = TTFont(ROOT / "website" / "fonts" / f"{name}-normal.woff2")
        font.flavor = None
        font.save(folder / f"{name}.ttf")
        out[use] = FontProperties(fname=folder / f"{name}.ttf")
    return out


FONT = fonts()


def write(ax, x, y, text, size, use="text", color=INK, **more):
    return ax.text(x, y, text, fontproperties=FONT[use], fontsize=size, color=color, **more)


def figure(height: float):
    return plt.figure(figsize=(WIDE, height), facecolor="white")


def save(fig, name: str, credit: str) -> None:
    fig.text(0.012, 0.06 / fig.get_figheight(), credit, fontproperties=FONT["text"], fontsize=11, color=SOFT)
    file = OUT / f"{name}.png"
    fig.savefig(file, dpi=DPI)
    plt.close(fig)
    Image.open(file).convert("RGB").quantize(128, dither=Image.Dither.NONE).save(file)
    print(f"{file.relative_to(ROOT)}: {file.stat().st_size // 1024} KB")


# --- Maps --------------------------------------------------------------------


def germany() -> list[np.ndarray]:
    with gzip.open(ROOT / "resources" / "OSMB-germany.geojson.gz") as f:
        outline = shapely.simplify(shape(json.load(f)["features"][0]["geometry"]), 0.01)
    return [np.array(p.exterior.coords) for p in getattr(outline, "geoms", [outline]) if p.area > 0.002]


def maps(name: str, panels, across: int, credit: str = OSM) -> None:
    """One map of Germany for each of the panels (title, records)."""
    gap, top = 0.25, 0.95
    wide = (WIDE - 0.24 - gap * (across - 1)) / across
    high = wide * 1.33
    rows = -(-len(panels) // across)
    fig = figure(rows * (top + high) + 0.35)
    land, small = germany(), across > 2
    for n, (title, records) in enumerate(panels):
        row, column = divmod(n, across)
        left = 0.12 + column * (wide + gap)
        if row == rows - 1:  # the last row stands in the middle
            left += (across * rows - len(panels)) * (wide + gap) / 2
        bottom = fig.get_figheight() - (row + 1) * (top + high)
        ax = fig.add_axes([left / WIDE, bottom / fig.get_figheight(), wide / WIDE, high / fig.get_figheight()])
        for ring in land:
            ax.fill(*ring.T, facecolor=PANEL, edgecolor=CASING, lw=0.8, zorder=1)
        points = np.array([(r["lon"], r["lat"]) for r in records]).T
        ax.scatter(*points, s=11 if small else 20, c=RED, alpha=0.55, lw=0, zorder=3)
        for city, lon, lat in (
            ("Berlin", 13.4, 52.52),
            ("Hamburg", 10, 53.55),
            ("Köln", 6.96, 50.94),
            ("München", 11.58, 48.14),
        ):
            ax.plot(lon, lat, "o", ms=4, mfc="white", mec=INK, mew=1.1, zorder=5)
            halo = [effects.withStroke(linewidth=3, foreground="white")]
            write(ax, lon + 0.2, lat, city, 10 if small else 12, zorder=6, va="center", path_effects=halo)
        ax.set(xlim=(5.7, 15.2), ylim=(47.15, 55.15), aspect="auto")
        ax.axis("off")
        write(ax, 0, 1.0 + 0.42 / high, f"{len(records):,}", 26, "head", transform=ax.transAxes)
        write(ax, 0, 1.0 + 0.1 / high, title, 14 if small else 16, "bold", SOFT, transform=ax.transAxes)
    save(fig, name, credit)


# --- Bars --------------------------------------------------------------------


def bars(name: str, rows, credit: str = OSM, unit: str = "") -> None:
    """Rows of (label, number, whether it is what the picture is about)."""
    step = 0.72
    fig = figure(len(rows) * step + 0.5)
    ax = fig.add_axes([0.012, 0.4 / fig.get_figheight(), 0.976, 1 - 0.5 / fig.get_figheight()])
    most = max(number for _, number, _ in rows)
    ax.set(xlim=(0, most * 1.13), ylim=(len(rows), 0))
    ax.axis("off")
    for y, (label, number, main) in enumerate(rows):
        ax.barh(y + 0.7, number, 0.34, color=RED if main else QUIET, zorder=2)
        write(ax, 0, y + 0.43, label, 16, "bold" if main else "text")
        write(ax, number + most * 0.012, y + 0.7, f"{number:,}{unit}", 16, "bold", va="center_baseline")
    save(fig, name, credit)


def rates(name: str, title: str, panels, credit: str) -> None:
    """Of how many streets the signs let bicycles in. Panels of (title, whether it helps to tell them, bins),
    each bin a label and what the signs of its streets say."""
    gap, top, foot, high = 0.5, 1.12, 0.98, 2.5
    fig = figure(top + high + foot)
    tall, bins = fig.get_figheight(), sum(len(some) for *_, some in panels)
    step, left = (WIDE - 0.24 - gap * (len(panels) - 1)) / bins, 0.12
    fig.text(0.012, 1 - 0.34 / tall, title, fontproperties=FONT["text"], fontsize=16, color=SOFT)
    for heading, helps, some in panels:
        wide = step * len(some)
        ax = fig.add_axes([left / WIDE, foot / tall, wide / WIDE, high / tall])
        left += wide + gap
        for x, (label, answers) in enumerate(some):
            share = sum(answers) / max(len(answers), 1)
            ax.bar(x + 0.5, share, 0.8, color=RED if helps else QUIET, zorder=2)
            write(ax, x + 0.5, share + 0.015, f"{share * 100:.0f} %", 16, "bold", ha="center")
            write(ax, x + 0.5, -0.04, label, 14, ha="center", va="top")
            write(ax, x + 0.5, -0.125, f"{len(answers)} streets", 11.5, color=SOFT, ha="center", va="top")
        ax.plot([0.08, len(some) - 0.08], [0, 0], color=CASING, lw=1, zorder=3)
        ax.set(xlim=(0, len(some)), ylim=(0, 0.8))
        ax.axis("off")
        write(ax, 0.08 / len(some), 1 + 0.14 / high, heading, 16, "bold", transform=ax.transAxes)
    save(fig, name, credit)


def oneway_rates(records) -> None:
    """What tells oneway streets that are open to bicycles from closed ones, by those whose signs are known."""
    known = [r for r in records if r["open"] is not None]

    def bins(value, *edges):
        """Labels and streets between these edges."""
        out = []
        for low, end in zip((0, *edges), (*edges, 9)):
            label = f"< {end * 100:.0f} %" if not low else f"> {low * 100:.0f} %"
            label = f"{low * 100:.0f}–{end * 100:.0f} %" if low and end < 9 else label
            out.append((label, [r["open"] for r in known if low <= value(r) < end]))
        return out

    def around(record):  # as in tasks.clues
        return (record["near"][0] + 2) / (record["near"][1] + 5)

    points = [min(max(r["clues"], 0), 3) for r in known]
    rates(
        "oneways-clues",
        "Share of the streets that are open to bicycles, where the signs are known",
        [
            ("Wrong-way rides", False, bins(lambda r: r["share"], 0.35, 0.5)),
            ("Open streets around it", True, bins(around, 0.3, 0.45, 0.6)),
            (
                "All clues together",
                True,
                [
                    (
                        "3 or more" if n == 3 else str(n) if n else "none",
                        [r["open"] for r, p in zip(known, points) if p == n],
                    )
                    for n in range(4)
                ],
            ),
        ],
        f"{OSM}. {RIDES}. Signs: Mapillary",
    )


# --- Sketches ----------------------------------------------------------------


class Sketch:
    """A square piece of map, in metres from its middle."""

    def __init__(self, ax, half: float, points: float):
        self.ax, self.half, self.scale = ax, half, points / (2 * half)  # points of a line per metre
        ax.set(xlim=(-half, half), ylim=(-half, half), xticks=[], yticks=[], facecolor=PANEL)
        for side in ax.spines.values():
            side.set_visible(False)

    def line(self, xy, color, metres, z, least=0.0, dashes="-"):
        xy = np.array(xy, float).reshape(-1, 2)
        wide = max(least, metres * self.scale)
        style = {"solid_capstyle": "round", "solid_joinstyle": "round", "dash_capstyle": "butt"}
        self.ax.plot(*xy.T, color=color, lw=wide, ls=dashes, zorder=z, **style)
        return xy

    def ways(self, ways):
        """Each [2 main road, 1 street, 0 path; whether it is a cycleway; x, y, x, y, ...]."""
        for wide, _, *xy in ways:
            if wide:
                self.line(xy, CASING, STREET_M[wide] + 1.6, 2)
        for wide, cycleway, *xy in ways:
            if wide:
                self.line(xy, "white", STREET_M[wide], 3)
            elif cycleway:
                self.line(xy, BLUE, 2.2, 4, 1.8)
            else:
                self.line(xy, PATH, 1.6, 4, 1.4, (0, (2.6, 1.7)))

    def arrows(self, xy, color, every, size):
        """Arrowheads in the direction in which a line is drawn."""
        line = shapely.linestrings(xy)
        n = max(1, int(line.length // every))
        for k in range(n):
            middle = (k + 0.5) * line.length / n
            a, b = (shapely.get_coordinates(shapely.line_interpolate_point(line, middle + d))[0] for d in (-2.5, 2.5))
            if np.abs(b).max() < self.half * 0.96:
                head = {"arrowstyle": "-|>,head_width=.42,head_length=.7", "color": color, "lw": 0}
                head |= {"mutation_scale": size, "shrinkA": 0, "shrinkB": 0}
                self.ax.annotate("", b + (b - a) * 0.6, a, arrowprops=head, zorder=8)

    def sign(self, number, x, y):
        """A traffic sign: blue with white for a cycleway, white with red for a ban, or a plate."""
        if number == "1022-10":
            box = {"boxstyle": "round,pad=.28", "fc": "white", "ec": INK, "lw": 1.6}
            write(self.ax, x, y, "frei", 13, "bold", ha="center", va="center", zorder=12, bbox=box)
            return
        blue = number in ("237", "239", "240", "241")
        ring = {"mfc": BLUE, "mec": "white", "mew": 1.8} if blue else {"mfc": "white", "mec": RED, "mew": 3.4}
        self.ax.plot(x, y, "o", ms=29, zorder=11, **ring)
        write(
            self.ax, x, y, number, 11.5, "bold", "white" if blue else INK, ha="center", va="center_baseline", zorder=12
        )

    def bar(self):
        metres = 100 if self.half >= 170 else 50
        x, y = -self.half * 0.94, -self.half * 0.93
        self.ax.plot([x, x + metres], [y, y], color=INK, lw=2.4, solid_capstyle="butt", zorder=12)
        halo = [effects.withStroke(linewidth=3, foreground=PANEL)]
        write(self.ax, x, y + self.half * 0.03, f"{metres} m", 13, "bold", zorder=12, path_effects=halo)


def examples(name: str, some, legend, credit: str = OSM, across: int = 2) -> None:
    """Example sketches, each with a title and a line below it, and what the colours mean."""
    gap, top, foot = 0.3, 0.82, 0.92
    wide = (WIDE - 0.24 - gap * (across - 1)) / across
    rows = -(-len(some) // across)
    fig = figure(rows * (top + wide + 0.14) + foot)
    tall = fig.get_figheight()
    for n, example in enumerate(some):
        row, column = divmod(n, across)
        left, bottom = 0.12 + column * (wide + gap), tall - (row + 1) * (top + wide) - row * 0.14
        ax = fig.add_axes([left / WIDE, bottom / tall, wide / WIDE, wide / tall])
        sketch = Sketch(ax, example["half"], wide * 72)
        sketch.ways(example["ways"])
        for look, *xy in example["lines"]:
            if look == "supposed":
                sketch.line(xy, RED, 2.6, 7, 4, (0, (1.5, 1.2)))
            elif look == "path":
                sketch.line(xy, AMBER, 2.4, 5, 3)
            elif look.startswith("cycleway"):
                xy = sketch.line(xy, BLUE, 3, 7, 4)
                if look == "cycleway>":
                    sketch.arrows(xy, BLUE, sketch.half * 0.7, 18)
            else:
                xy = sketch.line(xy, RED, 3.2, 6, 4.4)
                if look == "road>":
                    sketch.arrows(xy, RED, 60, 24)
        for x, y in example.get("spots", []):
            ax.plot(x, y, "o", ms=15, mfc="none", mec=RED, mew=4, zorder=7)
        for x, y in example.get("ends", []):
            if max(abs(x), abs(y)) < sketch.half:
                ax.plot(x, y, "o", ms=11, mfc="white", mec=INK, mew=2.6, zorder=9)
        for sign in example.get("signs", []):
            sketch.sign(*sign)
        sketch.bar()
        write(ax, 0, 1 + 0.37 / wide, example["title"], 18.5, "head", transform=ax.transAxes)
        write(ax, 0, 1 + 0.1 / wide, example["text"], 14, color=SOFT, transform=ax.transAxes)
    ax = fig.add_axes([0.012, 0.36 / tall, 0.976, 0.42 / tall])
    ax.set(xlim=(0, WIDE * 0.976), ylim=(0, 1))
    ax.axis("off")
    x = 0.0
    for look, text in legend:
        if look == "end":
            ax.plot(x + 0.17, 0.5, "o", ms=11, mfc="white", mec=INK, mew=2.6)
        elif look == "spot":
            ax.plot(x + 0.17, 0.5, "o", ms=13, mfc="none", mec=RED, mew=3.6)
        else:
            color = {"road": RED, "supposed": RED, "cycleway": BLUE, "way": AMBER, "foot": PATH}[look]
            dashes = {"supposed": (0, (1.5, 1.2)), "foot": (0, (2.6, 1.7))}.get(look, "-")
            ax.plot([x, x + 0.36], [0.5, 0.5], color=color, lw=2.4 if look == "foot" else 4.5, ls=dashes)
        said = write(ax, x + 0.46, 0.5, text, 14, va="center_baseline")
        x = said.get_window_extent(fig.canvas.get_renderer()).x1 / fig.dpi - 0.12 + 0.32
    save(fig, name, credit)


# --- What is drawn -----------------------------------------------------------


def main(results: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    first = json.loads((results / "findings.json").read_text(encoding="utf-8"))
    found = {c: [r for r in first["records"] if r["campaign"] == c] for c in ("gaps", "oneways")}
    dropped, folders = {"gaps": first["dropped"]}, dict.fromkeys(found, results)
    for c in ("farm_tracks", "sidepaths", "missing_cycleways"):
        folders[c] = results / "cycle_routes" / c
        some = json.loads((folders[c] / "findings.json").read_text(encoding="utf-8"))
        found[c], dropped[c] = some["records"], some["dropped"]
    unsigned = len(found["farm_tracks"])
    # Only what became a task.
    tasks = {c: _tasks(folder / f"tasks_{c}.ndjson") for c, folder in folders.items()}
    ids = {c: {t["id"] for t in some} for c, some in tasks.items()}
    found = {c: [r for r in records if r["id"] in ids[c]] for c, records in found.items()}
    unsigned -= len(found["farm_tracks"])
    total = {c: len(records) for c, records in found.items()}

    maps(
        "overview",
        [
            ("routers go round", found["gaps"]),
            ("oneway streets", found["oneways"]),
            ("closed farm tracks", found["farm_tracks"]),
            ("route beside the cycleway", found["sidepaths"]),
            ("cycleway missing", found["missing_cycleways"]),
        ],
        3,
        f"{OSM}, 21 December 2026. {RIDES}",
    )

    kinds = Counter(r["kinds"][0] for r in found["gaps"])
    of = lambda *some: [r for r in found["gaps"] if r["kinds"][0] in some]  # noqa: E731
    rest = [k for k in kinds if k not in ("untagged", "access")]
    some = [("paths without bicycle=*", of("untagged")), ("closed ways", of("access")), ("other gaps", of(*rest))]
    maps("gaps-map", some, 3, f"{OSM}. {RIDES}")
    bars(
        "gaps-kinds",
        [
            ("Footway or path without bicycle=*", kinds["untagged"], True),
            ("Way closed by vehicle=* or access=*, mostly a farm track", kinds["access"], True),
            ("No way at all, or none that is connected", kinds["missing_way"] + kinds["connection"], True),
            ("Barrier or old closure", kinds["barrier"] + kinds["closure"], True),
            ("Others", kinds["sidepath"] + kinds["oneway"], True),
        ],
    )
    out = dropped["gaps"]
    bars(
        "gaps-left-out",
        [
            ("Task on MapRoulette", total["gaps"], True),
            ("Fewer than 50 rides", out["too few rides"], False),
            ("Mapped that way on purpose", out["mapped that way on purpose"], False),
            ("Valhalla takes no detour", out["no detour in Valhalla"], False),
            ("Only against a oneway street: a campaign of its own", out["oneway only (campaign of its own)"], False),
            ("Works or a closure that someone looks after", out["works or closure, maintained"], False),
        ],
        f"{OSM}. {RIDES}. Counted in 166 boxes that overlap, so some spots count twice",
    )
    oneway_rates([r for r in first["records"] if r["campaign"] == "oneways"])
    bars("oneways-left-out", _left_out(total["oneways"], first["no_task"]["oneways"]), f"{OSM}. Signs: Mapillary")

    lets_in = [r for r in found["farm_tracks"] if r["id"] in _of_priority(tasks["farm_tracks"], "high")]
    others = [r for r in found["farm_tracks"] if r not in lets_in]
    maps("farm-tracks-map", [("the sign lets bicycles in", lets_in), ("“no vehicles”", others)], 2)
    out = dropped["farm_tracks"]
    bars(
        "farm-tracks-left-out",
        [
            ("Task on MapRoulette", total["farm_tracks"], True),
            ("No sign known", unsigned, False),
            ("OSM knows a sign that closes the way", out["a sign in OSM says so"], False),
            ("The campaign about gaps asks already", out["in another campaign"], False),
        ],
    )

    side = found["sidepaths"]
    both = [r for r in side if r["cycleways"][0]["towards"] is None]
    each = [r for r in side if len(r["cycleways"]) == 2]
    one = [r for r in side if r not in both and r not in each]
    maps(
        "sidepaths-map",
        [("one for both directions", both), ("one for each direction", each), ("route in one direction", one)],
        3,
    )
    out = dropped["sidepaths"]
    bars(
        "sidepaths-left-out",
        [
            ("Task on MapRoulette", total["sidepaths"], True),
            ("Shorter than 100 m", out["short"], False),
            ("No cycleway from one end to the other", out["no cycleway from end to end"], False),
            ("Roundabout", out["ring"], False),
        ],
    )

    beside = {"a path without bicycle=*": [], "nothing beside the road": [], "only a closed footway": []}
    for r in found["missing_cycleways"]:
        kinds = {way["kind"] for way in r["cycleways"]}
        n = 0 if "path_without_bicycle" in kinds else 2 if "footway_closed_to_bicycles" in kinds else 1
        list(beside.values())[n].append(r)
    maps("missing-cycleways-map", list(beside.items()), 3)
    out = dropped["missing_cycleways"]
    bars(
        "missing-cycleways-left-out",
        [
            ("Task on MapRoulette", total["missing_cycleways"], True),
            (
                "Cycleway for both directions on the other side",
                out["a cycleway for both directions on the other side"],
                False,
            ),
            ("Side road or track beside it", out["a side road or track beside it"], False),
            ("Cycleway that swings away from the road", out["a cycleway that swings away from the road"], False),
            ("Cycleway further away", out["a cycleway further away"], False),
        ],
    )

    of = json.loads((OUT / "examples.json").read_text(encoding="utf-8"))
    foot = ("foot", "path or footway")
    examples(
        "gaps-examples",
        of["gaps"],
        [("road", "what to look at"), ("end", "asked: from here to there"), foot],
        f"{OSM}. {RIDES}",
    )
    examples(
        "oneways-examples", of["oneways"], [("road", "oneway street without oneway:bicycle=*"), foot], f"{OSM}. {RIDES}"
    )
    examples(
        "farm-tracks-examples",
        of["farm_tracks"],
        [("road", "closed farm track on a cycle route"), ("cycleway", "cycleway"), foot],
    )
    examples(
        "sidepaths-examples",
        of["sidepaths"],
        [("road", "road the route is on"), ("cycleway", "cycleway it belongs on"), foot],
    )
    examples(
        "missing-cycleways-examples",
        of["missing_cycleways"],
        [("supposed", "should be here"), ("way", "path not open to bicycles"), ("cycleway", "cycleway"), foot],
    )


def _tasks(file: Path) -> list[dict]:
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]


def _left_out(tasks: int, no_task: dict[str, int]) -> list[tuple]:
    """Rows for bars(): what became a task, and why the others did not."""
    others = sorted(no_task.items(), key=lambda reason: -reason[1])
    return [("Task on MapRoulette", tasks, True)] + [(f"{why[0].upper()}{why[1:]}", n, False) for why, n in others]


def _of_priority(tasks: list[dict], priority: str) -> set[str]:
    return {t["id"] for t in tasks if t["properties"]["mr:priority"] == priority}


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "out")
