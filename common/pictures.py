"""Reads incidents from the database and builds the full picture of each one."""

from collections import defaultdict
from datetime import UTC, datetime

from psycopg.rows import dict_row

from common.advice import facts_key
from common.report import load_reports
from common.verification import DENIAL_GAP, Decision, assess, denies


def _rows(db, query, values):
    with db.cursor(row_factory=dict_row) as rows:
        return rows.execute(query, values).fetchall()


def _denying_messages(db, reports):
    """Messages near in time whose saved facts describe nobody."""
    found = _rows(
        db,
        """
        SELECT m.external_id AS message_id, t.text, m.received_at
        FROM messages m JOIN message_texts t ON t.message_id = m.id
        JOIN LATERAL (SELECT id FROM extractions WHERE message_id = m.id
                      ORDER BY made_by = 'person' DESC, id DESC LIMIT 1) e ON true
        WHERE m.received_at BETWEEN %s AND %s AND t.text IS NOT NULL
          AND NOT EXISTS (SELECT FROM extracted_reports WHERE extraction_id = e.id)
        ORDER BY m.received_at, m.id
        """,
        [min(r.received_at for r in reports) - DENIAL_GAP]
        + [max(r.received_at for r in reports) + DENIAL_GAP],
    )
    return [message for message in found if denies(message, reports)]


def build(db, incident_ids=None, as_of=None):
    """The pictures of these incidents, or of all. Merged-away incidents are left out.

    as_of: show things as they stood at that time, for replaying a day.
    """
    as_of = as_of or datetime.now(UTC)
    members = _rows(
        db,
        """
        SELECT ir.incident_id, ir.report_id, g.id AS link_id, g.reason, g.made_by, g.person
        FROM incident_reports ir
        LEFT JOIN merges g ON g.report_id = ir.report_id AND g.undone_at IS NULL
        WHERE %(ids)s::bigint[] IS NULL OR ir.incident_id = ANY(%(ids)s)
        """,
        {"ids": incident_ids},
    )
    links = {row["report_id"]: row for row in members}
    grouped = defaultdict(list)
    for report in load_reports(db, links):
        if report.received_at <= as_of:
            grouped[links[report.id]["incident_id"]].append(report)

    decisions = {
        row.pop("incident_id"): Decision(**row)
        for row in _rows(
            db,
            """
            SELECT DISTINCT ON (incident_id)
                   incident_id, outcome, report_ids, resolved_by, note
            FROM incident_decisions WHERE incident_id = ANY(%s)
            ORDER BY incident_id, id DESC
            """,
            [list(grouped)],
        )
    }
    matches = defaultdict(set)
    for one, other in db.execute(
        """
        SELECT a.incident_id, b.incident_id FROM match_questions q
        JOIN incident_reports a ON a.report_id = q.report_id
        JOIN incident_reports b ON b.report_id = q.other_id
        WHERE q.answer IS NULL AND a.incident_id <> b.incident_id
        """
    ):
        matches[one].add(other)
        matches[other].add(one)

    pictures = []
    for id, reports in sorted(grouped.items()):
        denying = [m for m in _denying_messages(db, reports) if m["received_at"] <= as_of]
        picture = assess(reports, as_of, denying, decisions.get(id))
        roles = picture.pop("roles")
        wording = _rows(
            db,
            "SELECT explanation, message_ids, model FROM priority_explanations"
            " WHERE incident_id = %s AND facts_key = %s ORDER BY id DESC LIMIT 1",
            [id, facts_key(picture)],
        )
        pictures.append(
            {"incident_id": id, "as_of": as_of}
            | picture
            | {
                "explanation": wording[0] if wording else None,
                "possible_matches": sorted(matches[id] & set(grouped)),
                "messages": [
                    {
                        "id": report.message_id,
                        "message_id": report.external_id,
                        "report_id": report.id,
                        "text": report.text,
                        "source": report.source,
                        "received_at": report.received_at,
                        "role": roles[report.id],
                        # The first report joined nothing, so it has no link to undo.
                        "link_id": links[report.id]["link_id"],
                        "reason": links[report.id]["reason"] or "Started this incident",
                        "joined_by": links[report.id]["person"] or links[report.id]["made_by"],
                    }
                    for report in reports
                ],
            }
        )
    return pictures
