"""The two campaigns: what their MapRoulette challenges are called and say. Edit freely -
`radluecken upload` brings changes here to the challenge, too."""

from __future__ import annotations

from dataclasses import dataclass

WEBSITE = "https://vizsim-lab.github.io/radluecken/"

# How the rides must be credited, from the data set's page.
RIDES = (
    "Fahrtdaten: Grubitzsch P., Lißner S., Huber S., Springer T., [2021] Technische Universität Dresden, "
    "Professur für Rechnernetze und Professur für Verkehrsökologie (MOVEBIS, CC BY-NC)."
)

_HOW = (
    """\
**So entstehen die Aufgaben:** Grundlage sind Radfahrten aus STADTRADELN (Projekt MOVEBIS, aufgezeichnet bis 2020). \
{how}

**Wichtig:** Die Fahrten sind nur ein Hinweis, keine Quelle für OSM. Bitte trage nur ein, was auf Bildern zu sehen \
oder dir vor Ort bekannt ist. Lässt es sich nicht erkennen, überspringe die Aufgabe, statt zu raten.

**Übersicht:** [Karte mit allen Stellen]("""
    + WEBSITE
    + """)

"""
    + RIDES
)


@dataclass(frozen=True)
class Campaign:
    name: str
    description: str
    difficulty: str  # easy, normal, expert
    comment: str
    hashtag: str  # one per campaign, so their changesets can be told apart
    changeset_source: str = "Mapillary; local knowledge"
    info_url: str | None = WEBSITE
    # Its number on MapRoulette, for the links on the website. An upload finds the challenge without it.
    challenge: int | None = None

    @property
    def changeset_comment(self) -> str:
        return f"{self.comment} {self.hashtag} #maproulette"


CAMPAIGNS = {
    "gaps": Campaign(
        name="Radlücken in Deutschland: Hier fahren Router Umwege",
        description="""\
Hier sind viele Menschen mit dem Rad durchgefahren, Fahrrad-Router machen auf dem heutigen OSM-Netz aber einen Umweg. \
Oft fehlt nur eine Kleinigkeit: ein `bicycle=*` an einer Querung oder ein gemeinsamer Knoten zwischen zwei Wegen, \
oder eine Barriere ist längst weg.

"""
        + _HOW.format(
            how="Ein Skript prüft, welche gefahrenen Wege auf dem aktuellen OSM-Netz nicht mehr durchgehen. "
            "Übrig bleiben die Stellen, an denen auch der Router Valhalla einen Umweg macht."
        ),
        difficulty="normal",
        comment="Lücke im Radnetz geprüft (Radrouting)",
        hashtag="#missing-bike-link_ridden-routes",
        challenge=57655,
    ),
    "oneways": Campaign(
        name="Einbahnstraßen in Deutschland: Radverkehr in Gegenrichtung frei?",
        description="""\
In diesen Einbahnstraßen sind viele Menschen mit dem Rad auch gegen die Fahrtrichtung gefahren. In OSM steht nichts \
dazu, ob das erlaubt ist (`oneway:bicycle=*` fehlt). Meist genügt ein Blick auf die Schilder am Ende der Straße. \
Nicht jede ist freigegeben: Auch „Kein Fehler“ ist ein gutes Ergebnis.

"""
        + _HOW.format(
            how="Ein Skript zählt, wie viele Fahrten in welche Richtung gingen. Eine Aufgabe wird daraus ab "
            "20 Fahrten und einem Viertel gegen die Einbahnrichtung."
        ),
        difficulty="easy",
        comment="Einbahnstraße: Radverkehr in Gegenrichtung geprüft",
        hashtag="#missing-oneway-bicycle_ridden-routes",
        challenge=57656,
    ),
}
