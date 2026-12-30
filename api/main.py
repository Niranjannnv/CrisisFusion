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
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from api.incidents import router as incident_routes
from api.text import Text
from api.voice import router as voice_routes
from common import queue as job_queue
from common.extractions import save_reports
from common.reply_format import FORMAT_VERSION, BadReply, PersonReport, check_reports

log = logging.getLogger("uvicorn.error")


class NewMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: Text
    source: Literal["sms", "whatsapp", "web_form", "phone_call", "voice_note"]
    text: Annotated[Text, Field(max_length=4000)]
    received_at: AwareDatetime
    sender_id: Text | None = None
    language: Literal["en", "ml", "ml-Latn", "hi", "mixed"] | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved_by: Text
    note: Text | None = None


class FillIn(Decision):
    outcome: Literal["filled_in"]
    reports: Annotated[list[PersonReport], Field(min_length=1)]


class HeardWords(Decision):
    """What a person heard in a voice note. The facts are taken from these words."""

    outcome: Literal["heard"]
    text: Annotated[Text, Field(max_length=4000)]


class TryAgain(Decision):
    outcome: Literal["try_again"]


class NothingToExtract(Decision):
    outcome: Literal["nothing_to_extract"]
    note: Text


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

    def queue_now(db, message_id=None):
        """Queue due jobs. If the queue is down, the regular check does it later."""
        try:
            job_queue.queue_due_jobs(db, app.state.queue, stream, message_id=message_id)
        except redis.RedisError as error:
            log.warning("Messages are saved but not queued yet: %s", error)

    app = FastAPI(title="CrisisFusion message API", lifespan=lifespan)
    app.include_router(incident_routes)
    app.include_router(voice_routes)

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
                queue_now(db, row[0])
                return {"id": row[0], "status": "waiting"}

            id, body, status = db.execute(
                """
                SELECT m.id, m.body, j.status
                FROM messages m LEFT JOIN extraction_jobs j ON j.message_id = m.id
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
        """Show the original, its job status, and any facts and possible places."""
        with app.state.pool.connection() as db, db.cursor(row_factory=dict_row) as rows:
            message = rows.execute(
                """
                SELECT m.id, m.external_id AS message_id, m.source, m.sender_id, m.language,
                       t.text, m.received_at, m.saved_at,
                       m.audio_path IS NOT NULL AS has_recording,
                       -- A recording has no extraction job until a person has checked it.
                       coalesce(j.status, CASE WHEN v.status = 'done' THEN 'in_review'
                                          WHEN v.status IS NOT NULL THEN 'transcribing'
                                     END) AS status,
                       coalesce(j.tries, v.tries) AS tries,
                       (SELECT jsonb_agg(jsonb_build_object(
                            'made_by', made_by, 'model', model, 'person', person,
                            'text', text, 'warning', warning, 'created_at', created_at)
                        ORDER BY id) FROM transcripts WHERE message_id = m.id) AS transcripts
                FROM messages m
                JOIN message_texts t ON t.message_id = m.id
                LEFT JOIN extraction_jobs j ON j.message_id = m.id
                LEFT JOIN transcription_jobs v ON v.message_id = m.id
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
                           danger_and_time_words, evidence, l.location
                    FROM extracted_reports r LEFT JOIN LATERAL (
                        -- The newest result. Null means it was not looked up yet.
                        SELECT jsonb_build_object(
                            'note', note, 'rules_version', rules_version, 'map_date', map_date,
                            'candidates', coalesce((
                                SELECT jsonb_agg(jsonb_build_object(
                                    'osm_id', osm_id, 'name', name, 'type', type,
                                    'lat', ST_Y(point::geometry), 'lon', ST_X(point::geometry),
                                    'circle_metres', circle_metres,
                                    'confidence', confidence, 'reason', reason
                                ) ORDER BY rank)
                                FROM location_candidates WHERE result_id = location_results.id
                            ), '[]')
                        ) AS location
                        FROM location_results WHERE report_id = r.id ORDER BY id DESC LIMIT 1
                    ) l ON true
                    WHERE extraction_id = %s ORDER BY position
                    """,
                    [extraction.pop("id")],
                ).fetchall()
        return message | {"extraction": extraction}

    @app.get("/status")
    def count_messages():
        """Count messages by where they are in the process."""
        counts = dict.fromkeys(["transcribing", "waiting", "working", "extracted", "in_review"], 0)
        with app.state.pool.connection() as db:
            counts |= dict(
                db.execute(
                    """
                    SELECT status, count(*) FROM (
                        SELECT status FROM extraction_jobs
                        UNION ALL
                        SELECT CASE status WHEN 'done' THEN 'in_review' ELSE 'transcribing' END
                        FROM transcription_jobs v WHERE NOT EXISTS (
                            SELECT FROM extraction_jobs WHERE message_id = v.message_id)
                    ) s GROUP BY status
                    """
                )
            )
            saved = db.execute("SELECT count(*) FROM messages").fetchone()[0]
        return {"saved": saved} | counts

    @app.get("/review")
    def list_review_items(limit: Annotated[int, Field(ge=1, le=500)] = 100):
        """List messages that need a person, longest waiting first."""
        with app.state.pool.connection() as db, db.cursor(row_factory=dict_row) as rows:
            return rows.execute(
                """
                SELECT r.id AS review_id, m.id, m.external_id AS message_id, m.source,
                       m.language, t.text, m.received_at, r.reason, r.details,
                       r.created_at AS in_review_since,
                       (SELECT raw_reply FROM extraction_attempts a
                        WHERE a.message_id = m.id ORDER BY a.id DESC LIMIT 1) AS last_reply,
                       -- For a voice note nobody has checked: what the model heard.
                       CASE WHEN t.text IS NULL THEN
                            (SELECT text FROM transcripts WHERE message_id = m.id
                             ORDER BY id DESC LIMIT 1) END AS draft_transcript,
                       CASE WHEN m.audio_path IS NOT NULL
                            THEN format('/messages/%%s/recording', m.id) END AS recording
                FROM review_items r JOIN messages m ON m.id = r.message_id
                JOIN message_texts t ON t.message_id = m.id
                WHERE r.outcome IS NULL ORDER BY r.id LIMIT %s
                """,
                [limit],
            ).fetchall()

    @app.post("/review/{review_id}/resolve")
    def resolve_review_item(
        review_id: Annotated[int, Field(ge=1, lt=2**63)],
        decision: Annotated[
            FillIn | HeardWords | TryAgain | NothingToExtract, Field(discriminator="outcome")
        ],
    ):
        """Record what a person decided about one message."""
        with app.state.pool.connection() as db:
            with db.transaction():
                item = db.execute(
                    """
                    SELECT r.message_id, r.outcome, t.text
                    FROM review_items r JOIN message_texts t ON t.message_id = r.message_id
                    WHERE r.id = %s FOR UPDATE OF r
                    """,
                    [review_id],
                ).fetchone()
                if not item:
                    raise HTTPException(404, "There is no review item with this id.")
                message_id, earlier_outcome, text = item
                if earlier_outcome:
                    raise HTTPException(409, f"Already resolved as {earlier_outcome}.")
                if decision.outcome == "heard" and text is not None:
                    raise HTTPException(409, "The words of this message are already known.")
                if decision.outcome == "filled_in" and text is None:
                    raise HTTPException(409, 'Send what the recording says first, as "heard".')

                reports = decision.reports if decision.outcome == "filled_in" else []
                try:
                    check_reports(reports, text or "", evidence_needed=False)
                except BadReply as error:
                    raise HTTPException(422, str(error)) from None

                db.execute(
                    "UPDATE review_items SET outcome = %s, resolved_by = %s,"
                    " resolved_at = now(), note = %s WHERE id = %s",
                    [decision.outcome, decision.resolved_by, decision.note, review_id],
                )
                if decision.outcome == "heard":
                    status = "waiting"
                    db.execute(
                        "INSERT INTO transcripts (message_id, made_by, person, text)"
                        " VALUES (%s, 'person', %s, %s)",
                        [message_id, decision.resolved_by, decision.text],
                    )
                    db.execute("INSERT INTO extraction_jobs (message_id) VALUES (%s)", [message_id])
                elif decision.outcome == "try_again" and text is None:
                    status = "transcribing"
                    db.execute(
                        "UPDATE transcription_jobs SET status = 'waiting', tries = 0,"
                        " next_try_at = now() WHERE message_id = %s",
                        [message_id],
                    )
                elif decision.outcome == "try_again":
                    status = "waiting"
                    db.execute(
                        "UPDATE extraction_jobs SET status = 'waiting', tries = 0,"
                        " next_try_at = now() WHERE message_id = %s",
                        [message_id],
                    )
                else:
                    status = "extracted"
                    extraction_id = db.execute(
                        "INSERT INTO extractions (message_id, made_by, format_version, note)"
                        " VALUES (%s, 'person', %s, %s) RETURNING id",
                        [message_id, FORMAT_VERSION, decision.note],
                    ).fetchone()[0]
                    save_reports(db, extraction_id, reports)
                    db.execute(
                        # A voice note with nothing to extract has no job yet.
                        "INSERT INTO extraction_jobs (message_id, status) VALUES (%s, 'extracted')"
                        " ON CONFLICT (message_id) DO UPDATE SET status = 'extracted'",
                        [message_id],
                    )
            if status == "waiting":
                queue_now(db, message_id)
        return {"id": message_id, "status": status}

    @app.post("/review/retry-unavailable")
    def retry_all_unavailable(decision: Decision):
        """Try again for every message that failed because Claude was unavailable."""
        with app.state.pool.connection() as db:
            with db.transaction():
                ids = [
                    row[0]
                    for row in db.execute(
                        "UPDATE review_items SET outcome = 'try_again', resolved_by = %s,"
                        " resolved_at = now(), note = %s"
                        " WHERE outcome IS NULL AND reason = 'service_unavailable'"
                        " RETURNING message_id",
                        [decision.resolved_by, decision.note],
                    )
                ]
                db.execute(
                    "UPDATE extraction_jobs SET status = 'waiting', tries = 0,"
                    " next_try_at = now() WHERE message_id = ANY(%s)",
                    [ids],
                )
            queue_now(db)
        return {"queued_again": len(ids)}

    return app


def start():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    return create_app(os.environ["DATABASE_URL"], os.environ["REDIS_URL"])
