"""An invented flood morning, played one message at a time.

It stands in for the real incidents of Weeks 4 and 5. The grouping of messages is
written in sample_day.json, and the priority rules below are a simple copy of the
Week 5 draft. Neither is a result of the project.
"""

import json
from datetime import datetime
from pathlib import Path

from planner.models import Boat, Evidence, Incident
from planner.routes import Network

SAMPLE_DAY = Path(__file__).with_name("sample_day.json")


def simulated_boats():
    """The invented boats and water network, also used with incidents from the database."""
    day = json.loads(SAMPLE_DAY.read_text(encoding="utf-8"))
    network = Network(
        {name: tuple(point) for name, point in day["points"].items()},
        {link_id: tuple(ends) for link_id, ends in day["links"].items()},
    )
    return [Boat(**boat) for boat in day["boats"]], network


class SampleDay:
    def __init__(self):
        self.messages = json.loads(SAMPLE_DAY.read_text(encoding="utf-8"))["messages"]
        self.boats, self.network = simulated_boats()
        self.start_over()

    def start_over(self):
        self.shown = 1
        self.taken_out = set()  # messages whose merge a person has undone

    def next_message(self):
        if self.shown == len(self.messages):
            raise ValueError("That was the last message.")
        self.shown += 1

    def catch_up(self):
        pass  # nothing is read here, the facts are already in the file

    def now(self):
        return datetime.fromisoformat(self.messages[self.shown - 1]["received_at"])

    def incidents(self):
        groups = {}
        for message in self.messages[: self.shown]:
            home = message["incident_id"]
            if message["message_id"] in self.taken_out:
                home = f"{home} / {message['message_id']}"
            groups.setdefault(home, []).append(message)
        return [self._build(id, messages) for id, messages in groups.items()]

    def newest_message(self):
        return self.messages[self.shown - 1]

    def current_id(self, incident_id):
        home, _, message_id = incident_id.partition(" / ")
        return incident_id if message_id in self.taken_out else home

    def undo_merge(self, incident_id, message_id, by, reason):
        incident = next((i for i in self.incidents() if i.incident_id == incident_id), None)
        message = incident and next(
            (m for m in incident.messages if m.message_id == message_id), None
        )
        if not message:
            raise ValueError(f"{message_id} is not in {incident_id}.")
        if not message.can_undo_merge:
            raise ValueError(f"{message_id} started this incident, so there is no merge to undo.")
        self.taken_out.add(message_id)
        return {"other_incident_id": f"{incident_id} / {message_id}"}

    def put_back(self, decision, by, reason):
        self.taken_out.remove(decision.message_id)

    def questions(self):
        return []

    def waiting(self):
        return None  # this day starts from finished incidents, so nothing waits

    def resolve(self, review_id, decision):
        raise ValueError("There is no such message.")

    def recording(self, id):
        return None

    def answer(self, question_id, same, by, reason):
        raise ValueError("There is no such question.")

    def undo_answer(self, decision, by, reason):
        raise ValueError("There is no such answer.")

    def _build(self, id, messages):
        facts, said_by = {}, {}
        for message in messages:
            if message["role"] == "duplicate" and message is not messages[0]:
                continue  # a repeat adds nothing, so it cannot bring back old facts
            for name, value in message["facts"].items():
                facts[name] = value
                said_by[name] = message["message_id"]
        people = facts.pop("people", None)
        first = datetime.fromisoformat(messages[0]["received_at"])
        waited = (self.now() - first).total_seconds() / 3600
        return Incident(
            incident_id=id,
            people_min=people,
            people_max=people,
            first_message_at=first,
            messages=[
                Evidence(
                    can_undo_merge=message is not messages[0],
                    **{
                        name: message.get(name)
                        for name in Evidence.model_fields
                        if name != "can_undo_merge"
                    },
                )
                for message in messages
            ],
            **facts,
            **priority(facts, said_by, waited, messages[0]["message_id"]),
        )


def priority(facts, said_by, hours_waited, first_message):
    """The draft rules U1 to U3, to be replaced by Week 5's."""

    def result(level, rule, reason, *evidence):
        ids = tuple(dict.fromkeys(id for id in evidence if id))
        return {
            "priority": level,
            "urgent_rule": rule,
            "priority_reason": reason,
            "priority_message_ids": ids,
        }

    danger, source = facts.get("danger"), said_by.get("danger")
    if danger is None:
        return result(None, None, "The messages do not say how dangerous it is.")
    if facts.get("state") == "closed" or danger == 0:
        return result(4, None, "The people are reported safe.", source)
    if danger == 3:
        return result(1, "U1", "Life at risk now.", source)
    if danger == 1:
        return result(3, None, "Safe for now, but needs help.", source)
    for name, who in [
        ("has_children", "a child"),
        ("has_elderly", "an older person"),
        ("has_limited_mobility", "someone who cannot move without help"),
    ]:
        if facts.get(name):
            return result(2, "U2", f"Trapped, with {who}.", source, said_by[name])
    if hours_waited >= 3:
        return result(2, "U3", "Trapped for 3 hours or more.", source, first_message)
    return result(3, None, "Trapped. No child, older or immobile person is mentioned.", source)
