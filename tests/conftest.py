"""Creates a separate test database, so tests never touch your real data."""

import os
import uuid
from pathlib import Path

import psycopg
import pytest
import redis
from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from psycopg import conninfo, sql
from psycopg_pool import ConnectionPool

from workers.extraction import Worker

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


@pytest.fixture
def live_db(fresh_database_url):
    """A connection to the fresh copy, whose changes are really saved."""
    with psycopg.connect(fresh_database_url, autocommit=True) as connection:
        yield connection


class Script:
    """Gives the listed answers in order, and remembers what it was asked."""

    model = "test-model"
    prompt_version = "1"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def ask(self, message, problem=None):
        self.asked.append((message, problem))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer() if callable(answer) else answer


@pytest.fixture
def make_worker(fresh_database_url):
    queue = redis.Redis.from_url(os.environ["REDIS_URL"])
    stream = f"test-{uuid.uuid4()}"
    with ConnectionPool(fresh_database_url, min_size=1, open=True) as pool:

        def make(*answers, asker=None):
            worker = Worker(pool, queue, asker or Script(*answers), stream)
            worker.join_queue()
            return worker

        yield make
    queue.delete(stream)


def add_message(db, text="Stuck near the old temple", number=1):
    id = db.execute(
        "INSERT INTO messages (source, external_id, body, received_at)"
        " VALUES ('sms', %s, %s, now()) RETURNING id",
        [f"M-{number}", text],
    ).fetchone()[0]
    db.execute("INSERT INTO extraction_jobs (message_id) VALUES (%s)", [id])
    return id




def add_report(db, place_words, number=1):
    """A message with one saved report. Returns the report's id."""
    message = add_message(db, f"Stuck {place_words}", number)
    extraction = db.execute(
        "INSERT INTO extractions (message_id, made_by, format_version)"
        " VALUES (%s, 'person', '1') RETURNING id",
        [message],
    ).fetchone()[0]
    return db.execute(
        "INSERT INTO extracted_reports"
        " (extraction_id, position, place_words, needs, danger_and_time_words, evidence)"
        " VALUES (%s, 1, %s, '{}', '{}', '[]') RETURNING id",
        [extraction, place_words],
    ).fetchone()[0]
