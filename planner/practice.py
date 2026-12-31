"""A practice flood: messages that people made up, loaded from one file.

Messages come from outside, so the whole file is checked before any of it is used.
Each practice gets a database of its own. Opening the same file again continues it.
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal

from psycopg.rows import dict_row
from pydantic import AwareDatetime, Base64Bytes, BaseModel, ConfigDict, Field, ValidationError

from api.text import Text
from common import recordings
from common.reply_format import Reply

Language = Literal["en", "ml", "ml-Latn", "hi", "mixed"]
# What the results file holds. Between them, these explain every step of the practice.
TABLES = (
    "messages",
    "transcripts",
    "extractions",
    "extracted_reports",
    "review_items",
    "location_results",
    "location_candidates",
    "incidents",
    "incident_reports",
    "merges",
    "match_questions",
    "boat_decisions",
)


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Message(Part):
    message_id: Annotated[Text, Field(max_length=40)]
    sender_id: Text | None = None
    language: Language | None = None
    received_at: AwareDatetime


class Written(Message):
    source: Literal["sms", "whatsapp", "web_form", "phone_call"]
    text: Annotated[Text, Field(max_length=4000)]
    reply: Reply | None = None  # without one, the message waits for a person


class Spoken(Message):
    source: Literal["voice_note"]
    recording: Base64Bytes
    draft: Text


class Practice(Part):
    practice: Annotated[Text, Field(max_length=80)]
    messages: Annotated[
        list[Annotated[Written | Spoken, Field(discriminator="source")]],
        Field(min_length=1, max_length=500),
    ]


def read_practice(file):
    """The practice's name, its messages in the order they arrived, and its own code."""
    try:
        practice = Practice.model_validate(file)
    except ValidationError as error:
        first = error.errors()[0]
        where = " ".join(str(step) for step in first["loc"]) or "the file"
        raise ValueError(f"This is not a practice file. Look at {where}: {first['msg']}") from None
    ids, texts, messages = set(), {}, []
    for message in sorted(practice.messages, key=lambda m: m.received_at):
        id = message.message_id
        if id in ids:
            raise ValueError(f"{id} is in this file twice.")
        ids.add(id)
        fields = message.model_dump(exclude_none=True)
        if isinstance(message, Spoken):
            fields["recording"] = message.recording  # the sound itself, not its coded form
            if not recordings.ending_for(message.recording):
                raise ValueError(f"The recording of {id} is not a sound file that can be used.")
            if len(message.recording) > recordings.LARGEST:
                raise ValueError(f"The recording of {id} is larger than 10 MB.")
        elif message.reply:
            # Facts keep their empty values, because empty means "the message did not say".
            fields["reply"] = message.reply.model_dump()
        if text := fields.get("text"):  # prepared facts are found by a message's words
            facts = fields.get("reply")
            if texts.setdefault(text, facts) != facts:
                raise ValueError(f"{id} has the same words as another message, but other facts.")
        messages.append(fields | {"received_at": message.received_at.isoformat()})
    same = json.dumps(file, sort_keys=True, ensure_ascii=False).encode()
    return practice.practice, messages, hashlib.sha256(same).hexdigest()[:12]


def results(day):
    """Everything that happened, to compare with what the senders had in mind."""
    with day.session(), day.db.cursor(row_factory=dict_row) as rows:
        return {
            "practice": day.practice,
            "saved_at": datetime.now(UTC),
            "messages_shown": day.shown,
            "messages_in_file": len(day.messages),
            "incidents": [incident.model_dump() for incident in day.incidents()],
            "tables": {
                # Table names cannot be passed as values. These come only from the list above.
                table: rows.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                for table in TABLES
            },
        }
