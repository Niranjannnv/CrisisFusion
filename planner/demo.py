"""The whole system in one window, with prepared messages and no paid calls.

    python -m planner.demo

Each press of "Next message" sends one invented message to the real message API.
The real workers then read it, find its place and put it in an incident. Only
Claude is replaced, by the replies written in data/dev/demo_day.json.

It uses a database of its own, so the messages in your main database are untouched.
The page can also open a practice file, see planner/practice.py.
"""

import json
import logging
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx2
import psycopg
import redis
import uvicorn
from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from psycopg import conninfo, sql
from psycopg_pool import ConnectionPool

from api.main import create_app as create_api
from common import queue as job_queue
from planner.desk import Desk
from planner.practice import read_practice
from planner.sample import simulated_boats
from planner.saved import DatabaseDay
from workers.answers import SavedReplies
from workers.extraction import Worker
from workers.incidents import IncidentWorker
from workers.location import LocationWorker
from workers.map_data import MAP_FILE, load_map
from workers.transcription import Heard, TranscriptionWorker

ROOT = Path(__file__).resolve().parents[1]
MESSAGES = ROOT / "data" / "dev" / "demo_day.json"
DATABASE = "crisisfusion_demo"
PRACTICE_DATABASE = "crisisfusion_practice"
STREAM = "demo-extraction"
API_PORT = 8011
LONGEST_WAIT = 30  # seconds for one message to become an incident


class PreparedDrafts:
    """Stands in for the speech model, which is a large download."""

    model = "prepared-draft"

    def __init__(self, messages):
        self.drafts = {
            m["recording"]: m["draft"] for m in messages if "recording" in m
        }

    def hear(self, sound):
        return Heard(self.drafts[sound])


def demo_messages():
    messages = json.loads(MESSAGES.read_text(encoding="utf-8"))
    for message in messages:
        if "recording" in message:
            message["recording"] = (ROOT / message["recording"]).read_bytes()
    return messages


class DemoDay(DatabaseDay):
    def __init__(self, main_url, redis_url, database=DATABASE, stream=STREAM, port=API_PORT):
        if conninfo.conninfo_to_dict(main_url)["dbname"] == database:
            raise ValueError("DATABASE_URL must name your main database, not the demo's.")
        super().__init__(None)
        self.main_url, self.redis_url = main_url, redis_url
        self.database, self.stream, self.port = database, stream, port
        self.messages = demo_messages()
        self.practice = None  # its name, if a practice file is open
        self.server = None

    @property
    def url(self):
        return conninfo.make_conninfo(self.main_url, dbname=self.database)

    # Starting and stopping

    def open_practice(self, file, database=PRACTICE_DATABASE):
        """Switch to the messages in a practice file. Nothing that is saved is deleted."""
        name, messages, code = read_practice(file)
        before = self.practice, self.messages, self.database
        self.close()
        self.practice, self.messages, self.database = name, messages, f"{database}_{code}"
        try:
            self.open()
        except Exception:
            self.practice, self.messages, self.database = before
            self.open()
            raise

    def open(self):
        """Create the demo database if needed, then start the API and the workers."""
        with psycopg.connect(self.main_url, autocommit=True) as admin:
            exists = "SELECT FROM pg_database WHERE datname = %s"
            if admin.execute(exists, [self.database]).fetchone() is None:
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self.database)))
        config = Config(ROOT / "alembic.ini")
        # Alembic needs a web-style address, and only the database name differs.
        config.attributes["database_url"] = self.main_url.rsplit("/", 1)[0] + "/" + self.database
        command.upgrade(config, "head")
        with psycopg.connect(self.url) as db:
            if not db.execute("SELECT EXISTS (SELECT FROM place_names)").fetchone()[0]:
                load_map(db, MAP_FILE)

        self.pool = ConnectionPool(self.url, min_size=1, timeout=5, open=True)
        self.queue = job_queue.connect(self.redis_url)
        self.extraction = Worker(self.pool, self.queue, SavedReplies.of(self.messages), self.stream)
        self.extraction.join_queue()
        self.transcription = TranscriptionWorker(self.pool, PreparedDrafts(self.messages))
        self.location = LocationWorker(self.pool)
        self.grouping = IncidentWorker(self.pool)

        api = create_api(self.url, self.redis_url, self.stream)
        settings = uvicorn.Config(api, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(settings)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            if not self.thread.is_alive():
                raise RuntimeError(f"The message API could not start. Is port {self.port} in use?")
            time.sleep(0.05)
        return self

    def close(self):
        if self.server:
            self.server.should_exit = True
            self.thread.join()
            self.pool.close()
            self.queue.close()
            self.server = None

    def start_over(self):
        """Throw the demo database away and make a new one. Only ever the demo's."""
        self.close()
        with redis.Redis.from_url(self.redis_url) as queue:
            queue.delete(self.stream)
        with psycopg.connect(self.main_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(self.database)
                )
            )
        self.open()

    # Playing the messages

    @property
    def shown(self):
        with self.session():
            return self.db.execute("SELECT count(*) FROM messages").fetchone()[0]

    def now(self):
        """The time of the newest message, because the day is replayed."""
        newest = self.newest_message()
        return newest["received_at"] if newest else self._time(self.messages[0])

    def as_of(self):
        return self.now()

    @staticmethod
    def _time(message):
        return datetime.fromisoformat(message["received_at"])

    def next_message(self):
        """Send the next message to the API, and wait until it has been read."""
        if self.shown == len(self.messages):
            raise ValueError("That was the last message.")
        message = self.messages[self.shown]
        sent = {k: v for k, v in message.items() if k not in ("reply", "recording", "draft")}
        if "recording" in message:
            sent.pop("text", None)  # the words are not known yet
            del sent["source"]
            path = "/voice-notes"
            body = {
                "data": sent,
                "files": {"recording": message["recording"]},
            }
        else:
            path, body = "/messages", {"json": sent}
        # Ask our own computer directly, even if the internet goes through a proxy.
        with httpx2.Client(trust_env=False, timeout=10) as api:
            api.post(f"http://127.0.0.1:{self.port}{path}", **body).raise_for_status()
        self.catch_up()

    def catch_up(self):
        """Run the workers until nothing is left to read. A person's answer needs this too."""
        while self.transcription.run_once():
            pass
        give_up = time.monotonic() + LONGEST_WAIT
        while self._unread():
            if time.monotonic() > give_up:
                raise ValueError("The message is saved, but reading it takes too long.")
            self.extraction.run_once(wait_ms=200)
        for worker in (self.location, self.grouping):
            while worker.run_once():
                pass

    def _unread(self):
        with self.pool.connection() as db:
            return db.execute(
                "SELECT EXISTS (SELECT FROM extraction_jobs WHERE status IN ('waiting', 'working'))"
            ).fetchone()[0]


def main():
    from planner.server import create_app, serve

    logging.basicConfig(level=logging.WARNING)
    load_dotenv(ROOT / ".env")
    if "DATABASE_URL" not in os.environ or "REDIS_URL" not in os.environ:
        sys.exit("There is no .env file yet. See 'Start the database and queue' in README.md.")
    print("Preparing the demo. The first time takes a little longer.")
    day = DemoDay(os.environ["DATABASE_URL"], os.environ["REDIS_URL"])
    try:
        day.open()
    except (psycopg.OperationalError, redis.RedisError):
        sys.exit(
            "The database or queue is not answering. Open Docker Desktop, then run:\n"
            "docker compose up -d --build --wait"
        )
    boats, network = simulated_boats()
    try:
        serve(create_app(Desk(day, boats, network, records=day)))
    finally:
        day.close()


if __name__ == "__main__":
    main()
