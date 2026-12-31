"""Messages that wait for a person, for the API and the dashboard."""

from psycopg.rows import dict_row

from common.extractions import save_reports
from common.reply_format import FORMAT_VERSION, BadReply, check_reports

SHOWN = 100  # the most messages of each kind sent to the dashboard at once

OPEN_ITEMS = """
    SELECT r.id AS review_id, m.id, m.external_id AS message_id, m.source,
           m.language, t.text, m.received_at, r.reason, r.details,
           r.created_at AS in_review_since,
           (SELECT raw_reply FROM extraction_attempts a
            WHERE a.message_id = m.id ORDER BY a.id DESC LIMIT 1) AS last_reply,
           -- For a voice note nobody has checked: what the model heard.
           CASE WHEN t.text IS NULL THEN
                (SELECT text FROM transcripts WHERE message_id = m.id
                 ORDER BY id DESC LIMIT 1) END AS draft_transcript,
           CASE WHEN m.audio_path IS NOT NULL
                THEN format('/messages/%%s/recording', m.id) END AS recording
    FROM review_items r JOIN messages m ON m.id = r.message_id
    JOIN message_texts t ON t.message_id = m.id
    WHERE r.outcome IS NULL
      AND (%(no_facts)s::boolean IS NULL OR (r.reason = 'no_facts') = %(no_facts)s)
    ORDER BY m.received_at, r.id LIMIT %(limit)s
"""

# Messages without a result yet: a recording without a draft, a message without
# facts, or facts without an incident. If a person redid the facts, theirs count.
STILL_READING = """
    SELECT count(*) AS count,
           -- A message that a person has just answered starts again from then.
           min(greatest(m.saved_at, (SELECT max(resolved_at) FROM review_items
                                     WHERE message_id = m.id))) AS oldest_since
    FROM messages m
    WHERE EXISTS (SELECT FROM transcription_jobs
                  WHERE message_id = m.id AND status IN ('waiting', 'working'))
       OR EXISTS (SELECT FROM extraction_jobs
                  WHERE message_id = m.id AND status IN ('waiting', 'working'))
       OR EXISTS (
            SELECT FROM extracted_reports r
            WHERE r.extraction_id = (SELECT id FROM extractions WHERE message_id = m.id
                                     ORDER BY made_by = 'person' DESC, id DESC LIMIT 1)
              AND NOT EXISTS (SELECT FROM incident_reports WHERE report_id = r.id)
              -- An incident keeps the facts it started with.
              AND NOT EXISTS (SELECT FROM incident_reports i
                              JOIN extracted_reports o ON o.id = i.report_id
                              JOIN extractions e ON e.id = o.extraction_id
                              WHERE e.message_id = m.id AND e.id <> r.extraction_id))
"""


def open_items(db, limit, no_facts=None):
    """Messages that need a person, longest waiting first.

    no_facts: True for only those in which the model found no facts, False for only
    the others, None for both.
    """
    with db.cursor(row_factory=dict_row) as rows:
        return rows.execute(OPEN_ITEMS, {"limit": limit, "no_facts": no_facts}).fetchall()


def overview(db, limit=SHOWN):
    """What the dashboard shows. The counts are complete even if the lists are cut."""
    with db.cursor(row_factory=dict_row) as rows:
        counts = rows.execute(
            "SELECT count(*) FILTER (WHERE reason <> 'no_facts') AS count,"
            " count(*) FILTER (WHERE reason = 'no_facts') AS no_facts_count"
            " FROM review_items WHERE outcome IS NULL"
        ).fetchone()
        still_reading = rows.execute(STILL_READING).fetchone()
    return counts | {
        "items": open_items(db, limit, no_facts=False),
        "no_facts": open_items(db, limit, no_facts=True),
        "still_reading": still_reading,
    }


class CannotResolve(Exception):
    """The decision was refused. The text says why, and code is the web status."""

    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code


def resolve(db, review_id, decision):
    """Save what a person decided. The caller's transaction keeps it all together.

    decision is one of those in api/decisions.py. Returns the message's id, its own
    message_id and its new status. "waiting" means the extraction worker reads it next.
    """
    item = db.execute(
        """
        SELECT r.message_id, m.external_id, r.outcome, t.text, r.reason
        FROM review_items r JOIN message_texts t ON t.message_id = r.message_id
        JOIN messages m ON m.id = r.message_id
        WHERE r.id = %s FOR UPDATE OF r
        """,
        [review_id],
    ).fetchone()
    if not item:
        raise CannotResolve(404, "There is no review item with this id.")
    id, message_id, earlier_outcome, text, reason = item
    outcome = decision.outcome
    if earlier_outcome:
        raise CannotResolve(409, f"Already resolved as {earlier_outcome}.")
    if outcome == "heard" and text is not None:
        raise CannotResolve(409, "The words of this message are already known.")
    if outcome == "try_again" and reason == "no_facts":
        raise CannotResolve(409, "The model has read this message. Fill in the facts yourself.")
    if outcome == "filled_in" and text is None:
        raise CannotResolve(409, 'Send what the recording says first, as "heard".')

    reports = decision.reports if outcome == "filled_in" else []
    try:
        check_reports(reports, text or "", evidence_needed=False)
    except BadReply as error:
        raise CannotResolve(422, str(error)) from None

    db.execute(
        "UPDATE review_items SET outcome = %s, resolved_by = %s,"
        " resolved_at = now(), note = %s WHERE id = %s",
        [outcome, decision.resolved_by, decision.note, review_id],
    )
    if outcome == "heard":
        status = "waiting"
        db.execute(
            "INSERT INTO transcripts (message_id, made_by, person, text)"
            " VALUES (%s, 'person', %s, %s)",
            [id, decision.resolved_by, decision.text],
        )
        db.execute("INSERT INTO extraction_jobs (message_id) VALUES (%s)", [id])
    elif outcome == "try_again":
        # A voice note without words is listened to again, anything else is read again.
        status, jobs = (
            ("transcribing", "transcription_jobs")
            if text is None
            else ("waiting", "extraction_jobs")
        )
        db.execute(
            f"UPDATE {jobs} SET status = 'waiting', tries = 0,"
            " next_try_at = now() WHERE message_id = %s",
            [id],
        )
    else:
        status = "extracted"
        extraction_id = db.execute(
            "INSERT INTO extractions (message_id, made_by, format_version, note)"
            " VALUES (%s, 'person', %s, %s) RETURNING id",
            [id, FORMAT_VERSION, decision.note],
        ).fetchone()[0]
        save_reports(db, extraction_id, reports)
        db.execute(
            # A voice note with nothing to extract has no job yet.
            "INSERT INTO extraction_jobs (message_id, status) VALUES (%s, 'extracted')"
            " ON CONFLICT (message_id) DO UPDATE SET status = 'extracted'",
            [id],
        )
    return {"id": id, "message_id": message_id, "status": status}
