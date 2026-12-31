import os

import pytest
from conftest import add_message, add_report
from fastapi.testclient import TestClient
from test_worker import BAD, BUSY, GOOD, TEXT, count, job

from api.main import create_app
from common import incidents, reviews
from workers.answers import Answer

ME = {"resolved_by": "niranjan"}


@pytest.fixture
def worker(make_worker):
    return make_worker()


@pytest.fixture
def api(fresh_database_url, worker):
    app = create_app(fresh_database_url, os.environ["REDIS_URL"], worker.stream)
    with TestClient(app) as client:
        yield client


def fail(live_db, worker, *answers, number=1):
    """Put one message on the review list. Returns the message's id."""
    id = add_message(live_db, TEXT, number)
    worker.asker.answers = list(answers)
    while worker.handle(id) != "in_review":
        pass
    return id


def resolve(api, review_id, **decision):
    return api.post(f"/review/{review_id}/resolve", json=ME | decision)


def test_list_shows_the_original_the_reason_and_the_last_reply(api, live_db, worker):
    assert api.get("/review").json() == []
    id = fail(live_db, worker, BAD, BAD)
    (item,) = api.get("/review").json()
    assert (item["id"], item["text"], item["reason"]) == (id, TEXT, "bad_reply")
    assert item["last_reply"] == BAD.raw_reply
    assert "reports" in item["details"]


def test_person_fills_in_the_facts(api, live_db, worker):
    id = fail(live_db, worker, BAD, BAD)
    review_id = api.get("/review").json()[0]["review_id"]
    report = {"has_elderly": True, "place_words": ["near the old temple"], "danger": 2}
    reply = resolve(api, review_id, outcome="filled_in", reports=[report], note="Clear")
    assert (reply.status_code, reply.json()) == (200, {"id": id, "status": "extracted"})

    message = api.get(f"/messages/{id}").json()
    assert (message["text"], message["status"]) == (TEXT, "extracted")
    assert message["extraction"]["made_by"] == "person"
    (saved,) = message["extraction"]["reports"]
    assert saved["people_min"] is None and saved["has_children"] is None
    assert (saved["has_elderly"], saved["danger"]) == (True, 2)
    assert api.get("/review").json() == []
    assert count(live_db, "extraction_attempts") == 2  # the failed replies are kept
    row = live_db.execute("SELECT resolved_by, note, resolved_at IS NULL FROM review_items")
    assert row.fetchone() == ("niranjan", "Clear", False)


@pytest.mark.parametrize(
    "decision",
    [
        {"outcome": "filled_in"},
        {"outcome": "filled_in", "reports": []},
        {"outcome": "filled_in", "reports": [{"danger": 7}]},
        {"outcome": "filled_in", "reports": [{"people_min": 5, "people_max": 2}]},
        {"outcome": "filled_in", "reports": [{"place_words": ["at the airport"]}]},
        {"outcome": "filled_in", "reports": [{"needs": ["rescue", "rescue"]}]},
        {"outcome": "nothing_to_extract"},
        {"outcome": "try_again", "resolved_by": " "},
        {"outcome": "try_again", "reports": [{}]},
        {"outcome": "delete"},
        {},
    ],
)
def test_bad_decisions_are_refused_and_change_nothing(api, live_db, worker, decision):
    fail(live_db, worker, BAD, BAD)
    (item,) = api.get("/review").json()
    assert resolve(api, item["review_id"], **decision).status_code == 422
    assert api.get("/review").json() == [item]
    assert job(live_db)[0] == "in_review"
    assert count(live_db, "extractions") == 0


def test_nothing_to_extract_is_saved_as_an_empty_list(api, live_db, worker):
    id = fail(live_db, worker, Answer("declined"))
    review_id = api.get("/review").json()[0]["review_id"]
    resolve(api, review_id, outcome="nothing_to_extract", note="Only a thank you")
    extraction = api.get(f"/messages/{id}").json()["extraction"]
    assert (extraction["reports"], extraction["note"]) == ([], "Only a thank you")


def test_try_again_gives_a_fresh_set_of_tries(api, live_db, worker):
    id = fail(live_db, worker, BAD, BAD)
    review_id = api.get("/review").json()[0]["review_id"]
    assert resolve(api, review_id, outcome="try_again").json()["status"] == "waiting"
    assert job(live_db) == ("waiting", 0)
    worker.asker.answers = [GOOD]
    assert worker.run_once() == "extracted"
    assert api.get(f"/messages/{id}").json()["extraction"]["made_by"] == "model"


def test_message_can_come_back_to_review_after_another_try(api, live_db, worker):
    fail(live_db, worker, BAD, BAD)
    review_id = api.get("/review").json()[0]["review_id"]
    resolve(api, review_id, outcome="try_again")
    worker.asker.answers = [BAD, BAD]
    assert worker.run_once() == "in_review"
    assert api.get("/review").json()[0]["review_id"] != review_id


def test_item_can_be_resolved_only_once(api, live_db, worker):
    fail(live_db, worker, BAD, BAD)
    review_id = api.get("/review").json()[0]["review_id"]
    assert resolve(api, review_id, outcome="nothing_to_extract", note="x").status_code == 200
    assert resolve(api, review_id, outcome="try_again").status_code == 409
    assert resolve(api, 999, outcome="try_again").status_code == 404
    assert job(live_db)[0] == "extracted"


def test_all_outage_failures_can_be_retried_at_once(api, live_db, worker):
    for number in (1, 2):
        fail(live_db, worker, *[BUSY] * 5, number=number)
    bad = fail(live_db, worker, BAD, BAD, number=3)
    assert api.post("/review/retry-unavailable", json=ME).json() == {"queued_again": 2}
    assert [item["id"] for item in api.get("/review").json()] == [bad]
    worker.asker.answers = [GOOD, GOOD]
    assert [worker.run_once(), worker.run_once()] == ["extracted"] * 2
    status = api.get("/status").json()
    assert status["saved"] == status["extracted"] + status["in_review"] == 3


NO_FACTS = Answer("replied", '{"reports": []}')


def test_a_message_without_facts_waits_for_a_person(api, live_db, worker):
    id = fail(live_db, worker, NO_FACTS)
    (item,) = api.get("/review").json()
    assert (item["id"], item["reason"]) == (id, "no_facts")
    # The same model gives the same answer, so only a person can add facts.
    assert resolve(api, item["review_id"], outcome="try_again").status_code == 409
    report = {"danger": 3}
    assert resolve(api, item["review_id"], outcome="filled_in", reports=[report]).is_success
    message = api.get(f"/messages/{id}").json()
    assert (message["status"], message["extraction"]["made_by"]) == ("extracted", "person")
    assert count(live_db, "extractions") == 2  # the model's empty answer is kept


def test_overview_counts_everything_even_if_the_lists_are_cut(live_db, worker):
    ids = [fail(live_db, worker, Answer("declined"), number=n) for n in (1, 2, 3)]
    quiet = fail(live_db, worker, NO_FACTS, number=4)
    add_message(live_db, TEXT, 5)  # not read yet
    add_report(live_db, ["the temple"], 6)  # read, but in no incident yet
    seen = reviews.overview(live_db, limit=2)
    assert (seen["count"], [i["id"] for i in seen["items"]]) == (3, ids[:2])
    assert (seen["no_facts_count"], [i["id"] for i in seen["no_facts"]]) == (1, [quiet])
    assert seen["still_reading"]["count"] == 2


def test_a_message_in_an_incident_is_no_longer_being_read(live_db):
    report = add_report(live_db, ["the temple"])
    live_db.execute("UPDATE extraction_jobs SET status = 'extracted'")
    assert reviews.overview(live_db)["still_reading"]["count"] == 1
    incidents.start_incident(live_db, report)
    still = reviews.overview(live_db)["still_reading"]
    assert still == {"count": 0, "oldest_since": None}


def test_an_answered_message_starts_its_reading_time_again(api, live_db, worker):
    fail(live_db, worker, Answer("declined"))
    (item,) = api.get("/review").json()
    resolve(api, item["review_id"], outcome="try_again")
    answered = live_db.execute("SELECT resolved_at FROM review_items").fetchone()[0]
    assert reviews.overview(live_db)["still_reading"]["oldest_since"] == answered


def test_the_longest_wait_comes_first(live_db, worker):
    new = fail(live_db, worker, Answer("declined"), number=1)
    old = live_db.execute(
        "INSERT INTO messages (source, external_id, body, received_at)"
        " VALUES ('sms', 'M-2', 'x', now() - interval '1 hour') RETURNING id"
    ).fetchone()[0]
    live_db.execute("INSERT INTO review_items (message_id, reason) VALUES (%s, 'declined')", [old])
    assert [i["id"] for i in reviews.overview(live_db)["items"]] == [old, new]
