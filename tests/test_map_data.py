import io
import json
import urllib.error

import pytest
from psycopg import errors

from workers import map_data
from workers.map_data import DownloadFailed, load_map, names_of, read_places, save_map


def item(id=1, kind="node", **tags):
    place = {"type": kind, "id": id, "tags": {k.replace("__", ":"): v for k, v in tags.items()}}
    point = {"lat": 9.44, "lon": 76.4}
    return place | (point if kind == "node" else {"center": point})


def reply(*items, **extra):
    return {"osm3s": {"timestamp_osm_base": "2026-12-30T10:00:00Z"}, "elements": list(items)} | extra


@pytest.fixture
def any_size(monkeypatch):
    monkeypatch.setattr(map_data, "FEWEST_PLACES", 1)


@pytest.mark.parametrize(
    "tags, expected",
    [
        ({"name": "Thakazhi", "place": "village"}, "village"),
        ({"name": "Alappuzha", "place": "district"}, None),
        ({"name": "St George", "amenity": "place_of_worship", "religion": "christian"}, "church"),
        ({"name": "Kavu", "amenity": "place_of_worship"}, "worship"),
        ({"name": "Devi Temple", "building": "yes"}, "temple"),
        ({"name": "St. George Church, Edathua", "building": "yes"}, "church"),
        ({"name": "St. Michael's church Neendoor", "building": "yes"}, "church"),
        ({"name": "Marthoma Church Auditorium", "building": "yes"}, None),
        ({"name": "Alankar Driving school", "building": "yes"}, None),
        ({"name": "Galaxy Super Market", "building": "yes"}, None),
        ({"name": "Primary Health Centre Muttar", "building": "yes"}, "hospital"),
        ({"name": "Temple Road Stores", "building": "yes"}, None),
        ({"name": "Reach Supermarket", "building": "yes"}, None),
        ({"name": "Fish Market", "building": "yes", "shop": "seafood"}, None),
        ({"name": "Muhamma Boat Jetty", "amenity": "ferry_terminal"}, "jetty"),
        ({"name": "Main Road", "bridge": "yes"}, None),
        ({"name": "Main Road", "bridge": "yes", "bridge:name": "Moncompu"}, "bridge"),
        ({"name": "പുളിങ്കുന്ന് പാലം", "bridge": "yes"}, "bridge"),
        ({"name": "Thanneermukkom Bund", "waterway": "dam"}, "dam"),
        ({"name": "Cherthala Karthyayani Temple", "landuse": "religious"}, "temple"),
        ({"name": "Parish hall", "landuse": "religious"}, None),
        ({"name": "City Bank", "amenity": "bank"}, None),
    ],
)
def test_the_type_comes_from_the_map_or_the_name(tags, expected):
    places = read_places(reply(item() | {"tags": tags}))
    assert [place["type"] for place in places] == ([expected] if expected else [])


def test_every_language_is_kept_but_notes_about_names_are_not():
    tags = {"name": "Thakazhi", "name:ml": "തകഴി", "alt_name": " Thakazhy ", "name:etymology": "x"}
    assert names_of(tags) == {"name": "Thakazhi", "name:ml": "തകഴി", "alt_name": "Thakazhy"}


def test_a_bridge_uses_its_own_name_and_not_its_road_name():
    tags = {"name": "SH11", "bridge:name": "Nedumudy Bridge", "bridge:name:ml": "നെടുമുടി പാലം"}
    assert names_of(tags) == {"name": "Nedumudy Bridge", "name:ml": "നെടുമുടി പാലം"}


def test_a_repeated_or_unnamed_place_is_not_listed_twice():
    school = item(7, "way", name="LP School", amenity="school")
    places = read_places(reply(school, school, item(8, amenity="school")))
    assert [(place["osm_id"], place["lat"]) for place in places] == [("way/7", 9.44)]


def test_a_bad_download_leaves_the_old_file_alone(tmp_path):
    path = tmp_path / "map.json"
    path.write_text("old map")
    with pytest.raises(DownloadFailed, match="Only 1 places"):
        save_map(reply(item(name="Thakazhi", place="village")), path)
    assert path.read_text() == "old map"


def answers(body):
    return lambda request, timeout: io.BytesIO(json.dumps(body).encode())


def test_a_half_finished_answer_is_refused():
    body = reply(remark="runtime error: Query timed out")
    with pytest.raises(DownloadFailed, match="incomplete"):
        map_data.ask_server(answers(body))
    assert map_data.ask_server(answers(reply()))["elements"] == []


@pytest.mark.parametrize(
    "error, message",
    [
        (urllib.error.HTTPError("", 429, "", {}, None), "busy"),
        (urllib.error.HTTPError("", 406, "", {}, None), "code 406"),
        (urllib.error.URLError("no internet"), "no internet"),
    ],
)
def test_a_failed_download_says_what_happened(error, message):
    def fail(request, timeout):
        raise error

    with pytest.raises(DownloadFailed, match=message):
        map_data.ask_server(fail)


def test_loading_twice_updates_places_without_repeating_them(db, tmp_path, any_size):
    path = tmp_path / "map.json"
    first = item(1, name="Thakazhi", place="village")
    save_map(reply(first, item(2, name="Muttar", place="village")), path)
    load_map(db, path)
    id_before = db.execute("SELECT id FROM places WHERE osm_id = 'node/1'").fetchone()

    newer = reply(item(1, name="Thakazhi", name__ml="തകഴി", place="village"))
    newer["osm3s"]["timestamp_osm_base"] = "2027-01-15T10:00:00Z"
    save_map(newer, path)
    load_map(db, path)

    rows = db.execute(
        "SELECT osm_id, names->>'name:ml', map_date::text, ST_Y(point::geometry), ST_X(point::geometry)"
        " FROM places ORDER BY osm_id"
    ).fetchall()
    assert rows == [
        ("node/1", "തകഴി", "2027-01-15", 9.44, 76.4),
        ("node/2", None, "2026-12-30", 9.44, 76.4),
    ]
    assert db.execute("SELECT id FROM places WHERE osm_id = 'node/1'").fetchone() == id_before


def test_an_older_map_cannot_replace_a_newer_one(db, tmp_path, any_size):
    path = tmp_path / "map.json"
    save_map(reply(item(name="Thakazhi", place="village")), path)
    db.execute(
        "INSERT INTO places (osm_id, type, names, point, map_date)"
        """ VALUES ('node/9', 'village', '{"name": "x"}', 'POINT(76.4 9.4)', '2027-02-01')"""
    )
    with pytest.raises(ValueError, match="newer map"):
        load_map(db, path)


def test_the_database_refuses_a_place_without_a_name(db):
    with pytest.raises(errors.CheckViolation):
        db.execute(
            "INSERT INTO places (osm_id, type, names, point, map_date)"
            " VALUES ('node/9', 'village', '{}', 'POINT(76.4 9.4)', '2027-02-01')"
        )
