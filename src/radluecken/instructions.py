"""The task texts, in German: what is wrong, what to check, which tags to set.

Layout and links follow the campaigns of vizsim/mapillary_trafficsigns.
"""

from __future__ import annotations

import math
from datetime import date
from urllib.parse import quote

from radluecken import classify, sidepaths
from radluecken.evidence import ANSWERS, ONEWAY_ANSWERS, SIGNS
from radluecken.missing_cycleways import CLOSED, PATH

# A hard line break in Markdown is two spaces at the end of a line. A constant, because
# editors trim trailing spaces.
BR = "  "

TITLE = {
    classify.UNTAGGED: "Darf man hier Rad fahren?",
    classify.ACCESS: "Gilt die Sperre auch für Fahrräder?",
    classify.BLOCKED: "Kommt man hier mit dem Rad durch?",
    classify.UNCONNECTED: "Treffen sich diese Wege?",
    classify.SIDEPATH: "Wo fährt man hier neben der Fahrbahn?",
    classify.OUTDATED: "Ist hier noch gesperrt?",
    classify.MISSING: "Fehlt hier ein Weg?",
    classify.DIRECTION: "Einbahnstraße: Ist Radverkehr in Gegenrichtung frei?",
}

CHECK = {
    classify.UNTAGGED: """\
Ohne `bicycle=*` fahren Router nicht über einen Fußweg. Es kommt auf das Schild an:

- Radweg-Schild (237, 240 oder 241) → `bicycle=designated`
- Gehweg mit „Radverkehr frei“ (1022-10) → `bicycle=yes`
- kein Schild und kein Gehweg, zum Beispiel ein breiter Weg durch Wald oder Feld → `highway=path`
- Gehweg ohne Freigabe → „Kein Fehler“ (Not an Issue). `bicycle=no` ist dann nicht nötig.""",
    classify.ACCESS: """\
`vehicle=*` und `access=*` sperren auch für Fahrräder, solange `bicycle=*` fehlt. Es kommt auf das Schild an:

- Verbot für Kraftfahrzeuge (260), oft mit „Landwirtschaftlicher Verkehr frei“ → `motor_vehicle=agricultural` statt \
`vehicle=agricultural`. Räder dürfen durch.
- Verbot für Fahrzeuge aller Art (250) → gilt auch fürs Rad, OSM stimmt also. Ergänze nur `traffic_sign=DE:250`.
- 250 mit „Radverkehr frei“ (1022-10) → `bicycle=yes`
- Privatweg → `bicycle=permissive`, wenn Radfahren geduldet ist, sonst „Kein Fehler“ (Not an Issue)

Oft geht die Sperre auf den nächsten Abschnitten weiter. Bitte prüfe sie gleich mit.""",
    classify.BLOCKED: """\
An diesem Punkt endet für Router der Weg.

- Barriere ist weg → `barrier=*` am Knoten löschen
- Durchgang oder Lücke für Räder → `bicycle=yes` am Knoten
- Barriere steht neben dem Weg, nicht darauf → Knoten vom Weg lösen
- wirklich zu → „Kein Fehler“ (Not an Issue)""",
    classify.UNCONNECTED: """\
In OSM haben sie keinen gemeinsamen Punkt, Router kommen nicht von einem auf den anderen.

- vor Ort verbunden → gemeinsamen Knoten setzen
- es fehlt ein kurzes Stück → als eigenen Weg ergänzen
- durch Bordstein, Grünstreifen oder Zaun getrennt → „Kein Fehler“ (Not an Issue)""",
    classify.SIDEPATH: """\
Die Fahrbahn ist mit `use_sidepath` für Räder gesperrt, daneben fehlt in OSM aber ein durchgehender Radweg.

- Radweg fehlt oder ist nicht angeschlossen → ergänzen und verbinden
- Radweg ist da, aber ohne Freigabe → `bicycle=designated`
- kein blaues Radweg-Schild mehr (237, 240, 241) → `bicycle=optional_sidepath`""",
    classify.OUTDATED: """\
Die Sperrung steht schon länger unverändert in OSM.

- wieder offen → Sperrung entfernen (`access=no` löschen, `highway=construction` durch die richtige Klasse ersetzen)
- noch gesperrt → `check_date=*` und, wenn bekannt, `opening_date=*` eintragen""",
    classify.MISSING: """\
Als die Fahrten aufgezeichnet wurden, führte hier ein Weg durch. Heute fehlt er in OSM oder hat keinen Anschluss. \
Der Punkt auf der Karte zeigt nur ungefähr, wo.

- Weg ist da → ergänzen und auf beiden Seiten anschließen
- Weg ist weg (überbaut, eingezäunt) → „Kein Fehler“ (Not an Issue)""",
    classify.DIRECTION: """\
Zu klären ist, was auf den Schildern steht:

- „Radverkehr frei“ (1022-10) unter „Verbot der Einfahrt“ (267) am Ende der Straße → `oneway:bicycle=no`
- „Radverkehr im Gegenverkehr“ (1000-33) unter dem Einbahnstraßen-Schild (220) am Anfang → `oneway:bicycle=no`
- ein Radweg (237, 240 oder 241) führt daneben gegen die Einbahnrichtung → fehlt er in OSM, trage ihn ein
- 267 ist gut zu sehen, aber ohne Zusatzschild → „Kein Fehler“ (Not an Issue). \
`oneway:bicycle=yes` ist dann nicht nötig.""",
}

# The same in one line, for the further causes of a finding.
ALSO = {
    classify.ACCESS: "Ein Stück ist mit `vehicle=*` oder `access=*` gesperrt. Gilt das auch fürs Rad? "
    "Sonst `bicycle=yes` ergänzen.",
    classify.UNTAGGED: "Auch einem Fußweg fehlt hier `bicycle=*`. Ist Radfahren dort laut Schild erlaubt, ergänze es.",
    classify.SIDEPATH: "Die Fahrbahn ist mit `use_sidepath` für Räder gesperrt. Ist der Radweg daneben durchgehend "
    "eingetragen?",
    classify.DIRECTION: "Ein Stück ist Einbahnstraße. Ist Radverkehr in Gegenrichtung frei? Dann "
    "`oneway:bicycle=no` ergänzen.",
    classify.UNCONNECTED: "Zwei Wege treffen sich hier in OSM nicht. Sind sie vor Ort verbunden, setze einen "
    "gemeinsamen Knoten.",
    classify.OUTDATED: "Ein Stück ist als gesperrt eingetragen. Ist das noch aktuell?",
}

UNSURE = "**Nicht zu erkennen?** Dann überspringe die Aufgabe bitte, statt zu raten."

# Every task begins with whether there is an image. Without one it gets a heading of its own, so that nobody
# reads the whole task to find that out.
NO_IMAGE = "### 🚫 Kein Mapillary-Bild"
ONLY_LOCALS = "**Nur mit Ortskenntnis lösbar.** Kennst du die Stelle nicht, überspringe die Aufgabe bitte."
SIGN_IN_OSM = "**Lösbar ist die Aufgabe trotzdem:** Das Schild steht schon in OSM."
FROM_ABOVE = {  # where aerial images may help
    classify.UNCONNECTED: "Vielleicht zeigt das Luftbild, ob sich die Wege treffen, sonst weiß es nur, wer die Stelle "
    "kennt.",
    classify.MISSING: "Vielleicht zeigt das Luftbild, ob dort ein Weg ist, sonst weiß es nur, wer die Stelle kennt.",
    "missing_cycleways": "Ob dort ein Radweg liegt, siehst du oft auf dem Luftbild. Welches Schild daran hängt, weiß "
    "nur, wer die Stelle kennt.",
}
UNSEEN = "Hilft beides nicht, überspringe die Aufgabe bitte."
# Findings that are not about a sign.
WITHOUT_SIGN = {classify.BLOCKED, classify.UNCONNECTED, classify.OUTDATED, classify.MISSING}

CROSSING = (
    "- Querung mit Radfurt oder Fahrrad-Symbol in der Ampel → `bicycle=yes`; fehlt die Radfurt in OSM, ergänze sie"
)

# With this share of rides against the direction, the direction itself may be wrong.
WRONG_WAY_SHARE = 0.65
WRONG_WAY = (
    "**Die meisten fuhren hier entgegen der eingetragenen Richtung.** Prüfe deshalb zuerst, ob die Einbahnrichtung "
    "in OSM stimmt. Falls nicht, drehe den Weg um."
)

# Shown per element: what decides whether a bicycle gets through.
DECISIVE = (
    "highway",
    "footway",
    "construction",
    "barrier",
    "access",
    "vehicle",
    "bicycle",
    "bicycle:forward",
    "bicycle:backward",
    "oneway",
    "traffic_sign",
    "bridge",
    "tunnel",
)

SIGN_TOOL = "https://trafficsigns.osm-verkehrswende.org/DE?signs=DE:"
WIKI = "https://wiki.openstreetmap.org/wiki/DE:"
_BICYCLE = ("bicycle", WIKI + "Key:bicycle")
_FACILITIES = ("Radverkehrsanlagen kartieren", WIKI + "Bicycle/Radverkehrsanlagen_kartieren")
LINKS = {  # kind -> signs for the tool, wiki pages
    classify.UNTAGGED: ("239,1022-10", [_BICYCLE, _FACILITIES]),
    classify.ACCESS: ("260,1026-36", [("access", WIKI + "Key:access"), _BICYCLE]),
    classify.BLOCKED: (None, [("barrier", WIKI + "Key:barrier"), _BICYCLE]),
    classify.UNCONNECTED: (None, [_FACILITIES]),
    classify.SIDEPATH: ("240", [_BICYCLE, _FACILITIES]),
    classify.OUTDATED: (None, [("access", WIKI + "Key:access")]),
    classify.MISSING: (None, [_FACILITIES]),
    classify.DIRECTION: ("267,1022-10", [("oneway:bicycle", WIKI + "Key:oneway:bicycle")]),
}


def text(record) -> str:
    """The task text of one finding, in Markdown."""
    of = {"farm_tracks": _of_farm_track, "sidepaths": _of_sidepath, "missing_cycleways": _of_missing_cycleway}
    task = of.get(record["campaign"], _of_rides)(record)
    return f"{_image_first(record)}\n\n{task}" if "images" in record else task


def _image_first(record) -> str:
    """Whether there is an image of the place, and whether a sign was found on it."""
    images, kind = record["images"], record["kinds"][0]
    if images:
        signs = ", mit erkanntem Schild" if any(i["sign"] for i in images) else ", aber ohne erkanntes Schild"
        what = f"Mapillary-Bild vorhanden{'' if kind in WITHOUT_SIGN else signs}"
        return f"📷 **{what}:** [**Bild vom {_date(images[0]['date'])}**]({_photo(record, images[0])})"
    if record["campaign"] == "farm_tracks" and any(classify.sign_says(e["tags"]) for e in record["elements"]):
        return f"{NO_IMAGE}\n\n{SIGN_IN_OSM}"
    if record["campaign"] == "sidepaths" and sidepaths.signed(record):
        return f"{NO_IMAGE}\n\n{SIGN_IN_OSM}"
    above = FROM_ABOVE.get(record["campaign"]) or FROM_ABOVE.get(kind)
    return f"{NO_IMAGE}\n\n{f'{above} {UNSEEN}' if above else ONLY_LOCALS}"


def _of_rides(record) -> str:
    """The same for a gap and a oneway street, both found by the rides."""
    kind = record["kinds"][0]
    parts = [f"### 🚧 Aufgabe: {TITLE[kind]}\n\n{_what_happened(record)}"]
    elements = _elements(record["elements"])
    if elements:
        parts.append(f"**So steht es in OSM:**\n\n{elements}")
    elif record.get("beside"):
        parts.append(f"**In OSM liegt dort nur:**\n\n{_elements(record['beside'])}")
    if record.get("routes"):
        names = " und ".join(f"„{name}“" for name in record["routes"])
        clue = " Das spricht dafür, dass Radfahren hier erlaubt ist." if record["campaign"] == "gaps" else ""
        parts.append(f"🚲 **Hier verläuft die Radroute {names}.**{clue}")
    parts.append(f"---\n\n### 🔍 Bitte prüfen\n\n{_check(record)}")
    parts.append(f"---\n\n### 🖼️ Bild & Karte\n\n{_image_line(record)}\n\n{_map_lines(record)}")
    parts.append(f"---\n\n### 📚 Nützliche Links\n\n{_links(*LINKS[kind])}")
    parts.append(
        "---\n\nDie Radfahrten sind nur ein Hinweis, keine Quelle: Trage bitte nur ein, was du auf Bildern "
        "siehst oder vor Ort kennst.\n\nViel Erfolg beim Prüfen und Mappen! 🗺️\n\n"
        f"*Stand der OSM-Daten: {_date(record['as_of'])}. Fahrten: MOVEBIS/STADTRADELN, TU Dresden, "
        "aufgezeichnet bis 2020.*"
    )
    return "\n\n".join(parts) + "\n"


# The plate below the sign, by the value of the tag that closes the way.
PLATE = {
    "agricultural": "1026-36",
    "forestry": "1026-37",
    "agricultural;forestry": "1026-38",
    "forestry;agricultural": "1026-38",
}
# What was detected at the entrance of a farm track, and what follows from it.
AT_ENTRANCE = {
    "250": "Hier wurde „Verbot für Fahrzeuge aller Art“ (250) erkannt. Hängt „Radverkehr frei“ darunter?",
    "254": "Hier wurde „Verbot für den Radverkehr“ (254) erkannt. Gehört es zu diesem Weg?",
    "239": "Hier wurde ein Gehweg-Schild (239) erkannt. Hängt „Radverkehr frei“ darunter?",
    "260": "Hier wurde „Verbot für Kraftfahrzeuge“ (260) erkannt. Stimmt das, dürfen Räder durch.",
    "251": "Hier wurde „Verbot für Kraftwagen“ (251) erkannt. Stimmt das, dürfen Räder durch.",
    "1022-10": "Hier wurde „Radverkehr frei“ (1022-10) erkannt.",
}
CYCLEWAY_AT_ENTRANCE = "Hier wurde ein Radweg-Schild ({sign}) erkannt. Gehört es zu diesem Weg?"
VIEW_IN = "Blick in den Weg hinein. Steht dort ein Schild?"
SIDE = ("Norden", "Nordosten", "Osten", "Südosten", "Süden", "Südwesten", "Westen", "Nordwesten")


def _of_farm_track(record) -> str:
    """The same for a cycle route on a farm track that is closed to bicycles."""
    tags = record["elements"][0]["tags"]
    key = "vehicle" if "vehicle" in tags else "access"
    value = tags[key]
    plate = f",{PLATE[value]}" if value in PLATE else ""
    on_foot = f"\n\nHängt dort 250, ersetze auch `{key}={value}` durch `vehicle={value}`: Zu Fuß darf man durch."
    more = "" if key == "vehicle" else on_foot
    look = "Ein Blick auf das Schild klärt es."
    if any(classify.sign_says(e["tags"]) for e in record["elements"]):
        look = "Das Schild steht schon in OSM und lässt Fahrräder durch. Dann stimmt die Sperre nicht."
    return f"""\
### 🚧 Aufgabe: {TITLE[classify.ACCESS]}

{_route_names(record)} hier **{metres(record["length"])}** über einen Weg, der in OSM für alle Fahrzeuge gesperrt \
ist, also auch für Fahrräder. Beides passt nicht zusammen. {look}

**So steht es in OSM:**

{_elements(record["elements"])}

---

### 🔍 Bitte prüfen

`{key}={value}` sperrt auch für Fahrräder, solange `bicycle=*` fehlt. Es kommt auf das Schild an:

- „Verbot für Kraftfahrzeuge“ (260) → `motor_vehicle={value}` statt `{key}={value}`. Räder dürfen durch.
- „Verbot für Fahrzeuge aller Art“ (250) mit „Radverkehr frei“ (1022-10) → `bicycle=yes` ergänzen
- 250 ohne „Radverkehr frei“ → gilt auch fürs Rad. Dann nur `traffic_sign=DE:250{plate}` ergänzen.
- Radweg-Schild (237, 240 oder 241) → `bicycle=designated` ergänzen{more}

Trage das Schild am besten immer mit ein, zum Beispiel `traffic_sign=DE:260{plate}`. Die Radroute lass bitte, wie sie \
ist.

{UNSURE}

---

### 🖼️ Bild & Karte

{_entrance_images(record)}

{_map_lines(record)}

---

### 📚 Nützliche Links

{_links(*LINKS[classify.ACCESS])}

---

Dass hier eine Radroute verläuft, ist nur ein Hinweis, kein Beleg: Trage bitte nur ein, was du auf Bildern siehst oder \
vor Ort kennst.

Viel Erfolg beim Prüfen und Mappen! 🗺️

*Stand der OSM-Daten: {_date(record["as_of"])}. Schilder und Bilder: © Mapillary, CC BY-SA 4.0.*
"""


def _route_names(record, most: int = 3) -> str:
    """ "Die Radroute „Rheinradweg“ führt", each name with a link to its relation."""
    named = [f"[**„{name}“**]({_osm('relation', number)})" for number, name in record["relations"] if name]
    if not named:
        return f"[**Eine Radroute**]({_osm('relation', record['relations'][0][0])}) führt"
    if len(named) == 1:
        return f"Die Radroute {named[0]} führt"
    if len(named) > most:
        others = "eine" if len(named) == most + 1 else len(named) - most
        return f"Die Radrouten {', '.join(named[:most])} und {others} weitere führen"
    return f"Die Radrouten {', '.join(named[:-1])} und {named[-1]} führen"


def _entrance_images(record) -> str:
    lines, shown = [], set()
    for image in record.get("images") or []:
        sign, entrance = image["sign"], image.get("entrance")
        shown.add((entrance, sign))
        shows = AT_ENTRANCE.get(sign, CYCLEWAY_AT_ENTRANCE.format(sign=sign)) if sign else VIEW_IN
        where = "vom Schild am Weg" if entrance is None else f"von der Einfahrt im {_side(record, entrance)}"
        lines.append(
            f"- 📷 [**Mapillary-Bild {where}**]({_photo(record, image)}){BR}\n"
            f"({shows} Aufgenommen am **{_date(image['date'])}**.)"
        )
    found = "Außerdem hat Mapillary hier erkannt" if lines else "Mapillary hat hier erkannt"
    lines = lines or [_photo_map(record)]
    others = [
        f"[**{s['number']}**]({SIGN_TOOL}{s['number']}) (zuletzt {_date(s['last_seen'])})"
        for s in (record.get("signs") or []) + (record.get("look_at") or [])
        if (s["entrance"], s["number"]) not in shown
    ]
    if others:
        lines.append(f"- 🛑 {found}: {', '.join(others)}")
    if record.get("covered", 0) >= 0.5:
        lines.append(f"- 🎥 Auch auf dem Weg selbst gibt es Mapillary-Bilder{' in 360°' if record['pano'] else ''}.")
    return "\n\n".join(lines)


def _side(record, entrance: int) -> str:
    """On which side of the way an entrance is, seen from the middle."""
    lines = record["geometry"]["coordinates"]
    points = lines if record["geometry"]["type"] == "LineString" else [p for line in lines for p in line]
    lons, lats = zip(*points)
    lon, lat = (min(lons) + max(lons)) / 2, (min(lats) + max(lats)) / 2
    door = record["entrances"][entrance]
    towards = math.atan2((door["lon"] - lon) * math.cos(math.radians(lat)), door["lat"] - lat)
    return _compass(math.degrees(towards))


# What was detected at the cycleway beside a road.
AT_CYCLEWAY = {
    "237": "Hier wurde das blaue Schild „Radweg“ (237) erkannt.",
    "240": "Hier wurde das blaue Schild „Gemeinsamer Geh- und Radweg“ (240) erkannt.",
    "241": "Hier wurde das blaue Schild „Getrennter Rad- und Gehweg“ (241) erkannt.",
    "239": "Hier wurde ein Gehweg-Schild (239) erkannt. Hängt am Weg auch ein blaues Radweg-Schild?",
}
ROUTE_PAGES = [
    ("Radrouten und ihre Rollen", WIKI + "Tag:route=bicycle"),
    ("bicycle=use_sidepath", WIKI + "Tag:bicycle=use_sidepath"),
]
VIEW_OF_ROAD = "Blick auf die Straße. Hängt am Radweg daneben ein blaues Schild?"

MOVE = """\
**So hängst du die Route um:**

- **iD:** Klicke den Radweg an und füge ihn unten unter „Relationen“ mit „+“ zur Radroute hinzu. Klicke danach die \
Straße an und entferne sie dort aus der Radroute.
- **JOSM:** Setze im Relationseditor den Radweg an die Stelle der Straße."""
MOVE_ALL = "- Bitte hänge {n} Radrouten um, nicht nur eine."
MOVE_ROLES = "- Die Rolle `forward` heißt: in Zeichenrichtung des Wegs. `backward` heißt: dagegen."
MOVE_ENDS = """\
- An beiden Enden muss die Route ohne Lücke weitergehen. Reicht ein Radweg weiter, als sie ihm folgt, teile ihn dort \
vorher auf.
- Buslinien und andere Relationen bleiben auf der Straße."""
TAKE_OUT = """\
**So geht es:** Klicke in iD die Straße an und entferne sie unten unter „Relationen“ aus der Radroute. In JOSM geht \
das im Relationseditor. Buslinien und andere Relationen bleiben auf der Straße."""
GOES_ON = """\
**Schau auch weiter im {where}:** Dort läuft die Route auf der Straße weiter, und daneben liegt wieder ein Radweg. Nur \
ist die Straße dort nicht gesperrt. Hängt auch dort ein blaues Schild, ergänze `bicycle=use_sidepath` und hänge die \
Route gleich mit um."""


def _of_sidepath(record) -> str:
    """The same for a cycle route on a road that is closed to bicycles because of the cycleway beside it."""
    relations, ways = record["relations"], record["cycleways"]
    many, moved = len(relations) > 1, all(r["moved"] for r in relations)
    if moved:
        action, how = "Nimm die Straße aus der Route.", TAKE_OUT
    else:
        action = "Hänge die Route auf den Radweg um."
        steps = [
            MOVE,
            MOVE_ALL.format(n="beide" if len(relations) == 2 else f"alle {len(relations)}") if many else None,
        ]
        steps += [MOVE_ROLES if any(e["role"] for way in ways for e in way["elements"]) else None, MOVE_ENDS]
        how = "\n".join(step for step in steps if step)
    if record["goes_on"]:
        how += "\n\n" + GOES_ON.format(where=" und im ".join(map(_compass, record["goes_on"])))
    return f"""\
### 🚧 Aufgabe: Gehört die Radroute hier auf den Radweg?

{_on_road(record, moved)}

**Das muss aus der Route heraus:**

{_elements(record["elements"])}

{_into_route(record, moved)}

---

### 🔍 Bitte prüfen

Es kommt auf das Schild am Radweg an:

- blaues Schild (237, 240 oder 241) → {action} `bicycle=use_sidepath` bleibt an der Straße.
- kein blaues Schild → Dann muss man den Radweg nicht benutzen. Setze an der Straße `bicycle=optional_sidepath` und \
lass die Route, wie sie ist.

{how}

{UNSURE}

---

### 🖼️ Bild & Karte

{_cycleway_images(record)}

{_tilda_line(record)}

{_route_lines(record)}

---

### 📚 Nützliche Links

{_links("240", ROUTE_PAGES)}

---

Die Vorschläge kommen aus einem Skript, das nur OSM-Daten vergleicht. Übernimm sie bitte nicht ungeprüft.

Viel Erfolg beim Prüfen und Mappen! 🗺️

*Stand der OSM-Daten: {_date(record["as_of"])}. Schilder und Bilder: © Mapillary, CC BY-SA 4.0.*
"""


def _on_road(record, moved: bool) -> str:
    """Which routes are on which road, and what lies beside it."""
    relations, ways, tags = record["relations"], record["cycleways"], record["elements"][0]["tags"]
    many = len(relations) > 1
    if many:
        lead = f"**{len(relations)} Radrouten** führen"
    elif relations[0]["name"]:
        lead = f"Die Radroute {_relation(relations[0])} führt"
    else:
        lead = f"[**Eine Radroute**]({_osm('relation', relations[0]['id'])}) führt"
    names = [f"**„{name}“**" for name in dict.fromkeys(e["name"] for e in record["elements"]) if name]
    street = f"den Straßen {names[0]} und {names[1]}. Die sind" if len(names) > 1 else "der Straße"
    street = street if len(names) > 1 else " ".join([street, *names]) + ". Die ist"
    tag = next(k for k in ("bicycle", "bicycle:forward", "bicycle:backward") if tags.get(k) == "use_sidepath")
    if moved:
        beside = "Auf dem Radweg liegt die Route schon, nur die Straße ist noch nicht heraus."
    else:
        if len(ways) == 2:
            beside = "Für jede Richtung ist daneben ein eigener Radweg eingetragen, und beide führen durch."
        elif ways[0]["towards"] is None:
            beside = "Der ist als eigener Weg eingetragen und führt durch, in beiden Richtungen derselbe."
        else:
            towards = _compass(ways[0]["towards"])
            beside = f"Die Route führt hier nur Richtung {towards}. Dafür ist ein Radweg eingetragen, der durchführt."
        beside += f" Stimmt das, {'gehören auch die Routen' if many else 'gehört auch die Route'} dorthin."
    if sidepaths.signed(record):
        beside += " Das blaue Schild steht schon in OSM."
    if record["others"]:
        other = next((r for r in record["others"] if r["name"]), record["others"][0])
        name = f"Die Radroute {_relation(other)}" if other["name"] else "Eine andere Radroute"
        beside += f" {name} liegt hier schon auf dem Radweg."
    out = (
        f"{lead} hier **{metres(record['length'])}** auf {street} in OSM für Fahrräder gesperrt: "
        f"`{tag}=use_sidepath` heißt, dass man den Radweg daneben benutzen muss. {beside}"
    )
    if not many:
        return out
    lines = []
    for r in relations:
        only = f"nur Richtung {_compass(r['towards'])}" if r["towards"] is not None else None
        there = "liegt schon auf dem Radweg, nur die Straße muss heraus" if r["moved"] and not moved else None
        lines.append(f"- {_relation(r)}" + _notes(only, there))
    return out + "\n\n**Diese Radrouten sind es:**\n\n" + "\n".join(lines)


def _relation(relation) -> str:
    name = f"„{relation['name']}“" if relation["name"] else f"Relation {relation['id']}, ohne Namen"
    return f"[**{name}**]({_osm('relation', relation['id'])})"


def _notes(*notes) -> str:
    notes = [note for note in notes if note]
    return f" – {', '.join(notes)}" if notes else ""


def _into_route(record, moved: bool) -> str:
    """The cycleways that have to go into the routes, by direction and with their roles."""
    ways, numbers = record["cycleways"], {r["id"] for r in record["relations"]}

    def lines(way, most=15):
        out = []
        for e in way["elements"]:
            shown = ("highway", "bicycle", "oneway", "traffic_sign")
            tags = " ".join(f"`{k}={e['tags'][k]}`" for k in shown if k in e["tags"])
            role = f" mit Rolle `{e['role']}`" if e["role"] and not moved else ""
            there = (
                "schon in der Route" if set(e["on"]) == numbers else "schon in einer der Routen" if e["on"] else None
            )
            longer = "reicht weiter als die Straße" if e["longer"] else None
            notes = "" if moved else _notes(there, longer)
            out.append(f"- [**Weg {e['id']}**]({_osm('way', e['id'])}){role}: {tags}{notes}")
        if len(out) > most:
            out[most - 1 :] = [f"- und {len(out) - most + 1} weitere Wege dazwischen"]
        return "\n".join(out)

    if moved:
        return "**Auf diesem Radweg liegt sie schon:**\n\n" + "\n".join(map(lines, ways))
    if ways[0]["towards"] is None:
        return f"**Das gehört hinein:**\n\n{lines(ways[0])}"
    return "\n\n".join(f"**Das gehört hinein, Richtung {_compass(w['towards'])}:**\n\n{lines(w)}" for w in ways)


def _cycleway_images(record) -> str:
    """The images beside a road: of the signs at its cycleway, or where that is missing."""
    missing = record["campaign"] == "missing_cycleways"
    shows, view = (WHERE_MISSING, VIEW_BESIDE_ROAD) if missing else (AT_CYCLEWAY, VIEW_OF_ROAD)
    lines, shown = [], set()
    for image in record.get("images") or []:
        sign = image["sign"]
        shown.add(sign)
        where = "von der Straße"
        if sign and missing:
            where = f"vom Schild {_side_of_road(record['cycleways'][image['cycleway']])}"
        elif sign:
            where = "vom Schild am Radweg"
            if len(record["cycleways"]) > 1:
                where += f" Richtung {_compass(record['cycleways'][image['cycleway']]['towards'])}"
        lines.append(
            f"- 📷 [**Mapillary-Bild {where}**]({_photo(record, image)}){BR}\n"
            f"({shows[sign] if sign else view} Aufgenommen am **{_date(image['date'])}**.)"
        )
    lines = lines or [_photo_map(record)]
    others = {}
    for sign in (record.get("signs") or []) + (record.get("look_at") or []):
        if sign["number"] not in shown:
            others.setdefault(sign["number"], sign["last_seen"])  # the newest come first
    if others:
        found = ", ".join(f"[**{n}**]({SIGN_TOOL}{n}) (zuletzt {_date(seen)})" for n, seen in others.items())
        lines.append(f"- 🛑 {'Außerdem hat Mapillary' if shown - {None} else 'Mapillary hat'} hier erkannt: {found}")
    return "\n\n".join(lines)


# What was detected where a cycleway is missing on the map. Below one in six of the blue signs hangs "Ende".
WHERE_MISSING = {number: f"{words} Steht „Ende“ darunter, hört er dort auf." for number, words in AT_CYCLEWAY.items()}
WHERE_MISSING |= {
    "239": "Hier wurde ein Gehweg-Schild (239) erkannt. Hängt „Radverkehr frei“ darunter?",
    "1022-10": "Hier wurde „Radverkehr frei“ (1022-10) erkannt. Hängt es unter einem Gehweg-Schild (239)?",
}
VIEW_BESIDE_ROAD = "Blick auf die Straße. Liegt daneben ein Radweg?"
CYCLEWAY_TAGS = """\
- 237 (Radweg): `highway=cycleway` `bicycle=designated`
- 240 (gemeinsamer Geh- und Radweg): `highway=path` `bicycle=designated` `foot=designated` `segregated=no`
- 241 (getrennter Geh- und Radweg): wie 240, aber `segregated=yes`
- kein Schild, aber klar als Radweg angelegt: dasselbe und `traffic_sign=none`

Trage das Schild am besten immer mit ein, zum Beispiel `traffic_sign=DE:240`. Gilt der Radweg nur in einer Richtung, \
ergänze `oneway:bicycle=yes`."""
FOUND_NOTHING = """\
- **Radweg, der durch einen Grünstreifen oder Ähnliches von der Fahrbahn getrennt ist** → Zeichne ihn als eigenen Weg \
ein und verbinde ihn an beiden Enden und an den Einmündungen.
- **Radweg direkt am Bordstein** → Es reicht, an der Straße `separate` durch `track` zu ersetzen.
- **nur ein Streifen auf der Fahrbahn** → an der Straße `lane` statt `separate`
- **kein Radweg** → an der Straße `no` statt `separate`"""
FOUND_PATH = """\
- **Radweg oder gemeinsamer Geh- und Radweg** → Setze am Weg `bicycle=designated` und was nach dem Schild noch dazu \
gehört.
- **Gehweg mit „Radverkehr frei“** (239 und 1022-10) → am Weg `bicycle=yes`, an der Straße `no` statt `separate`
- **Gehweg ohne Freigabe** → an der Straße `no` statt `separate`"""
ONLY_COMPULSORY = {  # with bicycle=use_sidepath as the only hint there is no `separate` to replace
    "an der Straße `separate` durch `track` zu ersetzen": "an der Straße `bicycle=use_sidepath` durch "
    "`cycleway:right=track` zu ersetzen",
    "an der Straße `lane` statt `separate`": "an der Straße `cycleway:right=lane` statt `bicycle=use_sidepath`",
    "an der Straße `no` statt `separate`": "`bicycle=use_sidepath` an der Straße entfernen",
}
BOTH_SIDES = (
    "Steht an der Straße `cycleway:both=separate` und stimmt das nur auf einer Seite, trage beide einzeln ein: "
    "`cycleway:left=*` und `cycleway:right=*`."
)
COMPULSORY = (
    "An der Straße steht auch `bicycle=use_sidepath`. Das stimmt nur, wenn daneben ein eigener Weg mit blauem Schild "
    "liegt (237, 240 oder 241). Sonst entferne es."
)


def _of_missing_cycleway(record) -> str:
    """The same for a cycle route on a road whose cycleway should be mapped beside it, and is not."""
    ways, tags = record["cycleways"], [e["tags"] for e in record["elements"]]
    paths = {e["id"]: e for way in ways for e in way["elements"]}
    nothing = any(not way["elements"] for way in ways) and not (paths and ways[0]["either"])
    compulsory = any("use_sidepath" in t.values() for t in tags)
    found = "\n\n".join(
        text
        for text in (
            FOUND_NOTHING if nothing else None,
            ("**Und der Weg, der dort schon eingetragen ist?**\n\n" if nothing else "") + FOUND_PATH if paths else None,
        )
        if text
    )
    if not any("separate" in t.values() for t in tags):
        for words, instead in ONLY_COMPULSORY.items():
            found = found.replace(words, instead)
    hints = ["Gilt das nur für ein Stück der Straße, teile sie dort."]
    hints += [BOTH_SIDES] if any(t.get("cycleway:both") == "separate" for t in tags) else []
    hints += [COMPULSORY] if compulsory and any("separate" in t.values() for t in tags) else []
    title = "Fehlt hier der Radweg?" if nothing else "Ist der Weg neben der Straße ein Radweg?"
    beside = f"\n\n**Und so der Weg daneben:**\n\n{_tagged(paths.values())}" if paths else ""
    return f"""\
### 🚧 Aufgabe: {title}

{_beside_road(record)}

**So steht die Straße in OSM:**

{_tagged(record["elements"])}{beside}

---

### 🔍 Bitte prüfen

**Was liegt dort wirklich?**

{found}

{" ".join(hints)} Die Radroute lass bitte, wie sie ist.

**Tags für den Radweg, je nach Schild:**

{CYCLEWAY_TAGS}

{UNSURE}

---

### 🖼️ Bild & Karte

{_cycleway_images(record)}

{_map_lines(record) if record["closed"] else _tilda_line(record)}

---

### 📚 Nützliche Links

{_links("240", [_FACILITIES, ("cycleway", WIKI + "Key:cycleway")])}

---

Das Skript kennt nur OSM-Daten und erkannte Schilder. Trage bitte nur ein, was du auf Bildern siehst oder vor Ort \
kennst.

Viel Erfolg beim Prüfen und Mappen! 🗺️

*Stand der OSM-Daten: {_date(record["as_of"])}. Schilder und Bilder: © Mapillary, CC BY-SA 4.0.*
"""


def _beside_road(record) -> str:
    """Which routes are on which road, where that says its cycleway is, and what is there."""
    ways = record["cycleways"]
    names = [f"**„{name}“**" for name in dict.fromkeys(e["name"] for e in record["elements"]) if name]
    street = f"den Straßen {names[0]} und {names[1]}" if len(names) > 1 else " ".join(["der Straße", *names])
    out = [f"{_route_names(record)} hier an {street if names else 'einer Straße'} entlang."]

    def there(way) -> str:
        """ "ist auf 260 m keiner", with the verb first."""
        long = f"auf **{metres(way['metres'])}**"
        if way["kind"] == CLOSED:
            return f"liegt {long} nur ein Gehweg, der in OSM für Fahrräder gesperrt ist"
        return f"liegt {long} nur ein Weg, an dem `bicycle=*` fehlt" if way["elements"] else f"ist {long} keiner"

    if ways[0]["either"]:
        separate = any("separate" in e["tags"].values() for e in record["elements"])
        out.append(
            "Laut OSM ist der Radweg als eigener Weg eingetragen, aber die Seite steht nicht dabei."
            if separate
            else "Laut OSM muss man den Radweg daneben benutzen (`bicycle=use_sidepath`)."
        )
        paths = [way for way in ways if way["elements"]]
        where = "auf beiden Seiten" if len(paths) > 1 else _side_of_road(paths[0]) if paths else "daneben"
        way = max(paths or ways, key=lambda way: way["metres"])
        out.append(f"{where[0].upper()}{where[1:]} {there(way)}{', sonst nichts' if len(paths) == 1 else ''}.")
    elif len(ways) == 1:
        out.append(f"Laut OSM ist der Radweg {_side_of_road(ways[0])} als eigener Weg eingetragen.")
        verb, rest = there(ways[0]).split(" ", 1)
        out.append(f"Dort {verb} aber {rest}.")
    else:
        out.append("Laut OSM ist der Radweg auf beiden Seiten als eigener Weg eingetragen. Das passt nicht:")
        sides = [f"- {_side_of_road(way)} {there(way)}" for way in ways]
        out = [" ".join(out) + "\n\n" + "\n".join(sides) + "\n\n"]
    joins = max(way["joins"] for way in ways)
    more = []
    if joins:
        more.append(f"An {'beiden Enden' if joins == 2 else 'einem Ende'} geht es mit einem Radweg weiter.")
    if any(way["facing"] for way in ways):
        more.append("Auf der anderen Seite gibt es einen Radweg, aber nur für die Gegenrichtung.")
    if sidepaths.signed(record):
        more.append("Das blaue Schild steht schon in OSM.")
    if record["closed"] and not any(way["kind"] == PATH for way in ways):
        more.append("Die Straße selbst ist für Fahrräder gesperrt, ein Fahrrad-Router kommt hier also nicht durch.")
    return (" ".join(out) + " " + " ".join(more)).replace("\n ", "\n").strip()


def _side_of_road(way) -> str:
    """ "auf der Südseite", or by the tag of the road when that winds too much to say."""
    if way["towards"] is not None:
        return f"auf der {_compass(way['towards']).removesuffix('en')}seite"
    return f"{'links' if way['side'] == 'left' else 'rechts'} (in Zeichenrichtung der Straße)"


def _tagged(elements, most: int = 6) -> str:
    """One line per way with all tags about its cycleway."""
    shown = ("highway", "footway", "bicycle", "bicycle:forward", "bicycle:backward", "foot", "cycleway")
    shown += ("cycleway:both", "cycleway:left", "cycleway:right", "oneway", "oneway:bicycle", "traffic_sign")
    lines = []
    for e in elements:
        tags = " ".join(f"`{k}={e['tags'][k]}`" for k in shown if k in e["tags"])
        name = f" „{e['name']}“" if e["name"] else ""
        lines.append(f"- [**Weg {e['id']}**]({_osm('way', e['id'])}){name}: {tags}")
    if len(lines) > most:
        lines[most - 1 :] = [f"- und {len(lines) - most + 1} weitere Wege, siehe Karte"]
    return "\n".join(lines)


def _route_lines(record) -> str:
    """Where to see the route, and where to see after the edit whether it has a gap."""
    number = next((r for r in record["relations"] if not r["moved"]), record["relations"][0])["id"]
    trails = f"https://cycling.waymarkedtrails.org/#route?id={number}&map=16/{record['lat']:.5f}/{record['lon']:.5f}"
    return (
        f"- 🧭 [**Route auf Waymarked Trails ansehen**]({trails}){BR}\n(Zeigt den ganzen Verlauf.)\n\n"
        f"- ✅ [**Route auf Lücken prüfen**](https://ra.osmsurround.org/analyzeRelation?relationId={number}){BR}\n"
        "(Nach deiner Änderung: „no cache“ ankreuzen und neu laden.)"
    )


def _compass(degrees: float) -> str:
    return SIDE[round(degrees / 45) % 8]


def _what_happened(record) -> str:
    if record["campaign"] == "oneways":
        share = f"{record['share'] * 100:.0f} %"
        return (
            f"**{record['against']} von {record['rides']} Radfahrten ({share})** gingen hier entgegen der "
            "Einbahnrichtung. In OSM steht nichts dazu, ob das erlaubt ist, deshalb lassen Fahrrad-Router nur "
            "eine Richtung zu."
        )
    route = record["route"]
    rides = f"**{record['rides']} Radfahrten** gingen hier durch (beide Richtungen)."
    if route["now"] is None:
        return f"{rides} Ein Fahrrad-Router (Valhalla) findet hier heute **keine Route**."
    return (
        f"{rides} Ein Fahrrad-Router (Valhalla) macht hier heute einen Umweg: "
        f"**{metres(route['now'])} statt {metres(route['ridden'])}**."
    )


def metres(m: float) -> str:
    """ "470 m" or "3,2 km"."""
    if m >= 950:
        return f"{m / 1000:.1f} km".replace(".", ",")
    return f"{round(m, -1):.0f} m" if m >= 20 else f"{m:.0f} m"


def _elements(elements, most: int = 5) -> str:
    """One line per OSM element: link, the tags that matter, what is odd about them."""
    per = {}
    for e in elements:
        per.setdefault((e["type"], e["id"]), []).append(e)
    lines = []
    for (what, number), causes in per.items():
        e = causes[0]
        tags = " ".join(f"`{k}={e['tags'][k]}`" for k in DECISIVE if k in e["tags"])
        street = f" „{e['name']}“" if e.get("name") else ""
        notes = [note for note in map(_note, causes) if note]
        lines.append(
            f"- [**{'Knoten' if what == 'node' else 'Weg'} {number}**]({_osm(what, number)}){street}: {tags}"
            + "".join(f" – {note}" for note in dict.fromkeys(notes))
        )
    if len(lines) > most:
        lines[most - 1 :] = [f"- und {len(lines) - most + 1} weitere Wege, siehe Karte"]
    return "\n".join(lines)


def _note(e) -> str | None:
    if e["kind"] == classify.UNCONNECTED:
        return f"kein Anschluss an [Knoten {e['node']}]({_osm('node', e['node'])}), {max(e['metres'], 1):.0f} m daneben"
    if e["kind"] in (classify.UNTAGGED, classify.ACCESS) and classify.sign_says(e["tags"]):
        return "laut `traffic_sign` für Räder frei"
    if e["kind"] == classify.UNTAGGED:
        return "kein `bicycle=*`"
    if e["kind"] == classify.OUTDATED:
        return f"zuletzt bearbeitet am {_date(e['edited'])}"
    return None


def _osm(what, number) -> str:
    return f"https://www.openstreetmap.org/{what}/{number}"


def _check(record) -> str:
    kind, *others = record["kinds"]
    out = CHECK[kind]
    crossing = any(e["tags"].get("footway") == "crossing" for e in record["elements"])
    if kind == classify.UNTAGGED and crossing:
        out += "\n" + CROSSING
    if kind == classify.DIRECTION and record.get("share", 0) >= WRONG_WAY_SHARE:
        out = f"{WRONG_WAY}\n\n{out}"
    out += "\n\n" + UNSURE
    if others:
        out += "\n\n**Außerdem:** " + " ".join(ALSO[k] for k in others if k in ALSO)
    return out


# What an image shows, by where it was taken and the sign on it. The plate below the sign decides.
IMAGE = {
    "spot": "Mapillary-Bild anzeigen",
    "out": "Mapillary-Bild vom Ende der Straße",
    "in": "Mapillary-Bild vom Anfang der Straße",
    "street": "Mapillary-Bild aus der Straße",
}
SHOWS = {
    "267": "Hier wurde „Verbot der Einfahrt“ (267) erkannt. Hängt „Radverkehr frei“ darunter?",
    "220-10": "Hier wurde das Einbahnstraßen-Schild (220) erkannt. Hängt „Radverkehr im Gegenverkehr“ darunter?",
    "1022-10": "Hier wurde „Radverkehr frei“ (1022-10) erkannt.",
    "1000-33": "Hier wurde „Radverkehr im Gegenverkehr“ (1000-33) erkannt.",
}
WITH_PLATE = {
    "267": "Hier wurde „Verbot der Einfahrt“ (267) erkannt und darunter noch ein Schild. Ist es „Radverkehr frei“?",
    "220-10": "Hier wurde das Einbahnstraßen-Schild (220) erkannt und darunter noch ein Schild. "
    "Ist es „Radverkehr im Gegenverkehr“?",
}
WITHOUT_PLATE = {
    "267": "Hier wurde „Verbot der Einfahrt“ (267) erkannt, ohne Schild darunter. Ist das noch so, auch am Schild "
    "gegenüber?",
    "220-10": "Hier wurde das Einbahnstraßen-Schild (220) erkannt, ohne Schild darunter. "
    "Es kommt also auf das andere Ende der Straße an.",
}
BESIDE_CYCLEWAY = (
    "Hier wurde „Verbot der Einfahrt“ (267) erkannt, ohne Schild darunter, in der Nähe aber ein Radweg-Schild "
    "({signs}). Führt ein Radweg gegen die Einbahnrichtung, der in OSM fehlt?"
)
for texts in (SHOWS, WITH_PLATE, WITHOUT_PLATE):
    texts["220-20"] = texts["220-10"]
VIEW = {
    "spot": "Blick auf die Stelle.",
    "out": "Blick in die Straße hinein, gegen die Einbahnrichtung.",
    "in": "Blick auf die Einmündung.",
    "street": "Die Schilder hängen am Anfang und am Ende der Straße: Klicke dich von hier aus dorthin.",
}


def _photo(record, image) -> str:
    """The link to an image, on which the signs that matter are marked."""
    return f"https://www.mapillary.com/app/?pKey={image['id']}&focus=photo{_highlight(record)}"


def _photo_map(record) -> str:
    """Without an image the link to the map of all images."""
    url = f"https://www.mapillary.com/app/?lat={record['lat']:.6f}&lng={record['lon']:.6f}&z=18{_highlight(record)}"
    note = "Aufnahmen und erkannte Schilder hier" if "images" not in record else "Vielleicht ist inzwischen eins da"
    return f"- 📷 [**Mapillary-Karte öffnen**]({url}){BR}\n({note}.)"


def _highlight(record) -> str:
    if record["campaign"] in ("sidepaths", "missing_cycleways"):
        numbers = WHERE_MISSING if record["campaign"] == "missing_cycleways" else AT_CYCLEWAY
        classes = [value for value, number in (SIGNS | ANSWERS).items() if number in numbers]
    else:
        classes = SIGNS | (ONEWAY_ANSWERS if record["campaign"] == "oneways" else ANSWERS)
    return "".join(f"&trafficSign[]={value}" for value in classes)


def _image_line(record) -> str:
    lines = []
    for image in record.get("images") or []:
        sign, texts = image["sign"], {True: WITH_PLATE, False: WITHOUT_PLATE}.get(image.get("below"), SHOWS)
        shows = texts.get(sign, f"Hier wurde das Zeichen {sign} erkannt.") if sign else VIEW[image["where"]]
        if sign == "267" and texts is WITHOUT_PLATE and record.get("cycleway_signs"):
            shows = BESIDE_CYCLEWAY.format(signs=", ".join(record["cycleway_signs"]))
        taken = f"Aufgenommen am **{_date(image['date'])}**."
        lines.append(f"- 📷 [**{IMAGE[image['where']]}**]({_photo(record, image)}){BR}\n({shows} {taken})")
    lines = lines or [_photo_map(record)]
    if record.get("signs"):
        found = ", ".join(
            f"[**{s['number']}**]({SIGN_TOOL}{s['number']}) (zuletzt {_date(s['last_seen'])})" for s in record["signs"]
        )
        lines.append(f"- 🚲 Mapillary hat hier Radverkehrs-Schilder erkannt: {found}")
    return "\n\n".join(lines)


def _tilda_line(record) -> str:
    # The map of TILDA opens with the direction layer switched on for oneway streets.
    layers = "u2l1yy.u2x5.0" if record["campaign"] == "oneways" else "u2l1yy.twll.0"
    tilda = (
        f"https://tilda-geo.de/regionen/radinfra?map=17.4/{record['lat']:.5f}/{record['lon']:.5f}"
        f"&config={layers}&v=4&data=mapillary-cycleway-traffic-signs"
    )
    return (
        f"- 🗺️ [**In radinfra.de bzw. TILDA ansehen**]({tilda}){BR}\n"
        "(Hinweis: Ist hilfreich, um den aktuellen Stand der Radinfrastruktur vor Ort zu prüfen.)"
    )


def _map_lines(record) -> str:
    look = _tilda_line(record)
    if not record["route"]:  # a ring has no ends to go between
        return look
    start, end = record["route"]["start"], record["route"]["end"]
    route = quote(f"{start[1]:.5f},{start[0]:.5f};{end[1]:.5f},{end[0]:.5f}", safe="")
    return (
        f"{look}\n\n- 🧭 [**Fahrrad-Route auf openstreetmap.org**](https://www.openstreetmap.org/directions"
        f"?engine=fossgis_valhalla_bicycle&route={route}){BR}\n"
        "(Zeigt den Umweg. Etwa ein bis zwei Tage nach deiner Änderung sollte er weg sein.)"
    )


def _links(signs, pages) -> str:
    lines = [f"- 🛑 [**Traffic Sign Tool** – DE:{signs}]({SIGN_TOOL}{signs})"] if signs else []
    lines += [f"- 🚴 [**OSM-Wiki: {title}**]({url})" for title, url in pages]
    lines.append(
        "- 📷 [**Chrome Browser plugin: Mapillary Traffic Sign & Image ID Copier**]"
        "(https://chromewebstore.google.com/detail/mapillary-traffic-sign-im/eagencdgcmgechomeedlbkhfcihdjhdg)"
    )
    return "\n".join(lines)


def _date(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d.%m.%Y")
