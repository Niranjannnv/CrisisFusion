"""Allow Hindi messages, and find jobs left unfinished by a stopped worker."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("""
        ALTER TABLE messages DROP CONSTRAINT messages_language_check;
        ALTER TABLE messages ADD CONSTRAINT messages_language_check
            CHECK (language IN ('en', 'ml', 'ml-Latn', 'hi', 'mixed'));

        DROP INDEX extraction_jobs_waiting;
        CREATE INDEX extraction_jobs_unfinished ON extraction_jobs (next_try_at)
            WHERE status IN ('waiting', 'working');
        COMMENT ON COLUMN extraction_jobs.next_try_at IS
            'Waiting: when to queue the job (again). Working: when to assume the worker died.';
    """)


def downgrade():
    op.execute("""
        ALTER TABLE messages DROP CONSTRAINT messages_language_check;
        ALTER TABLE messages ADD CONSTRAINT messages_language_check
            CHECK (language IN ('en', 'ml', 'ml-Latn', 'mixed'));

        DROP INDEX extraction_jobs_unfinished;
        CREATE INDEX extraction_jobs_waiting ON extraction_jobs (next_try_at)
            WHERE status = 'waiting';
        COMMENT ON COLUMN extraction_jobs.next_try_at IS NULL;
    """)
