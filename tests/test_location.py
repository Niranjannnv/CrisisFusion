"""Checks that places are saved for each report, once, and never changed."""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ROOT, add_message, add_report
from fastapi.testclient import TestClient
from psycopg import OperationalError, errors
from psycopg_pool import ConnectionPool

from api.main import create_app
from workers import location
from workers.answers import SavedReplies
from workers.location import LocationWorker
from workers.map_data import MAP_FILE, load_map

BRIDGE = ["Nedumudy palathinte aduthulla veedu"]


@pytest.fixture
def worker(fresh_database_url):
    with ConnectionPool(fresh_database_url, min_size=1, open=True) as pool:
        yield LocationWorker(pool)


@pytest.fixture
def map_db(live_db):
    """The real map file, so these tests cover the whole path."""
    with live_db.transaction():
        load_map(live_db, MAP_FILE)
    return live_db


def results(db):
    return db.execute(
        "SELECT report_id, rules_version, note FROM location_results ORDER BY id"
    ).fetchall()


def candidates(db):
    return db.execute(
        "SELECT rank, name, confidence FROM location_candidates ORDER BY result_id, rank"
    ).fetchall()


def test_places_are_saved_once(map_db, worker):
    report = add_report(map_db, BRIDGE)
    assert worker.run_once() == "located"
    assert results(map_db) == [(report, "1", None)]
    assert candidates(map_db)[0] == (1, "Nedumudy Bridge", "high")
    assert len(candidates(map_db)) <= 3
    assert worker.run_once() is None


def test_no_place_is_saved_with_the_reason(map_db, worker):
    add_report(map_db, ["near the bridge"], 1)
    add_report(map_db, [], 2)
    add_report(map_db, ["Kottayam church"], 3)
    assert [worker.run_once() for _ in range(3)] == ["located"] * 3
    notes = [note for _, _, note in results(map_db)]
    assert notes == ["no named place", "no named place", "outside the district"]
    assert candidates(map_db) == []


def test_nothing_is_saved_without_a_map(live_db, worker):
    add_report(live_db, BRIDGE)
    assert worker.run_once() == "no map"
    assert results(live_db) == []
    load_map(live_db, MAP_FILE)
    assert worker.run_once() == "located"


def test_a_stop_halfway_saves_nothing_and_a_new_worker_carries_on(map_db, worker, monkeypatch):
    add_report(map_db, BRIDGE)

    def stop(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(location.log, "info", stop)  # after the inserts, before the save
        with pytest.raises(KeyboardInterrupt):
            worker.run_once()
    assert results(map_db) == [] and candidates(map_db) == []
    assert LocationWorker(worker.pool).run_once() == "located"
    assert len(results(map_db)) == 1


def test_one_bad_report_does_not_stop_the_others(map_db, worker, monkeypatch):
    add_report(map_db, ["bad"], 1)
    good = add_report(map_db, BRIDGE, 2)
    real = location.match

    def sometimes(db, words):
        if words == ["bad"]:
            raise ValueError("a bug in the rules")
        return real(db, words)

    monkeypatch.setattr(location, "match", sometimes)
    assert [worker.run_once() for _ in range(3)] == ["failed", "located", None]
    assert [row[0] for row in results(map_db)] == [good]


def test_a_lost_database_is_not_blamed_on_the_report(map_db, worker, monkeypatch):
    add_report(map_db, BRIDGE)

    def lost(*args):
        raise OperationalError("connection lost")

    with monkeypatch.context() as patch:
        patch.setattr(location, "match", lost)
        with pytest.raises(OperationalError):
            worker.run_once()
    assert worker.run_once() == "located"


def test_two_workers_save_one_result(map_db, worker):
    for number in range(6):
        add_report(map_db, BRIDGE, number)

    def work(_):
        mine = LocationWorker(worker.pool)
        while mine.run_once():
            pass

    with ThreadPoolExecutor(2) as threads:
        list(threads.map(work, range(2)))
    assert len({row[0] for row in results(map_db)}) == len(results(map_db)) == 6


def test_new_rules_or_a_new_map_add_a_result_and_keep_the_old_one(map_db, worker, monkeypatch):
    add_report(map_db, BRIDGE)
    worker.run_once()
    monkeypatch.setattr(location, "RULES_VERSION", "2")
    assert [worker.run_once(), worker.run_once()] == ["located", None]
    map_db.execute("UPDATE places SET map_date = map_date + 1")
    assert [worker.run_once(), worker.run_once()] == ["located", None]
    assert [version for _, version, _ in results(map_db)] == ["1", "2", "2"]


@pytest.mark.parametrize("table", ["location_results", "location_candidates"])
@pytest.mark.parametrize(
    "change", ["UPDATE {} SET {} = {}", "DELETE FROM {}", "TRUNCATE {} CASCADE"]
)
def test_saved_places_cannot_be_changed(map_db, worker, table, change):
    add_report(map_db, BRIDGE)
    worker.run_once()
    column = "note" if table == "location_results" else "name"
    with pytest.raises(errors.RaiseException, match="kept forever"):
        map_db.execute(change.format(table, column, column))


def test_the_whole_path_from_message_to_map(map_db, fresh_database_url, make_worker, worker):
    asker = SavedReplies(ROOT / "data/dev/saved_replies.json")
    texts = [
        item["text"]
        for item in json.loads((ROOT / "data/dev/saved_replies.json").read_text("utf-8"))
    ]
    ids = [add_message(map_db, text, number) for number, text in enumerate(texts[3:6])]
    with TestClient(create_app(fresh_database_url, os.environ["REDIS_URL"], "test-unused")) as api:
        extractor = make_worker(asker=asker)
        assert [extractor.run_once() for _ in ids] == ["extracted"] * 3

        def show(id):
            return api.get(f"/messages/{id}").json()["extraction"]["reports"][0]["location"]

        assert show(ids[0]) is None  # not looked up yet
        while worker.run_once():
            pass
        bridge, church, market = [show(id) for id in ids]
    assert bridge["candidates"][0]["name"] == "Nedumudy Bridge"
    assert bridge["candidates"][0]["circle_metres"] == 150
    assert "St. George" in church["candidates"][0]["name"]
    assert church["candidates"][0]["confidence"] == "medium"
    assert (market["candidates"][0]["type"], market["candidates"][0]["confidence"]) == (
        "village",
        "low",
    )
