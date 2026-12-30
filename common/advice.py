"""Optional opinions from a model, checked before they are saved.

A model may comment on an unclear pair, or word a priority. It decides nothing:
only a person or the written rules can merge incidents or set a priority. For now
the replies come from a file, so nothing here calls Claude or costs money.
"""

import json
from typing import Annotated, Literal

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from common.reply_format import BadReply, appears_in


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Quote(Part):
    message: Literal["first", "second"]
    quote: str


class PairOpinion(Part):
    answer: Literal["same", "different", "unclear"]
    reason: Annotated[str, Field(min_length=1, max_length=500)]
    quotes: Annotated[list[Quote], Field(min_length=1)]


class Explanation(Part):
    priority: Annotated[int, Field(ge=1, le=4)]
    explanation: Annotated[str, Field(min_length=1, max_length=500)]
    message_ids: Annotated[list[str], Field(min_length=1)]


class SavedOpinions:
    """Replies from a file. Real ones would come from Claude, with the same checks."""

    model = "saved-replies"
    prompt_version = "none"

    def __init__(self, path):
        with open(path, encoding="utf-8") as file:
            saved = json.load(file)
        self.pairs = {tuple(item["texts"]): item["reply"] for item in saved["pairs"]}
        self.priorities = {
            (frozenset(item["texts"]), item["priority"]): item["reply"]
            for item in saved["priorities"]
        }

    def compare(self, first, second):
        return self._raw(self.pairs.get((first, second)))

    def explain(self, messages, priority):
        texts = frozenset(message["text"] for message in messages)
        return self._raw(self.priorities.get((texts, priority)))

    @staticmethod
    def _raw(reply):
        return None if reply is None else json.dumps(reply, ensure_ascii=False)


def _read(kind, raw):
    try:
        return kind.model_validate_json(raw)
    except ValidationError as error:
        raise BadReply(f"The reply does not have the right format: {error}") from None


def read_pair_opinion(raw, messages):
    """messages: {"first": text, "second": text}. Every quote must really be there."""
    opinion = _read(PairOpinion, raw)
    for item in opinion.quotes:
        if not appears_in(item.quote, messages[item.message]):
            raise BadReply(f"This quote is not in the {item.message} message: {item.quote!r}")
    if opinion.answer != "unclear" and len({item.message for item in opinion.quotes}) < 2:
        raise BadReply("A clear answer needs a quote from both messages")
    return opinion


def read_explanation(raw, priority, allowed_ids):
    """The model may word the rules' priority, but not change it or cite anything else."""
    found = _read(Explanation, raw)
    if found.priority != priority:
        raise BadReply(f"It says priority {found.priority}, but the rules set {priority}")
    if other := set(found.message_ids) - set(allowed_ids):
        raise BadReply(f"It cites messages that are not the evidence: {sorted(other)}")
    return found


def facts_key(picture):
    """Changes when the priority or its evidence changes, so old wording is not shown."""
    cited = ",".join(sorted(picture["priority_message_ids"]))
    return f"{picture['priority']}|{picture['urgent_rule']}|{cited}"


def save_pair_opinion(db, question_id, source, opinion):
    db.execute(
        "INSERT INTO match_advice (question_id, model, prompt_version, answer, reason, quotes)"
        " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
        [question_id, source.model, source.prompt_version, opinion.answer, opinion.reason]
        + [Jsonb([quote.model_dump() for quote in opinion.quotes])],
    )


def save_explanation(db, incident_id, picture, source, found):
    db.execute(
        "INSERT INTO priority_explanations"
        " (incident_id, facts_key, model, prompt_version, explanation, message_ids)"
        " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
        [incident_id, facts_key(picture), source.model, source.prompt_version]
        + [found.explanation, found.message_ids],
    )
