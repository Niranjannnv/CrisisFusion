"""The boat planner: who gets a boat, who waits, and who needs a person first."""

import itertools
import math
import random
from datetime import UTC, datetime, timedelta

import pytest

from planner.models import Boat, Incident
from planner.plan import make_plan
from planner.routes import Network, distance_km

NOW = datetime(2026, 7, 19, 9, 0, tzinfo=UTC)

# Four points in a line, about 1.1 km apart, and a long way round from A to C.
NETWORK = Network(
    {"A": (9.40, 76.40), "B": (9.41, 76.40), "C": (9.42, 76.40), "D": (9.41, 76.43)},
    {"AB": ("A", "B"), "BC": ("B", "C"), "AD": ("A", "D"), "DC": ("D", "C")},
)


def incident(id, at="B", people=4, priority=3, danger=2, waited=60, **facts):
    lat, lon = NETWORK.points[at] if at else (None, None)
    return Incident(
        **{
            "incident_id": id,
            "lat": lat,
            "lon": lon,
            "place_precision": "spot" if at else "unknown",
            "people_min": people,
            "people_max": people,
            "danger": danger,
            "priority": priority,
            "first_message_at": NOW - timedelta(minutes=waited),
        }
        | facts
    )


def boat(id, seats=6, at="A"):
    return Boat(boat_id=id, seats=seats, at=at)


def pairs(plan):
    return {(s.boat_id, s.incident_id) for s in plan.suggestions}


def ids(rows):
    return [row.incident_id for row in rows]


def test_the_more_urgent_group_gets_the_only_boat():
    plan = make_plan(
        [incident("old", waited=300), incident("urgent", priority=1, danger=3, waited=1)],
        [boat("b1")],
        NETWORK,
        NOW,
    )
    assert pairs(plan) == {("b1", "urgent")}
    assert ids(plan.waiting) == ["old"]


def test_one_priority_1_group_comes_before_many_lower_ones():
    crowd = [incident(f"low{n}", priority=2, people=10, waited=500) for n in range(5)]
    urgent = incident("urgent", priority=1, danger=3, people=1, waited=0)
    plan = make_plan([*crowd, urgent], [boat("b1", 10)], NETWORK, NOW)
    assert pairs(plan) == {("b1", "urgent")}


def test_boats_are_shared_so_that_everyone_has_a_seat():
    plan = make_plan(
        [incident("big", people=9), incident("small", people=3)],
        [boat("large", 10, "C"), boat("little", 4, "A")],
        NETWORK,
        NOW,
    )
    assert pairs(plan) == {("large", "big"), ("little", "small")}


def test_the_nearest_boat_goes_when_both_fit():
    plan = make_plan([incident("i")], [boat("far", at="D"), boat("near")], NETWORK, NOW)
    assert pairs(plan) == {("near", "i")}


def test_a_second_boat_goes_only_when_seats_are_short():
    boats = [boat("b1", 6), boat("b2", 6)]
    assert len(make_plan([incident("i", people=6)], boats, NETWORK, NOW).suggestions) == 1
    assert len(make_plan([incident("i", people=7)], boats, NETWORK, NOW).suggestions) == 2


def test_a_shortage_of_seats_is_stated():
    plan = make_plan([incident("i", people=9)], [boat("b1", 6)], NETWORK, NOW)
    assert plan.suggestions[0].notes == ("3 of 9 people will still need a seat.",)


def test_the_larger_count_is_used_for_seats():
    crowd = incident("i", people_min=2, people_max=8)
    plan = make_plan([crowd], [boat("small", 4), boat("large", 8, "D")], NETWORK, NOW)
    assert pairs(plan) == {("large", "i")}


def test_an_unknown_count_stays_unknown_and_is_pointed_out():
    plan = make_plan([incident("i", people=None)], [boat("b1"), boat("b2")], NETWORK, NOW)
    assert len(plan.suggestions) == 1
    assert "not known" in plan.suggestions[0].notes[0]


def test_equal_groups_are_served_by_waiting_time():
    plan = make_plan(
        [incident("new", waited=5), incident("old", waited=90)], [boat("b1")], NETWORK, NOW
    )
    assert pairs(plan) == {("b1", "old")}


@pytest.mark.parametrize(
    "facts, words",
    [
        ({"danger": None, "priority": None}, "how dangerous"),
        ({"priority": None}, "no priority"),
        ({"at": None}, "place is not known"),
        ({"place_precision": "area"}, "Only the village"),
        ({"verdict": "unverifiable"}, "confirmed"),
    ],
)
def test_unclear_incidents_go_to_a_person(facts, words):
    plan = make_plan([incident("i", **facts)], [boat("b1")], NETWORK, NOW)
    assert not plan.suggestions
    assert words in plan.needs_person[0].reason


def test_safe_closed_and_false_incidents_get_no_boat():
    plan = make_plan(
        [
            incident("safe", danger=1),
            incident("gone", people=0),
            incident("closed", state="closed"),
            incident("false", verdict="false"),
        ],
        [boat("b1")],
        NETWORK,
        NOW,
    )
    assert not plan.suggestions and not plan.waiting and not plan.needs_person
    assert set(ids(plan.not_needed)) == {"safe", "gone"}


def test_an_approved_boat_is_never_moved():
    low, urgent = incident("low"), incident("urgent", priority=1, danger=3)
    plan = make_plan([low, urgent], [boat("b1")], NETWORK, NOW, approved=[("b1", "low")])
    assert not plan.suggestions
    assert [(w.incident_id, w.reason) for w in plan.waiting] == [("urgent", "No boat is free.")]


def test_another_boat_is_suggested_when_an_approved_one_is_now_too_small():
    plan = make_plan(
        [incident("i", people=9)],
        [boat("b1", 6), boat("b2", 6)],
        NETWORK,
        NOW,
        approved=[("b1", "i")],
    )
    assert pairs(plan) == {("b2", "i")}


def test_rejected_pairs_and_held_incidents_are_respected():
    boats = [boat("b1"), boat("b2", at="D")]
    plan = make_plan([incident("i")], boats, NETWORK, NOW, banned=[("b1", "i")])
    assert pairs(plan) == {("b2", "i")}
    plan = make_plan([incident("i")], boats, NETWORK, NOW, on_hold=["i"])
    assert not plan.suggestions and ids(plan.needs_person) == ["i"]


def test_a_blocked_link_sends_the_boat_the_long_way():
    place = [incident("i", at="C")]
    short = make_plan(place, [boat("b1")], NETWORK, NOW).suggestions[0]
    long = make_plan(place, [boat("b1")], NETWORK, NOW, blocked=["BC"]).suggestions[0]
    assert NETWORK.points["B"] in short.points
    assert NETWORK.points["D"] in long.points
    assert long.minutes > short.minutes


def test_a_group_that_no_boat_can_reach_waits():
    plan = make_plan([incident("i")], [boat("b1")], NETWORK, NOW, blocked=["AB", "BC"])
    assert not plan.suggestions
    assert "No free boat can get there" in plan.waiting[0].reason


def test_a_place_far_from_the_network_is_out_of_reach():
    assert NETWORK.route("A", (9.40, 76.50)) is None
    assert distance_km((9.40, 76.40), (9.41, 76.40)) == pytest.approx(1.11, abs=0.01)


def test_the_same_facts_give_the_same_plan():
    incidents = [incident("i1"), incident("i2")]
    boats = [boat("b1"), boat("b2")]
    first = make_plan(incidents, boats, NETWORK, NOW)
    again = make_plan(incidents[::-1], boats[::-1], NETWORK, NOW)
    assert first == again and first.version == again.version
    assert make_plan(incidents, boats[:1], NETWORK, NOW).version != first.version


def test_the_plan_matches_trying_every_possibility():
    """Compare with a slow, simple search on small invented cases."""
    for seed in range(12):
        dice = random.Random(seed)
        incidents = [
            incident(
                f"i{n}",
                at=dice.choice("ABCD"),
                people=dice.randint(1, 12),
                priority=dice.randint(1, 3),
                waited=dice.randint(0, 200),
            )
            for n in range(4)
        ]
        boats = [boat(f"b{n}", dice.choice([4, 6, 10]), dice.choice("ABCD")) for n in range(3)]

        def score(chosen):
            result = []
            for level in (1, 2, 3):
                reached = seated = waited = 0
                for i in incidents:
                    sent = [b.seats for b, id in zip(boats, chosen) if id == i.incident_id]
                    if i.priority == level and sent:
                        reached += 1
                        seated += min(i.people, sum(sent))
                        waited += (NOW - i.first_message_at).total_seconds() // 60
                result += [reached, seated, waited]
            minutes = 0
            for b, id in zip(boats, chosen):
                if id:
                    place = next((i.lat, i.lon) for i in incidents if i.incident_id == id)
                    km = NETWORK.route(b.at, place).km
                    minutes += max(1, math.ceil(km / b.speed_kmh * 60))
            return [*result, -minutes]

        ids_or_none = [None, *(i.incident_id for i in incidents)]
        best = max(score(c) for c in itertools.product(ids_or_none, repeat=len(boats)))
        sent = {s.boat_id: s.incident_id for s in make_plan(incidents, boats, NETWORK, NOW).suggestions}
        assert score([sent.get(b.boat_id) for b in boats]) == best


def test_a_busy_day_is_planned_in_seconds():
    dice = random.Random(1)
    incidents = [
        incident(f"i{n}", at=dice.choice("ABCD"), people=dice.randint(1, 12),
                 priority=dice.randint(1, 3), waited=dice.randint(0, 300))
        for n in range(50)
    ]
    boats = [boat(f"b{n}", dice.choice([4, 6, 10]), dice.choice("ABCD")) for n in range(15)]
    assert len(make_plan(incidents, boats, NETWORK, NOW).suggestions) == 15
