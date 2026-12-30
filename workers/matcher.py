"""Finds which places on the map a message's place words could mean.

It uses fixed rules, so the same words always give the same answer. It only
reads the database, and treats the words as names to compare, never as
instructions. Try it, after loading the map:

    python -m workers.matcher "Nedumudy palathinte aduthulla veedu"
"""

import argparse
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from common.place_words import (
    OUTSIDE_TOWNS,
    base_forms,
    is_ignored,
    name_sound,
    position_of,
    split_position,
    types_of,
)
from common.sounds import sound_spelling

# Change this whenever the rules, limits or word lists change. Saved results keep
# their version, and the location worker then saves new ones beside them.
RULES_VERSION = "1"

MOST_CANDIDATES = 3
LANDMARK_CIRCLE = 150  # metres
VILLAGE_CIRCLE = 2000  # metres; a landmark this close to a village counts as in it
TOO_FAR = 5000  # metres; further than this from the named village, it is another place

# How alike two sounds are, from 0 to 1. Tuned on the practice messages.
NAME_AGREES = 0.7
NAME_PARTLY_AGREES = 0.45
VILLAGE_AGREES = 0.6
NEARLY_AS_WELL = 0.1

LEVELS = ("high", "medium", "low")
WORSHIP = {"temple", "church", "mosque"}


@dataclass
class Words:
    """What one phrase says about a place, by sound."""

    types: tuple = ()
    names: list = field(default_factory=list)  # right before the type: St George church
    others: list = field(default_factory=list)  # names anywhere else in the phrase
    position: str | None = None


@dataclass
class Candidate:
    place_id: int
    osm_id: str
    name: str
    type: str
    lat: float
    lon: float
    circle: int  # metres
    confidence: str
    reason: str


@dataclass
class Match:
    candidates: list
    note: str | None = None  # why there are no candidates


# Reading the words


def longest(check, words, start):
    """The longest run of up to three words that the check knows."""
    for length in range(min(3, len(words) - start), 0, -1):
        found = check(" ".join(words[start : start + length]))
        if found:
            return found, length
    return None, 0


def split_phrase(phrase):
    words = re.findall(r"[^\s,;:.!?()\"/]+|[,;:!?()]", re.sub(r"\b(\w)\.(?=\w\b)", r"\1 ", phrase))
    result = Words()
    run = []  # names since the last word that is not a name

    def end_run():
        result.others += run
        run.clear()

    place = 0
    while place < len(words):
        word = words[place]
        position, length = longest(position_of, words, place)
        if position:
            result.position = result.position or position
            end_run()
            place += length
            continue
        types, length = longest(types_of, words, place)
        if not types:
            first, position = split_position(word)
            if position:
                result.position = result.position or position
                types, length = types_of(first), 1
                if not types:
                    run.append(first)
        if types:
            if result.types:
                end_run()
            else:
                result.types, result.names = types, list(run)
                run.clear()
        elif position or not sound_spelling(word) or is_ignored(word):
            end_run()
        else:
            run.append(word)
        place += max(length, 1)
    end_run()
    return result


# Looking at the map


def find_villages(db, words):
    """Villages named by the words. Returns {sound: [place row]} and the words left."""
    villages, left, place = [], [], 0
    while place < len(words):
        for length in range(min(3, len(words) - place), 0, -1):
            *start, last = name_sound(" ".join(words[place : place + length])).split() or [""]
            forms = [" ".join([*start, form]) for form in base_forms(last)]
            rows = village_rows(db, forms, length)
            if rows:
                villages += rows
                break
        else:
            left.append(words[place])
            length = 1
        place += length
    return villages, left


def village_rows(db, forms, length):
    query = """
        SELECT p.id, p.osm_id, n.name, n.sound, ST_Y(p.point::geometry) AS lat,
               ST_X(p.point::geometry) AS lon, similarity(n.sound, f.form) AS fit
        FROM unnest(%s::text[]) WITH ORDINALITY AS f (form, nth)
        JOIN place_names n ON {}
        JOIN places p ON p.id = n.place_id
        WHERE p.type = 'village' AND char_length(f.form) > 3
          AND p.map_date = (SELECT max(map_date) FROM places)
        ORDER BY f.nth, fit DESC, p.id
    """
    rows = db.execute(query.format("n.sound = f.form"), [forms]).fetchall()
    if not rows and length == 1:  # a small spelling mistake
        rows = db.execute(
            query.format(
                "n.sound %% f.form AND similarity(n.sound, f.form) >= 0.65"
                " AND abs(char_length(n.sound) - char_length(f.form)) <= 2"
            ),
            [forms],
        ).fetchall()
    if not rows:
        return []
    best = rows[0][3]
    return [row for row in rows if row[3] == best]


def landmark_rows(db, types, name, villages):
    """Landmarks of these kinds whose name is alike, or which are near the village."""
    return db.execute(
        """
        WITH village AS (
            SELECT p.point, v.sound
            FROM unnest(%(ids)s::bigint[], %(sounds)s::text[]) AS v (id, sound)
            JOIN places p ON p.id = v.id
        ), fits AS (
            SELECT p.id, p.osm_id, n.name, p.type, p.point,
                   strict_word_similarity(%(name)s, n.sound) AS name_fit,
                   coalesce((SELECT max(strict_word_similarity(sound, n.sound)) FROM village), 0)
                       AS village_fit,
                   similarity(%(whole)s, n.sound) AS whole_fit,
                   (SELECT min(ST_Distance(p.point, village.point)) FROM village) AS metres,
                   coalesce(n.sound = ANY(%(sounds)s::text[]), false) AS only_village
            FROM places p LEFT JOIN place_names n ON n.place_id = p.id
            WHERE p.type = ANY(%(types)s)
              AND p.map_date = (SELECT max(map_date) FROM places)
        )
        SELECT DISTINCT ON (id) id, osm_id, name, type,
               ST_Y(point::geometry), ST_X(point::geometry),
               coalesce(name_fit, 0), coalesce(village_fit, 0), coalesce(whole_fit, 0), metres,
               only_village
        FROM fits
        WHERE name_fit >= %(least)s OR village_fit >= %(village)s OR metres <= %(circle)s
        ORDER BY id, coalesce(name_fit, 0) + coalesce(village_fit, 0) DESC, whole_fit DESC
        """,
        {
            "ids": [row[0] for row in villages],
            "sounds": [row[3] for row in villages],
            "name": name,
            "whole": " ".join([name, *{row[3] for row in villages}]).strip(),
            "types": [*types, *(["worship"] if WORSHIP & set(types) else [])],
            "least": NAME_PARTLY_AGREES,
            "village": VILLAGE_AGREES,
            "circle": VILLAGE_CIRCLE,
        },
    ).fetchall()


# Choosing


def metres_apart(one, other):
    # Close enough over a few hundred metres in Kerala.
    north, east = (one.lat - other.lat) * 110_600, (one.lon - other.lon) * 109_800
    return (north**2 + east**2) ** 0.5


def rate(row, name, villages):
    """A candidate and its score, or None if it does not fit."""
    id, osm_id, found, type, lat, lon, name_fit, village_fit, whole_fit, metres, only_village = row
    kind = type.replace("_", " ")
    named_after_village = village_fit >= VILLAGE_AGREES
    in_village = named_after_village or (metres is not None and metres <= VILLAGE_CIRCLE)
    village = villages[0][2] if villages else None
    if not name:  # only a village and a type, such as "Nedumudy bridge"
        name_fit = village_fit
        name_agrees = named_after_village
    else:
        name_agrees = name_fit >= NAME_AGREES

    weak = False  # weak fits come after the village itself
    if name_agrees and in_village:
        level, reason = "high", f"The name, the type ({kind}) and the village all agree"
    elif name_agrees and not villages:
        level, reason = "medium", f"The name and the type ({kind}) agree, but no village is named"
    elif only_village:  # "Mullakkal Bhagavathi temple" may be the map's "Mullakkal Temple"
        level, reason = "medium", f"The type ({kind}) and village agree. The map has no more name"
        name_fit = village_fit
    elif named_after_village:
        level, reason = "low", f"The type ({kind}) and the village agree, but not the rest"
    elif name_agrees and metres <= TOO_FAR:
        weak = True
        far = f"it is {metres / 1000:.0f} km from {village}"
        level, reason = "low", f"The name and type ({kind}) agree, but {far}"
    elif name and name_fit >= NAME_PARTLY_AGREES and (in_village or not villages):
        level, reason = "low", f"The type ({kind}) agrees, and part of the name"
    elif not name and in_village:
        weak = True
        level, reason = "low", f"A {kind} near {village}, but its name does not say {village}"
    else:
        return None
    candidate = Candidate(
        id, osm_id, found or f"unnamed {kind}", type, lat, lon, LANDMARK_CIRCLE, level, reason
    )
    score = (
        LEVELS.index(level),
        weak,
        -round(name_fit, 3),
        not named_after_village,
        -round(whole_fit, 3),
        metres or 0,
        id,
    )
    return score, candidate


def without_repeats(rated):
    """Places of one type inside one circle are one answer. The best fit stays."""
    kept = []
    for score, candidate in sorted(rated, key=lambda item: item[0]):
        if not any(
            candidate.type == other.type and metres_apart(candidate, other) <= LANDMARK_CIRCLE
            for _, other in kept
        ):
            kept.append((score, candidate))
    return kept


def lower_if_rivals(rated):
    """At most one place can be "high", and only if no other fits nearly as well."""
    result = []
    for place, (score, candidate) in enumerate(rated):
        others = rated[1:2] if place == 0 else rated[:1]
        rival = any(o.confidence == "high" for _, o in others) and (
            place > 0 or others[0][0][2] - score[2] <= NEARLY_AS_WELL
        )
        if candidate.confidence == "high" and rival:
            reason = candidate.reason + ", but another place fits as well or better"
            candidate = replace(candidate, confidence="medium", reason=reason)
            score = (LEVELS.index("medium"), *score[1:])
        result.append((score, candidate))
    return sorted(result, key=lambda item: item[0])


def village_candidates(villages, confidence, reason):
    found = {}
    for id, osm_id, name, _, lat, lon, _ in villages:
        found[id] = Candidate(
            id, osm_id, name, "village", lat, lon, VILLAGE_CIRCLE, confidence, reason
        )
    return list(found.values())


def match(db, phrases):
    """Up to three candidates for one group of people, best first."""
    parts = [split_phrase(phrase) for phrase in phrases]
    read = []
    for part in parts:
        villages, names = find_villages(db, part.names)
        other_villages, others = find_villages(db, part.others)
        read.append((part, villages or other_villages, names, others))

    villages = next((found for _, found, _, _ in read if found), [])
    # The phrase that names a landmark most fully decides.
    part, _, names, _ = max(
        read,
        key=lambda r: (bool(r[0].types), bool(r[2]) + bool(r[1])),
        default=(Words(), [], [], []),
    )
    unknown = [word for _, _, names_left, others in read for word in names_left + others]

    if not villages and any(
        form in OUTSIDE_SOUNDS for word in unknown for form in base_forms(name_sound(word))
    ):
        return Match([], "outside the district")

    name = name_sound(" ".join(names))
    says = f'. The message says "{part.position}"' if part.position else ""
    rated = []
    if part.types and (name or villages):
        rows = landmark_rows(db, part.types, name, villages)
        rated = [found for row in rows if (found := rate(row, name, villages))]
        rated = lower_if_rivals(without_repeats(rated))
    strong, weak = [
        [replace(c, reason=c.reason + says) for score, c in rated if score[1] == is_weak]
        for is_weak in (False, True)
    ]

    in_words = []
    if villages and not part.types:
        several = len({row[0] for row in villages}) > 1
        in_words = village_candidates(
            villages,
            "medium" if several or unknown else "high",
            "The message names only this village" + (", and there are several" if several else ""),
        )
    elif villages and not (strong and strong[0].confidence == "high"):
        reason = (
            "The landmark may be another one, but the village is named"
            if strong
            else "The landmark was not found on the map, so this is only the village"
        )
        in_words = village_candidates(villages, "low", reason)
    found = strong + in_words + weak
    if found:
        return Match(found[:MOST_CANDIDATES])
    if part.types and not name or not unknown:
        return Match([], "no named place")
    return Match([], "not on the map")


OUTSIDE_SOUNDS = {sound_spelling(town) for town in OUTSIDE_TOWNS.split(",")}


def main():
    parser = argparse.ArgumentParser(description="Find place words on the map.")
    parser.add_argument("phrases", nargs="+", help="place words, each in quotes")
    phrases = parser.parse_args().phrases
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        result = match(db, phrases)
    for number, c in enumerate(result.candidates, start=1):
        print(f"{number}. {c.name} ({c.type}), {c.confidence}: {c.reason}.")
        print(f"   https://www.openstreetmap.org/{c.osm_id}")
    if result.note:
        print(f"No candidates: {result.note}.")


if __name__ == "__main__":
    main()
