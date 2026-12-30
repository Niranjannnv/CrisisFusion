"""Compares verdicts and priorities with the drafted answers. Runs free.

    python -m eval.priority_check

It uses the drafted groups, so it measures the Week 5 rules alone. A wrong or
missed merge would come on top. Nothing is kept in the database.
"""

import os
import sys
from collections import defaultdict
from datetime import datetime

import psycopg
from dotenv import load_dotenv

from common.priority import RULES_VERSION
from common.report import load_reports
from common.verification import assess
from eval.incident_matching import (
    RESULTS,
    ROOT,
    YEARS_BACK,
    percent,
    practice_time,
    read_practice,
    replay,
)

ANSWERS = ROOT / "data" / "dev" / "incident_answers.jsonl"
COMPARED = ("priority", "urgent_rule", "state", "verdict")


def pictures(db, rows, answers):
    """{incident: (drafted answer, our picture)}, as things stood at its last message."""
    truth = replay(db, rows)
    grouped = defaultdict(list)
    for report in load_reports(db, truth):
        report.external_id = truth[report.id][0]["message_id"]
        grouped[truth[report.id][1]].append(report)
    empty = [
        {"message_id": r["message_id"], "text": r["text"], "received_at": practice_time(r)}
        for r in rows
        if not r["reports"]
    ]
    found = {}
    for name, reports in sorted(grouped.items()):
        time = datetime.fromisoformat(answers[name]["as_of"])
        picture = assess(reports, time.replace(year=time.year - YEARS_BACK), empty)
        found[name] = (answers[name], picture)
    return found


def write_report(found):
    urgent = [(a, p) for a, p in found.values() if a["urgent"] == "yes"]
    missed = [a["incident_id"] for a, p in urgent if p["urgent_rule"] is None]
    calm = [(a, p) for a, p in found.values() if a["urgent"] == "no"]
    extra = [a["incident_id"] for a, p in calm if p["urgent_rule"] is not None]
    lines = [
        "# Priority check, practice incidents",
        f"- Priority rules version {RULES_VERSION}",
        "- **Provisional.** Nobody has checked the drafted answers, and the sample is small.",
        "- The drafted groups are used, so mistakes in matching would come on top.",
        "",
        f"- **Urgent incidents missed:** {percent(len(missed), len(urgent))}",
        f"- Marked urgent but should not be: {percent(len(extra), len(calm))}",
        "",
        "| Incident | Differs from the draft | Why the rules said so |",
        "| --- | --- | --- |",
    ]
    for name, (answer, picture) in found.items():
        differs = [
            f"{part}: {answer[part]}, we say {picture[part]}"
            for part in COMPARED
            if answer[part] != picture[part]
        ]
        why = f"{picture['priority_reason']}. {picture['verdict_reason']}"
        lines.append(f"| {name} | {'; '.join(differs) or 'Same'} | {why} |")
    return "\n".join(lines) + "\n"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(ROOT / ".env")
    answers = {row["incident_id"]: row for row in read_practice(ANSWERS)}
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        report = write_report(pictures(db, read_practice(), answers))
        db.rollback()
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"priority-practice-rules-{RULES_VERSION}.md").write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
