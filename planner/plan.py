"""Suggests which boat goes to which incident, using OR-Tools.

This file can only suggest. Dispatches are made in planner/desk.py, by a person.
"""

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field

from ortools.sat.python import cp_model

SECONDS_PER_GOAL = 5


class NoPlan(Exception):
    """The best plan was not found in time, so nothing is suggested."""

FACTS = (
    "place_name", "people_min", "people_max", "needs", "danger", "priority",
    "priority_message_ids",
)  # fmt: skip


@dataclass(frozen=True)
class Suggestion:
    incident_id: str
    boat_id: str
    seats: int
    minutes: int
    km: float
    points: tuple
    notes: tuple = ()
    # The facts behind it. If they change, the version changes, so nobody can
    # approve a boat while looking at old facts.
    facts: dict = field(default_factory=dict)


@dataclass(frozen=True)
class NoBoat:
    incident_id: str
    reason: str


@dataclass(frozen=True)
class Plan:
    suggestions: tuple  # boats a person may approve
    waiting: tuple  # should get a boat, but none can come
    needs_person: tuple  # a person must check something first
    not_needed: tuple  # open, but nobody needs a boat now

    @property
    def version(self):
        """Changes whenever anything in the plan changes."""
        text = json.dumps(asdict(self), sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]


def why_check(incident):
    """What a person must find out before a boat can be suggested, or None."""
    if incident.danger is None:
        return "The messages do not say how dangerous it is."
    if incident.priority is None:
        return "It has no priority yet."
    if incident.verdict != "supported":
        return "Nobody at the place has confirmed this."
    if incident.lat is None or incident.lon is None or incident.place_precision == "unknown":
        return "The place is not known."
    if incident.place_precision == "area":
        return "Only the village is known, not the exact place."
    return None


def make_plan(incidents, boats, network, now, approved=(), blocked=(), banned=(), on_hold=()):
    """Work out the best plan for this moment.

    boats: the boats that may be used, including approved ones.
    approved: (boat_id, incident_id) pairs. They are fixed and never moved.
    blocked: ids of blocked water links.
    banned: (boat_id, incident_id) pairs that a person rejected.
    on_hold: ids of incidents that a person wants to check first.
    """
    seats_sent, busy = {}, set()
    seats = {boat.boat_id: boat.seats for boat in boats}
    for boat_id, incident_id in approved:
        busy.add(boat_id)
        seats_sent[incident_id] = seats_sent.get(incident_id, 0) + seats.get(boat_id, 0)
    free = sorted((b for b in boats if b.boat_id not in busy), key=lambda b: b.boat_id)

    jobs, needs_person, not_needed = [], [], []
    ordered = sorted(
        incidents, key=lambda i: (i.priority or 0, i.first_message_at, i.incident_id)
    )
    for incident in ordered:
        if incident.state == "closed" or incident.verdict == "false":
            continue
        id = incident.incident_id
        if incident.people == 0:
            not_needed.append(NoBoat(id, "The messages say nobody is left there."))
        elif incident.danger is not None and incident.danger < 2:
            not_needed.append(NoBoat(id, "The people are safe for now."))
        elif id in seats_sent and (incident.people or 0) <= seats_sent[id]:
            continue  # an approved boat already has enough seats
        elif id in on_hold:
            needs_person.append(NoBoat(id, "Someone asked to check this first."))
        elif problem := why_check(incident):
            needs_person.append(NoBoat(id, problem))
        else:
            jobs.append((incident, max(1, (incident.people or 1) - seats_sent.get(id, 0))))

    routes = {}
    for incident, _ in jobs:
        for boat in free:
            if (boat.boat_id, incident.incident_id) not in banned:
                route = network.route(boat.at, (incident.lat, incident.lon), blocked)
                if route:
                    routes[boat.boat_id, incident.incident_id] = route

    minutes = {
        (boat.boat_id, incident_id): max(1, math.ceil(route.km / boat.speed_kmh * 60))
        for boat in free
        for (boat_id, incident_id), route in routes.items()
        if boat_id == boat.boat_id
    }
    chosen = choose(jobs, free, minutes, now)

    suggestions, waiting = [], []
    for incident, needed in jobs:
        id = incident.incident_id
        sent = [b for b in free if (b.boat_id, id) in chosen]
        short = needed - sum(b.seats for b in sent)
        notes = []
        if incident.people is None:
            notes.append("The number of people is not known, so this boat may be too small.")
        elif short > 0:
            notes.append(f"{short} of {incident.people} people will still need a seat.")
        if incident.possible_matches:
            others = ", ".join(incident.possible_matches)
            notes.append(f"This may be the same group as {others}. Check before sending two boats.")
        for boat in sent:
            route = routes[boat.boat_id, id]
            suggestions.append(
                Suggestion(
                    id,
                    boat.boat_id,
                    boat.seats,
                    minutes[boat.boat_id, id],
                    round(route.km, 1),
                    route.points,
                    tuple(notes),
                    incident.model_dump(include=set(FACTS), mode="json"),
                )
            )
        if not sent:
            if not free:
                reason = "No boat is free."
            elif not any((b.boat_id, id) in routes for b in free):
                reason = "No free boat can get there: routes are blocked, too far or rejected."
            else:
                reason = "The free boats that can get there are suggested for other groups."
            waiting.append(NoBoat(id, reason))
    return Plan(tuple(suggestions), tuple(waiting), tuple(needs_person), tuple(not_needed))


def choose(jobs, boats, minutes, now):
    """Return the best set of (boat_id, incident_id) pairs."""
    if not minutes:
        return set()
    model = cp_model.CpModel()
    go = {pair: model.new_bool_var("/".join(pair)) for pair in minutes}
    for boat in boats:
        model.add_at_most_one(v for (boat_id, _), v in go.items() if boat_id == boat.boat_id)

    reached, seated = {}, {}
    for incident, needed in jobs:
        id = incident.incident_id
        mine = [(b, go[b.boat_id, id]) for b in boats if (b.boat_id, id) in go]
        reached[id] = model.new_bool_var(f"reached {id}")
        model.add(sum(v for _, v in mine) >= reached[id])
        seated[id] = model.new_int_var(0, needed, f"seated {id}")
        model.add(sum(min(b.seats, needed) * v for b, v in mine) >= seated[id])
        model.add(seated[id] <= needed * reached[id])
        # A boat beyond what the seats need would never help, so do not consider it.
        for b, v in mine:
            others = sum(o.seats * w for o, w in mine if o is not b)
            model.add(others < needed).only_enforce_if(v)

    goals = []  # in order of importance; every goal is made as large as possible
    for level in sorted({incident.priority for incident, _ in jobs}):
        group = [i for i, _ in jobs if i.priority == level]
        waited = {
            i.incident_id: max(0, int((now - i.first_message_at).total_seconds() // 60))
            for i in group
        }
        goals.append(sum(reached[i.incident_id] for i in group))
        goals.append(sum(seated[i.incident_id] for i in group))
        goals.append(sum(waited[i.incident_id] * reached[i.incident_id] for i in group))
    goals.append(-sum(minutes[pair] * go[pair] for pair in go))
    # Equal plans: always pick the same one, so the screen does not flicker.
    goals.append(-sum(n * go[pair] for n, pair in enumerate(sorted(go))))

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 1
    solver.parameters.linearization_level = 2  # much faster when boats are scarce
    solver.parameters.max_time_in_seconds = SECONDS_PER_GOAL
    for goal in goals:
        model.maximize(goal)
        if solver.solve(model) != cp_model.OPTIMAL:
            raise NoPlan("The planner could not find the best plan in time.")
        model.add(goal >= round(solver.objective_value))
    return {pair for pair in go if solver.value(go[pair])}
