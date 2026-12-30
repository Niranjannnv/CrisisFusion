"""Downloads the named places of Alappuzha district from OpenStreetMap, and
loads them into the database. Both are free and need no key.

    python -m workers.map_data download   (once, needs the internet)
    python -m workers.map_data load       (needs the database, not the internet)
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

from common.place_words import name_sound, name_without_type

ROOT = Path(__file__).resolve().parents[1]
MAP_FILE = ROOT / "data" / "map" / "alappuzha_places.json"
SERVER = "https://overpass-api.de/api/interpreter"
FEWEST_PLACES = 1000  # fewer than this means something went wrong

# Overpass numbers an area as 3600000000 plus its OpenStreetMap relation.
# Relation 3743889 is Alappuzha district.
QUERY = """
[out:json][timeout:180];
area(3603743889)->.district;
(
  nwr(area.district)[name][place];
  nwr(area.district)[name][amenity];
  nwr(area.district)[name][building];
  nwr(area.district)[name][landuse=religious];
  nwr(area.district)[name][man_made=bridge];
  nwr(area.district)[name][bridge];
  nwr(area.district)["bridge:name"];
  nwr(area.district)[name][railway~"^(station|halt)$"];
  nwr(area.district)[name][waterway~"^(dam|weir|lock_gate)$"];
  nwr(area.district)[name][natural=beach];
  nwr(area.district)[name][tourism=hostel];
);
out tags center;
"""

VILLAGES = {
    "city", "town", "village", "hamlet", "isolated_dwelling",
    "suburb", "quarter", "neighbourhood", "locality", "island", "islet",
}  # fmt: skip
WORSHIP = {"hindu": "temple", "christian": "church", "muslim": "mosque"}
# What the map says a place is, checked in this order.
TYPES_BY_TAG = {
    "amenity": {
        "school": "school",
        "college": "school",
        "hospital": "hospital",
        "clinic": "hospital",
        "post_office": "post_office",
        "ferry_terminal": "jetty",
        "bus_station": "bus_station",
        "marketplace": "market",
    },
    "railway": {"station": "railway_station", "halt": "railway_station"},
    "waterway": {"dam": "dam", "weir": "dam", "lock_gate": "dam"},
    "natural": {"beach": "beach"},
    "tourism": {"hostel": "hostel"},
    "building": {
        "temple": "temple",
        "church": "church",
        "chapel": "church",
        "cathedral": "church",
        "mosque": "mosque",
        "school": "school",
        "college": "school",
        "hospital": "hospital",
    },
}
# Many buildings have a telling name but no exact type.
TYPES_BY_NAME = {
    "temple": r"temple|kshethram|kshetram|ക്ഷേത്രം",
    "church": r"church|chapel|cathedral",
    "mosque": r"mosque|masjid",
    "school": r"(?<!driving )school|l\.?p\.?s\.?|u\.?p\.?s\.?|h\.?s\.?s\.?",
    "hospital": r"hospital|health cent(?:re|er)|dispensary",
    "post_office": r"post office",
    "jetty": r"jetty",
    "bridge": r"bridge|paa?lam|പാലം",
    "market": r"(?<!super )(?<!hyper )market|chantha|ചന്ത",
    "hostel": r"hostel",
}
# Something beside or named after the place, such as "Temple Road Stores".
NOT_THE_PLACE = re.compile(
    r"\b(auditorium|bakery|building|canteen|cemetery|complex|convent|ground|hall|hotel"
    r"|house|junction|office room|parish|parking|pond|quarters|residency|road|shop|shopping"
    r"|stage|stall|stores?|stadium|textiles?|toilet|workshop)\b",
    re.I,
)
NAME_TAGS = {
    "name", "alt_name", "old_name", "official_name", "loc_name", "short_name", "int_name",
}  # fmt: skip


class DownloadFailed(Exception):
    """The map could not be downloaded. The text says what to do."""


# Reading the map


def names_of(tags):
    """Every name the place has, such as {"name": "Thakazhi", "name:ml": "തകഴി"}."""
    # A bridge's plain name is often the name of its road.
    prefix = "bridge:" if tags.get("bridge:name") else ""
    names = {}
    for tag, value in tags.items():
        if not tag.startswith(prefix):
            continue
        tag = tag.removeprefix(prefix)
        kind, _, language = tag.partition(":")
        # "name:ml" is a language. "name:etymology" is not.
        if kind in NAME_TAGS and re.fullmatch(r"([a-z]{2,3}(-\w+)?)?", language):
            if value.strip():
                names[tag] = value.strip()
    return names


def type_from_name(names):
    for place_type, words in TYPES_BY_NAME.items():
        for name in names.values():
            found = re.search(rf"(?<!\w)(?:{words})(?!\w)", name, re.I)
            if found and not NOT_THE_PLACE.search(name):
                return place_type
    return None


def type_of(tags, names):
    """What kind of place this is, or None if it is not one we keep."""
    if tags.get("place") in VILLAGES:
        return "village"
    if tags.get("amenity") == "place_of_worship":
        # Unknown stays unknown: a name may still tell us, else it is just "worship".
        return WORSHIP.get(tags.get("religion")) or type_from_name(names) or "worship"
    if tags.get("man_made") == "bridge" or tags.get("bridge:name"):
        return "bridge"
    for tag, types in TYPES_BY_TAG.items():
        if tags.get(tag) in types:
            return types[tags[tag]]
    if tags.get("bridge"):
        return "bridge" if type_from_name(names) == "bridge" else None
    # The grounds of a temple or church. Some places are only mapped this way.
    if tags.get("landuse") == "religious":
        return type_from_name(names)
    # A shop, office or bank keeps its own type even if its name says "market".
    if tags.get("building") and not {"amenity", "shop", "office"} & tags.keys():
        return type_from_name(names)
    return None


def read_places(reply):
    """Turn the map server's reply into our places, in a steady order."""
    places = {}
    for item in reply["elements"]:
        tags = item.get("tags", {})
        names = names_of(tags)
        place_type = type_of(tags, names)
        point = item.get("center", item)  # a building has a centre, a dot does not
        if not names or not place_type or "lat" not in point:
            continue
        osm_id = f"{item['type']}/{item['id']}"
        places[osm_id] = {
            "osm_id": osm_id,
            "type": place_type,
            "names": dict(sorted(names.items())),
            "lat": round(point["lat"], 6),
            "lon": round(point["lon"], 6),
        }
    return [places[osm_id] for osm_id in sorted(places)]


# Downloading


def ask_server(open_url=urllib.request.urlopen):
    request = urllib.request.Request(
        SERVER,
        data=urllib.parse.urlencode({"data": QUERY}).encode(),
        headers={"User-Agent": "district-map-download/1.0"},
    )
    try:
        with open_url(request, timeout=240) as answer:
            reply = json.load(answer)
    except urllib.error.HTTPError as error:
        if error.code in (429, 504):
            raise DownloadFailed("The free map server is busy. Try again in 10 minutes.") from None
        raise DownloadFailed(f"The map server refused the request (code {error.code}).") from None
    except (OSError, ValueError) as error:
        raise DownloadFailed(f"No usable answer from the map server: {error}") from None
    # The server can stop halfway and still answer. It then adds a remark.
    if "elements" not in reply or "error" in reply.get("remark", ""):
        raise DownloadFailed(f"The answer is incomplete: {reply.get('remark', 'no places')}")
    return reply


def save_map(reply, path):
    places = read_places(reply)
    if len(places) < FEWEST_PLACES:
        raise DownloadFailed(f"Only {len(places)} places came back, so the file was not changed.")
    about = {
        "source": "© OpenStreetMap contributors",
        "licence": "https://opendatacommons.org/licenses/odbl/1-0/",
        "map_date": reply["osm3s"]["timestamp_osm_base"][:10],
    }
    lines = ",\n".join(json.dumps(place, ensure_ascii=False) for place in places)
    text = json.dumps(about, ensure_ascii=False, indent=0)[:-2] + f',\n"places": [\n{lines}\n]}}\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the old file first, so a crash never leaves half a map.
    unfinished = path.with_suffix(".tmp")
    unfinished.write_text(text, encoding="utf-8", newline="\n")
    unfinished.replace(path)
    return places


# Loading


def load_map(db, path):
    """Copy the file into the places table. Running it twice changes nothing."""
    content = json.loads(path.read_text(encoding="utf-8"))
    map_date = date.fromisoformat(content["map_date"])
    newest = db.execute("SELECT max(map_date) FROM places").fetchone()[0]
    if newest and newest > map_date:
        raise ValueError(f"The database already has a newer map, from {newest}.")
    with db.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO places (osm_id, type, names, point, map_date)
            VALUES (%(osm_id)s, %(type)s, %(names)s,
                    ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), %(map_date)s)
            ON CONFLICT (osm_id) DO UPDATE
            SET type = excluded.type, names = excluded.names,
                point = excluded.point, map_date = excluded.map_date
            """,
            [
                place | {"names": Jsonb(place["names"]), "map_date": map_date}
                for place in content["places"]
            ],
        )
    load_names(db)
    return len(content["places"])


def load_names(db):
    """Fill place_names again from places. Nothing else is kept there."""
    db.execute("DELETE FROM place_names")
    rows = []
    for place_id, place_type, names in db.execute("SELECT id, type, names FROM places").fetchall():
        for name in {part.strip() for value in names.values() for part in value.split(";")}:
            sound = name_sound(name) if place_type == "village" else name_without_type(name)
            if sound:  # "Temple" alone says nothing, and some scripts cannot be read
                rows.append((place_id, name, sound))
    with db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO place_names (place_id, name, sound) VALUES (%s, %s, %s)"
            " ON CONFLICT DO NOTHING",
            sorted(rows),
        )


def summary(places):
    """How many places of each type, and how many have a Malayalam name."""
    counts = {}
    for place in places:
        count = counts.setdefault(place["type"], [0, 0])
        count[0] += 1
        count[1] += any(re.search("[\u0d00-\u0d7f]", name) for name in place["names"].values())
    return "\n".join(
        f"{place_type}: {total}, {malayalam} with a Malayalam name"
        for place_type, (total, malayalam) in sorted(counts.items(), key=lambda c: -c[1][0])
    )


def main():
    parser = argparse.ArgumentParser(description="The free map of Alappuzha district.")
    parser.add_argument("action", choices=["download", "load"])
    action = parser.parse_args().action
    try:
        if action == "download":
            print("Asking OpenStreetMap. This can take a few minutes.")
            places = save_map(ask_server(), MAP_FILE)
            print(f"Saved {len(places)} places in {MAP_FILE.relative_to(ROOT)}")
            print(summary(places))
        elif not MAP_FILE.exists():
            sys.exit("There is no map file yet. Run the download first.")
        else:
            load_dotenv(ROOT / ".env")
            with psycopg.connect(os.environ["DATABASE_URL"]) as db:
                print(f"Loaded {load_map(db, MAP_FILE)} places into the database.")
    except (DownloadFailed, ValueError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
