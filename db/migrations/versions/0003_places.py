"""Add the places table, a copy of the OpenStreetMap file in data/map."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""
        -- The main database has this already. New ones, such as the test one, do not.
        CREATE EXTENSION IF NOT EXISTS postgis;

        CREATE TABLE places (
            id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            osm_id   text NOT NULL UNIQUE CHECK (osm_id ~ '^(node|way|relation)/[0-9]+$'),
            type     text NOT NULL
                     CHECK (type IN ('village', 'temple', 'church', 'mosque', 'worship',
                                     'school', 'hospital', 'post_office', 'bridge', 'jetty',
                                     'railway_station', 'bus_station', 'market', 'hostel',
                                     'beach', 'dam')),
            names    jsonb NOT NULL CHECK (jsonb_typeof(names) = 'object' AND names <> '{}'),
            point    geography(Point, 4326) NOT NULL,
            map_date date NOT NULL
        );
        COMMENT ON COLUMN places.type IS
            'worship: a place of worship whose religion the map does not say.';
        COMMENT ON COLUMN places.map_date IS
            'The newest map that has this place. An older date means it has since gone.';
        CREATE INDEX places_point ON places USING gist (point);
    """)


def downgrade():
    # Safe to undo: the places can be loaded again from the file.
    op.execute("DROP TABLE places")
