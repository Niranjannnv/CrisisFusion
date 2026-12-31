"""Show messages in which the model found no facts to a person."""

from alembic import op

revision = "0010"
down_revision = "0009"

REASONS = "'bad_reply', 'declined', 'service_unavailable', 'check_transcript', 'no_transcript'"


def allow(reasons):
    op.execute(f"""
        ALTER TABLE review_items DROP CONSTRAINT review_items_reason_check;
        ALTER TABLE review_items ADD CONSTRAINT review_items_reason_check
            CHECK (reason IN ({reasons}));
    """)


def upgrade():
    allow(REASONS + ", 'no_facts'")
    # Messages that were already passed over without telling anyone.
    op.execute("""
        WITH passed_over AS (
            INSERT INTO review_items (message_id, reason, details)
            SELECT j.message_id, 'no_facts', 'The model found no facts in this message'
            FROM extraction_jobs j
            WHERE j.status = 'extracted'
              AND EXISTS (SELECT FROM extractions WHERE message_id = j.message_id)
              AND NOT EXISTS (SELECT FROM extractions
                              WHERE message_id = j.message_id AND made_by = 'person')
              AND NOT EXISTS (SELECT FROM extracted_reports r
                              JOIN extractions e ON e.id = r.extraction_id
                              WHERE e.message_id = j.message_id)
            ORDER BY j.message_id
            ON CONFLICT (message_id) WHERE outcome IS NULL DO NOTHING
            RETURNING message_id
        )
        UPDATE extraction_jobs SET status = 'in_review'
        WHERE message_id IN (SELECT message_id FROM passed_over);
    """)


def downgrade():
    used = "SELECT EXISTS (SELECT FROM review_items WHERE reason = 'no_facts')"
    if op.get_bind().exec_driver_sql(used).scalar():
        raise RuntimeError("Undoing this change would hide messages that wait for a person.")
    allow(REASONS)
