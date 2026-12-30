"""Add the six tables for message intake and fact extraction."""

from alembic import op

revision = "0001"
down_revision = None

TABLES = """
-- What arrived, exactly as it arrived.
CREATE TABLE messages (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source      text NOT NULL
                CHECK (source IN ('sms', 'whatsapp', 'web_form', 'phone_call', 'voice_note')),
    external_id text NOT NULL CHECK (external_id ~ '\\S'),
    sender_id   text,
    language    text CHECK (language IN ('en', 'ml', 'ml-Latn', 'mixed')),
    body        text CHECK (body ~ '\\S' AND char_length(body) <= 4000),
    audio_path  text CHECK (audio_path ~ '\\S'),
    received_at timestamptz NOT NULL,
    saved_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, external_id),
    CHECK (body IS NOT NULL OR audio_path IS NOT NULL)
);
COMMENT ON COLUMN messages.external_id IS
    'The ID the message came with, such as M-0001. Other tables use messages.id.';
COMMENT ON COLUMN messages.received_at IS
    'Comes with the message. saved_at is when we stored it.';

-- Where each message is in the process.
CREATE TABLE extraction_jobs (
    message_id  bigint PRIMARY KEY REFERENCES messages (id),
    status      text NOT NULL DEFAULT 'waiting'
                CHECK (status IN ('waiting', 'working', 'extracted', 'in_review')),
    tries       integer NOT NULL DEFAULT 0 CHECK (tries >= 0),
    next_try_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX extraction_jobs_waiting ON extraction_jobs (next_try_at)
    WHERE status = 'waiting';

-- Every call to Claude, whether it worked or not.
CREATE TABLE extraction_attempts (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id     bigint NOT NULL REFERENCES messages (id),
    model          text NOT NULL,
    prompt_version text NOT NULL,
    format_version text NOT NULL,
    outcome        text NOT NULL
                   CHECK (outcome IN ('ok', 'cut_short', 'failed_check', 'declined',
                                      'temporary_error', 'setup_error')),
    error          text,
    raw_reply      text,
    input_tokens   integer CHECK (input_tokens >= 0),
    output_tokens  integer CHECK (output_tokens >= 0),
    duration_ms    integer CHECK (duration_ms >= 0),
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome = 'ok') = (error IS NULL))
);
CREATE INDEX extraction_attempts_message ON extraction_attempts (message_id);

-- One finished extraction, by a model or a person.
CREATE TABLE extractions (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id     bigint NOT NULL REFERENCES messages (id),
    made_by        text NOT NULL CHECK (made_by IN ('model', 'person')),
    model          text,
    prompt_version text,
    format_version text NOT NULL,
    note           text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(model, prompt_version) = CASE made_by WHEN 'model' THEN 2 ELSE 0 END)
);
COMMENT ON COLUMN extractions.prompt_version IS
    'Change this whenever the instructions or the effort level change.';
CREATE INDEX extractions_message ON extractions (message_id);
-- Stops a repeated job from saving the same result twice.
CREATE UNIQUE INDEX extractions_one_per_version
    ON extractions (message_id, model, prompt_version, format_version)
    WHERE made_by = 'model';

-- The facts: one row for each group of people a message describes.
-- An empty (null) value means the message did not say.
CREATE TABLE extracted_reports (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    extraction_id         bigint NOT NULL REFERENCES extractions (id),
    position              integer NOT NULL CHECK (position >= 1),
    people_min            integer CHECK (people_min >= 0),
    people_max            integer CHECK (people_max >= 0),
    has_children          boolean,
    has_elderly           boolean,
    has_limited_mobility  boolean,
    place_words           text[] NOT NULL CHECK (array_position(place_words, NULL) IS NULL),
    needs                 text[] NOT NULL
                          CHECK (needs <@ ARRAY['rescue', 'medical', 'medicine',
                                                'food_water', 'shelter']),
    danger                smallint CHECK (danger BETWEEN 0 AND 3),
    danger_and_time_words text[] NOT NULL
                          CHECK (array_position(danger_and_time_words, NULL) IS NULL),
    evidence              jsonb NOT NULL CHECK (jsonb_typeof(evidence) = 'array'),
    UNIQUE (extraction_id, position),
    CHECK (people_min <= people_max)
);

-- Messages that need a person. A row is open until outcome is filled in.
CREATE TABLE review_items (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id  bigint NOT NULL REFERENCES messages (id),
    reason      text NOT NULL CHECK (reason IN ('bad_reply', 'declined', 'service_unavailable')),
    details     text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    outcome     text CHECK (outcome IN ('filled_in', 'try_again', 'nothing_to_extract')),
    resolved_by text CHECK (resolved_by ~ '\\S'),
    resolved_at timestamptz,
    note        text,
    CHECK (num_nonnulls(outcome, resolved_by, resolved_at) IN (0, 3))
);
CREATE UNIQUE INDEX review_items_one_open ON review_items (message_id)
    WHERE outcome IS NULL;
"""

KEEP_FOREVER = ("messages", "extraction_attempts", "extractions", "extracted_reports")


def upgrade():
    op.execute(TABLES)
    op.execute("""
        CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Rows in % are kept forever and cannot be changed or deleted',
                TG_TABLE_NAME;
        END $$
    """)
    for table in KEEP_FOREVER:
        op.execute(f"""
            CREATE TRIGGER keep_forever BEFORE UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()
        """)


def downgrade():
    raise RuntimeError("Undoing this change would delete the original messages.")
