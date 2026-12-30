"""Counts wrong merges and missed duplicates on the practice messages. Runs free.

    python -m eval.incident_matching

It starts from the drafted facts, not from Claude, so it measures the matching
rules alone. Everything is written to the database inside one transaction that is
then thrown away, so nothing is kept.
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from common import incidents
from common.extractions import save_reports
from common.reply_format import FORMAT_VERSION, PersonReport
from workers.grouping import RULES_VERSION
from workers.incidents import place_report
from workers.location import LocationWorker
from workers.map_data import MAP_FILE, load_map
from workers.matcher import RULES_VERSION as PLACE_RULES_VERSION

ROOT = Path(__file__).resolve().parents[1]
PRACTICE = ROOT / "data" / "dev" / "incident_practice.jsonl"
RESULTS = ROOT / "eval" / "results"
YEARS_BACK = 100  # so these messages never mix with ones really saved


def read_practice(path=PRACTICE):
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def practice_time(row):
    time = datetime.fromisoformat(row["received_at"])
    return time.replace(year=time.year - YEARS_BACK)


def save_row(db, row):
    """Save one practice message and its facts. Returns (message id, report ids)."""
    message = db.execute(
        "INSERT INTO messages (source, external_id, sender_id, language, body, received_at)"
        " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        [row["source"], f"practice {row['message_id']}", row["sender_id"], row["language"]]
        + [row["text"], practice_time(row)],
    ).fetchone()[0]
    extraction = db.execute(
        "INSERT INTO extractions (message_id, made_by, format_version, note)"
        " VALUES (%s, 'person', %s, 'practice facts') RETURNING id",
        [message, FORMAT_VERSION],
    ).fetchone()[0]
    facts = [{k: v for k, v in r.items() if k != "incident_id"} for r in row["reports"]]
    save_reports(db, extraction, [PersonReport(**f) for f in facts])
    ids = db.execute(
        "SELECT id FROM extracted_reports WHERE extraction_id = %s ORDER BY position", [extraction]
    ).fetchall()
    return message, [id for (id,) in ids]


def replay(db, rows):
    """Send the rows through the real location and incident rules, in time order.

    Returns {report id: (row, true incident)}.
    """
    if not db.execute("SELECT EXISTS (SELECT FROM place_names)").fetchone()[0]:
        load_map(db, MAP_FILE)
    map_date = db.execute("SELECT max(map_date) FROM places").fetchone()[0]
    truth = {}
    for row in sorted(rows, key=lambda row: (row["received_at"], row["message_id"])):
        _, ids = save_row(db, row)
        for id, facts in zip(ids, row["reports"]):
            truth[id] = (row, facts["incident_id"])
            LocationWorker(None).locate(db, id, facts["place_words"], map_date)
            place_report(db, id)
    return truth


def groups(db, truth):
    """{our incident: its reports}"""
    found = defaultdict(list)
    for report in truth:
        found[incidents.incident_of(db, report)].append(report)
    return dict(found)


def score(db, truth):
    """Wrong merges, and missed duplicates with and without a question for a person."""
    found = groups(db, truth)
    mixed = {
        id: sorted({truth[r][1] for r in reports})
        for id, reports in found.items()
        if len({truth[r][1] for r in reports}) > 1
    }
    # The reports in our incident that are not in its most common true incident.
    wrong = []
    for reports in found.values():
        names = [truth[r][1] for r in reports]
        main = max(names, key=names.count)
        wrong += [r for r in reports if truth[r][1] != main]

    parts = defaultdict(set)
    for report, (_, name) in truth.items():
        parts[name].add(incidents.incident_of(db, report))
    questions = db.execute(
        "SELECT report_id, other_id, reason FROM match_questions"
        " WHERE answer IS NULL AND report_id = ANY(%s) ORDER BY id",
        [list(truth)],
    ).fetchall()
    linked = defaultdict(set)
    for one, other, _ in questions:
        if truth[one][1] == truth[other][1]:
            pair = {incidents.incident_of(db, one), incidents.incident_of(db, other)}
            for id in pair:
                linked[id] |= pair
    asked, silent = 0, []
    for name, ids in sorted(parts.items()):
        left, pieces = set(ids), 0
        while left:  # count what is left after every right question is answered "same"
            reach, pieces = {left.pop()}, pieces + 1
            while more := set().union(*(linked[id] for id in reach)) - reach:
                reach |= more
            left -= reach
        asked += len(ids) - pieces
        if pieces > 1:
            silent.append((name, pieces - 1))
    return {
        "reports": len(truth),
        "true_incidents": len(parts),
        "our_incidents": len(found),
        "joined": len(truth) - len(found),
        "wrong": wrong,
        "mixed": mixed,
        "duplicates": len(truth) - len(parts),
        "asked": asked,
        "silent": silent,
        "questions": questions,
    }


def percent(part, whole):
    return f"{part} of {whole}" + (f" ({part / whole:.0%})" if whole else "")


def write_report(db, results):
    lines = [
        "# Incident matching, practice messages",
        f"- Matching rules version {RULES_VERSION}, place rules version {PLACE_RULES_VERSION}",
        "- **Provisional.** The incident labels are drafts nobody has checked, the sample is"
        " small, and whoever wrote the rules had read every message in both groups.",
        "- It starts from drafted facts. Mistakes by Claude would come on top.",
        "",
        "| | " + " | ".join(results) + " |",
        "| --- |" + " --- |" * len(results),
    ]
    measures = {
        "Reports": lambda s: s["reports"],
        "True incidents": lambda s: s["true_incidents"],
        "**Wrong merges** (reports put with another group)": lambda s: percent(
            len(s["wrong"]), s["joined"]
        ),
        "**Missed duplicates** (should have been joined, but were not)": lambda s: percent(
            s["asked"] + sum(n for _, n in s["silent"]), s["duplicates"]
        ),
        "... of these, a person is asked": lambda s: s["asked"],
        "... of these, nobody is told": lambda s: sum(n for _, n in s["silent"]),
        "Questions for a person": lambda s: len(s["questions"]),
    }
    for name, measure in measures.items():
        lines.append(
            f"| {name} | " + " | ".join(str(measure(s)) for s, _ in results.values()) + " |"
        )
    for name, (s, truth) in results.items():
        lines += ["", f"## {name}: details"]
        for report in s["wrong"]:
            row, incident = truth[report]
            lines.append(f"- Wrong merge: {row['message_id']} ({incident}) {row['text']}")
        for incident, extra in s["silent"]:
            lines.append(f"- {incident} is listed {extra + 1} times and nobody is told")
        for one, other, reason in s["questions"]:
            same = "same" if truth[one][1] == truth[other][1] else "different"
            lines.append(
                f"- Asked: {truth[one][0]['message_id']} and {truth[other][0]['message_id']}"
                f" (really {same}): {reason}"
            )
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Measure incident matching. Runs free.")
    parser.add_argument("--group", choices=["tuning", "first_look"], help="default: both")
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(ROOT / ".env")
    rows, results = read_practice(), {}
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        for group in [options.group] if options.group else ["tuning", "first_look"]:
            truth = replay(db, [row for row in rows if row["group"] == group])
            results[group] = (score(db, truth), truth)
            report = write_report(db, results)
            # Both groups are from the same days, so each is measured on its own.
            db.rollback()
    RESULTS.mkdir(exist_ok=True)
    name = f"incident-matching-{options.group or 'practice'}-rules-{RULES_VERSION}.md"
    (RESULTS / name).write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
