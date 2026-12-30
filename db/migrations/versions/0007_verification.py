"""Add people's decisions about incidents, and wording for priorities."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        -- A person says an incident is false, over, or open again. The newest one counts.
        CREATE TABLE incident_decisions (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            incident_id bigint NOT NULL REFERENCES incidents (id),
            outcome     text NOT NULL CHECK (outcome IN ('false', 'closed', 'open')),
            report_ids  bigint[] NOT NULL,
            resolved_by text NOT NULL CHECK (resolved_by ~ '\\S'),
            note        text NOT NULL CHECK (note ~ '\\S'),
            created_at  timestamptz NOT NULL DEFAULT now()
        );
        COMMENT ON COLUMN incident_decisions.report_ids IS
            'What the person had seen. A later report of danger opens the incident again.';
        CREATE INDEX incident_decisions_incident ON incident_decisions (incident_id);

        -- A model's wording of a priority the rules had already set.
        CREATE TABLE priority_explanations (
            id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            incident_id    bigint NOT NULL REFERENCES incidents (id),
            facts_key      text NOT NULL,
            model          text NOT NULL,
            prompt_version text NOT NULL,
            explanation    text NOT NULL CHECK (explanation ~ '\\S'),
            message_ids    text[] NOT NULL CHECK (message_ids <> '{}'),
            created_at     timestamptz NOT NULL DEFAULT now(),
            UNIQUE (incident_id, facts_key, model, prompt_version)
        );
        COMMENT ON COLUMN priority_explanations.facts_key IS
            'Made from the priority and its evidence. The wording is shown only while they match.';
    """)
    for table in ("incident_decisions", "priority_explanations"):
        op.execute(f"""
            CREATE TRIGGER keep_forever BEFORE UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()
        """)


def downgrade():
    if op.get_bind().exec_driver_sql("SELECT EXISTS (SELECT FROM incidents)").scalar():
        raise RuntimeError("Undoing this change would delete people's decisions about incidents.")
    op.execute("DROP TABLE priority_explanations, incident_decisions")
