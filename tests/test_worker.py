import json
import os
import uuid

import psycopg
import pytest
import redis
from psycopg_pool import ConnectionPool

from common.queue import queue_due_jobs
from conftest import ROOT
from workers import extraction
from workers.answers import Answer, SavedReplies
from workers.extraction import GROUP, Worker

SAVED_FILE = ROOT / "data/dev/saved_replies.json"
SAVED = json.loads(SAVED_FILE.read_text(encoding="utf-8"))
TEXT = SAVED[0]["text"]
GOOD = Answer("replied", json.dumps(SAVED[0]["reply"]), input_tokens=900, output_tokens=200)
BAD = Answer("replied", '{"reports": "none"}')
BUSY = Answer("temporary_error", error="Claude is busy")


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
def db(fresh_database_url):
    with psycopg.connect(fresh_database_url, autocommit=True) as connection:
        yield connection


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


def add_message(db, text=TEXT, number=1):
    id = db.execute(
        "INSERT INTO messages (source, external_id, body, received_at)"
        " VALUES ('sms', %s, %s, now()) RETURNING id",
        [f"M-{number}", text],
    ).fetchone()[0]
    db.execute("INSERT INTO extraction_jobs (message_id) VALUES (%s)", [id])
    return id


def job(db):
    return db.execute("SELECT status, tries FROM extraction_jobs").fetchone()


def seconds_to_next_try(db):
    query = "SELECT extract(epoch FROM next_try_at - now()) FROM extraction_jobs"
    return float(db.execute(query).fetchone()[0])


def make_due(db):
    db.execute("UPDATE extraction_jobs SET next_try_at = now()")


def count(db, table):
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def outcomes(db):
    return [r[0] for r in db.execute("SELECT outcome FROM extraction_attempts ORDER BY id")]


def review(db):
    return db.execute("SELECT reason, details FROM review_items").fetchone()


def queue_is_empty(worker):
    pending = worker.queue.xpending(worker.stream, GROUP)["pending"]
    return worker.queue.xlen(worker.stream) == 0 and pending == 0


def test_good_reply_is_saved(db, make_worker):
    add_message(db)
    worker = make_worker(GOOD)
    assert worker.run_once() == "extracted"
    assert job(db) == ("extracted", 1)
    assert worker.asker.asked == [(TEXT, None)]
    row = db.execute(
        "SELECT people_min, has_children, has_elderly, place_words, needs, danger, evidence"
        " FROM extracted_reports"
    ).fetchone()
    report = SAVED[0]["reply"]["reports"][0]
    assert row == (None, None, True, ["near the old temple"], ["rescue"], 2, report["evidence"])
    tokens = db.execute("SELECT outcome, input_tokens, output_tokens FROM extraction_attempts")
    assert tokens.fetchone() == ("ok", 900, 200)
    assert queue_is_empty(worker)
    assert worker.run_once(wait_ms=1) is None


def test_bad_reply_gets_one_more_try_that_names_the_problem(db, make_worker):
    add_message(db)
    worker = make_worker(BAD, GOOD)
    assert worker.run_once() == "extracted"
    assert outcomes(db) == ["failed_check", "ok"]
    assert "reports" in worker.asker.asked[1][1]
    assert job(db) == ("extracted", 2)


@pytest.mark.parametrize(
    "bad, outcome", [(BAD, "failed_check"), (Answer("cut_short", '{"rep'), "cut_short")]
)
def test_two_bad_replies_go_to_review_and_save_no_facts(db, make_worker, bad, outcome):
    add_message(db)
    worker = make_worker(bad, bad)
    assert worker.run_once() == "in_review"
    assert outcomes(db) == [outcome] * 2
    assert job(db) == ("in_review", 2)
    assert review(db)[0] == "bad_reply"
    assert count(db, "extractions") == 0
    assert queue_is_empty(worker)


def test_declined_message_goes_straight_to_review(db, make_worker):
    add_message(db)
    assert make_worker(Answer("declined")).run_once() == "in_review"
    assert review(db) == ("declined", "declined")


def test_outage_is_retried_with_growing_waits_then_reviewed(db, make_worker):
    add_message(db)
    worker = make_worker(*[BUSY] * 5)
    for wait in (5, 15, 45, 120):
        assert worker.run_once() == "retry_later"
        assert wait - 1 < seconds_to_next_try(db) <= wait * 1.2
        assert worker.run_once(wait_ms=1) is None  # not before it is due
        make_due(db)
    assert worker.run_once() == "in_review"
    assert job(db) == ("in_review", 5)
    assert review(db) == ("service_unavailable", "Claude is busy")


def test_message_recovers_after_an_outage(db, make_worker):
    add_message(db)
    worker = make_worker(BUSY, GOOD)
    worker.run_once()
    make_due(db)
    assert worker.run_once() == "extracted"


def test_longer_wait_asked_for_by_the_service_is_respected(db, make_worker):
    add_message(db)
    make_worker(Answer("temporary_error", retry_after=300)).run_once()
    assert 295 < seconds_to_next_try(db) <= 300


def test_setup_error_pauses_and_uses_no_try(db, make_worker):
    add_message(db)
    worker = make_worker(Answer("setup_error", error="The API key is wrong"), GOOD)
    assert worker.run_once() == "paused"
    assert job(db) == ("waiting", 0)
    assert count(db, "review_items") == 0
    make_due(db)
    assert worker.run_once() == "extracted"


# Repeats and crashes


def test_message_queued_twice_is_extracted_once(db, make_worker):
    id = add_message(db)
    worker = make_worker(GOOD)
    worker.queue.xadd(worker.stream, {"message_id": id})
    assert [worker.run_once(), worker.run_once()] == ["extracted", "skipped"]
    assert count(db, "extractions") == 1
    assert queue_is_empty(worker)


def test_message_being_worked_on_is_left_alone(db, make_worker):
    id = add_message(db)
    first = make_worker(GOOD)
    first.start(id)
    assert make_worker().handle(id) == "skipped"


def test_crashed_workers_message_is_found_again(db, make_worker):
    add_message(db)
    with pytest.raises(KeyboardInterrupt):
        make_worker(KeyboardInterrupt()).run_once()
    assert job(db) == ("working", 1)

    second = make_worker(GOOD)
    assert second.run_once(wait_ms=1) is None  # too soon to assume it crashed
    make_due(db)
    assert second.run_once() == "extracted"
    assert job(db) == ("extracted", 2)
    assert count(db, "extractions") == 1


def test_crashed_workers_queue_entry_is_taken_over(db, make_worker, monkeypatch):
    add_message(db)
    with pytest.raises(KeyboardInterrupt):
        make_worker(KeyboardInterrupt()).run_once()
    make_due(db)
    monkeypatch.setattr(extraction, "GIVE_UP_ON_WORKER", -30)
    monkeypatch.setattr(extraction.job_queue, "queue_due_jobs", lambda *args: 0)
    second = make_worker(GOOD)
    # The takeover alone must work, so mark a normal time limit for the new worker.
    entry_id, fields = second.next_entry(wait_ms=1)
    monkeypatch.setattr(extraction, "GIVE_UP_ON_WORKER", 180)
    assert second.handle(int(fields[b"message_id"])) == "extracted"


def test_crash_after_saving_but_before_telling_the_queue(db, make_worker):
    id = add_message(db)
    first = make_worker(GOOD)
    queue_due_jobs(db, first.queue, first.stream)
    first.next_entry(wait_ms=1)
    first.handle(id)
    assert make_worker().handle(id) == "skipped"
    assert count(db, "extractions") == 1


def test_slow_worker_cannot_overwrite_the_one_that_took_over(db, make_worker):
    id = add_message(db)

    def while_we_were_slow():
        make_due(db)
        assert make_worker(GOOD).handle(id) == "extracted"
        return BAD

    assert make_worker(while_we_were_slow).handle(id) == "taken_over"
    assert job(db) == ("extracted", 2)
    assert (count(db, "extractions"), count(db, "review_items")) == (1, 0)


def test_message_that_always_stops_the_worker_goes_to_review(db, make_worker):
    id = add_message(db)
    for _ in range(5):
        with pytest.raises(KeyboardInterrupt):
            make_worker(KeyboardInterrupt()).handle(id)
        make_due(db)
    assert make_worker().handle(id) == "in_review"
    assert review(db)[0] == "service_unavailable"


def test_unprintable_reply_is_still_recorded(db, make_worker):
    add_message(db)
    broken = Answer("replied", "\x00 \ud800")
    assert make_worker(broken, broken).run_once() == "in_review"
    assert count(db, "extraction_attempts") == 2


# The saved replies


def test_every_message_ends_as_extracted_or_in_review(db, make_worker):
    texts = [item["text"] for item in SAVED] + ["A message with no saved reply"]
    for number, text in enumerate(texts):
        add_message(db, text, number)
    worker = make_worker(asker=SavedReplies(SAVED_FILE))
    results = [worker.run_once() for _ in texts]
    assert results == ["extracted"] * 3 + ["in_review"] * 2
    assert count(db, "extracted_reports") == 3
    assert "family of four" in review(db)[1]
