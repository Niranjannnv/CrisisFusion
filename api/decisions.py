"""What a person can decide about a message that waits for them.

The API and the dashboard accept the same decisions.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from api.text import Text
from common.reply_format import PersonReport


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved_by: Text
    note: Text | None = None


class FillIn(Decision):
    outcome: Literal["filled_in"]
    reports: Annotated[list[PersonReport], Field(min_length=1)]


class HeardWords(Decision):
    """What a person heard in a voice note. The facts are taken from these words."""

    outcome: Literal["heard"]
    text: Annotated[Text, Field(max_length=4000)]


class TryAgain(Decision):
    outcome: Literal["try_again"]


class NothingToExtract(Decision):
    outcome: Literal["nothing_to_extract"]
    note: Text


AnyDecision = Annotated[
    FillIn | HeardWords | TryAgain | NothingToExtract, Field(discriminator="outcome")
]
