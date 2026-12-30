"""Builds one picture of an incident from all its reports, with evidence.

It settles facts that disagree, notices when people are safe, flags messages that
say a report is untrue, and sets the priority. Nothing is saved: the picture is
made again whenever someone looks, so waiting time is always right.

When facts disagree, the first rule that separates them wins:
    1. the same sender's newer words replace their older ones
    2. someone at the place beats someone who is not, and hearsay is weakest
    3. more independent senders beat fewer
    4. otherwise nobody wins, and the disagreement is shown
Being newer is not enough to win against another sender.
"""

from dataclasses import dataclass
from datetime import timedelta

from common.message_words import alike, says
from common.place_words import base_forms, name_without_type
from common.priority import VULNERABLE, set_priority
from common.sounds import sound_spelling

DENIAL_GAP = timedelta(hours=6)


@dataclass
class Decision:
    """What a person decided: false, closed or open."""

    outcome: str
    report_ids: list
    resolved_by: str
    note: str


# How much each statement counts


def standing(report):
    """2: at the place. 1: does not say. 0: only heard about it."""
    if says("hearsay", report.text):
        return 0
    return 2 if says("at the place", report.text) else 1


def newest_by_sender(reports):
    """The last report of each sender. Reports without a sender all count."""
    newest = {}
    for report in reports:
        newest[report.sender_id or ("unknown", report.id)] = report
    return list(newest.values())


def ids(reports):
    return list(dict.fromkeys(report.external_id for report in reports))


# Settling facts


def overlap(ranges):
    """What all the ranges have in common: 10 to 12 and 12 give 12. None if nothing."""
    low, high = max(low for low, _ in ranges), min(high for _, high in ranges)
    return (low, high) if low <= high else None


def settle_people(reports):
    """Returns ((least, most) or None, the reports behind it, disagreement or None)."""
    stated = newest_by_sender([report for report in reports if report.people])
    if not stated:
        return None, [], None
    everyone = overlap([report.people for report in stated])
    if everyone:
        return everyone, stated, None

    conflict = {
        "fact": "people",
        "statements": [
            {"message_id": r.external_id, "says": f"{r.people[0]}" if r.people[0] == r.people[1]
             else f"{r.people[0]} to {r.people[1]}"}
            for r in stated
        ],
    }  # fmt: skip
    best = max(standing(report) for report in stated)
    top = [report for report in stated if standing(report) == best]
    agreed = overlap([report.people for report in top])
    if agreed:
        why = "someone at the place" if best == 2 else "not hearsay"
        return agreed, top, conflict | {"settled": f"Used {', '.join(ids(top))}: {why}"}
    # Do more independent senders agree on one number?
    camps = [[r for r in top if overlap([r.people, one.people])] for one in top]
    camps.sort(key=len, reverse=True)
    biggest = camps[0]
    rivals = [camp for camp in camps if ids(camp) != ids(biggest) and len(camp) == len(biggest)]
    agreed = overlap([report.people for report in biggest])
    if best > 0 and len(biggest) > 1 and not rivals and agreed:
        why = f"Used {', '.join(ids(biggest))}: more senders agree"
        return agreed, biggest, conflict | {"settled": why}
    return None, [], conflict | {"settled": None}


def settle_yes_no(reports, part, label):
    """True if someone says so and nobody better placed says no."""
    stated = newest_by_sender([r for r in reports if getattr(r, part) is not None])
    yes = [report for report in stated if getattr(report, part)]
    no = [report for report in stated if not getattr(report, part)]
    if not yes or not no:
        return (True, yes, None) if yes else (False if no else None, no, None)
    conflict = {
        "fact": part,
        "statements": [
            {"message_id": r.external_id, "says": "yes" if getattr(r, part) else "no"}
            for r in stated
        ],
    }
    if max(map(standing, no)) > max(map(standing, yes)):
        return False, no, conflict | {"settled": f"Used {', '.join(ids(no))}: better placed"}
    # Missing someone who needs help is worse than sending help for nobody.
    return True, yes, conflict | {"settled": f"Not settled. Treated as {label} there, to be safe"}


def settle_state(reports, people):
    """Returns (state, danger, reports behind it, all-clears that were not enough)."""
    danger = [report for report in newest_by_sender([r for r in reports if r.danger])]
    clears = [report for report in reports if report.danger == 0]
    if clears and not danger:
        return "closed", 0, clears[-1:], []
    not_enough = []
    for clear in reversed(clears):
        involved = any(
            clear.sender_id and r.sender_id == clear.sender_id and r is not clear for r in reports
        )
        trusted = standing(clear) == 2 or (standing(clear) == 1 and involved)
        part_only = says("some are left", clear.text) or (
            clear.people and people and clear.people[1] < people[0]
        )
        newer = [r for r in reports if r.danger and r.received_at > clear.received_at]
        # Forwarded copies of an old report do not open it again.
        newer = [r for r in newer if standing(r) > 0]
        if trusted and not part_only and not newer:
            return "closed", 0, [clear], []
        why = (
            "only some of the people"
            if part_only
            else "a newer message still reports danger"
            if newer
            else "the sender is not known to be there"
        )
        not_enough.append((clear, why))
    if not danger:
        return "open", None, [], not_enough
    worst = max(report.danger for report in danger)
    return "open", worst, [r for r in danger if r.danger == worst], not_enough


# Place, roles and denials


def best_place(reports):
    """Returns (name, lat, lon, precision). Coordinates only if the map is sure enough."""
    surest = {"high": 0, "medium": 1, "low": 2}
    spots, areas = [], []
    for report in reports:
        for rank, place in enumerate(report.places):
            if place.type == "village":
                areas.append((surest[place.confidence], place))
            elif rank == 0 and place.confidence != "low":
                rival = any(
                    other.confidence == place.confidence and other.type != "village"
                    for other in report.places[1:]
                )
                if not rival:
                    spots.append((surest[place.confidence], place))
    for found, precision in ((spots, "spot"), (areas, "area")):
        if found:
            place = min(found, key=lambda item: item[0])[1]
            return place.name, place.lat, place.lon, precision
    words = next((", ".join(r.place_words) for r in reports if r.place_words), None)
    return words, None, None, "unknown"


def role_of(report, earlier):
    """first_report, correction, update or duplicate, compared with earlier reports."""
    if not earlier:
        return "first_report"
    counts = [r.people for r in earlier if r.people]
    new_count = report.people and report.people not in counts
    if new_count and counts and says("takes back", report.text):
        return "correction"
    adds = (
        new_count
        or any(
            getattr(report, part) is not None
            and all(getattr(r, part) != getattr(report, part) for r in earlier)
            for part in VULNERABLE
        )
        or set(report.needs) - {need for r in earlier for need in r.needs}
        or (report.danger is not None and report.danger not in {r.danger for r in earlier})
    )
    return "update" if adds else "duplicate"


def denies(message, reports):
    """Whether a message that reports nobody says that this incident is untrue."""
    if not says("says it is not true", message["text"]):
        return False
    if min(abs(message["received_at"] - r.received_at) for r in reports) > DENIAL_GAP:
        return False
    names = {
        word
        for report in reports
        for place in report.places[:1]
        for word in name_without_type(place.name).split()
        if len(word) > 3
    }
    forms = {f for word in message["text"].split() for f in base_forms(sound_spelling(word))}
    return any(alike(form, name) for form in forms if form for name in names)


# The whole picture


def assess(reports, as_of, empty_messages=(), decision=None):
    """One incident's current facts, verdict, state and priority, each with evidence.

    reports: oldest first. empty_messages: messages that describe nobody, which may
    still say that a report is untrue.
    """
    sources, conflicts, facts = {}, [], {}

    def keep(part, found, conflict):
        if found:
            sources[part] = ids(found)
        if conflict:
            conflicts.append(conflict)

    # "A boat took 2 of us" counts who left, not who is still there.
    not_safe = [report for report in reports if report.danger != 0]
    people, found, conflict = settle_people(not_safe or reports)
    keep("people", found, conflict)
    facts["people_min"], facts["people_max"] = people or (None, None)
    for part, label in VULNERABLE.items():
        facts[part], found, conflict = settle_yes_no(reports, part, label)
        keep(part, found, conflict)

    state, danger, found, not_enough = settle_state(reports, people)
    keep("state" if state == "closed" else "danger", found, None)
    for clear, why in not_enough:
        conflicts.append({
            "fact": "state",
            "statements": [{"message_id": clear.external_id, "says": "the people are safe"}],
            "settled": f"Still open: {why}",
        })  # fmt: skip

    denials = [m for m in empty_messages if denies(m, reports)]
    if denials:
        conflicts.append({
            "fact": "whole_report",
            "statements": [
                {"message_id": m["message_id"], "says": "it is not true"} for m in denials
            ],
            "settled": None,
        })  # fmt: skip
    facts["needs"] = sorted({need for report in reports for need in report.needs})
    verdict, why = judge_claim(reports, denials, danger, facts["needs"])

    if decision and decision.outcome != "open":
        unseen = [r for r in reports if r.danger and r.id not in decision.report_ids]
        by = f"{decision.resolved_by}: {decision.note}"
        if unseen:
            conflicts.append({
                "fact": "state",
                "statements": [{"message_id": id, "says": "danger"} for id in ids(unseen)],
                "settled": f"Open again: this came after a person marked it {decision.outcome}",
            })  # fmt: skip
        else:
            state, danger = "closed", 0
            sources["state"] = sources["verdict"] = ids(reports)
            if decision.outcome == "false":
                verdict = "false"
            why = f"Decided by {by}"
    if state == "closed":
        facts["needs"] = []

    name, lat, lon, precision = best_place(reports)
    facts |= {"danger": danger, "state": state, "verdict": verdict}
    first = reports[0]
    priority = set_priority(facts, sources, as_of - first.received_at, first.external_id)
    return {
        "place_name": name,
        "lat": lat,
        "lon": lon,
        "place_precision": precision,
        **facts,
        "verdict_reason": why,
        "urgent_rule": priority.rule,
        "priority": priority.level,
        "priority_reason": priority.reason,
        "priority_message_ids": priority.message_ids,
        "first_message_at": first.received_at,
        "last_message_at": reports[-1].received_at,
        "fact_message_ids": sources,
        "conflicts": conflicts,
        "roles": {r.id: role_of(r, reports[:place]) for place, r in enumerate(reports)},
    }


def judge_claim(reports, denials, danger, needs):
    """supported or unverifiable, with a reason. Only a person can call it false."""
    if denials:
        said = ", ".join(m["message_id"] for m in denials)
        return "unverifiable", f"Another message says it is not true ({said}). A person decides"
    if all(standing(report) == 0 for report in reports):
        return "unverifiable", "Every message only passes on what someone else said"
    if not any(report.places for report in reports):
        return "unverifiable", "No place on the map was found"
    if danger is None and not needs:
        return "unverifiable", "No message states a danger or a need"
    return "supported", "Reported without a contradiction"
