"""Add location_results and location_candidates: where each report could be."""

from alembic import op

revision = "0005"
down_revision = "0004"

TABLES = """
-- One row for each group of people, for each version of the rules and the map.
CREATE TABLE location_results (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id     bigint NOT NULL REFERENCES extracted_reports (id),
    rules_version text NOT NULL,
    map_date      date NOT NULL,
    note          text CHECK (note IN ('no named place', 'not on the map',
                                       'outside the district')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    -- Also stops two workers from saving the same result twice.
    UNIQUE (report_id, rules_version, map_date)
);
COMMENT ON COLUMN location_results.note IS
    'Why there are no candidates. Empty (null) when there are some.';

-- Up to three places for each result, best first. The place is copied, because
-- the places table changes when a newer map is loaded.
CREATE TABLE location_candidates (
    result_id     bigint NOT NULL REFERENCES location_results (id),
    rank          smallint NOT NULL CHECK (rank BETWEEN 1 AND 3),
    osm_id        text NOT NULL,
    name          text NOT NULL,
    type          text NOT NULL,
    point         geography(Point, 4326) NOT NULL,
    circle_metres integer NOT NULL CHECK (circle_metres > 0),
    confidence    text NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    reason        text NOT NULL CHECK (reason ~ '\\S'),
    PRIMARY KEY (result_id, rank)
);
"""


def upgrade():
    op.execute(TABLES)
    for table in ("location_results", "location_candidates"):
        op.execute(f"""
            CREATE TRIGGER keep_forever BEFORE UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()
        """)


def downgrade():
    # Safe to undo: the worker can make the results again from the facts and the map.
    op.execute("DROP TABLE location_candidates, location_results")
