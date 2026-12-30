"""The approval desk: the only place where a dispatch can be made.

The planner suggests, a person decides, and every decision stays in the log.
Nothing here contacts a real boat.
"""

import threading
from dataclasses import dataclass, replace
from datetime import datetime

from planner.plan import make_plan


class Refused(Exception):
    """The decision was not accepted. The message says why."""


@dataclass(frozen=True)
class Decision:
    number: int
    kind: str
    by: str
    at: datetime
    text: str
    reason: str | None = None
    boat_id: str | None = None
    incident_id: str | None = None
    message_id: str | None = None
    link_id: str | None = None
    undoes: int | None = None
    undone_by: int | None = None


REJECTIONS = {
    "not_this_boat": "Do not send this boat to this incident",
    "boat_unavailable": "The boat is not available",
    "check_first": "Check with the caller first",
}


class Desk:
    def __init__(self, source, boats, network):
        self.source = source
        self.boats = list(boats)
        self.network = network
        self.log = []
        self.lock = threading.RLock()
        self._planned = None

    # What stands now

    def standing(self, *kinds):
        return [d for d in self.log if d.kind in kinds and d.undone_by is None]

    def dispatches(self):
        """The approved boats. Only approve() adds to these."""
        return self.standing("approve")

    def unavailable(self):
        return {d.boat_id for d in self.standing("boat_unavailable")}

    def blocked(self):
        return {d.link_id for d in self.standing("block_route")}

    def plan(self):
        with self.lock:
            approved = [(d.boat_id, d.incident_id) for d in self.dispatches()]
            busy = {boat_id for boat_id, _ in approved}
            facts = (
                self.source.incidents(),
                [b for b in self.boats if b.boat_id in busy or b.boat_id not in self.unavailable()],
                self.source.now(),
                approved,
                sorted(self.blocked()),
                sorted((d.boat_id, d.incident_id) for d in self.standing("not_this_boat")),
                sorted(d.incident_id for d in self.standing("check_first")),
            )
            # The same facts always give the same plan, so work it out only once.
            if not self._planned or self._planned[0] != facts:
                incidents, boats, now, approved, blocked, banned, on_hold = facts
                plan = make_plan(
                    incidents, boats, self.network, now, approved, blocked, banned, on_hold
                )
                self._planned = facts, plan
            return self._planned[1]

    # What a person can do

    def approve(self, boat_id, incident_id, plan_version, by):
        """Record a (simulated) dispatch. A person must name the exact suggestion."""
        with self.lock:
            by = self._person(by)
            self._check_suggested(boat_id, incident_id, plan_version)
            return self._add(
                "approve", by, f"Approved {boat_id} for {incident_id}.",
                boat_id=boat_id, incident_id=incident_id,
            )

    def reject(self, boat_id, incident_id, plan_version, by, why, note=None):
        with self.lock:
            by = self._person(by)
            if why not in REJECTIONS:
                raise Refused("Choose one of the listed reasons.")
            self._check_suggested(boat_id, incident_id, plan_version)
            return self._add(
                why, by, f"Rejected {boat_id} for {incident_id}. {REJECTIONS[why]}.",
                reason=(note or "").strip() or None, boat_id=boat_id, incident_id=incident_id,
            )

    def block_route(self, link_id, by, reason):
        with self.lock:
            by, reason = self._person(by), self._reason(reason)
            if link_id not in self.network.links:
                raise Refused("There is no such route.")
            if link_id in self.blocked():
                raise Refused("This route is already marked as blocked.")
            a, b = self.network.links[link_id]
            return self._add(
                "block_route", by, f"Marked {a} to {b} as blocked.",
                reason=reason, link_id=link_id,
            )

    def undo_merge(self, incident_id, message_id, by, reason):
        with self.lock:
            by, reason = self._person(by), self._reason(reason)
            try:
                self.source.undo_merge(incident_id, message_id)
            except ValueError as error:
                raise Refused(str(error)) from None
            return self._add(
                "undo_merge", by, f"Took {message_id} out of {incident_id}.",
                reason=reason, incident_id=incident_id, message_id=message_id,
            )

    def undo(self, number, by):
        """Reverse any decision. The original line stays in the log."""
        with self.lock:
            by = self._person(by)
            old = next((d for d in self.log if d.number == number), None)
            if not old or old.kind == "undo":
                raise Refused("There is no such decision to undo.")
            if old.undone_by is not None:
                raise Refused("This decision was already undone.")
            if old.kind == "undo_merge":
                self.source.put_back(old.incident_id, old.message_id)
            new = self._add("undo", by, f"Undid: {old.text}", undoes=number)
            self.log[self.log.index(old)] = replace(old, undone_by=new.number)
            return new

    # Checks

    def warnings(self):
        """Approved boats whose incident has changed: decision number -> what to check."""
        with self.lock:
            incidents = {i.incident_id: i for i in self.source.incidents()}
            seats = {b.boat_id: b.seats for b in self.boats}
            sent = {}
            for d in self.dispatches():
                sent[d.incident_id] = sent.get(d.incident_id, 0) + seats[d.boat_id]
            found = {}
            for d in self.dispatches():
                incident = incidents.get(d.incident_id)
                if not incident:
                    found[d.number] = "This incident no longer exists."
                elif incident.verdict == "false":
                    found[d.number] = "The report was false, so the boat may not be needed."
                elif incident.state == "closed" or incident.people == 0 or incident.danger == 0:
                    found[d.number] = "The people are reported safe, so the boat may not be needed."
                elif (incident.people or 0) > sent[d.incident_id]:
                    found[d.number] = (
                        f"There are now {incident.people} people"
                        f" and only {sent[d.incident_id]} approved seats."
                    )
                elif incident.verdict != "supported":
                    found[d.number] = "Nobody at the place confirms this report any more."
            return found

    def _check_suggested(self, boat_id, incident_id, plan_version):
        plan = self.plan()
        if plan.version != plan_version:
            raise Refused("The plan has changed since you saw it. Look at the new plan first.")
        if not any(
            (s.boat_id, s.incident_id) == (boat_id, incident_id) for s in plan.suggestions
        ):
            raise Refused("The current plan does not suggest that boat for that incident.")

    @staticmethod
    def _person(by):
        if not isinstance(by, str) or not by.strip():
            raise Refused("Type your name first. A person must make every decision.")
        return by.strip()

    @staticmethod
    def _reason(reason):
        if not isinstance(reason, str) or not reason.strip():
            raise Refused("Write down the reason first.")
        return reason.strip()

    def _add(self, kind, by, text, **details):
        decision = Decision(len(self.log) + 1, kind, by, self.source.now(), text, **details)
        self.log.append(decision)
        return decision
