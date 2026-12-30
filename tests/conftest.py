"""Creates a separate test database, so tests never touch your real data."""

import os
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from psycopg import conninfo, sql

ROOT = Path(__file__).resolve().parents[1]
TEST_DATABASE = "crisisfusion_test"


@pytest.fixture(scope="session")
def database_url():
    load_dotenv(ROOT / ".env")
    real_url = os.environ["DATABASE_URL"]
    assert conninfo.conninfo_to_dict(real_url)["dbname"] != TEST_DATABASE
    name = sql.Identifier(TEST_DATABASE)

    with psycopg.connect(real_url, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))

    test_url = real_url.rsplit("/", 1)[0] + "/" + TEST_DATABASE
    config = Config(ROOT / "alembic.ini")
    config.attributes["database_url"] = test_url
    command.upgrade(config, "head")
    yield test_url

    with psycopg.connect(real_url, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(name))


@pytest.fixture
def db(database_url):
    """A connection whose changes are undone after each test."""
    connection = psycopg.connect(database_url)
    yield connection
    connection.rollback()
    connection.close()


@pytest.fixture
def fresh_database_url(database_url):
    """An empty copy of the test database, for tests that really save messages.

    Saved messages cannot be deleted, so the whole copy is removed afterwards.
    """
    copy = TEST_DATABASE + "_copy"
    admin_url = os.environ["DATABASE_URL"]
    drop = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(copy))
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(drop)
        admin.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                sql.Identifier(copy), sql.Identifier(TEST_DATABASE)
            )
        )
        yield database_url + "_copy"
        admin.execute(drop)
