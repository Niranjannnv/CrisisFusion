"""Add what people decide about boats, routes and merges on the dashboard."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.execute("""
        -- Every row is one person's decision. Undoing one adds a row that names it.
        CREATE TABLE boat_decisions (
            id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            kind              text NOT NULL CHECK (kind IN (
                                  'approve', 'not_this_boat', 'boat_unavailable', 'check_first',
                                  'block_route', 'undo_merge', 'merge', 'keep_apart', 'undo')),
            person            text NOT NULL CHECK (person ~ '\\S'),
            decided_for       timestamptz NOT NULL,
            summary           text NOT NULL CHECK (summary ~ '\\S'),
            reason            text CHECK (reason ~ '\\S'),
            boat_id           text,
            incident_id       bigint REFERENCES incidents (id),
            other_incident_id bigint REFERENCES incidents (id),
            message_id        text,
            merge_id          bigint REFERENCES merges (id),
            route_id          text,
            plan_version      text,
            suggestion        jsonb,
            undoes            bigint UNIQUE REFERENCES boat_decisions (id),
            created_at        timestamptz NOT NULL DEFAULT now(),
            CHECK ((kind = 'undo') = (undoes IS NOT NULL)),
            CHECK (kind <> 'approve' OR
                   num_nulls(boat_id, incident_id, plan_version, suggestion) = 0)
        );
        COMMENT ON COLUMN boat_decisions.decided_for IS
            'The time on the dashboard. In a replayed day this is not the real time.';
        COMMENT ON COLUMN boat_decisions.suggestion IS
            'What the planner suggested and the person saw when approving.';

        CREATE TRIGGER keep_forever BEFORE UPDATE OR DELETE OR TRUNCATE ON boat_decisions
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

        -- Boats that a person approved and nobody took back.
        CREATE VIEW dispatches AS
            SELECT d.id, d.boat_id, d.incident_id, d.suggestion, d.plan_version,
                   d.person AS approved_by, d.decided_for, d.created_at
            FROM boat_decisions d
            WHERE d.kind = 'approve'
              AND NOT EXISTS (SELECT FROM boat_decisions u WHERE u.undoes = d.id);

        CREATE FUNCTION one_dispatch_per_boat() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtext('dispatches'));
            IF EXISTS (SELECT FROM dispatches WHERE boat_id = NEW.boat_id) THEN
                RAISE EXCEPTION '% is already approved for an incident', NEW.boat_id;
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER one_dispatch BEFORE INSERT ON boat_decisions
        FOR EACH ROW WHEN (NEW.kind = 'approve') EXECUTE FUNCTION one_dispatch_per_boat();
    """)


def downgrade():
    if op.get_bind().exec_driver_sql("SELECT EXISTS (SELECT FROM boat_decisions)").scalar():
        raise RuntimeError("Undoing this change would delete people's decisions about boats.")
    op.execute("""
        DROP VIEW dispatches;
        DROP TABLE boat_decisions;
        DROP FUNCTION one_dispatch_per_boat;
    """)
