"""The fixed JSON format for extracted facts, and the checks for guessed values."""

import re
import unicodedata
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

FORMAT_VERSION = "1"

Count = Annotated[int, Field(ge=0, le=1_000_000)]
Danger = Annotated[int, Field(ge=0, le=3)]
Need = Literal["rescue", "medical", "medicine", "food_water", "shelter"]
SINGLE_PARTS = (
    "people_min",
    "people_max",
    "has_children",
    "has_elderly",
    "has_limited_mobility",
    "danger",
)


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(Part):
    part: Literal[
        "people_min",
        "people_max",
        "has_children",
        "has_elderly",
        "has_limited_mobility",
        "needs",
        "danger",
    ]
    quote: str


class Report(Part):
    """What a message says about one group of people. None means it did not say."""

    people_min: Count | None
    people_max: Count | None
    has_children: bool | None
    has_elderly: bool | None
    has_limited_mobility: bool | None
    place_words: list[str]
    needs: list[Need]
    danger: Danger | None
    danger_and_time_words: list[str]
    evidence: list[Evidence]


class PersonReport(Report):
    """Facts a person fills in. Anything left out means the message did not say."""

    people_min: Count | None = None
    people_max: Count | None = None
    has_children: bool | None = None
    has_elderly: bool | None = None
    has_limited_mobility: bool | None = None
    place_words: list[str] = []
    needs: list[Need] = []
    danger: Danger | None = None
    danger_and_time_words: list[str] = []
    evidence: list[Evidence] = []


class Reply(Part):
    reports: list[Report]


class BadReply(Exception):
    """The reply cannot be trusted. The text says which checks failed."""


# Older and newer ways of typing the same Malayalam letter (chillu).
CHILLU = {
    "\u0d23\u0d4d\u200d": "\u0d7a",
    "\u0d28\u0d4d\u200d": "\u0d7b",
    "\u0d30\u0d4d\u200d": "\u0d7c",
    "\u0d32\u0d4d\u200d": "\u0d7d",
    "\u0d33\u0d4d\u200d": "\u0d7e",
    "\u0d15\u0d4d\u200d": "\u0d7f",
}


def same_spelling(text):
    """Remove differences in spacing and Unicode spelling, and nothing else."""
    text = unicodedata.normalize("NFC", text)
    for old, new in CHILLU.items():
        text = text.replace(old, new)
    return " ".join(text.split())


def appears_in(quote, message):
    quote = same_spelling(quote)
    if not quote:
        return False
    # "5" must not be found inside "15".
    before = r"(?<!\d)" if quote[0].isdigit() else ""
    after = r"(?!\d)" if quote[-1].isdigit() else ""
    return re.search(before + re.escape(quote) + after, same_spelling(message)) is not None


def report_problems(report, message, evidence_needed=True):
    quoted = [item.part for item in report.evidence]
    for part in SINGLE_PARTS:
        filled = getattr(report, part) is not None
        if evidence_needed and filled and part not in quoted:
            yield f"{part} is filled but has no evidence"
        if not filled and part in quoted:
            yield f"{part} is empty but has evidence"
    if len(set(report.needs)) != len(report.needs):
        yield "needs lists the same need twice"
    if evidence_needed and quoted.count("needs") < len(report.needs):
        yield "needs must have one evidence quote for each need"
    if not report.needs and "needs" in quoted:
        yield "needs is empty but has evidence"

    if None not in (report.people_min, report.people_max):
        if report.people_min > report.people_max:
            yield "people_min is above people_max"

    for item in report.evidence:
        if not appears_in(item.quote, message):
            yield f"the evidence for {item.part} is not in the message: {item.quote!r}"
    for part in ("place_words", "danger_and_time_words"):
        for phrase in getattr(report, part):
            if not appears_in(phrase, message):
                yield f"a phrase in {part} is not in the message: {phrase!r}"


def check_reports(reports, message, evidence_needed=True):
    problems = [
        f"report {number}: {problem}"
        for number, report in enumerate(reports, start=1)
        for problem in report_problems(report, message, evidence_needed)
    ]
    if problems:
        raise BadReply("; ".join(problems))


def read_reply(raw, message):
    """Turn Claude's raw reply into checked facts, or raise BadReply."""
    try:
        reply = Reply.model_validate_json(raw)
    except ValidationError as error:
        problems = [
            f"{'.'.join(map(str, e['loc'])) or 'reply'}: {e['msg']}" for e in error.errors()
        ]
        raise BadReply("; ".join(problems)) from None
    check_reports(reply.reports, message)
    return reply
