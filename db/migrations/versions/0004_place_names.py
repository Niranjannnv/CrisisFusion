"""Add place_names: every name of every place, written by its sound."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
        CREATE EXTENSION IF NOT EXISTS pg_trgm;

        CREATE TABLE place_names (
            place_id bigint NOT NULL REFERENCES places (id) ON DELETE CASCADE,
            name     text NOT NULL,
            sound    text NOT NULL CHECK (sound <> ''),
            PRIMARY KEY (place_id, sound)
        );
        COMMENT ON TABLE place_names IS
            'Made from places by "python -m workers.map_data load". Run it again after '
            'changing common/sounds.py or common/place_words.py.';
        COMMENT ON COLUMN place_names.sound IS
            'The name by its sound, without words like temple or bridge.';
        CREATE INDEX place_names_sound ON place_names USING gin (sound gin_trgm_ops);
    """)


def downgrade():
    # Safe to undo: the names can be made again from places.
    op.execute("DROP TABLE place_names")
