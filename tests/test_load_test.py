"""Checks the load test itself: would it notice a lost or doubled message?"""

import pytest

from common.reply_format import read_reply
from eval.load_test import MockClaude, find_problems, kind_of, people_in, text_of

MESSAGES = 6  # numbers 1 to 4 go wrong on purpose, see kind_of


@pytest.fixture
def filled(live_db, make_worker, tmp_path):
    """A database in which the real worker has handled every message."""
    for number in range(MESSAGES):
        add(live_db, number)
    worker = make_worker(asker=MockClaude(0, tmp_path))
    while live_db.execute(
        "SELECT 1 FROM extraction_jobs WHERE status = 'waiting' LIMIT 1"
    ).fetchone():
        live_db.execute("UPDATE extraction_jobs SET next_try_at = now() WHERE status = 'waiting'")
        worker.run_once(wait_ms=10)
    return live_db


def add(db, number, text=None, external_id=None):
    id = db.execute(
        "INSERT INTO messages (source, external_id, body, received_at)"
        " VALUES (%s, %s, %s, now()) RETURNING id",
        ["web_form" if external_id else "sms", external_id or f"L-{number}",
         text or text_of(number)],
    ).fetchone()[0]  # fmt: skip
    db.execute("INSERT INTO extraction_jobs (message_id) VALUES (%s)", [id])
    return id


def test_nothing_is_reported_when_all_is_well(filled):
    assert find_problems(filled, MESSAGES) == []


def test_a_lost_message_is_noticed(filled):
    assert "1 messages were lost, such as L-6" in find_problems(filled, MESSAGES + 1)


def test_a_message_saved_twice_is_noticed(filled):
    add(filled, 0, external_id="L-0")
    assert "1 messages were saved twice" in find_problems(filled, MESSAGES)


def test_facts_counted_twice_are_noticed(filled):
    filled.execute(
        "INSERT INTO extractions (message_id, made_by, model, prompt_version, format_version)"
        " SELECT message_id, 'model', 'another', '1', '1' FROM extractions LIMIT 1"
    )
    problems = find_problems(filled, MESSAGES)
    assert "sets of facts: expected 4, found 5" in problems
    assert any("have the wrong result" in problem for problem in problems)


def test_an_unfinished_message_is_noticed(filled):
    filled.execute(
        "UPDATE extraction_jobs SET status = 'waiting' WHERE message_id ="
        " (SELECT id FROM messages WHERE external_id = 'L-0')"
    )
    assert "messages not finished: expected 0, found 1" in find_problems(filled, MESSAGES)


def test_changed_text_is_noticed(filled):
    add(filled, 6, text="Something else")
    assert "1 messages do not have the text that was sent" in find_problems(filled, 7)


def test_mock_answers_pass_the_real_checks(tmp_path):
    mock = MockClaude(0, tmp_path)
    assert kind_of(105) == "ordinary"
    [report] = read_reply(mock.ask(text_of(105)).raw_reply, text_of(105)).reports
    assert report.people_min == people_in(105)


def test_mock_is_busy_once_even_with_another_worker(tmp_path):
    kinds = [MockClaude(0, tmp_path).ask(text_of(4)).kind for _ in range(2)]
    assert kinds == ["temporary_error", "replied"]
