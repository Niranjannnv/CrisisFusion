"""The extraction worker: takes queued messages and saves the facts they state.

Ask Claude, which costs money and needs ANTHROPIC_API_KEY in .env:
    python -m workers.extraction
Try it with saved replies, at no cost:
    python -m workers.extraction --saved-replies data/dev/saved_replies.json
"""

import argparse
import logging
import os
import random
import time
import uuid
from pathlib import Path

import psycopg
import redis
from dotenv import load_dotenv
from psycopg_pool import ConnectionPool

from common import queue as job_queue
from common.extractions import save_reports
from common.reply_format import FORMAT_VERSION, BadReply, read_reply
from workers import claude
from workers.answers import SavedReplies

log = logging.getLogger("extraction")

GROUP = "extraction-workers"
MAX_TRIES = 5
RETRY_WAITS = [5, 15, 45, 120]  # seconds after the 1st, 2nd, 3rd and 4th try
PAUSE = 60  # seconds to wait after a setup error, such as a wrong API key

# A worker that has not finished by now is treated as stopped. This must be
# longer than two calls to Claude, the most one message needs at a time.
GIVE_UP_ON_WORKER = 180


class Worker:
    def __init__(self, pool, queue, asker, stream=job_queue.STREAM):
        self.pool = pool
        self.queue = queue
        self.asker = asker
        self.stream = stream
        self.name = f"worker-{uuid.uuid4()}"

    # The queue

    def join_queue(self):
        try:
            self.queue.xgroup_create(self.stream, GROUP, id="0", mkstream=True)
        except redis.ResponseError as error:
            if "BUSYGROUP" not in str(error):  # the group already exists
                raise

    def next_entry(self, wait_ms):
        """Take over an entry from a stopped worker, or else read a new one."""
        idle_ms = (GIVE_UP_ON_WORKER + 30) * 1000
        _, entries, *_ = self.queue.xautoclaim(
            self.stream, GROUP, self.name, idle_ms, count=1
        )
        if entries:
            return entries[0]
        found = self.queue.xreadgroup(
            GROUP, self.name, {self.stream: ">"}, count=1, block=wait_ms
        )
        return found[0][1][0] if found else None

    def run_once(self, wait_ms=1000):
        """Handle one queued message. Returns what happened, or None if none came."""
        with self.pool.connection() as db:
            job_queue.queue_due_jobs(db, self.queue, self.stream)
        entry = self.next_entry(wait_ms)
        if entry is None:
            return None
        entry_id, fields = entry
        result = self.handle(int(fields[b"message_id"]))
        # Only now, with the result saved, is the queue told the job is finished.
        self.queue.xack(self.stream, GROUP, entry_id)
        self.queue.xdel(self.stream, entry_id)
        return result

    def run(self):
        joined = False
        while True:
            try:
                if not joined:
                    self.join_queue()
                    joined = True
                if self.run_once() == "paused":
                    time.sleep(PAUSE)
            except (redis.RedisError, psycopg.OperationalError) as error:
                log.error("The queue or database is not available: %s", error)
                joined = False
                time.sleep(2)

    # One message

    def handle(self, message_id):
        job = self.start(message_id)
        if job is None:
            return "skipped"
        text, tries = job
        if tries > MAX_TRIES:
            error = f"The worker stopped {MAX_TRIES} times without finishing this message"
            return self.send_to_review(message_id, tries, "service_unavailable", error)

        problem = None
        while True:
            started = time.monotonic()
            answer = self.asker.ask(text, problem)
            duration_ms = round((time.monotonic() - started) * 1000)

            outcome, error, reply = answer.kind, answer.error, None
            if answer.kind == "replied":
                try:
                    reply = read_reply(answer.raw_reply, text)
                    outcome = "ok"
                except BadReply as bad:
                    outcome, error = "failed_check", str(bad)
            elif error is None:
                error = answer.kind.replace("_", " ")
            self.record_attempt(message_id, answer, outcome, error, duration_ms)

            if outcome == "ok":
                return self.save_facts(message_id, tries, reply)
            if outcome == "declined":
                return self.send_to_review(message_id, tries, "declined", error)
            if outcome == "setup_error":
                log.error("Paused. Fix this first: %s", error)
                return self.wait(message_id, tries, PAUSE, "paused", used_a_try=False)
            if outcome == "temporary_error":
                if tries >= MAX_TRIES:
                    return self.send_to_review(message_id, tries, "service_unavailable", error)
                seconds = max(
                    RETRY_WAITS[tries - 1] * random.uniform(1, 1.2), answer.retry_after
                )
                return self.wait(message_id, tries, seconds, "retry_later")

            # A bad reply gets one more try, which is told what was wrong.
            if problem is not None or tries >= MAX_TRIES:
                return self.send_to_review(message_id, tries, "bad_reply", error)
            problem = error
            tries = self.count_another_try(message_id, tries)
            if tries is None:
                return "taken_over"

    def start(self, message_id):
        """Mark the job as ours. Returns None if it is done or someone else has it."""
        with self.pool.connection() as db:
            return db.execute(
                """
                UPDATE extraction_jobs j
                SET status = 'working', tries = tries + 1,
                    next_try_at = now() + make_interval(secs => %s)
                FROM message_texts m
                WHERE m.message_id = j.message_id AND j.message_id = %s
                  AND m.text IS NOT NULL
                  AND (status = 'waiting' OR (status = 'working' AND next_try_at <= now()))
                RETURNING m.text, j.tries
                """,
                [GIVE_UP_ON_WORKER, message_id],
            ).fetchone()

    def count_another_try(self, message_id, tries):
        with self.pool.connection() as db:
            row = db.execute(
                "UPDATE extraction_jobs SET tries = tries + 1"
                " WHERE message_id = %s AND status = 'working' AND tries = %s RETURNING tries",
                [message_id, tries],
            ).fetchone()
        return row and row[0]

    def finish(self, db, message_id, tries, status):
        """Move our job on. False means another worker took it over meanwhile."""
        row = db.execute(
            "UPDATE extraction_jobs SET status = %s"
            " WHERE message_id = %s AND status = 'working' AND tries = %s RETURNING 1",
            [status, message_id, tries],
        ).fetchone()
        return row is not None

    # Saving what happened

    def record_attempt(self, message_id, answer, outcome, error, duration_ms):
        def storable(text):
            # The database cannot hold null characters or broken ones.
            return text and text.replace("\x00", "\ufffd").encode("utf-8", "replace").decode()

        with self.pool.connection() as db:
            db.execute(
                """
                INSERT INTO extraction_attempts
                    (message_id, model, prompt_version, format_version, outcome, error,
                     raw_reply, input_tokens, output_tokens, duration_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    message_id,
                    self.asker.model,
                    self.asker.prompt_version,
                    FORMAT_VERSION,
                    outcome,
                    storable(error),
                    storable(answer.raw_reply),
                    answer.input_tokens,
                    answer.output_tokens,
                    duration_ms,
                ],
            )

    def save_facts(self, message_id, tries, reply):
        # A message without facts joins no incident, so a person must look at it.
        result = "extracted" if reply.reports else "in_review"
        with self.pool.connection() as db:
            if not self.finish(db, message_id, tries, result):
                return "taken_over"
            row = db.execute(
                """
                INSERT INTO extractions
                    (message_id, made_by, model, prompt_version, format_version)
                VALUES (%s, 'model', %s, %s, %s)
                ON CONFLICT DO NOTHING RETURNING id
                """,
                [message_id, self.asker.model, self.asker.prompt_version, FORMAT_VERSION],
            ).fetchone()
            if row:
                save_reports(db, row[0], reply.reports)
            if not reply.reports:
                db.execute(
                    "INSERT INTO review_items (message_id, reason, details)"
                    " VALUES (%s, 'no_facts', 'The model found no facts in this message')"
                    " ON CONFLICT (message_id) WHERE outcome IS NULL DO NOTHING",
                    [message_id],
                )
        log.info("Message %s: %s", message_id, "facts saved" if reply.reports else "no facts")
        return result

    def send_to_review(self, message_id, tries, reason, details):
        details = details.replace("\x00", "\ufffd").encode("utf-8", "replace").decode()
        with self.pool.connection() as db:
            if not self.finish(db, message_id, tries, "in_review"):
                return "taken_over"
            db.execute(
                "INSERT INTO review_items (message_id, reason, details) VALUES (%s, %s, %s)"
                " ON CONFLICT (message_id) WHERE outcome IS NULL DO NOTHING",
                [message_id, reason, details],
            )
        log.info("Message %s: needs a person (%s)", message_id, details)
        return "in_review"

    def wait(self, message_id, tries, seconds, result, used_a_try=True):
        with self.pool.connection() as db:
            if not self.finish(db, message_id, tries, "waiting"):
                return "taken_over"
            db.execute(
                "UPDATE extraction_jobs SET tries = tries - %s,"
                " next_try_at = now() + make_interval(secs => %s) WHERE message_id = %s",
                [0 if used_a_try else 1, seconds, message_id],
            )
        return result


def main():
    parser = argparse.ArgumentParser(description="Extract facts from queued messages.")
    parser.add_argument(
        "--saved-replies",
        metavar="FILE",
        help="answer from this file instead of calling Claude",
    )
    options = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    if options.saved_replies:
        asker = SavedReplies(options.saved_replies)
    else:
        try:
            asker = claude.from_settings()
        except ValueError as error:
            parser.error(str(error))
        log.info("Asking %s, instructions %s", asker.model, asker.prompt_version)
    with ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        timeout=5,
        check=ConnectionPool.check_connection,
    ) as pool:
        log.info("Waiting for messages. Press Ctrl+C to stop.")
        try:
            Worker(pool, job_queue.connect(os.environ["REDIS_URL"]), asker).run()
        except KeyboardInterrupt:
            log.info("Stopped.")


if __name__ == "__main__":
    main()
