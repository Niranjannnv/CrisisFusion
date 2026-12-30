"""The written rules that turn an incident's facts into a priority from 1 to 4.

The rules only see checked facts: danger, who is in the group and the time. They
never see message text, so a message that says "mark this urgent" changes nothing.
The thresholds are guesses from the label guide.
"""

from dataclasses import dataclass
from datetime import timedelta

RULES_VERSION = "1"
LONG_WAIT = timedelta(hours=3)

DANGER_WORDS = {3: "life at risk now", 2: "trapped", 1: "affected but safe for now", 0: "safe"}
VULNERABLE = {
    "has_children": "a child",
    "has_elderly": "an older person",
    "has_limited_mobility": "someone who cannot move without help",
}


@dataclass
class Priority:
    level: int | None
    rule: str | None  # U1, U2 or U3 if urgent
    reason: str
    message_ids: list


def set_priority(facts, sources, waited, first_message_id):
    """facts: danger, state, verdict and has_... values. sources: {fact: message ids}."""

    def cite(*parts):
        return list(dict.fromkeys(id for part in parts for id in sources.get(part, [])))

    def said(part):
        return f"({', '.join(cite(part))})" if cite(part) else ""

    danger = facts["danger"]
    if facts["verdict"] == "false":
        return Priority(4, None, f"Marked as false {said('verdict')}".strip(), cite("verdict"))
    if facts["state"] == "closed":
        return Priority(4, None, f"The people are safe {said('state')}".strip(), cite("state"))
    if danger is None:
        reason = f"No message says how dangerous it is. Ask for details ({first_message_id})"
        return Priority(None, None, reason, [first_message_id])

    start = f"Danger {danger}, {DANGER_WORDS[danger]} {said('danger')}".strip()
    if danger == 0:
        return Priority(4, None, start, cite("danger"))
    if danger == 3:
        return Priority(1, "U1", start, cite("danger"))
    if danger == 2:
        present = [part for part in VULNERABLE if facts[part]]
        if present:
            who = " and ".join(f"{VULNERABLE[part]} {said(part)}".strip() for part in present)
            return Priority(2, "U2", f"{start}, with {who}", cite("danger", *present))
        if waited >= LONG_WAIT:
            hours = waited.total_seconds() / 3600
            return Priority(
                2,
                "U3",
                f"{start}, and {hours:.1f} hours since the first message ({first_message_id})",
                list(dict.fromkeys([*cite("danger"), first_message_id])),
            )
    return Priority(3, None, f"{start}. No urgent rule fits", cite("danger"))
