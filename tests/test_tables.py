import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from psycopg.types.json import Jsonb

from conftest import ROOT


def insert(db, table, **values):
    columns = ", ".join(values)
    slots = ", ".join(["%s"] * len(values))
    key = "message_id" if table == "extraction_jobs" else "id"
    query = f"INSERT INTO {table} ({columns}) VALUES ({slots}) RETURNING {key}"
    return db.execute(query, list(values.values())).fetchone()[0]


def add_message(db, **changes):
    values = {
        "source": "sms",
        "external_id": "M-0001",
        "body": "Stuck near the old temple",
        "received_at": "2026-08-14T09:10:00+05:30",
    }
    return insert(db, "messages", **(values | changes))


def add_extraction(db, message_id, **changes):
    values = {
        "message_id": message_id,
        "made_by": "model",
        "model": "claude-haiku-5-5",
        "prompt_version": "1",
        "format_version": "1",
    }
    return insert(db, "extractions", **(values | changes))


def add_report(db, extraction_id, **changes):
    values = {
        "extraction_id": extraction_id,
        "position": 1,
        "place_words": [],
        "needs": [],
        "danger_and_time_words": [],
        "evidence": Jsonb([]),
    }
    return insert(db, "extracted_reports", **(values | changes))


def add_attempt(db, message_id, **changes):
    values = {
        "message_id": message_id,
        "model": "claude-haiku-5-5",
        "prompt_version": "1",
        "format_version": "1",
        "outcome": "ok",
    }
    return insert(db, "extraction_attempts", **(values | changes))


# Kept forever


@pytest.mark.parametrize(
    "table", ["messages", "extraction_attempts", "extractions", "extracted_reports"]
)
@pytest.mark.parametrize(
    "change", ["UPDATE {} SET id = DEFAULT", "DELETE FROM {}", "TRUNCATE {} CASCADE"]
)
def test_kept_rows_cannot_be_changed_or_deleted(db, table, change):
    message = add_message(db)
    add_attempt(db, message)
    add_report(db, add_extraction(db, message))
    with pytest.raises(errors.RaiseException, match="kept forever"):
        db.execute(change.format(table))


def test_original_text_cannot_be_edited(db):
    add_message(db)
    with pytest.raises(errors.RaiseException, match="kept forever"):
        db.execute("UPDATE messages SET body = 'changed'")


def test_undoing_the_first_change_is_refused(database_url):
    config = Config(ROOT / "alembic.ini")
    config.attributes["database_url"] = database_url
    with pytest.raises(RuntimeError, match="delete the original messages"):
        command.downgrade(config, "base")
    with psycopg.connect(database_url) as db:
        assert db.execute("SELECT count(*) FROM messages").fetchone() == (0,)


# Messages


@pytest.mark.parametrize(
    "body",
    [
        "  two spaces, a new line\nand a tab\t ",
        "പുത്തൻകടവ് ഫെറിക്കടുത്തുള്ള നീല വീട്ടിൽ",
        "x" * 4000,
    ],
)
def test_text_is_stored_exactly(db, body):
    message = add_message(db, body=body)
    row = db.execute("SELECT body FROM messages WHERE id = %s", [message]).fetchone()
    assert row == (body,)


@pytest.mark.parametrize(
    "changes",
    [
        {"body": ""},
        {"body": " \n "},
        {"body": "x" * 4001},
        {"body": None},
        {"external_id": " "},
        {"source": "fax"},
        {"language": "fr"},
    ],
)
def test_bad_messages_are_refused(db, changes):
    with pytest.raises(errors.CheckViolation):
        add_message(db, **changes)


@pytest.mark.parametrize("language", ["en", "ml", "ml-Latn", "hi", "mixed", None])
def test_known_languages_are_accepted(db, language):
    add_message(db, language=language)


def test_same_id_from_same_source_is_refused(db):
    add_message(db)
    with pytest.raises(errors.UniqueViolation):
        add_message(db, body="Different text")


def test_same_text_from_two_people_is_kept_twice(db):
    assert add_message(db) != add_message(db, external_id="M-0002")


def test_voice_message_needs_no_text(db):
    add_message(db, source="voice_note", body=None, audio_path="audio/1.ogg")


# Jobs


def test_new_job_is_waiting(db):
    insert(db, "extraction_jobs", message_id=add_message(db))
    row = db.execute("SELECT status, tries FROM extraction_jobs").fetchone()
    assert row == ("waiting", 0)


# Extractions


def test_same_model_result_cannot_be_saved_twice(db):
    message = add_message(db)
    add_extraction(db, message)
    with pytest.raises(errors.UniqueViolation):
        add_extraction(db, message)


def test_new_prompt_or_person_adds_a_version(db):
    message = add_message(db)
    add_extraction(db, message)
    add_extraction(db, message, prompt_version="2")
    for _ in range(2):
        add_extraction(db, message, made_by="person", model=None, prompt_version=None)
    assert db.execute("SELECT count(*) FROM extractions").fetchone() == (4,)


def test_model_result_must_name_its_model(db):
    with pytest.raises(errors.CheckViolation):
        add_extraction(db, add_message(db), model=None)


def test_unstated_facts_stay_empty(db):
    add_report(db, add_extraction(db, add_message(db)))
    row = db.execute(
        "SELECT people_min, people_max, has_children, has_elderly,"
        " has_limited_mobility, danger FROM extracted_reports"
    ).fetchone()
    assert row == (None,) * 6


def test_one_message_can_describe_two_families(db):
    extraction = add_extraction(db, add_message(db))
    add_report(db, extraction, people_min=3, people_max=4, needs=["rescue"])
    add_report(db, extraction, position=2, people_min=5, people_max=5)
    with pytest.raises(errors.UniqueViolation):
        add_report(db, extraction, position=2)


@pytest.mark.parametrize(
    "changes",
    [
        {"people_min": -1},
        {"people_min": 5, "people_max": 4},
        {"danger": 4},
        {"needs": ["helicopter"]},
        {"needs": ["rescue", None]},
        {"place_words": [None]},
        {"evidence": Jsonb({"part": "danger"})},
    ],
)
def test_impossible_facts_are_refused(db, changes):
    extraction = add_extraction(db, add_message(db))
    with pytest.raises(errors.CheckViolation):
        add_report(db, extraction, **changes)


# Attempts and review


def test_failed_attempt_must_say_why(db):
    message = add_message(db)
    add_attempt(db, message, outcome="declined", error="Claude declined")
    with pytest.raises(errors.CheckViolation):
        add_attempt(db, message, outcome="declined")


def test_message_has_one_open_review_at_a_time(db):
    message = add_message(db)
    insert(db, "review_items", message_id=message, reason="bad_reply")
    db.execute(
        "UPDATE review_items SET outcome = 'try_again',"
        " resolved_by = 'niranjan', resolved_at = now()"
    )
    insert(db, "review_items", message_id=message, reason="bad_reply")
    with pytest.raises(errors.UniqueViolation):
        insert(db, "review_items", message_id=message, reason="declined")


def test_review_decision_must_say_who_and_when(db):
    insert(db, "review_items", message_id=add_message(db), reason="bad_reply")
    with pytest.raises(errors.CheckViolation):
        db.execute("UPDATE review_items SET outcome = 'filled_in'")
