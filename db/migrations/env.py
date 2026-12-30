"""Connects Alembic, the tool that applies database changes, to our database."""

import os
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine, make_url, pool

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def database_url():
    # Tests pass their own address, so they never touch the real database.
    url = context.config.attributes.get("database_url") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env first.")
    return make_url(url).set(drivername="postgresql+psycopg")


if context.is_offline_mode():
    raise RuntimeError("Start the database, then run without --sql.")

engine = create_engine(database_url(), poolclass=pool.NullPool)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
