import json

import pytest

from common.reply_format import PersonReport, check_reports
from eval.extraction_accuracy import (
    LABELS,
    Stopped,
    collect,
    grade_list,
    grade_message,
    read_lines,
    spread,
    write_report,
)
from workers.answers import Answer

ROWS = read_lines(LABELS)


class Script:
    model = "claude-haiku-5-5"
    prompt_version = "1"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def ask(self, message, problem=None):
        self.asked.append((message, problem))
        return self.answers.pop(0)


def facts(**values):
    return PersonReport(**values).model_dump()


def row(text, *reports, number=1, language="en"):
    return {
        "message_id": f"M-{number}",
        "part": "scoring",
        "language": language,
        "text": text,
        "reports": list(reports),
        "checked_by": "someone",
    }


def replied(*reports):
    raw = json.dumps({"reports": list(reports)}, ensure_ascii=False)
    return Answer("replied", raw, input_tokens=1000, output_tokens=100)


# The drafted answers


def test_labels_are_100_messages_split_40_and_60():
    parts = [r["part"] for r in ROWS]
    assert (parts.count("practice"), parts.count("scoring")) == (40, 60)
    assert len({r["message_id"] for r in ROWS}) == 100


def test_labels_pass_the_same_checks_as_a_persons_facts():
    for r in ROWS:
        check_reports([PersonReport(**f) for f in r["reports"]], r["text"], evidence_needed=False)


def test_no_message_from_the_proposed_locked_set():
    assert not [r for r in ROWS if r["message_id"].startswith("M-4")]


# Grading


def test_single_fields():
    label = facts(people_min=3, people_max=3, danger=2)
    found = facts(people_min=3, people_max=4, has_children=True)
    grades = {field: grade for field, grade, *_ in grade_message([label], [found])}
    assert grades["people_min"] == "correct"
    assert grades["people_max"] == "wrong"
    assert grades["has_children"] == "invented"
    assert grades["danger"] == "missed"
    assert grades["has_elderly"] == "correctly empty"


def test_zero_and_false_are_values_not_empty():
    label, found = facts(danger=0, has_children=False), facts()
    grades = {field: grade for field, grade, *_ in grade_message([label], [found])}
    assert grades["danger"] == grades["has_children"] == "missed"


def test_list_items_are_graded_one_by_one():
    grades = list(grade_list(["rescue", "medical"], ["rescue", "medicine"], phrases=False))
    assert grades == [
        ("correct", "rescue", "rescue"),
        ("missed", "medical", None),
        ("invented", None, "medicine"),
    ]


def test_phrases_ignore_capitals_and_full_stops_but_not_length():
    grades = list(grade_list(["Near the ferry", "red house"], ["near the ferry.", "house"], True))
    assert [grade for grade, *_ in grades] == ["correct", "wrong"]


def test_reports_in_another_order_still_match():
    a, b = facts(people_min=3, people_max=3), facts(people_min=7, people_max=7)
    assert "wrong" not in [grade for _, grade, *_ in grade_message([a, b], [b, a])]


# Asking


def test_a_bad_reply_gets_one_more_try_and_both_are_paid_for(tmp_path):
    asker = Script(replied(facts(people_min=9)), replied(facts()))
    collect(asker, [row("Stuck")], tmp_path / "a.jsonl")
    [saved] = read_lines(tmp_path / "a.jsonl")
    assert saved["outcome"] == "ok"
    assert saved["input_tokens"] == 2000
    assert "people_min" in asker.asked[1][1]


def test_answers_are_kept_when_stopped_and_not_asked_again(tmp_path):
    rows = [row("One"), row("Two", number=2)]
    path = tmp_path / "a.jsonl"
    with pytest.raises(Stopped, match="Wrong key"):
        collect(Script(replied(), Answer("setup_error", error="Wrong key")), rows, path)
    again = Script(replied())
    collect(again, rows, path)
    assert [message for message, _ in again.asked] == ["Two"]
    assert len(read_lines(path)) == 2


def test_a_small_run_is_spread_over_the_list():
    assert spread(list(range(40)), 5) == [0, 8, 16, 24, 32]
    assert spread([1, 2], 5) == [1, 2]


# The report


def make_report(tmp_path, rows, *answers):
    path = tmp_path / "a.jsonl"
    collect(Script(*answers), rows, path)
    return write_report("scoring", rows, read_lines(path), "claude-haiku-5-5", "1")


def test_report_counts_everything_and_leaves_nothing_out(tmp_path):
    good = facts(needs=["rescue"], evidence=[{"part": "needs", "quote": "boat"}])
    child = facts(has_children=True, evidence=[{"part": "has_children", "quote": "mother"}])
    rows = [
        row("Send a boat", facts(needs=["rescue"])),
        row("My mother is | here", facts(), number=2),
        row("Two groups", facts(), facts(), number=3, language="ml"),
        row("Declined", facts(), number=4),
    ]
    text = make_report(
        tmp_path, rows, replied(good), replied(child), replied(facts()),
        Answer("declined", error="Claude declined to answer"),
    )  # fmt: skip
    assert "Scored below: 2 of 4 (50%)" in text
    assert "Sent to review: 1 of 4 (25%)" in text
    assert "Different number of reports, not scored: 1 of 4 (25%)" in text
    assert "| needs | 2 of 2 (100%) | 1 | 1 | 0 | 0 | 0 |" in text
    assert "| M-2 | has_children | None | True | My mother is \\| here |" in text
    assert "| M-4 | Claude declined to answer | Declined |" in text
    assert "Not a real score yet" not in text


def test_report_warns_about_unchecked_answers(tmp_path):
    rows = [row("Hello") | {"checked_by": None}]
    assert "Not a real score yet: 1 of 1" in make_report(tmp_path, rows, replied())
