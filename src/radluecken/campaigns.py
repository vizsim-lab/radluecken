"""The campaigns: what their MapRoulette challenges are called and say. Edit freely -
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
    # Its number on MapRoulette. With it the challenge is on the website, an upload finds it without.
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
            "20 Fahrten und einem Viertel gegen die Einbahnrichtung, und nur, wenn noch etwas für eine Freigabe "
            "spricht: ein Zusatzschild auf einem Bild, eine Radroute oder viele freigegebene Einbahnstraßen ringsum."
        ),
        difficulty="easy",
        comment="Einbahnstraße: Radverkehr in Gegenrichtung geprüft",
        hashtag="#missing-oneway-bicycle_ridden-routes",
        challenge=57656,
    ),
    "farm_tracks": Campaign(  # without rides: only OSM and Mapillary
        name="Radrouten in Deutschland: Sperrt das Schild am Feldweg auch Fahrräder?",
        description="""\
Hier führen Radrouten über Feld- und Waldwege, die in OSM für alle Fahrzeuge gesperrt sind (zum Beispiel \
`vehicle=agricultural`), also auch für Fahrräder. Oft hängt an der Einfahrt aber nur „Verbot für Kraftfahrzeuge“ \
(260), oder „Radverkehr frei“ steht darunter. Meist genügt ein Blick auf das Schild. Nicht jeder Weg ist frei: Auch \
„Kein Fehler“ ist ein gutes Ergebnis.

**So entstehen die Aufgaben:** Ein Skript vergleicht die Radrouten in OSM mit den Tags der Wege. Eine Aufgabe wird \
daraus nur, wo das Schild bekannt ist: weil Mapillary es erkannt hat oder weil es schon in OSM steht. Zuerst kommen \
Schilder, die Fahrräder durchlassen.

**Wichtig:** Dass eine Radroute über einen Weg führt, ist nur ein Hinweis, kein Beleg. Bitte trage nur ein, was auf \
Bildern zu sehen oder dir vor Ort bekannt ist. Lässt es sich nicht erkennen, überspringe die Aufgabe, statt zu raten.

Verkehrszeichen: © Mapillary (CC BY-SA 4.0), aufbereitet auf [data.vizsim.de](https://data.vizsim.de/).
""",
        difficulty="easy",
        comment="Feldweg an Radroute: Sperre für Fahrräder geprüft",
        hashtag="#closed-farm-track_cycle-routes",
        info_url="https://github.com/vizsim-lab/radluecken",
        challenge=57661,
    ),
    "sidepaths": Campaign(  # the same
        name="Radrouten in Deutschland: Gehört die Route auf den Radweg daneben?",
        description="""\
Hier liegen Radrouten in OSM auf der Straße, obwohl die für Fahrräder gesperrt ist: `bicycle=use_sidepath` heißt, dass \
man den Radweg daneben benutzen muss. Der ist als eigener Weg eingetragen und führt durch. Dann gehört auch die Route \
auf den Radweg. Jede Aufgabe nennt die Straße, die aus der Route heraus muss, und die Radwege, die hinein gehören.

**Für wen?** Du solltest schon einmal eine Relation bearbeitet haben.

**So entstehen die Aufgaben:** Ein Skript vergleicht die Radrouten in OSM mit den Tags der Straßen und sucht für \
jede Richtung den Radweg daneben. Zuerst kommen Radwege, die beide Richtungen nutzen und an denen ein blaues Schild \
bekannt ist, weil Mapillary es erkannt hat oder weil es schon in OSM steht. Zuletzt kommen Straßen, die für jede \
Richtung einen eigenen Radweg haben.

**Wichtig:** Die Vorschläge kommen nur aus OSM-Daten. Bitte prüfe am Schild, ob der Radweg wirklich \
benutzungspflichtig ist. Lässt es sich nicht erkennen, überspringe die Aufgabe, statt zu raten.

Verkehrszeichen: © Mapillary (CC BY-SA 4.0), aufbereitet auf [data.vizsim.de](https://data.vizsim.de/).
""",
        difficulty="expert",
        comment="Radroute von der Straße auf den benutzungspflichtigen Radweg umgehängt",
        hashtag="#route-beside-cycleway_cycle-routes",
        info_url="https://github.com/vizsim-lab/radluecken",
        challenge=57662,
    ),
    "missing_cycleways": Campaign(  # the same
        name="Radrouten in Deutschland: Fehlt hier der Radweg neben der Straße?",
        description="""\
Hier führen Radrouten an Straßen entlang, die laut OSM einen eigenen Radweg haben (zum Beispiel \
`cycleway:right=separate`). Eingetragen ist dort aber keiner, oder nur ein Weg ohne `bicycle=*` oder mit \
`bicycle=no`. Es gibt drei Möglichkeiten: Der Radweg fehlt auf der Karte, die Tags am Weg daneben stimmen nicht, oder \
das Tag an der Straße stimmt nicht.

**So entstehen die Aufgaben:** Ein Skript sieht alle 10 Meter nach, ob neben der Straße ein Radweg liegt. Liegt auf \
der anderen Seite einer für beide Richtungen, wird keine Aufgabe daraus. Zuerst kommen Stellen, an denen Mapillary ein \
blaues Radweg-Schild erkannt hat, an denen an beiden Enden ein Radweg weitergeht oder an denen die Straße für \
Fahrräder gesperrt ist.

**Wichtig:** Das Skript kennt nur OSM-Daten und erkannte Schilder. Ob dort ein Radweg liegt, siehst du auf dem \
Luftbild oder auf Mapillary, für das Schild brauchst du ein Straßenfoto oder Ortskenntnis. Lässt es sich nicht \
erkennen, überspringe die Aufgabe, statt zu raten.

Verkehrszeichen: © Mapillary (CC BY-SA 4.0), aufbereitet auf [data.vizsim.de](https://data.vizsim.de/).
""",
        difficulty="normal",
        comment="Radroute: Radweg neben der Straße geprüft",
        hashtag="#missing-cycleway_cycle-routes",
        changeset_source="Mapillary; aerial imagery; local knowledge",
        info_url="https://github.com/vizsim-lab/radluecken",
        challenge=57667,
    ),
}
