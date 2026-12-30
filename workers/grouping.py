"""Decides whether a new report belongs to an incident we already have.

Fixed rules, so the same reports always give the same answer, with a reason. A
wrong merge is worse than a missed duplicate, so there are three answers:

    join      the place, the people and the time all fit, and something particular
              to this group agrees, such as a yellow house or an owner's name
    ask       it could be the same, so it stays separate and a person decides
    separate  something clearly differs, or nothing suggests a match

Nothing here reads or changes the database.
"""

from dataclasses import dataclass, field
from datetime import timedelta

from common.message_words import RARE_BUILDINGS, alike, says
from common.report import Report

# Raise this whenever a rule or word list changes.
RULES_VERSION = "1"

# All of these are guesses, listed in docs/decisions.md for niranjan to check.
TIME_GAP = timedelta(hours=6)
SAME_LANDMARK = 150  # metres; the map often lists one place twice
FAR_APART = 5000  # metres; further than this, a shared name means nothing
NEARLY_EQUAL = 0.2  # 8 people and 7 people may be the same group, counted twice
MOST_QUESTIONS = 3  # for one report, so that people are not flooded with them
LARGE_GROUP = 10  # two reports of the same large number are rarely a coincidence


@dataclass
class Comparison:
    answer: str  # join, ask or separate
    reason: str
    matched: Report  # the earlier report that fits best
    evidence: dict = field(default_factory=dict)


# Comparing one thing at a time


def metres(one, other):
    # Close enough over a few kilometres in Kerala.
    north, east = (one.lat - other.lat) * 110_600, (one.lon - other.lon) * 109_800
    return (north**2 + east**2) ** 0.5


PLACE_ORDER = ["same", "maybe", "area", "different", "unknown"]


def compare_places(one, other):
    """same, maybe, area (same village only), different, or unknown."""
    if not one.places or not other.places:
        return "unknown"
    first, second = one.places[0], other.places[0]
    apart = metres(first, second)
    if apart <= SAME_LANDMARK and first.type == second.type:
        if first.type == "village":
            return "area"
        # At low confidence the map did not have the landmark, so this is a guess.
        return "maybe" if "low" in (first.confidence, second.confidence) else "same"
    if any(metres(a, b) <= max(a.circle, b.circle) for a in one.places for b in other.places):
        return "maybe"
    return "different"


def compare_people(new, earlier):
    """fits, near, clash or unknown, comparing with every number already given."""
    if new.people is None:
        return "unknown"
    numbers = [report.people for report in earlier if report.people]
    if not numbers:
        return "unknown"
    low, high = new.people
    if any(low <= most and least <= high for least, most in numbers):
        return "fits"
    for least, most in numbers:
        gap = low - most if low > most else least - high
        if gap <= max(1, NEARLY_EQUAL * max(high, most)):
            return "near"
    return "clash"


def _shared(ones, others):
    return sorted(one for one in ones if any(alike(one, other) for other in others))


BEHIND, FRONT = {"behind"}, {"opposite", "in front of"}


def compare_details(new, earlier):
    """What agrees and what differs in words such as "yellow house behind"."""
    shared, differs = [], []
    for part, label in (("colours", "colour"), ("buildings", "building")):
        ones, others = getattr(new, part), getattr(earlier, part)
        if ones & others - {"house"}:
            shared += [(label, value) for value in sorted(ones & others - {"house"})]
        elif ones and others and not ones & others:
            differs.append(f"{'/'.join(sorted(ones))} is not {'/'.join(sorted(others))}")
    for one_side, other_side in ((BEHIND, FRONT), (FRONT, BEHIND)):
        if new.positions & one_side and earlier.positions & other_side:
            if not new.positions & earlier.positions:
                differs.append("one is behind the landmark and the other in front of it")
    names = _shared(new.names | new.others, earlier.names | earlier.others)
    if names:
        shared += [("name", name) for name in names]
    return shared, differs


def compare_facts(new, earlier):
    """Facts both state, such as an older person and a need for a doctor."""
    labels = {
        "has_children": "children",
        "has_elderly": "an older person",
        "has_limited_mobility": "someone who cannot move alone",
    }
    agree = [
        label
        for part, label in labels.items()
        if getattr(new, part) and any(getattr(report, part) for report in earlier)
    ]
    for need in ("medical", "medicine"):
        if need in new.needs and any(need in report.needs for report in earlier):
            agree.append(f"a {need} need")
    return agree


# Comparing a report with a whole incident


def _nearest_in_time(new, earlier):
    return min(abs(new.received_at - report.received_at) for report in earlier)


def is_closed(earlier):
    """The newest report that mentions danger says the people are safe."""
    known = [report for report in earlier if report.danger is not None]
    return bool(known) and max(known, key=lambda r: (r.received_at, r.id)).danger == 0


def _names_a_place(report):
    d = report.details
    return bool(report.places or d.colours or d.names or d.others or d.buildings - {"house"})


def _takes_back(new, earlier):
    """The sender is correcting a number: "sorry, 7", or it repeats the old one."""
    old = {str(n) for report in earlier if report.people for n in report.people}
    digits = "".join(c if c.isdigit() else " " for c in new.text).split()
    return says("takes back", new.text) or bool(old & set(digits))


def compare(new, earlier, sender_incidents=1):
    """Compare a new report with all reports of one incident.

    sender_incidents: how many recent incidents this sender has reported.
    """
    gap = _nearest_in_time(new, earlier)
    by_sender = [r for r in earlier if new.sender_id and r.sender_id == new.sender_id]
    pairs = [(compare_places(new, report), report) for report in earlier]
    place, matched = min(pairs, key=lambda pair: PLACE_ORDER.index(pair[0]))

    details = earlier[0].details
    for report in earlier[1:]:
        details = details | report.details
    shared, differs = compare_details(new.details, details)
    people = compare_people(new, earlier)
    facts = compare_facts(new, earlier)
    # Point at the report that explains the match, for the evidence.
    if shared:
        fitting = [r for p, r in pairs if p == place and compare_details(new.details, r.details)[0]]
        matched = (fitting or [r for r in earlier if compare_details(new.details, r.details)[0]])[0]
    if by_sender and place not in ("same",) and not shared:
        matched = by_sender[-1]

    evidence = {
        "messages": [new.message_id, matched.message_id],
        "place": place,
        "people": people,
        "people_new": new.people,
        "people_earlier": sorted({r.people for r in earlier if r.people}),
        "agrees": [f"{label}: {value}" for label, value in shared] + facts,
        "differs": differs,
        "same_sender": bool(by_sender),
        "minutes_apart": round(gap.total_seconds() / 60),
    }

    def result(answer, reason):
        return Comparison(answer, reason, matched, evidence)

    if any(report.message_id == new.message_id for report in earlier):
        return result("separate", "One message described them as two groups")
    if gap > TIME_GAP:
        return result("separate", "More than 6 hours apart")
    if differs:
        return result("separate", "The place words differ: " + "; ".join(differs))

    answer, reason = _judge(new, earlier, by_sender, sender_incidents, place, people, shared)
    if answer == "separate":  # small signs are worth a question, never a merge
        if new.danger == 0 and place in ("same", "maybe", "area"):
            answer, reason = "ask", "Someone near there is said to be safe. It may be this group"
        elif facts and people == "near" and place in ("same", "maybe", "area"):
            answer, reason = "ask", f"Nearly the same number, and both mention {', '.join(facts)}"
        elif len(facts) > 1 and people == "fits" and place == "unknown":
            answer, reason = "ask", f"The same number, and both mention {', '.join(facts)}"
    if answer == "join" and new.danger and is_closed(earlier):
        return result("ask", "It fits, but that group was already reported safe")
    return result(answer, reason)


def _judge(new, earlier, by_sender, sender_incidents, place, people, shared):
    kinds = {label for label, _ in shared}
    words = ", ".join(value for _, value in shared)
    particular = bool(kinds & {"colour", "name"}) or any(v in RARE_BUILDINGS for _, v in shared)

    if by_sender:
        another = says("another group", new.text)
        corrects = people in ("near", "clash") and _takes_back(new, earlier)
        people_fit = people in ("fits", "unknown") or corrects
        if not _names_a_place(new):
            if another:
                return "ask", "The same sender, but the message mentions another group"
            if sender_incidents > 1:
                return "ask", "The same sender, who has reported more than one group"
            if not people_fit:
                return "ask", "The same sender, but a different number of people"
            if corrects:
                return "join", "The same sender corrects the number of people"
            return "join", "The same sender, with no new place or group"
        if place != "different" and people_fit and not another:
            if shared:
                return "join", f"The same sender, and the place words agree ({words})"
            vaguer = new.places and new.places[0].type == "village"
            if (
                place == "same" or (place in ("area", "maybe") and vaguer)
            ) and sender_incidents == 1:
                return "join", "The same sender names the same place"
        if place == "different" and not shared and new.places[0].confidence != "high":
            return "ask", "The same sender, and the map is not sure where the new place is"
        if place == "different" and not shared:
            return "separate", "The same sender names a different place"
        if place in ("same", "maybe", "area") or shared or people == "fits":
            return "ask", "The same sender, but it is not clear that the group is the same"
        return "separate", "The same sender names another place"

    if place == "same":
        if shared and people == "fits":
            return "join", f"The same landmark, the same number of people and: {words}"
        if particular and people == "unknown":
            return "join", f"The same landmark and: {words}. One message gives no number"
        if kinds & {"colour", "name"} and people == "near":
            return "join", f"The same landmark and: {words}. The numbers are close"
        if people == "fits" and new.people[0] >= LARGE_GROUP:
            return "join", "The same landmark and the same large number of people"
        if shared:
            return "ask", f"The same landmark and: {words}, but the number of people differs"
        if people == "fits":
            return "ask", "The same landmark and number of people, but nothing more to go on"
        if people == "unknown":
            return "ask", "The same landmark, but one message gives no number of people"
        return "separate", "The same landmark, but a different number of people"

    if place in ("maybe", "area"):
        if shared and people != "clash":
            return "ask", f"The place may be the same, and these agree: {words}"
        if kinds & {"name"} or particular:
            return "ask", f"These agree: {words}, but the number of people differs"
        if people == "fits":
            return "ask", "The place may be the same, and the number of people fits"
        return "separate", "Only the area is the same"

    if "name" in kinds and people != "clash":
        if place == "unknown":
            return "ask", f"The same name ({words}), but one place is not on the map"
        nearest = min(metres(a, b) for r in earlier for a in new.places for b in r.places)
        if nearest <= FAR_APART:
            return "ask", f"The same name ({words}), at two places near each other"
    if place == "different":
        return "separate", "Different places"
    if "colour" in kinds and people == "fits":
        return "ask", f"The number of people and: {words} agree, but one place is unknown"
    return "separate", "Nothing particular agrees"


# Choosing between incidents


@dataclass
class Choice:
    """join is one incident's id, or None to start a new incident."""

    join: int | None
    comparison: Comparison | None
    questions: list  # (incident id, Comparison) pairs for a person


def choose(new, incidents):
    """incidents: {id: its reports, oldest first}."""
    of_sender = sum(
        any(
            new.sender_id
            and r.sender_id == new.sender_id
            and abs(r.received_at - new.received_at) <= TIME_GAP
            for r in reports
        )
        for reports in incidents.values()
    )
    compared = [(id, compare(new, reports, of_sender)) for id, reports in incidents.items()]
    joins = [pair for pair in compared if pair[1].answer == "join"]
    asks = [pair for pair in compared if pair[1].answer == "ask"]
    if len(joins) == 1:
        # A clear match answers the vaguer ones.
        return Choice(joins[0][0], joins[0][1], [])
    for _, comparison in joins:
        comparison.reason = "It fits more than one incident. " + comparison.reason
    # The likeliest first: a full match, then a surer place, then agreeing numbers.
    asks.sort(
        key=lambda pair: (
            PLACE_ORDER.index(pair[1].evidence["place"]),
            pair[1].evidence["people"] != "fits",
        )
    )
    questions = (joins + asks)[:MOST_QUESTIONS]
    for _, comparison in questions:
        comparison.evidence["possible_matches"] = len(joins + asks)
    return Choice(None, None, questions)
