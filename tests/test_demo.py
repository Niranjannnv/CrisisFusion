"""From message to approval: the real API, workers, incidents, planner and database."""

import base64
import os
import socket
import uuid

import psycopg
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from psycopg import errors, sql

from planner.demo import DemoDay
from planner.desk import Desk, Refused
from planner.plan import NoPlan
from planner.sample import simulated_boats
from planner.server import create_app
from conftest import ROOT

DATABASE = "crisisfusion_test_demo"


def new_day(stream):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    urls = os.environ["DATABASE_URL"], os.environ["REDIS_URL"]
    return DemoDay(*urls, database=DATABASE, stream=stream, port=port)


@pytest.fixture
def day(monkeypatch, tmp_path):
    load_dotenv(ROOT / ".env")
    monkeypatch.setenv("RECORDINGS_FOLDER", str(tmp_path))
    day = new_day(f"test-{uuid.uuid4()}")
    day.start_over()
    yield day
    day.queue.delete(day.stream)
    day.close()
    with psycopg.connect(day.main_url, autocommit=True) as admin:
        found = "SELECT datname FROM pg_database WHERE starts_with(datname, %s)"
        for (name,) in admin.execute(found, [DATABASE]).fetchall():
            drop = sql.SQL("DROP DATABASE {} WITH (FORCE)")
            admin.execute(drop.format(sql.Identifier(name)))


@pytest.fixture
def desk(day):
    return make_desk(day)


def make_desk(day):
    return Desk(day, *simulated_boats(), records=day)


def play_until(day, message_id):
    while True:
        newest = day.newest_message()
        if newest and newest["message_id"] == message_id:
            return
        day.next_message()


def home(day, message_id):
    """The incident that a message is in now."""
    return next(
        i.incident_id
        for i in day.incidents()
        if message_id in [m.message_id for m in i.messages]
    )


def suggested(desk):
    return {s.incident_id: s.boat_id for s in desk.plan().suggestions}


def approve(desk, incident_id):
    boat_id = suggested(desk)[incident_id]
    return desk.approve(boat_id, incident_id, desk.plan().version, "Asha")


def rows(day, query):
    with psycopg.connect(day.url) as db:
        return db.execute(query).fetchall()


def test_messages_become_incidents_and_a_plan_but_never_a_dispatch(day, desk):
    play_until(day, "D-06")
    before = suggested(desk)
    day.next_message()  # D-07: life at risk
    urgent = next(i for i in day.incidents() if i.priority == 1)
    assert urgent.messages[0].message_id == "D-07"
    assert suggested(desk)[urgent.incident_id] == "Boat 2" == before[home(day, "D-01")]
    play_until(day, "V-01")
    # The voice note and the message with a wrong answer wait for a person.
    assert rows(day, "SELECT reason FROM review_items ORDER BY id") == [
        ("bad_reply",),
        ("check_transcript",),
    ]
    assert rows(day, "SELECT count(*) FROM boat_decisions") == [(0,)]
    with pytest.raises(ValueError, match="last message"):
        day.next_message()


def test_an_approval_is_still_there_after_a_restart(day, desk):
    play_until(day, "D-02")
    made = approve(desk, home(day, "D-01"))
    day.close()
    again = new_day(day.stream).open()
    try:
        desk = make_desk(again)
        assert desk.dispatches() == [made] and again.shown == 2
        assert made.suggestion["facts"]["people_max"] == 5
        assert "Boat 2" not in suggested(desk).values()
        desk.undo(made.number, "Ravi")
        assert desk.dispatches() == [] and [d.kind for d in desk.log] == ["approve", "undo"]
    finally:
        again.close()


def test_the_database_itself_guards_dispatches(day, desk):
    play_until(day, "D-02")
    approve(desk, home(day, "D-01"))
    copy = """
        INSERT INTO boat_decisions (kind, person, decided_for, summary, boat_id, incident_id,
                                    plan_version, suggestion)
        SELECT kind, {}, decided_for, summary, {}, incident_id, plan_version, {}
        FROM boat_decisions
    """
    for values, refusal in [
        (("' '", "'Boat 1'", "suggestion"), errors.CheckViolation),
        (("person", "'Boat 1'", "NULL"), errors.CheckViolation),
        (("person", "boat_id", "suggestion"), errors.RaiseException),
    ]:
        with pytest.raises(refusal), psycopg.connect(day.url) as db:
            db.execute(copy.format(*values))
    for change in ("UPDATE boat_decisions SET person = 'x'", "DELETE FROM boat_decisions"):
        with pytest.raises(errors.RaiseException, match="kept forever"):
            rows(day, change)


def test_an_old_plan_or_old_facts_cannot_be_approved(day, desk):
    day.next_message()
    old = desk.plan().version
    play_until(day, "D-02")
    with pytest.raises(Refused, match="changed"):
        desk.approve("Boat 2", home(day, "D-01"), old, "Asha")
    assert rows(day, "SELECT count(*) FROM boat_decisions") == [(0,)]


def test_a_merge_can_be_undone_and_put_back(day, desk):
    play_until(day, "D-10")
    together = home(day, "D-06")
    assert home(day, "D-10") == together
    split = desk.undo_merge(together, "D-10", "Asha", "Someone else")
    assert home(day, "D-10") == split.other_incident_id != together
    desk.undo(split.number, "Asha")
    assert home(day, "D-10") == home(day, "D-06") == together
    history = rows(day, "SELECT made_by, undone_by, undo_reason FROM merges ORDER BY id")
    assert history == [("rules", "Asha", "Someone else"), ("person", None, None)]


def test_an_approved_boat_follows_its_incident_into_a_merge(day, desk):
    play_until(day, "D-03")
    one, other = home(day, "D-01"), home(day, "D-03")
    boat = approve(desk, other).boat_id
    (question,) = day.questions()
    with pytest.raises(Refused, match="reason"):
        desk.answer(question["question_id"], True, "Asha", "")
    merge = desk.answer(question["question_id"], True, "Asha", "Phoned them")
    # One group with an approved boat, so no second boat is suggested for it.
    assert [(d.boat_id, d.incident_id) for d in desk.dispatches()] == [(boat, one)]
    assert one not in suggested(desk) and desk.warnings() == {}
    desk.undo(merge.number, "Asha")
    assert desk.dispatches()[0].incident_id == other and one in suggested(desk)


def test_saying_two_groups_differ_is_kept_and_closes_the_question(day, desk):
    play_until(day, "D-03")
    apart = desk.answer(day.questions()[0]["question_id"], False, "Asha", "Phoned them")
    assert day.questions() == []
    assert home(day, "D-01") != home(day, "D-03")
    with pytest.raises(Refused, match="no such decision"):
        desk.undo(apart.number, "Asha")


def test_a_decision_is_not_saved_if_the_new_plan_fails(day, desk, monkeypatch):
    play_until(day, "D-02")
    web = TestClient(create_app(desk))
    state = web.get("/api/state").json()
    s = state["plan"]["suggestions"][0]
    choice = {"boat_id": s["boat_id"], "incident_id": s["incident_id"], "by": "Asha"}
    choice["plan_version"] = state["plan"]["version"]
    with monkeypatch.context() as broken:

        def fail(*_, **__):
            raise NoPlan("Too slow")

        desk.plan()  # known already, so the approval itself is checked and made
        broken.setattr("planner.desk.make_plan", fail)
        assert web.post("/api/approve", json=choice).status_code == 503
    assert rows(day, "SELECT count(*) FROM boat_decisions") == [(0,)]
    state = web.post("/api/approve", json=choice).json()
    assert state["saved"] and state["dispatches"][0]["by"] == "Asha"


def test_starting_over_removes_only_the_demo(day, desk):
    day.next_message()
    web = TestClient(create_app(desk))
    state = web.post("/api/start-over", json={}).json()
    assert state["incidents"] == [] and state["newest_message"] is None
    assert (state["replay"]["number"], state["replay"]["count"]) == (0, 14)
    state = web.post("/api/next-message", json={}).json()
    assert state["newest_message"]["message_id"] == "D-01"


def test_the_demo_refuses_to_use_the_main_database():
    with pytest.raises(ValueError, match="main database"):
        DemoDay("postgresql://u:p@localhost/crisisfusion_demo", "redis://localhost")


def test_a_message_the_ai_got_wrong_gets_a_boat_only_after_a_person_reads_it(day, desk):
    play_until(day, "R-01")
    web = TestClient(create_app(desk))
    state = web.get("/api/state").json()
    (item,) = [i for i in state["waiting"]["items"] if i["message_id"] == "R-01"]
    assert item["reason"] == "bad_reply"
    assert not [i for i in day.incidents() if i.messages[0].message_id == "R-01"]
    facts = {"people_min": 3, "people_max": 3, "danger": 2, "has_limited_mobility": True}
    facts |= {"place_words": ["near Mankombu temple"], "needs": ["rescue"]}
    answer = {"outcome": "filled_in", "resolved_by": "Asha", "reports": [facts]}
    state = web.post(f"/api/review/{item['review_id']}", json=answer).json()
    assert state["last_change"]["cause"] == "R-01 was checked by Asha."
    assert state["waiting"]["still_reading"]["count"] == 0
    assert home(day, "R-01") in suggested(desk) and state["dispatches"] == []


def test_the_voice_note_is_read_only_after_a_person_wrote_the_words(day, desk):
    play_until(day, "V-01")
    prepared = day.messages[-1]
    web = TestClient(create_app(desk))
    state = web.get("/api/state").json()
    assert state["newest_message"]["text"] is None
    note = state["waiting"]["items"][-1]
    assert (note["message_id"], note["draft_transcript"]) == ("V-01", prepared["draft"])
    assert web.get(f"/api{note['recording']}").headers["content-type"] == "audio/ogg"
    answer = {"outcome": "heard", "resolved_by": "Asha", "text": prepared["text"]}
    state = web.post(f"/api/review/{note['review_id']}", json=answer).json()
    assert [i["message_id"] for i in state["waiting"]["items"]] == ["R-01"]
    # Another message is about people beside the same temple. A person decides if they match.
    assert home(day, "V-01") != home(day, "D-12")
    pairs = [(q["message_id"], q["other_message_id"]) for q in state["questions"]]
    assert ("V-01", "D-12") in pairs


def test_other_words_than_the_prepared_ones_come_back_to_the_person(day, desk):
    play_until(day, "V-01")
    web = TestClient(create_app(desk))
    note = web.get("/api/state").json()["waiting"]["items"][-1]
    answer = {"outcome": "heard", "resolved_by": "Asha", "text": "We are safe"}
    state = web.post(f"/api/review/{note['review_id']}", json=answer).json()
    again = state["waiting"]["items"][-1]
    assert (again["message_id"], again["text"], again["reason"]) == ("V-01", "We are safe", "declined")


def practice_file(**changes):
    """Two friends' messages, not in order: one voice note and one text without facts."""
    sound = (ROOT / "data/dev/demo_voice_note.ogg").read_bytes()
    note = {"message_id": "A-2", "source": "voice_note", "sender_id": "A", "draft": "Vote"}
    note |= {"received_at": "2027-01-02T10:04:30+05:30"}
    note |= {"recording": base64.b64encode(sound).decode()}
    text = {"message_id": "B-1", "source": "whatsapp", "sender_id": "B", "text": "Help us near Nedumudy bridge"}
    text |= {"received_at": "2027-01-02T10:00:00+05:30"}
    return {"practice": "Friends", "messages": [note, text]} | changes


@pytest.fixture
def practice(day, desk, monkeypatch):
    real = day.open_practice
    monkeypatch.setattr(day, "open_practice", lambda file: real(file, database=DATABASE))
    return TestClient(create_app(desk))


def test_a_practice_file_is_played_and_its_results_are_saved(day, practice):
    practice.post("/api/next-message", json={})
    state = practice.post("/api/practice", json=practice_file()).json()
    assert state["replay"]["practice"] == "Friends" and state["incidents"] == []
    state = practice.post("/api/next-message", json={}).json()
    assert state["newest_message"]["message_id"] == "B-1"  # the earliest comes first
    assert state["replay"]["seconds_to_next"] == 270
    state = practice.post("/api/next-message", json={}).json()
    assert state["replay"]["seconds_to_next"] is None
    # Nobody prepared facts for these, so both wait for a person.
    waiting = {i["message_id"]: i for i in state["waiting"]["items"]}
    assert waiting["B-1"]["reason"] == "declined"
    assert waiting["A-2"]["draft_transcript"] == "Vote"
    answer = {"outcome": "filled_in", "resolved_by": "Asha"}
    answer |= {"reports": [{"people_min": 2, "place_words": ["near Nedumudy bridge"]}]}
    practice.post(f"/api/review/{waiting['B-1']['review_id']}", json=answer)
    saved = practice.get("/api/results")
    assert "practice-results.json" in saved.headers["content-disposition"]
    saved = saved.json()
    assert [i["people_min"] for i in saved["incidents"]] == [2]
    assert [m["external_id"] for m in saved["tables"]["messages"]] == ["B-1", "A-2"]
    assert saved["tables"]["extractions"][0]["made_by"] == "person"


def test_opening_the_same_practice_again_continues_it(day, practice):
    practice.post("/api/practice", json=practice_file())
    practice.post("/api/next-message", json={})
    other = practice.post("/api/practice", json=practice_file(practice="Rehearsal")).json()
    assert other["replay"]["number"] == 0
    again = practice.post("/api/practice", json=practice_file()).json()
    assert again["replay"]["number"] == 1
    assert again["newest_message"]["message_id"] == "B-1"


@pytest.mark.parametrize(
    "change, words",
    [
        ({"messages": []}, "not a practice file"),
        ({"surprise": 1}, "not a practice file"),
        ({"messages": practice_file()["messages"] * 2}, "twice"),
        ({"messages": [practice_file()["messages"][0] | {"recording": "AAAA"}]}, "not a sound file"),
    ],
)
def test_a_wrong_file_changes_nothing(day, practice, change, words):
    practice.post("/api/next-message", json={})
    refused = practice.post("/api/practice", json=practice_file(**change))
    assert refused.status_code == 409 and words in refused.json()["detail"]
    state = practice.get("/api/state").json()
    assert state["replay"]["practice"] is None and state["replay"]["number"] == 1
