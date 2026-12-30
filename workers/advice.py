"""Adds saved example opinions to open questions and priorities. Runs free.

    python -m workers.advice --saved-replies data/dev/saved_opinions.json

It never merges anything and never changes a priority. A reply that fails its
checks is logged and left out.
"""

import argparse
import logging
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from common.advice import (
    SavedOpinions,
    read_explanation,
    read_pair_opinion,
    save_explanation,
    save_pair_opinion,
)
from common.pictures import build
from common.reply_format import BadReply

log = logging.getLogger("advice")

# The message that arrived first comes first.
OPEN_QUESTIONS = """
    SELECT q.id,
           CASE WHEN m.received_at <= n.received_at THEN mt.text ELSE nt.text END,
           CASE WHEN m.received_at <= n.received_at THEN nt.text ELSE mt.text END
    FROM match_questions q
    JOIN extracted_reports ra ON ra.id = q.report_id
    JOIN extractions ea ON ea.id = ra.extraction_id JOIN messages m ON m.id = ea.message_id
    JOIN message_texts mt ON mt.message_id = m.id
    JOIN extracted_reports rb ON rb.id = q.other_id
    JOIN extractions eb ON eb.id = rb.extraction_id JOIN messages n ON n.id = eb.message_id
    JOIN message_texts nt ON nt.message_id = n.id
    WHERE q.answer IS NULL AND NOT EXISTS (
        SELECT FROM match_advice WHERE question_id = q.id AND model = %s AND prompt_version = %s)
    ORDER BY q.id
"""


def advise(db, source, as_of=None):
    """Returns how many opinions and explanations were saved, and how many refused."""
    saved, refused = 0, 0
    questions = db.execute(OPEN_QUESTIONS, [source.model, source.prompt_version]).fetchall()
    for question, first, second in questions:
        raw = source.compare(first, second)
        if raw is None:
            continue
        try:
            opinion = read_pair_opinion(raw, {"first": first, "second": second})
        except BadReply as bad:
            log.warning("Question %s: opinion refused. %s", question, bad)
            refused += 1
            continue
        save_pair_opinion(db, question, source, opinion)
        saved += 1
    for picture in build(db, as_of=as_of):
        if picture["priority"] is None or picture["explanation"]:
            continue
        raw = source.explain(picture["messages"], picture["priority"])
        if raw is None:
            continue
        try:
            found = read_explanation(raw, picture["priority"], picture["priority_message_ids"])
        except BadReply as bad:
            log.warning("Incident %s: wording refused. %s", picture["incident_id"], bad)
            refused += 1
            continue
        save_explanation(db, picture["incident_id"], picture, source, found)
        saved += 1
    return saved, refused


def main():
    parser = argparse.ArgumentParser(description="Add saved opinions. Runs free.")
    parser.add_argument("--saved-replies", type=Path, required=True)
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        saved, refused = advise(db, SavedOpinions(options.saved_replies))
    log.info("Saved %s, refused %s", saved, refused)


if __name__ == "__main__":
    main()
