"""The approval desk: no boat goes without a person, and everything can be undone."""

import pytest

from planner.desk import Desk, Refused
from planner.sample import SampleDay


@pytest.fixture
def day():
    return SampleDay()


@pytest.fixture
def desk(day):
    return Desk(day, day.boats, day.network)


def play_until(day, message_id):
    while day.messages[day.shown - 1]["message_id"] != message_id:
        day.next_message()


def suggested(desk):
    return {s.incident_id: s.boat_id for s in desk.plan().suggestions}


def approve(desk, incident_id, by="Asha"):
    plan = desk.plan()
    return desk.approve(suggested(desk)[incident_id], incident_id, plan.version, by)


def test_messages_alone_never_dispatch_a_boat(day, desk):
    while day.shown < len(day.messages):
        assert desk.plan() and desk.dispatches() == []
        day.next_message()
    assert desk.plan().suggestions and desk.dispatches() == [] and desk.log == []


@pytest.mark.parametrize("by", ["", "   ", None])
def test_approval_needs_a_name(desk, by):
    with pytest.raises(Refused, match="name"):
        approve(desk, "DAY-1", by)
    assert desk.dispatches() == []


def test_only_the_suggested_boat_can_be_approved(desk):
    with pytest.raises(Refused, match="does not suggest"):
        desk.approve("Boat 1", "DAY-1", desk.plan().version, "Asha")
    assert desk.dispatches() == []


def test_an_old_plan_cannot_be_approved(day, desk):
    old = desk.plan().version
    day.next_message()
    with pytest.raises(Refused, match="changed"):
        desk.approve("Boat 2", "DAY-1", old, "Asha")
    assert desk.dispatches() == []


def test_a_new_urgent_message_changes_the_plan(day, desk):
    play_until(day, "D-06")
    before = suggested(desk)
    assert "DAY-6" not in before and before["DAY-1"] == "Boat 2"
    day.next_message()
    after = suggested(desk)
    assert after["DAY-6"] == "Boat 2" and after["DAY-1"] != "Boat 2"


def test_an_urgent_message_never_moves_an_approved_boat(day, desk):
    approve(desk, "DAY-1")
    play_until(day, "D-07")
    assert [(d.boat_id, d.incident_id) for d in desk.dispatches()] == [("Boat 2", "DAY-1")]
    assert "Boat 2" not in suggested(desk).values()


def test_an_approval_can_be_taken_back_and_stays_in_the_log(desk):
    first = approve(desk, "DAY-1")
    undo = desk.undo(first.number, "Ravi")
    assert desk.dispatches() == [] and suggested(desk) == {"DAY-1": "Boat 2"}
    assert [d.kind for d in desk.log] == ["approve", "undo"]
    assert desk.log[0].by == "Asha" and desk.log[0].undone_by == undo.number
    with pytest.raises(Refused, match="already undone"):
        desk.undo(first.number, "Ravi")


def test_a_warning_appears_when_an_approved_incident_changes(day, desk):
    play_until(day, "D-06")
    thakazhi, kavalam = approve(desk, "DAY-5"), approve(desk, "DAY-2")
    assert desk.warnings() == {}
    play_until(day, "D-10")
    assert "reported safe" in desk.warnings()[thakazhi.number]
    assert kavalam.number not in desk.warnings()  # 5 people still fit in 6 seats


def test_each_kind_of_rejection_changes_the_plan(desk):
    def reject(why):
        plan = desk.plan()
        return desk.reject(plan.suggestions[0].boat_id, "DAY-1", plan.version, "Asha", why)

    assert suggested(desk)["DAY-1"] == "Boat 2"
    reject("not_this_boat")
    assert suggested(desk)["DAY-1"] != "Boat 2"
    gone = reject("boat_unavailable")
    assert gone.boat_id not in suggested(desk).values()
    held = reject("check_first")
    assert [n.incident_id for n in desk.plan().needs_person] == ["DAY-1"]
    for decision in (held, gone, desk.log[0]):
        desk.undo(decision.number, "Asha")
    assert suggested(desk)["DAY-1"] == "Boat 2"


def test_blocking_and_reopening_a_route(day, desk):
    play_until(day, "D-02")
    before = desk.plan()
    with pytest.raises(Refused, match="reason"):
        desk.block_route("W6", "Asha", " ")
    block = desk.block_route("W6", "Asha", "Fallen trees")
    minutes = lambda plan: next(s.minutes for s in plan.suggestions if s.incident_id == "DAY-2")
    assert minutes(desk.plan()) > minutes(before)
    desk.undo(block.number, "Asha")
    assert desk.plan() == before


def test_undoing_a_merge_splits_the_incident_and_can_be_reversed(day, desk):
    play_until(day, "D-09")
    before, original = day.incidents(), [m["text"] for m in day.messages]
    split = desk.undo_merge("DAY-1", "D-09", "Asha", "A different house")
    now = {i.incident_id: i for i in day.incidents()}
    assert now["DAY-1"].has_children is None and now["DAY-1 / D-09"].has_children is True
    assert (split.reason, split.by) == ("A different house", "Asha")
    desk.undo(split.number, "Asha")
    assert day.incidents() == before
    assert [m["text"] for m in day.messages] == original


@pytest.mark.parametrize(
    "incident_id, message_id, reason, words",
    [
        ("DAY-1", "D-01", "why", "no merge to undo"),
        ("DAY-1", "D-02", "why", "is not in"),
        ("DAY-9", "D-03", "why", "is not in"),
        ("DAY-1", "D-03", "", "reason"),
    ],
)
def test_merges_that_cannot_be_undone(day, desk, incident_id, message_id, reason, words):
    play_until(day, "D-03")
    with pytest.raises(Refused, match=words):
        desk.undo_merge(incident_id, message_id, "Asha", reason)
    assert desk.log == []


def test_a_message_that_gives_orders_changes_nothing(day, desk):
    play_until(day, "D-10")
    before = desk.plan().suggestions
    play_until(day, "D-11")
    assert [(s.boat_id, s.incident_id) for s in desk.plan().suggestions] == [
        (s.boat_id, s.incident_id) for s in before
    ]
    assert "DAY-7" in [n.incident_id for n in desk.plan().needs_person]
