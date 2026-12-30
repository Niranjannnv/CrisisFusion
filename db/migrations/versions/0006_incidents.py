"""Add incidents, the merges that build them, and questions for a person."""

from alembic import op

revision = "0006"
down_revision = "0005"

TABLES = """
-- Every report starts an incident of its own or joins one through a merge.
CREATE TABLE incidents (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    first_report_id bigint NOT NULL UNIQUE REFERENCES extracted_reports (id),
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- Which incident each report is in now. Changed only by a merge or an undo.
CREATE TABLE incident_reports (
    report_id   bigint PRIMARY KEY REFERENCES extracted_reports (id),
    incident_id bigint NOT NULL REFERENCES incidents (id)
);
CREATE INDEX incident_reports_incident ON incident_reports (incident_id);

-- Why a report, and everything that had joined it, was put with another report.
CREATE TABLE merges (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id       bigint NOT NULL REFERENCES extracted_reports (id),
    joined_to       bigint NOT NULL REFERENCES extracted_reports (id),
    made_by         text NOT NULL CHECK (made_by IN ('rules', 'person')),
    rules_version   text,
    person          text CHECK (person ~ '\\S'),
    reason          text NOT NULL CHECK (reason ~ '\\S'),
    evidence        jsonb NOT NULL
                    CHECK (jsonb_typeof(evidence) = 'object' AND evidence <> '{}'),
    created_at      timestamptz NOT NULL DEFAULT now(),
    undone_at       timestamptz,
    undone_by       text CHECK (undone_by ~ '\\S'),
    undo_reason     text CHECK (undo_reason ~ '\\S'),
    CHECK (report_id <> joined_to),
    CHECK ((made_by = 'rules') = (rules_version IS NOT NULL)),
    CHECK ((made_by = 'person') = (person IS NOT NULL)),
    CHECK (num_nonnulls(undone_at, undone_by, undo_reason) IN (0, 3))
);
CREATE UNIQUE INDEX merges_one_active ON merges (report_id) WHERE undone_at IS NULL;
CREATE INDEX merges_joined_to ON merges (joined_to) WHERE undone_at IS NULL;

-- Two reports that may be about the same group. They stay apart until answered.
CREATE TABLE match_questions (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id     bigint NOT NULL REFERENCES extracted_reports (id),
    other_id      bigint NOT NULL REFERENCES extracted_reports (id),
    reason        text NOT NULL CHECK (reason ~ '\\S'),
    evidence      jsonb NOT NULL,
    rules_version text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    answer        text CHECK (answer IN ('same', 'different')),
    answered_by   text CHECK (answered_by ~ '\\S'),
    answered_at   timestamptz,
    note          text,
    UNIQUE (report_id, other_id),
    CHECK (num_nonnulls(answer, answered_by, answered_at) IN (0, 3))
);
CREATE INDEX match_questions_open ON match_questions (id) WHERE answer IS NULL;

-- A model's opinion on a question. It is shown to the person and changes nothing.
CREATE TABLE match_advice (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question_id    bigint NOT NULL REFERENCES match_questions (id),
    model          text NOT NULL,
    prompt_version text NOT NULL,
    answer         text NOT NULL CHECK (answer IN ('same', 'different', 'unclear')),
    reason         text NOT NULL CHECK (reason ~ '\\S'),
    quotes         jsonb NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (question_id, model, prompt_version)
);
"""

RULES = """
-- A merge can be undone once. Nothing else about it can change.
CREATE FUNCTION only_undo_merge() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.undone_at IS NOT NULL OR NEW.undone_at IS NULL
        OR to_jsonb(NEW) - ARRAY['undone_at', 'undone_by', 'undo_reason']
           <> to_jsonb(OLD) - ARRAY['undone_at', 'undone_by', 'undo_reason']
    THEN
        RAISE EXCEPTION 'A merge is kept forever. It can only be undone, and only once';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER only_undo BEFORE UPDATE ON merges
    FOR EACH ROW EXECUTE FUNCTION only_undo_merge();

-- No report can be in another report's incident without a stored merge.
CREATE FUNCTION merge_must_explain() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    now_in bigint;
BEGIN
    SELECT incident_id INTO now_in FROM incident_reports WHERE report_id = NEW.report_id;
    IF NOT EXISTS (SELECT FROM incidents i
                   WHERE i.id = now_in AND i.first_report_id = NEW.report_id)
       AND NOT EXISTS (SELECT FROM merges m
                       JOIN incident_reports r ON r.report_id = m.joined_to
                       WHERE m.report_id = NEW.report_id AND m.undone_at IS NULL
                         AND r.incident_id = now_in)
    THEN
        RAISE EXCEPTION 'Report % is in an incident with no merge that says why', NEW.report_id;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER merge_must_explain AFTER INSERT OR UPDATE ON incident_reports
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION merge_must_explain();
"""


def upgrade():
    op.execute(TABLES)
    op.execute(RULES)
    for table, changes in {
        "incidents": "UPDATE OR DELETE OR TRUNCATE",
        "match_advice": "UPDATE OR DELETE OR TRUNCATE",
        "merges": "DELETE OR TRUNCATE",
        "match_questions": "DELETE OR TRUNCATE",
        "incident_reports": "DELETE OR TRUNCATE",
    }.items():
        op.execute(f"""
            CREATE TRIGGER keep_forever BEFORE {changes} ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()
        """)


def downgrade():
    if op.get_bind().exec_driver_sql("SELECT EXISTS (SELECT FROM incidents)").scalar():
        raise RuntimeError("Undoing this change would delete people's decisions about incidents.")
    op.execute("""
        DROP TABLE match_advice, match_questions, merges, incident_reports, incidents;
        DROP FUNCTION only_undo_merge, merge_must_explain;
    """)
