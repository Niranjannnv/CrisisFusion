"""Saves incidents, merges and undos. The API and the workers both use these.

Reports form chains: each merge says "this report joined because of that one".
Undoing a merge therefore takes out the report and whatever joined because of
it, and leaves the rest alone.

Call these inside a transaction, after lock().
"""

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


class CannotDo(Exception):
    """The request does not fit the current state. The text says why."""


def lock(db):
    """One change to incidents at a time, until the transaction ends."""
    db.execute("SELECT pg_advisory_xact_lock(hashtext('incidents'))")


def incident_of(db, report_id):
    row = db.execute(
        "SELECT incident_id FROM incident_reports WHERE report_id = %s", [report_id]
    ).fetchone()
    return row and row[0]


def start_incident(db, report_id):
    id = db.execute(
        "INSERT INTO incidents (first_report_id) VALUES (%s) RETURNING id", [report_id]
    ).fetchone()[0]
    db.execute("INSERT INTO incident_reports VALUES (%s, %s)", [report_id, id])
    return id


def _record_merge(db, report_id, joined_to, reason, evidence, rules_version, person):
    return db.execute(
        """
        INSERT INTO merges (report_id, joined_to, made_by, rules_version, person, reason, evidence)
        VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id
        """,
        [report_id, joined_to, "person" if person else "rules", rules_version, person]
        + [reason, Jsonb(evidence)],
    ).fetchone()[0]


def join_incident(db, report_id, joined_to, reason, evidence, rules_version):
    """Put a new report, which has no incident yet, with an earlier one."""
    id = _record_merge(db, report_id, joined_to, reason, evidence, rules_version, None)
    db.execute(
        "INSERT INTO incident_reports VALUES (%s, %s)", [report_id, incident_of(db, joined_to)]
    )
    return id


def ask(db, report_id, other_id, reason, evidence, rules_version):
    db.execute(
        """
        INSERT INTO match_questions (report_id, other_id, reason, evidence, rules_version)
        VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
        """,
        [report_id, other_id, reason, Jsonb(evidence), rules_version],
    )


def _chain_start(db, report_id):
    """The one report in an incident that joined no other."""
    return db.execute(
        """
        WITH RECURSIVE up (id) AS (
            SELECT %s::bigint
            UNION
            SELECT m.joined_to FROM merges m JOIN up ON m.report_id = up.id
            WHERE m.undone_at IS NULL
        )
        SELECT id FROM up WHERE NOT EXISTS (
            SELECT FROM merges WHERE report_id = up.id AND undone_at IS NULL)
        """,
        [report_id],
    ).fetchone()[0]


def merge_incidents(db, one, other, reason, evidence, person):
    """A person joins the incidents of two reports. The older incident's number stays."""
    keep, move = incident_of(db, one), incident_of(db, other)
    if keep is None or move is None:
        raise CannotDo("A report is not in any incident yet.")
    if keep == move:
        raise CannotDo("They are already the same incident.")
    if keep > move:
        one, other, keep, move = other, one, move, keep
    start = _chain_start(db, other)
    id = _record_merge(db, start, one, reason, evidence, None, person)
    db.execute("UPDATE incident_reports SET incident_id = %s WHERE incident_id = %s", [keep, move])
    return id


def undo_merge(db, merge_id, person, reason):
    """Take one merge back. Returns the number of the incident that was split off."""
    row = db.execute(
        "SELECT report_id, undone_at FROM merges WHERE id = %s FOR UPDATE", [merge_id]
    ).fetchone()
    if row is None:
        return None
    report_id, undone_at = row
    if undone_at:
        raise CannotDo("This merge was already undone.")
    db.execute(
        "UPDATE merges SET undone_at = now(), undone_by = %s, undo_reason = %s WHERE id = %s",
        [person, reason, merge_id],
    )
    # An incident that was merged away gets its own number back.
    row = db.execute("SELECT id FROM incidents WHERE first_report_id = %s", [report_id]).fetchone()
    if row is None:
        row = db.execute(
            "INSERT INTO incidents (first_report_id) VALUES (%s) RETURNING id", [report_id]
        ).fetchone()
    db.execute(
        """
        WITH RECURSIVE down (id) AS (
            SELECT %s::bigint
            UNION
            SELECT m.report_id FROM merges m JOIN down ON m.joined_to = down.id
            WHERE m.undone_at IS NULL
        )
        UPDATE incident_reports SET incident_id = %s WHERE report_id IN (SELECT id FROM down)
        """,
        [report_id, row[0]],
    )
    return row[0]


def answer_question(db, question_id, answer, person, note):
    """Record a person's answer. "same" merges the two incidents. Returns the merge's id."""
    with db.cursor(row_factory=dict_row) as rows:
        question = rows.execute(
            "SELECT * FROM match_questions WHERE id = %s FOR UPDATE", [question_id]
        ).fetchone()
    if question is None:
        raise LookupError
    if question["answer"]:
        raise CannotDo(f"Already answered: {question['answer']}.")
    merge_id = None
    together = incident_of(db, question["report_id"]) == incident_of(db, question["other_id"])
    if together and answer == "different":
        raise CannotDo("They are in one incident now. Undo that merge first.")
    if answer == "same" and not together:
        merge_id = merge_incidents(
            db,
            question["other_id"],
            question["report_id"],
            note or f"A person confirmed: {question['reason']}",
            question["evidence"] | {"question_id": question_id},
            person,
        )
    db.execute(
        "UPDATE match_questions SET answer = %s, answered_by = %s, answered_at = now(), note = %s"
        " WHERE id = %s",
        [answer, person, note, question_id],
    )
    return merge_id
