"""Add voice notes: what is waiting to be written down, and what was heard."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    op.execute("""
        -- Where each recording is in the process. The recording itself is a file,
        -- named in messages.audio_path.
        CREATE TABLE transcription_jobs (
            message_id  bigint PRIMARY KEY REFERENCES messages (id),
            status      text NOT NULL DEFAULT 'waiting'
                        CHECK (status IN ('waiting', 'working', 'done')),
            tries       integer NOT NULL DEFAULT 0 CHECK (tries >= 0),
            next_try_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX transcription_jobs_unfinished ON transcription_jobs (next_try_at)
            WHERE status IN ('waiting', 'working');

        -- What a model or a person heard. A model's version is only a draft.
        CREATE TABLE transcripts (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            message_id  bigint NOT NULL REFERENCES messages (id),
            made_by     text NOT NULL CHECK (made_by IN ('model', 'person')),
            model       text,
            person      text CHECK (person ~ '\\S'),
            text        text NOT NULL CHECK (text ~ '\\S'),
            warning     text,
            created_at  timestamptz NOT NULL DEFAULT now(),
            CHECK ((made_by = 'model') = (model IS NOT NULL)),
            CHECK ((made_by = 'person') = (person IS NOT NULL)),
            CHECK (made_by = 'model' OR char_length(text) <= 4000)
        );
        CREATE INDEX transcripts_message ON transcripts (message_id);
        -- Facts are taken from the person's version once, so it cannot change later.
        CREATE UNIQUE INDEX transcripts_one_by_a_person ON transcripts (message_id)
            WHERE made_by = 'person';
        CREATE TRIGGER keep_forever BEFORE UPDATE OR DELETE OR TRUNCATE ON transcripts
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

        -- The words to work with: what was typed, or what a person wrote down from a
        -- recording. Null while no person has checked the recording.
        CREATE VIEW message_texts AS
            SELECT m.id AS message_id,
                   coalesce(m.body, (SELECT t.text FROM transcripts t
                                     WHERE t.message_id = m.id AND t.made_by = 'person')) AS text
            FROM messages m;

        ALTER TABLE review_items DROP CONSTRAINT review_items_reason_check;
        ALTER TABLE review_items ADD CONSTRAINT review_items_reason_check
            CHECK (reason IN ('bad_reply', 'declined', 'service_unavailable',
                              'check_transcript', 'no_transcript'));
        ALTER TABLE review_items DROP CONSTRAINT review_items_outcome_check;
        ALTER TABLE review_items ADD CONSTRAINT review_items_outcome_check
            CHECK (outcome IN ('filled_in', 'try_again', 'nothing_to_extract', 'heard'));
    """)


def downgrade():
    if op.get_bind().exec_driver_sql("SELECT EXISTS (SELECT FROM transcription_jobs)").scalar():
        raise RuntimeError("Undoing this change would delete what people heard in voice notes.")
    op.execute("""
        DROP VIEW message_texts;
        DROP TABLE transcripts, transcription_jobs;
        ALTER TABLE review_items DROP CONSTRAINT review_items_reason_check;
        ALTER TABLE review_items ADD CONSTRAINT review_items_reason_check
            CHECK (reason IN ('bad_reply', 'declined', 'service_unavailable'));
        ALTER TABLE review_items DROP CONSTRAINT review_items_outcome_check;
        ALTER TABLE review_items ADD CONSTRAINT review_items_outcome_check
            CHECK (outcome IN ('filled_in', 'try_again', 'nothing_to_extract'));
    """)
