"""The facts the planner and dashboard work with. Unknown values are None."""

from datetime import datetime
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Facts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Evidence(Facts):
    """One original message, and why it belongs to its incident."""

    message_id: str
    text: str
    english: str | None = None
    language: str | None = None
    source: str | None = None
    received_at: AwareDatetime
    role: Literal["first_report", "duplicate", "update", "correction"]
    reason: str
    can_undo_merge: bool = False


class Incident(Facts):
    """One group of people in one place, with the field names of the label guide."""

    incident_id: str
    place_name: str | None = None
    lat: float | None = None
    lon: float | None = None
    place_precision: Literal["spot", "area", "unknown"] = "unknown"
    people_min: int | None = Field(None, ge=0)
    people_max: int | None = Field(None, ge=0)
    has_children: bool | None = None
    has_elderly: bool | None = None
    has_limited_mobility: bool | None = None
    needs: tuple[str, ...] = ()
    danger: int | None = Field(None, ge=0, le=3)
    verdict: Literal["supported", "false", "unverifiable"] = "supported"
    state: Literal["open", "closed"] = "open"
    priority: int | None = Field(None, ge=1, le=4)
    urgent_rule: Literal["U1", "U2", "U3"] | None = None
    priority_reason: str | None = None
    priority_message_ids: tuple[str, ...] = ()
    first_message_at: AwareDatetime
    messages: tuple[Evidence, ...] = ()
    possible_matches: tuple[str, ...] = ()  # incidents that may be the same group
    conflicts: tuple[dict, ...] = ()  # facts on which the messages disagree

    @property
    def people(self):
        """The larger count, so nobody is left without a seat. None if unknown."""
        return self.people_max if self.people_max is not None else self.people_min


class Boat(Facts):
    """A simulated boat, waiting at one point of the water network."""

    boat_id: str
    seats: int = Field(ge=1)
    at: str
    speed_kmh: float = Field(12, gt=0)


class IncidentSource(Protocol):
    """Where incidents come from: the sample day or the database.

    Changes raise ValueError, with the reason in plain words, if they are refused.
    """

    def now(self) -> datetime: ...

    def incidents(self) -> list[Incident]: ...

    def current_id(self, incident_id: str) -> str:
        """Where an incident is now. It has another id if it was merged into one."""

    def undo_merge(self, incident_id: str, message_id: str, by: str, reason: str) -> dict:
        """Move one message out. Returns other_incident_id, the new incident's id."""

    def put_back(self, decision, by: str, reason: str) -> None:
        """Reverse undo_merge."""

    def questions(self) -> list[dict]:
        """Pairs of messages that may be about the same people."""

    def answer(self, question_id: int, same: bool, by: str, reason: str) -> dict: ...

    def undo_answer(self, decision, by: str, reason: str) -> None: ...

    def waiting(self) -> dict | None:
        """Messages that wait for a person, or None if this source has no such list."""

    def resolve(self, review_id: int, decision) -> str:
        """Save a person's answer about a waiting message. Returns its message_id."""

    def recording(self, id: int) -> str | None:
        """The file name of a voice note, for listening to it."""
