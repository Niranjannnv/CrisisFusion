"""The message API: save a message, look one up, and count progress.

Start it with: uvicorn --factory api.main:start
"""

import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import psycopg
import redis
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

from common import queue as job_queue

log = logging.getLogger("uvicorn.error")


def storable(value):
    if not value.strip():
        raise ValueError("must not be blank")
    if "\x00" in value:
        raise ValueError("must not contain a null character")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise ValueError("contains a broken character") from None
    return value


Text = Annotated[str, AfterValidator(storable)]


class NewMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: Text
    source: Literal["sms", "whatsapp", "web_form", "phone_call", "voice_note"]
    text: Annotated[Text, Field(max_length=4000)]
    received_at: AwareDatetime
    sender_id: Text | None = None
    language: Literal["en", "ml", "ml-Latn", "hi", "mixed"] | None = None


def create_app(database_url, redis_url, stream=job_queue.STREAM, check_every=60):
    @asynccontextmanager
    async def lifespan(app):
        app.state.pool = ConnectionPool(database_url, min_size=1, timeout=5, open=True)
        app.state.queue = job_queue.connect(redis_url)
        stop = threading.Event()

        def queue_missed_jobs():
            while not stop.wait(check_every):
                try:
                    with app.state.pool.connection() as db:
                        job_queue.queue_due_jobs(db, app.state.queue, stream)
                except (redis.RedisError, psycopg.Error) as error:
                    log.warning("Could not queue missed messages: %s", error)

        checker = threading.Thread(target=queue_missed_jobs, daemon=True)
        checker.start()
        yield
        stop.set()
        checker.join()
        app.state.queue.close()
        app.state.pool.close()

    app = FastAPI(title="CrisisFusion message API", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    def bad_request(request: Request, error: RequestValidationError):
        # Say what is wrong without repeating the input, which may not be printable.
        problems = [{key: e[key] for key in ("loc", "msg", "type")} for e in error.errors()]
        return JSONResponse({"detail": problems}, status_code=422)

    @app.exception_handler(psycopg.OperationalError)
    def database_down(request: Request, error: psycopg.OperationalError):
        log.error("Database problem: %s", error)
        return JSONResponse(
            {"detail": "The database is not available. It is safe to send the same message again."},
            status_code=503,
        )

    @app.post("/messages", status_code=202)
    def save_message(message: NewMessage, response: Response):
        """Save a text message and queue it. Repeats return the first copy."""
        with app.state.pool.connection() as db:
            with db.transaction():
                row = db.execute(
                    """
                    INSERT INTO messages
                        (source, external_id, sender_id, language, body, received_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source, external_id) DO NOTHING RETURNING id
                    """,
                    [
                        message.source,
                        message.message_id,
                        message.sender_id,
                        message.language,
                        message.text,
                        message.received_at,
                    ],
                ).fetchone()
                if row:
                    db.execute("INSERT INTO extraction_jobs (message_id) VALUES (%s)", row)

            if row:
                try:
                    job_queue.queue_due_jobs(db, app.state.queue, stream, message_id=row[0])
                except redis.RedisError as error:
                    log.warning("Message %s is saved but not queued yet: %s", row[0], error)
                return {"id": row[0], "status": "waiting"}

            id, body, status = db.execute(
                """
                SELECT m.id, m.body, j.status
                FROM messages m JOIN extraction_jobs j ON j.message_id = m.id
                WHERE m.source = %s AND m.external_id = %s
                """,
                [message.source, message.message_id],
            ).fetchone()
        if body != message.text:
            raise HTTPException(
                409, "This source already sent different text with the same message_id."
            )
        response.status_code = 200
        return {"id": id, "status": status}

    @app.get("/messages/{id}")
    def show_message(id: Annotated[int, Field(ge=1, lt=2**63)]):
        """Show the original, its job status and its facts, if there are any."""
        with app.state.pool.connection() as db, db.cursor(row_factory=dict_row) as rows:
            message = rows.execute(
                """
                SELECT m.id, m.external_id AS message_id, m.source, m.sender_id, m.language,
                       m.body AS text, m.received_at, m.saved_at, j.status, j.tries
                FROM messages m JOIN extraction_jobs j ON j.message_id = m.id
                WHERE m.id = %s
                """,
                [id],
            ).fetchone()
            if not message:
                raise HTTPException(404, "There is no message with this id.")
            # A person's version is used first, then the newest model version.
            extraction = rows.execute(
                """
                SELECT id, made_by, model, prompt_version, format_version, note, created_at
                FROM extractions WHERE message_id = %s
                ORDER BY made_by = 'person' DESC, id DESC LIMIT 1
                """,
                [id],
            ).fetchone()
            if extraction:
                extraction["reports"] = rows.execute(
                    """
                    SELECT people_min, people_max, has_children, has_elderly,
                           has_limited_mobility, place_words, needs, danger,
                           danger_and_time_words, evidence
                    FROM extracted_reports WHERE extraction_id = %s ORDER BY position
                    """,
                    [extraction.pop("id")],
                ).fetchall()
        return message | {"extraction": extraction}

    @app.get("/status")
    def count_messages():
        """Count messages by where they are in the process."""
        counts = dict.fromkeys(["waiting", "working", "extracted", "in_review"], 0)
        with app.state.pool.connection() as db:
            counts |= dict(
                db.execute("SELECT status, count(*) FROM extraction_jobs GROUP BY status")
            )
            saved = db.execute("SELECT count(*) FROM messages").fetchone()[0]
        return {"saved": saved} | counts

    return app


def start():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    return create_app(os.environ["DATABASE_URL"], os.environ["REDIS_URL"])
