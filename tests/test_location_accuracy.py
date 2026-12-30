"""Checks the scoring with invented places. These are not real results."""

import json

import pytest

from eval import location_accuracy
from eval.location_accuracy import NotReady, grade, read_truths, score, write_report
from workers.matcher import Candidate, Match


def place(osm_id="way/1", type="bridge", lat=9.40, confidence="high"):
    return Candidate(1, osm_id, "Invented place", type, lat, 76.40, 150, confidence, "why")


def truth(kind="landmark", number=1, **changes):
    values = {
        "message_id": f"T-{number}",
        "report": 1,
        "kind": kind,
        "name": "Invented Bridge",
        "osm_id": "way/1",
        "lat": 9.40,
        "lon": 76.40,
        "village_osm_id": "node/9",
        "checked_by": "tester",
    }
    return values | changes


def row(number=1, words=("near Invented Bridge",), language="en"):
    return {
        "message_id": f"T-{number}",
        "language": language,
        "reports": [{"place_words": list(words)}],
    }


VILLAGE = place("node/9", "village")
FAR = place("way/2", lat=9.50)


@pytest.mark.parametrize(
    "kind, candidates, expected",
    [
        ("landmark", [place()], "first"),
        ("landmark", [place(lat=9.4027)], "first"),  # 299 metres
        ("landmark", [place(lat=9.4028)], "missed"),  # 310 metres
        ("landmark", [FAR, VILLAGE, place()], "top three"),
        ("landmark", [FAR, VILLAGE], "village only"),
        ("landmark", [place("node/8", "village")], "missed"),  # a village is not a landmark
        ("landmark", [], "missed"),
        ("village", [VILLAGE], "first"),
        ("village", [place()], "missed"),
        ("missing", [place()], "missed"),
        ("missing", [VILLAGE], "village only"),
        ("none", [], "left empty"),
        ("none", [VILLAGE], "invented"),
    ],
)
def test_grades(kind, candidates, expected):
    assert grade(truth(kind), candidates) == expected


def saved(tmp_path, *truths):
    file = tmp_path / "true_places.jsonl"
    file.write_text("".join(json.dumps(t) + "\n" for t in truths), encoding="utf-8")
    return file


@pytest.mark.parametrize(
    "truths, problem",
    [
        ([truth(checked_by=None)], "not checked by a person"),
        ([], "has no true place"),
        ([truth(), truth()], "twice"),
        ([truth("maybe")], "unknown kind"),
        ([truth(lat=None)], "no position"),
        ([truth("village", village_osm_id=None)], "no village"),
    ],
)
def test_no_score_without_confirmed_places(tmp_path, truths, problem):
    with pytest.raises(NotReady, match=problem):
        read_truths(saved(tmp_path, *truths), [row()])


def test_no_score_without_the_file(tmp_path):
    with pytest.raises(NotReady, match="does not exist yet"):
        read_truths(tmp_path / "nothing.jsonl", [row()])


def test_the_report_counts_and_hides_scoring_mistakes(tmp_path, monkeypatch):
    rows = [row(n, language="ml" if n == 2 else "en") for n in range(1, 6)] + [row(6, words=())]
    truths = read_truths(
        saved(
            tmp_path,
            truth(number=1),
            truth(number=2),
            truth("missing", 3),
            truth("none", 4),
            truth("unsure", 5),
        ),
        rows,
    )
    answers = iter([[place()], [FAR, place()], [VILLAGE], []])
    monkeypatch.setattr(location_accuracy, "match", lambda db, words: Match(next(answers)))
    lines = score(None, rows, truths)

    report = write_report("practice", lines)
    assert "| True place in the top three | 2 of 3 (67%) |" in report
    assert "| True place first | 1 of 3 (33%) |" in report
    assert "| Right village only | 1 of 3 (33%) |" in report
    assert "| No place named, and left empty | 1 of 1 (100%) |" in report
    assert "| Not scored, because the true place is unsure | 1 |" in report
    assert "| ml | 1 of 1 (100%) |" in report
    assert "| high | 1 of 3 (33%) |" in report
    assert "| T-2 | top three |" in report
    assert "T-2" not in write_report("scoring", lines)
