"""Reports how often the matcher finds the true place. It never calls Claude, so it is free.

    python -m eval.location_accuracy practice
    python -m eval.location_accuracy scoring

It uses the checked place words, so it measures the matcher alone. It needs the
map in the database, and data/dev/true_places.jsonl, which a person must confirm.
"""

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from eval.extraction_accuracy import LABELS, RESULTS, ROOT, read_lines, share, table
from workers.matcher import RULES_VERSION, match, metres_apart

TRUE_PLACES = ROOT / "data" / "dev" / "true_places.jsonl"
CLOSE_ENOUGH = 300  # metres from the true landmark; a guess

# landmark: a place on our map.   village: only a village is named.
# missing: a real landmark that is not on our map, which counts as a miss.
# none: no place is named, so the right answer is no candidates.
# unsure: the person could not tell, so it is not scored.
KINDS = ("landmark", "village", "missing", "none", "unsure")
NAMED = ("landmark", "village", "missing")


class NotReady(Exception):
    """There is no fair score to give yet."""


class Point:
    def __init__(self, truth):
        self.lat, self.lon = truth["lat"], truth["lon"]


def read_truths(path, rows):
    """The confirmed place of every report with place words, or NotReady."""
    if not path.exists():
        raise NotReady(f"{path.name} does not exist yet. A person must confirm the places first.")
    truths, problems = {}, []
    for truth in read_lines(path):
        key = (truth["message_id"], truth["report"])
        if key in truths:
            problems.append(f"{key} is there twice")
        if truth["kind"] not in KINDS:
            problems.append(f"{key} has an unknown kind")
        if not truth.get("checked_by"):
            problems.append(f"{key} was not checked by a person")
        if truth["kind"] == "landmark" and None in (truth.get("lat"), truth.get("lon")):
            problems.append(f"{key} has no position")
        if truth["kind"] == "village" and not truth.get("village_osm_id"):
            problems.append(f"{key} has no village")
        truths[key] = truth
    for row in rows:
        for number, report in enumerate(row["reports"], start=1):
            if report["place_words"] and (row["message_id"], number) not in truths:
                problems.append(f"{(row['message_id'], number)} has no true place")
    if problems:
        raise NotReady(f"{path.name} is not ready: " + "; ".join(problems[:5]))
    return truths


def is_right(truth, candidate):
    if truth["kind"] == "village":
        return candidate.osm_id == truth["village_osm_id"]
    if truth["kind"] == "landmark":
        return candidate.type != "village" and metres_apart(Point(truth), candidate) <= CLOSE_ENOUGH
    return False


def grade(truth, candidates):
    if truth["kind"] == "none":
        return "invented" if candidates else "left empty"
    right = [is_right(truth, candidate) for candidate in candidates]
    if any(right):
        return "first" if right[0] else "top three"
    village = truth.get("village_osm_id")
    if village and any(c.osm_id == village for c in candidates):
        return "village only"
    return "missed"


def score(db, rows, truths):
    """One line for each report that has place words and a known answer."""
    lines = []
    for row in rows:
        for number, report in enumerate(row["reports"], start=1):
            if not report["place_words"]:
                continue
            truth = truths[row["message_id"], number]
            if truth["kind"] == "unsure":
                lines.append({"grade": "unsure"})
                continue
            candidates = match(db, report["place_words"]).candidates
            lines.append(
                {
                    "message_id": row["message_id"],
                    "language": row["language"],
                    "words": report["place_words"],
                    "truth": truth,
                    "candidates": candidates,
                    "grade": grade(truth, candidates),
                }
            )
    return lines


# The report


def in_top_three(lines):
    return sum(line["grade"] in ("first", "top three") for line in lines)


def write_report(part, lines):
    unsure = sum(line["grade"] == "unsure" for line in lines)
    lines = [line for line in lines if line["grade"] != "unsure"]
    named = [line for line in lines if line["truth"]["kind"] in NAMED]
    vague = [line for line in lines if line["truth"]["kind"] == "none"]
    missing = [line for line in named if line["truth"]["kind"] == "missing"]
    grades = Counter(line["grade"] for line in lines)
    places = {
        line["truth"].get("osm_id") or line["truth"].get("village_osm_id") or line["truth"]["name"]
        for line in named
    }

    text = [
        f"# Location accuracy: {part} messages",
        f"Rules version {RULES_VERSION}. Each line is one group of people, not one message.",
        table(
            ["Result", "Count"],
            [
                ["True place in the top three", share(in_top_three(named), len(named))],
                ["True place first", share(grades["first"], len(named))],
                ["Right village only", share(grades["village only"], len(named))],
                ["Landmark missing from the map (a miss)", share(len(missing), len(named))],
                ["No place named, and left empty", share(grades["left empty"], len(vague))],
                ["Not scored, because the true place is unsure", unsure],
            ],
        ),
        "## By language",
        table(
            ["Language", "True place in the top three"],
            [
                [language, share(in_top_three(group), len(group))]
                for language in sorted({line["language"] for line in named})
                if (group := [line for line in named if line["language"] == language])
            ],
        ),
        "## By confidence of the first place",
        table(
            ["Confidence", "First place is right"],
            [
                [level, share(sum(line["grade"] == "first" for line in group), len(group))]
                for level in ("high", "medium", "low")
                for group in [
                    [x for x in lines if x["candidates"] and x["candidates"][0].confidence == level]
                ]
            ],
        ),
    ]
    if part == "practice":
        wrong = [line for line in lines if line["grade"] not in ("first", "left empty")]
        text += [
            "## Not first",
            table(
                ["Message", "Result", "Place words", "True place", "Found"],
                [
                    [
                        line["message_id"],
                        line["grade"],
                        "; ".join(line["words"]),
                        line["truth"].get("name") or "none",
                        "; ".join(c.name for c in line["candidates"]) or "none",
                    ]
                    for line in wrong
                ],
            ),
        ]
    else:
        text.append(
            "The mistakes are not listed, so that nobody changes the rules to fit these messages."
        )
    limits = f"""## Limits

- The sample is small: {len(named)} groups of people name a place, and they name only
  {len(places)} different places between them.
- Claude wrote the messages and built the matcher, so it may have seen these messages.
- The place words had one quick check, not a close reading.
- Within {CLOSE_ENOUGH} metres counts as right. That distance is a guess.
- This measures matching alone. Mistakes in extraction would come on top.
"""
    return "\n\n".join([*text, limits])


def main():
    parser = argparse.ArgumentParser(description="Score the place matcher, at no cost.")
    parser.add_argument("part", choices=["practice", "scoring"])
    part = parser.parse_args().part
    load_dotenv(ROOT / ".env")
    rows = [row for row in read_lines(LABELS) if row["part"] == part]
    try:
        truths = read_truths(TRUE_PLACES, rows)
        with psycopg.connect(os.environ["DATABASE_URL"]) as db:
            if not db.execute("SELECT EXISTS (SELECT FROM place_names)").fetchone()[0]:
                raise NotReady("Load the map first: python -m workers.map_data load")
            report = write_report(part, score(db, rows, truths))
    except NotReady as error:
        sys.exit(f"No score: {error}")
    path = Path(RESULTS) / f"locations-{part}-rules-{RULES_VERSION}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved in {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
