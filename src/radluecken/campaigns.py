"""The two campaigns: what their MapRoulette challenges are called and say. Edit freely -
`radluecken upload` brings changes here to the challenge, too."""

from __future__ import annotations

from dataclasses import dataclass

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
oder dir vor Ort bekannt ist.

"""
    + RIDES
)


@dataclass(frozen=True)
class Campaign:
    name: str
    description: str
    difficulty: str  # easy, normal, expert
    changeset_comment: str
    changeset_source: str = "Mapillary; local knowledge"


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
        changeset_comment="Lücke im Radnetz geprüft (Radrouting) #radluecken #maproulette",
    ),
    "oneways": Campaign(
        name="Einbahnstraßen in Deutschland: Radverkehr in Gegenrichtung frei?",
        description="""\
In diesen Einbahnstraßen sind viele Menschen mit dem Rad auch gegen die Fahrtrichtung gefahren. In OSM steht nichts \
dazu, ob das erlaubt ist (`oneway:bicycle=*` fehlt). Meist genügt ein Blick auf die Schilder am Ende der Straße.

"""
        + _HOW.format(
            how="Ein Skript zählt, wie viele Fahrten in welche Richtung gingen. Eine Aufgabe wird daraus ab "
            "20 Fahrten und einem Viertel gegen die Einbahnrichtung."
        ),
        difficulty="easy",
        changeset_comment="Einbahnstraße: Radverkehr in Gegenrichtung geprüft #radluecken #maproulette",
    ),
}
