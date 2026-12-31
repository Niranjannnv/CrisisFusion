import json

import pytest
from conftest import ROOT, add_message

from common.queue import queue_due_jobs
from workers import extraction
from workers.answers import Answer, SavedReplies
from workers.extraction import GROUP

SAVED_FILE = ROOT / "data/dev/saved_replies.json"
SAVED = json.loads(SAVED_FILE.read_text(encoding="utf-8"))
TEXT = SAVED[0]["text"]
GOOD = Answer("replied", json.dumps(SAVED[0]["reply"]), input_tokens=900, output_tokens=200)
BAD = Answer("replied", '{"reports": "none"}')
BUSY = Answer("temporary_error", error="Claude is busy")


def job(live_db):
    return live_db.execute("SELECT status, tries FROM extraction_jobs").fetchone()


def seconds_to_next_try(live_db):
    query = "SELECT extract(epoch FROM next_try_at - now()) FROM extraction_jobs"
    return float(live_db.execute(query).fetchone()[0])


def make_due(live_db):
    live_db.execute("UPDATE extraction_jobs SET next_try_at = now()")


def count(live_db, table):
    return live_db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def outcomes(live_db):
    return [r[0] for r in live_db.execute("SELECT outcome FROM extraction_attempts ORDER BY id")]


def review(live_db):
    return live_db.execute("SELECT reason, details FROM review_items").fetchone()


def queue_is_empty(worker):
    pending = worker.queue.xpending(worker.stream, GROUP)["pending"]
    return worker.queue.xlen(worker.stream) == 0 and pending == 0


def test_good_reply_is_saved(live_db, make_worker):
    add_message(live_db, TEXT)
    worker = make_worker(GOOD)
    assert worker.run_once() == "extracted"
    assert job(live_db) == ("extracted", 1)
    assert worker.asker.asked == [(TEXT, None)]
    row = live_db.execute(
        "SELECT people_min, has_children, has_elderly, place_words, needs, danger, evidence"
        " FROM extracted_reports"
    ).fetchone()
    report = SAVED[0]["reply"]["reports"][0]
    assert row == (None, None, True, ["near the old temple"], ["rescue"], 2, report["evidence"])
    tokens = live_db.execute("SELECT outcome, input_tokens, output_tokens FROM extraction_attempts")
    assert tokens.fetchone() == ("ok", 900, 200)
    assert queue_is_empty(worker)
    assert worker.run_once(wait_ms=1) is None


def test_bad_reply_gets_one_more_try_that_names_the_problem(live_db, make_worker):
    add_message(live_db, TEXT)
    worker = make_worker(BAD, GOOD)
    assert worker.run_once() == "extracted"
    assert outcomes(live_db) == ["failed_check", "ok"]
    assert "reports" in worker.asker.asked[1][1]
    assert job(live_db) == ("extracted", 2)


@pytest.mark.parametrize(
    "bad, outcome", [(BAD, "failed_check"), (Answer("cut_short", '{"rep'), "cut_short")]
)
def test_two_bad_replies_go_to_review_and_save_no_facts(live_db, make_worker, bad, outcome):
    add_message(live_db, TEXT)
    worker = make_worker(bad, bad)
    assert worker.run_once() == "in_review"
    assert outcomes(live_db) == [outcome] * 2
    assert job(live_db) == ("in_review", 2)
    assert review(live_db)[0] == "bad_reply"
    assert count(live_db, "extractions") == 0
    assert queue_is_empty(worker)


def test_declined_message_goes_straight_to_review(live_db, make_worker):
    add_message(live_db, TEXT)
    assert make_worker(Answer("declined")).run_once() == "in_review"
    assert review(live_db) == ("declined", "declined")


def test_outage_is_retried_with_growing_waits_then_reviewed(live_db, make_worker):
    add_message(live_db, TEXT)
    worker = make_worker(*[BUSY] * 5)
    for wait in (5, 15, 45, 120):
        assert worker.run_once() == "retry_later"
        assert wait - 1 < seconds_to_next_try(live_db) <= wait * 1.2
        assert worker.run_once(wait_ms=1) is None  # not before it is due
        make_due(live_db)
    assert worker.run_once() == "in_review"
    assert job(live_db) == ("in_review", 5)
    assert review(live_db) == ("service_unavailable", "Claude is busy")


def test_message_recovers_after_an_outage(live_db, make_worker):
    add_message(live_db, TEXT)
    worker = make_worker(BUSY, GOOD)
    worker.run_once()
    make_due(live_db)
    assert worker.run_once() == "extracted"


def test_longer_wait_asked_for_by_the_service_is_respected(live_db, make_worker):
    add_message(live_db, TEXT)
    make_worker(Answer("temporary_error", retry_after=300)).run_once()
    assert 295 < seconds_to_next_try(live_db) <= 300


def test_setup_error_pauses_and_uses_no_try(live_db, make_worker):
    add_message(live_db, TEXT)
    worker = make_worker(Answer("setup_error", error="The API key is wrong"), GOOD)
    assert worker.run_once() == "paused"
    assert job(live_db) == ("waiting", 0)
    assert count(live_db, "review_items") == 0
    make_due(live_db)
    assert worker.run_once() == "extracted"


# Repeats and crashes


def test_message_queued_twice_is_extracted_once(live_db, make_worker):
    id = add_message(live_db, TEXT)
    worker = make_worker(GOOD)
    worker.queue.xadd(worker.stream, {"message_id": id})
    assert [worker.run_once(), worker.run_once()] == ["extracted", "skipped"]
    assert count(live_db, "extractions") == 1
    assert queue_is_empty(worker)


def test_message_being_worked_on_is_left_alone(live_db, make_worker):
    id = add_message(live_db, TEXT)
    first = make_worker(GOOD)
    first.start(id)
    assert make_worker().handle(id) == "skipped"


def test_crashed_workers_message_is_found_again(live_db, make_worker):
    add_message(live_db, TEXT)
    with pytest.raises(KeyboardInterrupt):
        make_worker(KeyboardInterrupt()).run_once()
    assert job(live_db) == ("working", 1)

    second = make_worker(GOOD)
    assert second.run_once(wait_ms=1) is None  # too soon to assume it crashed
    make_due(live_db)
    assert second.run_once() == "extracted"
    assert job(live_db) == ("extracted", 2)
    assert count(live_db, "extractions") == 1


def test_crashed_workers_queue_entry_is_taken_over(live_db, make_worker, monkeypatch):
    add_message(live_db, TEXT)
    with pytest.raises(KeyboardInterrupt):
        make_worker(KeyboardInterrupt()).run_once()
    make_due(live_db)
    monkeypatch.setattr(extraction, "GIVE_UP_ON_WORKER", -30)
    monkeypatch.setattr(extraction.job_queue, "queue_due_jobs", lambda *args: 0)
    second = make_worker(GOOD)
    # The takeover alone must work, so mark a normal time limit for the new worker.
    _entry_id, fields = second.next_entry(wait_ms=1)
    monkeypatch.setattr(extraction, "GIVE_UP_ON_WORKER", 180)
    assert second.handle(int(fields[b"message_id"])) == "extracted"


def test_crash_after_saving_but_before_telling_the_queue(live_db, make_worker):
    id = add_message(live_db, TEXT)
    first = make_worker(GOOD)
    queue_due_jobs(live_db, first.queue, first.stream)
    first.next_entry(wait_ms=1)
    first.handle(id)
    assert make_worker().handle(id) == "skipped"
    assert count(live_db, "extractions") == 1


def test_slow_worker_cannot_overwrite_the_one_that_took_over(live_db, make_worker):
    id = add_message(live_db, TEXT)

    def while_we_were_slow():
        make_due(live_db)
        assert make_worker(GOOD).handle(id) == "extracted"
        return BAD

    assert make_worker(while_we_were_slow).handle(id) == "taken_over"
    assert job(live_db) == ("extracted", 2)
    assert (count(live_db, "extractions"), count(live_db, "review_items")) == (1, 0)


def test_message_that_always_stops_the_worker_goes_to_review(live_db, make_worker):
    id = add_message(live_db, TEXT)
    for _ in range(5):
        with pytest.raises(KeyboardInterrupt):
            make_worker(KeyboardInterrupt()).handle(id)
        make_due(live_db)
    assert make_worker().handle(id) == "in_review"
    assert review(live_db)[0] == "service_unavailable"


def test_unprintable_reply_is_still_recorded(live_db, make_worker):
    add_message(live_db, TEXT)
    broken = Answer("replied", "\x00 \ud800")
    assert make_worker(broken, broken).run_once() == "in_review"
    assert count(live_db, "extraction_attempts") == 2


# The saved replies


def test_every_message_ends_as_extracted_or_in_review(live_db, make_worker):
    texts = [item["text"] for item in SAVED] + ["A message with no saved reply"]
    for number, text in enumerate(texts):
        add_message(live_db, text, number)
    worker = make_worker(asker=SavedReplies(SAVED_FILE))
    results = [worker.run_once() for _ in texts]
    assert results == ["extracted"] * 2 + ["in_review"] + ["extracted"] * 3 + ["in_review"] * 2
    assert count(live_db, "extracted_reports") == 6
    reasons = live_db.execute("SELECT reason, details FROM review_items ORDER BY id").fetchall()
    assert [reason for reason, _ in reasons] == ["no_facts", "bad_reply", "declined"]
    assert "family of four" in reasons[1][1]
