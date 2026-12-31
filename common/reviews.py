"""Messages that wait for a person, for the API and the dashboard."""

from psycopg.rows import dict_row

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
    SELECT count(*) AS count, min(received_at) AS oldest_received_at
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
