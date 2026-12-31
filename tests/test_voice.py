"""Voice notes, from the recording to the facts. The speech model is replaced here."""

import io
import math
import os
import struct
import wave

import pytest
from fastapi.testclient import TestClient
from psycopg import errors
from psycopg_pool import ConnectionPool
from test_worker import TEXT, count

from api.main import create_app
from common import recordings
from planner.desk import Desk
from planner.sample import simulated_boats
from planner.saved import DatabaseDay
from planner.server import create_app as create_dashboard
from workers.answers import Answer
from workers.transcription import LONGEST, CannotHear, Heard, TranscriptionWorker, read_sound

ME = {"resolved_by": "niranjan"}
DRAFT = "നെടുമുടി പാലത്തിന്റെ അടുത്ത് അഞ്ചുപേർ കുടിനി"


def tone(seconds=1, pitch=440):
    """A real WAV file with a plain tone in it."""
    levels = (int(9000 * math.sin(i * pitch / 1273)) for i in range(int(8000 * seconds)))
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(b"".join(struct.pack("<h", level) for level in levels))
    return file.getvalue()


SOUND = tone()


class Listener:
    """Gives the listed drafts in order, and remembers the recordings."""

    model = "test-listener"

    def __init__(self, *drafts):
        self.drafts, self.heard = list(drafts), []

    def hear(self, sound):
        self.heard.append(sound)
        draft = self.drafts.pop(0)
        if isinstance(draft, BaseException):
            raise draft
        return draft


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("RECORDINGS_FOLDER", str(tmp_path / "recordings"))
    return tmp_path / "recordings"


@pytest.fixture
def worker(make_worker):
    return make_worker()


@pytest.fixture
def api(fresh_database_url, worker):
    app = create_app(fresh_database_url, os.environ["REDIS_URL"], worker.stream)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def listen(fresh_database_url):
    """Runs the voice worker once with these drafts."""
    with ConnectionPool(fresh_database_url, min_size=1, open=True) as pool:

        def run(*drafts):
            listener = Listener(*drafts)
            return TranscriptionWorker(pool, listener).run_once(), listener

        yield run


def send(api, sound=SOUND, **changes):
    form = {"message_id": "V-1", "received_at": "2026-08-14T09:10:00+05:30"} | changes
    return api.post("/voice-notes", data=form, files={"recording": ("note.wav", sound)})


def resolve(api, **decision):
    (item,) = api.get("/review").json()
    return api.post(f"/review/{item['review_id']}/resolve", json=ME | decision)


# Saving


def test_recording_is_kept_exactly_and_waits_for_the_voice_worker(api, live_db, folder):
    reply = send(api, sender_id="S-1")
    assert reply.status_code == 202
    id = reply.json()["id"]
    message = api.get(f"/messages/{id}").json()
    assert (message["status"], message["text"], message["language"]) == ("transcribing", None, None)
    assert message["has_recording"] and message["transcripts"] is None
    played = api.get(f"/messages/{id}/recording")
    assert (played.content, played.headers["content-type"]) == (SOUND, "audio/wav")
    # Nothing without words may reach Claude.
    assert count(live_db, "extraction_jobs") == 0
    assert api.get("/status").json()["transcribing"] == 1
    assert len(list(folder.iterdir())) == 1


def test_repeat_returns_the_first_copy_and_a_different_recording_is_refused(api, live_db):
    first = send(api)
    again = send(api)
    assert (again.status_code, again.json()) == (200, first.json())
    assert send(api, tone(pitch=300)).status_code == 409
    assert api.get(f"/messages/{first.json()['id']}/recording").content == SOUND
    assert (count(live_db, "messages"), count(live_db, "transcription_jobs")) == (1, 1)


def test_typed_text_cannot_take_a_voice_notes_id(api):
    send(api)
    typed = {"message_id": "V-1", "source": "voice_note", "text": "Boat venam"}
    reply = api.post("/messages", json=typed | {"received_at": "2026-08-14T09:10:00Z"})
    assert reply.status_code == 409


@pytest.mark.parametrize(
    ("sound", "changes", "code"),
    [
        (b"MZ this is a program", {}, 415),
        (b"", {}, 415),
        (b"OggS" + bytes(recordings.LARGEST), {}, 413),
        (SOUND, {"message_id": " "}, 422),
        (SOUND, {"received_at": "2026-08-14T09:10:00"}, 422),
    ],
)
def test_bad_voice_notes_are_refused_and_not_saved(api, live_db, folder, sound, changes, code):
    assert send(api, sound, **changes).status_code == code
    assert count(live_db, "messages") == 0
    assert not folder.exists()


def test_a_changed_file_is_noticed(api, listen, folder):
    id = send(api).json()["id"]
    (file,) = folder.iterdir()
    file.write_bytes(tone(pitch=300))
    assert api.get(f"/messages/{id}/recording").status_code == 500
    result, listener = listen(Heard("never used"))
    assert (result, listener.heard) == ("no_draft", [])
    assert "damaged" in api.get("/review").json()[0]["details"]


# From the draft to the facts


def test_facts_come_from_the_persons_words_not_the_draft(api, live_db, listen, worker):
    id = send(api).json()["id"]
    result, listener = listen(Heard(DRAFT, "unsure"))
    assert (result, listener.heard) == ("drafted", [SOUND])

    (item,) = api.get("/review").json()
    assert (item["reason"], item["details"], item["text"]) == ("check_transcript", "unsure", None)
    assert item["draft_transcript"] == DRAFT
    assert api.get(item["recording"]).content == SOUND
    assert api.get(f"/messages/{id}").json()["status"] == "in_review"
    assert count(live_db, "extraction_jobs") == 0

    assert resolve(api, outcome="heard", text=TEXT).json() == {"id": id, "status": "waiting"}
    worker.asker.answers = [Answer("declined")]
    assert worker.run_once() == "in_review"
    assert worker.asker.asked == [(TEXT, None)]

    message = api.get(f"/messages/{id}").json()
    assert message["text"] == TEXT
    assert [(t["made_by"], t["person"], t["text"]) for t in message["transcripts"]] == [
        ("model", None, DRAFT),
        ("person", "niranjan", TEXT),
    ]
    # The original is still a recording with no text of its own.
    assert live_db.execute("SELECT body FROM messages").fetchone() == (None,)

    # The words are settled now, so review works as for a typed message.
    assert resolve(api, outcome="heard", text="Other words").status_code == 409
    facts = {"place_words": [TEXT.split()[0]], "danger": 2}
    assert resolve(api, outcome="filled_in", reports=[facts]).json()["status"] == "extracted"


def test_facts_cannot_be_filled_in_before_the_words(api, listen):
    send(api)
    listen(Heard(DRAFT))
    assert resolve(api, outcome="filled_in", reports=[{"danger": 3}]).status_code == 409
    assert len(api.get("/review").json()) == 1


def test_a_recording_with_nothing_to_report_can_be_closed(api, listen):
    id = send(api).json()["id"]
    listen(CannotHear("no sound"))
    done = resolve(api, outcome="nothing_to_extract", note="Only wind")
    assert done.json() == {"id": id, "status": "extracted"}
    status = api.get("/status").json()
    assert (status["extracted"], status["in_review"], status["transcribing"]) == (1, 0, 0)


def test_a_person_can_ask_for_another_draft(api, listen):
    send(api)
    listen(Heard(DRAFT))
    assert resolve(api, outcome="try_again").json()["status"] == "transcribing"
    assert listen(Heard("better"))[0] == "drafted"
    assert api.get("/review").json()[0]["draft_transcript"] == "better"


# When the voice worker has trouble


def make_due(live_db):
    live_db.execute("UPDATE transcription_jobs SET next_try_at = now()")


def test_no_words_goes_to_a_person(api, listen):
    send(api)
    assert listen(Heard(""))[0] == "no_draft"
    (item,) = api.get("/review").json()
    assert (item["reason"], item["draft_transcript"]) == ("no_transcript", None)


def test_errors_are_retried_and_then_a_person_is_asked(api, live_db, listen):
    send(api)
    for expected in ("retry_later", "retry_later", "no_draft"):
        assert listen(MemoryError())[0] == expected
        assert listen()[0] is None  # not due yet, or finished
        make_due(live_db)
    assert api.get("/review").json()[0]["reason"] == "no_transcript"


def test_a_stopped_workers_recording_is_taken_over_once(api, live_db, fresh_database_url):
    send(api)
    with ConnectionPool(fresh_database_url, min_size=1, open=True) as pool:

        class Slow(Listener):
            def hear(self, sound):
                make_due(live_db)  # it took too long, so another worker takes the job
                assert TranscriptionWorker(pool, Listener(Heard("second"))).run_once() == "drafted"
                return Heard("first, too late")

        assert TranscriptionWorker(pool, Slow()).run_once() == "taken_over"
    assert live_db.execute("SELECT text FROM transcripts").fetchall() == [("second",)]
    assert len(api.get("/review").json()) == 1


def test_stopping_the_worker_by_hand_loses_nothing(api, listen):
    send(api)
    with pytest.raises(KeyboardInterrupt):
        listen(KeyboardInterrupt())
    assert listen(Heard(DRAFT))[0] == "drafted"


# Kept forever


@pytest.mark.parametrize("change", ["UPDATE transcripts SET text = 'x'", "DELETE FROM transcripts"])
def test_transcripts_cannot_be_changed(api, live_db, listen, change):
    send(api)
    listen(Heard(DRAFT))
    with pytest.raises(errors.RaiseException, match="kept forever"):
        live_db.execute(change)


# Opening real sound files. These need requirements-voice.txt, but not the model.


def test_sound_is_read_as_one_channel_at_the_models_rate():
    pytest.importorskip("av")
    sound = read_sound(tone(seconds=2))
    assert abs(len(sound) - 32_000) < 200
    assert 0.2 < abs(sound).max() < 0.4


def test_sound_that_cannot_be_used_is_refused():
    pytest.importorskip("av")
    with pytest.raises(CannotHear, match="could not be opened"):
        read_sound(b"OggS and then nonsense")
    with pytest.raises(CannotHear, match="longer than"):
        read_sound(tone(seconds=LONGEST + 2))


def test_the_dashboard_shows_and_plays_a_waiting_voice_note(api, fresh_database_url, listen):
    id = send(api).json()["id"]
    with ConnectionPool(fresh_database_url, min_size=1, open=True) as pool:
        day = DatabaseDay(pool)
        web = TestClient(create_dashboard(Desk(day, *simulated_boats(), records=day)))
        waiting = web.get("/api/state").json()["waiting"]
        assert (waiting["count"], waiting["still_reading"]["count"]) == (0, 1)
        listen(Heard(DRAFT))
        waiting = web.get("/api/state").json()["waiting"]
        assert (waiting["count"], waiting["still_reading"]["count"]) == (1, 0)
        assert waiting["items"][0]["draft_transcript"] == DRAFT
        played = web.get(f"/api/messages/{id}/recording")
        assert (played.content, played.headers["content-type"]) == (SOUND, "audio/wav")
        assert web.get("/api/messages/999/recording").status_code == 404


def test_a_voice_note_can_be_answered_on_the_dashboard(
    api, live_db, fresh_database_url, listen, worker
):
    id = send(api).json()["id"]
    listen(Heard(DRAFT))
    with ConnectionPool(fresh_database_url, min_size=1, open=True) as pool:
        day = DatabaseDay(pool)
        web = TestClient(create_dashboard(Desk(day, *simulated_boats(), records=day)))

        def answer(**decision):
            (item,) = web.get("/api/state").json()["waiting"]["items"]
            return web.post(f"/api/review/{item['review_id']}", json=ME | decision)

        nameless = answer(outcome="heard", text=TEXT, resolved_by=" ")
        assert (nameless.status_code, count(live_db, "extraction_jobs")) == (422, 0)
        state = answer(outcome="heard", text=TEXT).json()
        assert state["last_change"]["cause"] == "V-1 was checked by niranjan."
        assert (state["waiting"]["count"], state["waiting"]["still_reading"]["count"]) == (0, 1)

        # The worker finds the words by itself, without being told by the dashboard.
        worker.asker.answers = [Answer("declined")]
        assert worker.run_once() == "in_review"
        assert worker.asker.asked == [(TEXT, None)]
        guessed = answer(outcome="filled_in", reports=[{"place_words": ["not in the text"]}])
        assert guessed.status_code == 409 and "place words are not" in guessed.json()["detail"]
        assert count(live_db, "extractions") == 0
        state = answer(outcome="filled_in", reports=[{"danger": 3}]).json()
        assert state["waiting"]["count"] == 0 and state["dispatches"] == []
    message = api.get(f"/messages/{id}").json()
    assert (message["status"], message["extraction"]["made_by"]) == ("extracted", "person")
