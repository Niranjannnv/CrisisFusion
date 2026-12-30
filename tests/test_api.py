import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
import redis
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from api.main import create_app
from common.queue import queue_due_jobs

NO_REDIS = "redis://127.0.0.1:1/0"
MESSAGE = {
    "message_id": "M-0001",
    "source": "whatsapp",
    "sender_id": "S-01",
    "language": "ml-Latn",
    "text": "  Boat venam.\nപുത്തൻകടവ് ",
    "received_at": "2026-08-14T09:10:00+05:30",
}


@pytest.fixture
def queue(fresh_database_url):
    """Reads a queue with a made-up name, so tests never touch the real one."""
    client = redis.Redis.from_url(os.environ["REDIS_URL"])
    client.stream = f"test-{uuid.uuid4()}"
    yield client
    client.delete(client.stream)


@pytest.fixture
def api(fresh_database_url, queue):
    with TestClient(
        create_app(fresh_database_url, os.environ["REDIS_URL"], queue.stream)
    ) as client:
        yield client


@pytest.fixture
def db(fresh_database_url):
    with psycopg.connect(fresh_database_url, autocommit=True) as connection:
        yield connection


def queued_ids(queue):
    return [int(fields[b"message_id"]) for _, fields in queue.xrange(queue.stream)]


def test_message_is_saved_exactly_and_queued_by_id_only(api, queue):
    reply = api.post("/messages", json=MESSAGE)
    assert reply.status_code == 202
    id = reply.json()["id"]
    assert reply.json() == {"id": id, "status": "waiting"}

    (_, fields), = queue.xrange(queue.stream)
    assert fields == {b"message_id": str(id).encode()}

    saved = api.get(f"/messages/{id}").json()
    assert saved["text"] == MESSAGE["text"]
    assert saved["message_id"] == "M-0001"
    assert saved["received_at"].startswith("2026-08-14T03:40:00")
    assert (saved["status"], saved["tries"], saved["extraction"]) == ("waiting", 0, None)


def test_details_that_were_not_given_stay_empty(api):
    message = {k: v for k, v in MESSAGE.items() if k not in ("sender_id", "language")}
    saved = api.get(f"/messages/{api.post('/messages', json=message).json()['id']}").json()
    assert (saved["sender_id"], saved["language"]) == (None, None)


def test_hindi_is_accepted(api):
    message = MESSAGE | {"language": "hi", "text": "नाव भेजो"}
    assert api.post("/messages", json=message).status_code == 202


def test_repeat_returns_the_first_copy(api, queue):
    first = api.post("/messages", json=MESSAGE)
    second = api.post("/messages", json=MESSAGE)
    assert (second.status_code, second.json()) == (200, first.json())
    assert api.get("/status").json()["saved"] == 1
    assert len(queued_ids(queue)) == 1


def test_same_message_sent_many_times_at_once_is_saved_once(api, queue):
    with ThreadPoolExecutor(8) as threads:
        replies = list(threads.map(lambda _: api.post("/messages", json=MESSAGE), range(16)))
    assert sorted(r.status_code for r in replies) == [200] * 15 + [202]
    assert len({r.json()["id"] for r in replies}) == 1
    assert len(queued_ids(queue)) == 1


def test_same_id_with_different_text_is_refused(api):
    id = api.post("/messages", json=MESSAGE).json()["id"]
    assert api.post("/messages", json=MESSAGE | {"text": "Changed"}).status_code == 409
    assert api.get(f"/messages/{id}").json()["text"] == MESSAGE["text"]


def test_same_words_from_two_people_are_two_messages(api):
    api.post("/messages", json=MESSAGE)
    other = MESSAGE | {"message_id": "M-0002", "sender_id": "S-02"}
    assert api.post("/messages", json=other).status_code == 202
    assert api.get("/status").json()["saved"] == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"text": ""},
        {"text": " \n\t\u00a0"},
        {"text": "x" * 4001},
        {"text": "a\x00b"},
        {"text": None},
        {"message_id": " "},
        {"sender_id": "S\x00"},
        {"source": "fax"},
        {"language": "fr"},
        {"received_at": "2026-08-14T09:10:00"},
        {"received_at": None},
        {"audio": "1.ogg"},
    ],
)
def test_bad_messages_are_refused_and_not_saved(api, changes):
    assert api.post("/messages", json=MESSAGE | changes).status_code == 422
    assert api.get("/status").json()["saved"] == 0


def test_broken_characters_are_refused(api):
    body = b'{"message_id":"M-1","source":"sms","text":"\\ud800","received_at":"2026-08-14T09:10:00Z"}'
    reply = api.post("/messages", content=body, headers={"content-type": "application/json"})
    assert reply.status_code == 422


def test_unknown_message_is_not_found(api):
    assert api.get("/messages/999").status_code == 404
    assert api.get(f"/messages/{2**70}").status_code == 422


def test_status_counts_each_stage(api, db):
    for number in range(3):
        api.post("/messages", json=MESSAGE | {"message_id": f"M-{number}"})
    db.execute(
        "UPDATE extraction_jobs SET status = 'in_review'"
        " WHERE message_id = (SELECT min(id) FROM messages)"
    )
    assert api.get("/status").json() == {
        "saved": 3,
        "waiting": 2,
        "working": 0,
        "extracted": 0,
        "in_review": 1,
    }


def test_persons_facts_are_shown_before_newer_model_facts(api, db):
    id = api.post("/messages", json=MESSAGE).json()["id"]

    def add(made_by, prompt_version, people):
        model = "claude-haiku-5-5" if made_by == "model" else None
        extraction = db.execute(
            "INSERT INTO extractions (message_id, made_by, model, prompt_version, format_version)"
            " VALUES (%s, %s, %s, %s, '1') RETURNING id",
            [id, made_by, model, prompt_version],
        ).fetchone()[0]
        db.execute(
            "INSERT INTO extracted_reports (extraction_id, position, people_min, place_words,"
            " needs, danger_and_time_words, evidence) VALUES (%s, 1, %s, '{}', '{}', '{}', %s)",
            [extraction, people, Jsonb([])],
        )

    def shown():
        extraction = api.get(f"/messages/{id}").json()["extraction"]
        return extraction["made_by"], extraction["reports"][0]["people_min"]

    add("model", "1", 1)
    add("model", "2", 2)
    assert shown() == ("model", 2)
    add("person", None, 3)
    add("model", "3", 4)
    assert shown() == ("person", 3)
    report = api.get(f"/messages/{id}").json()["extraction"]["reports"][0]
    assert report["people_max"] is None and report["danger"] is None


# When something is down


def test_message_is_saved_while_the_queue_is_down_and_queued_later(
    fresh_database_url, db, queue
):
    with TestClient(create_app(fresh_database_url, NO_REDIS)) as api:
        reply = api.post("/messages", json=MESSAGE)
    assert reply.status_code == 202

    assert queue_due_jobs(db, queue, queue.stream) == 1
    assert queued_ids(queue) == [reply.json()["id"]]
    assert queue_due_jobs(db, queue, queue.stream) == 0


def test_missed_message_is_queued_by_the_regular_check(fresh_database_url, db, queue):
    with TestClient(create_app(fresh_database_url, NO_REDIS)) as api:
        id = api.post("/messages", json=MESSAGE).json()["id"]
    app = create_app(fresh_database_url, os.environ["REDIS_URL"], queue.stream, check_every=0.05)
    with TestClient(app):
        deadline = time.monotonic() + 5
        while not queued_ids(queue) and time.monotonic() < deadline:
            time.sleep(0.05)
    assert queued_ids(queue) == [id]


def test_only_waiting_jobs_that_are_due_are_queued(api, db, queue):
    for number in range(3):
        api.post("/messages", json=MESSAGE | {"message_id": f"M-{number}"})
    queue.delete(queue.stream)
    db.execute("UPDATE extraction_jobs SET next_try_at = now()")
    first, second, third = [r[0] for r in db.execute("SELECT id FROM messages ORDER BY id")]
    db.execute("UPDATE extraction_jobs SET status = 'extracted' WHERE message_id = %s", [first])
    db.execute(
        "UPDATE extraction_jobs SET next_try_at = now() + '1 hour' WHERE message_id = %s", [second]
    )
    assert queue_due_jobs(db, queue, queue.stream) == 1
    assert queued_ids(queue) == [third]


def test_database_problem_is_reported_not_hidden(queue):
    app = create_app("postgresql://nobody@127.0.0.1:1/none", NO_REDIS)
    with TestClient(app) as api:
        reply = api.post("/messages", json=MESSAGE)
    assert reply.status_code == 503
