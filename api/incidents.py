"""Incident routes: the current picture, questions for a person, merge and undo."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from psycopg.rows import dict_row
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from api.text import Text
from common import incidents
from common.pictures import build

router = APIRouter()
Id = Annotated[int, Field(ge=1, lt=2**63)]


class Because(BaseModel):
    """Who decided, and why. Both are kept."""

    model_config = ConfigDict(extra="forbid")

    resolved_by: Text
    note: Text


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["same", "different"]
    resolved_by: Text
    note: Text | None = None


class Merge(Because):
    other_incident_id: Id


class IncidentDecision(Because):
    outcome: Literal["false", "closed", "open"]


def change(request, action):
    """Run one change to incidents, alone and all or nothing."""
    try:
        with request.app.state.pool.connection() as db, db.transaction():
            incidents.lock(db)
            return action(db)
    except incidents.CannotDo as problem:
        raise HTTPException(409, str(problem)) from None


def members(db, incident_id):
    rows = db.execute(
        "SELECT r.report_id, e.message_id FROM incident_reports r"
        " JOIN extracted_reports x ON x.id = r.report_id"
        " JOIN extractions e ON e.id = x.extraction_id"
        " WHERE r.incident_id = %s ORDER BY r.report_id",
        [incident_id],
    ).fetchall()
    if not rows:
        raise HTTPException(404, "There is no incident with this id, or it was merged.")
    return rows


@router.get("/incidents")
def list_incidents(
    request: Request,
    state: Literal["open", "closed", "all"] = "open",
    as_of: AwareDatetime | None = None,
):
    """Every incident, most urgent first. Unknown priority comes right after urgent ones."""
    with request.app.state.pool.connection() as db:
        found = build(db, as_of=as_of)
    found = [item for item in found if state in ("all", item["state"])]

    def order(item):
        level = item["priority"]
        return (2.5 if level is None else level, item["first_message_at"], item["incident_id"])

    return sorted(found, key=order)


@router.get("/incidents/{incident_id}")
def show_incident(incident_id: Id, request: Request, as_of: AwareDatetime | None = None):
    """One incident with its messages, evidence, and every merge ever made or undone."""
    with request.app.state.pool.connection() as db:
        found = build(db, [incident_id], as_of)
        if not found:
            raise HTTPException(404, "There is no incident with this id, or it was merged.")
        with db.cursor(row_factory=dict_row) as rows:
            history = rows.execute(
                """
                SELECT id AS link_id, report_id, joined_to, made_by, rules_version, person,
                       reason, evidence, created_at, undone_at, undone_by, undo_reason
                FROM merges WHERE report_id = ANY(%(ids)s) OR joined_to = ANY(%(ids)s) ORDER BY id
                """,
                {"ids": [message["report_id"] for message in found[0]["messages"]]},
            ).fetchall()
    return found[0] | {"merge_history": history}


@router.post("/incidents/links/{link_id}/undo")
def undo(link_id: Id, because: Because, request: Request):
    """Undo one merge. The report leaves, with any reports that joined because of it."""
    split_off = change(
        request,
        lambda db: incidents.undo_merge(db, link_id, because.resolved_by, because.note),
    )
    if split_off is None:
        raise HTTPException(404, "There is no merge with this id.")
    return {"split_off_incident_id": split_off}


@router.post("/incidents/{incident_id}/merge")
def merge(incident_id: Id, decision: Merge, request: Request):
    """A person puts two incidents together."""

    def action(db):
        one, other = members(db, incident_id), members(db, decision.other_incident_id)
        evidence = {"messages": sorted({message for _, message in one + other})}
        link_id = incidents.merge_incidents(
            db, one[0][0], other[0][0], decision.note, evidence, decision.resolved_by
        )
        return {"link_id": link_id, "incident_id": incidents.incident_of(db, one[0][0])}

    return change(request, action)


@router.post("/incidents/{incident_id}/decide")
def decide(incident_id: Id, decision: IncidentDecision, request: Request):
    """A person marks an incident as false, closed or open. New danger opens it again."""

    def action(db):
        reports = [report for report, _ in members(db, incident_id)]
        db.execute(
            "INSERT INTO incident_decisions (incident_id, outcome, report_ids, resolved_by, note)"
            " VALUES (%s, %s, %s, %s, %s)",
            [incident_id, decision.outcome, reports, decision.resolved_by, decision.note],
        )

    change(request, action)
    return {"incident_id": incident_id, "outcome": decision.outcome}


@router.get("/questions")
def list_questions(request: Request, limit: Annotated[int, Field(ge=1, le=500)] = 100):
    """Pairs of messages that may be about the same people, oldest first."""
    with request.app.state.pool.connection() as db, db.cursor(row_factory=dict_row) as rows:
        return rows.execute(
            """
            SELECT q.id AS question_id, q.reason, q.evidence, q.created_at,
                   a.incident_id, b.incident_id AS other_incident_id,
                   jsonb_build_array(
                       jsonb_build_object('message_id', m.external_id, 'text', mt.text,
                                          'received_at', m.received_at),
                       jsonb_build_object('message_id', n.external_id, 'text', nt.text,
                                          'received_at', n.received_at)) AS messages,
                   (SELECT jsonb_build_object('answer', answer, 'reason', reason,
                                              'quotes', quotes, 'model', model)
                    FROM match_advice WHERE question_id = q.id
                    ORDER BY id DESC LIMIT 1) AS advice
            FROM match_questions q
            JOIN incident_reports a ON a.report_id = q.report_id
            JOIN incident_reports b ON b.report_id = q.other_id
            JOIN extracted_reports ra ON ra.id = q.report_id
            JOIN extractions ea ON ea.id = ra.extraction_id
            JOIN messages m ON m.id = ea.message_id
            JOIN message_texts mt ON mt.message_id = m.id
            JOIN extracted_reports rb ON rb.id = q.other_id
            JOIN extractions eb ON eb.id = rb.extraction_id
            JOIN messages n ON n.id = eb.message_id
            JOIN message_texts nt ON nt.message_id = n.id
            WHERE q.answer IS NULL AND a.incident_id <> b.incident_id
            ORDER BY q.id LIMIT %s
            """,
            [limit],
        ).fetchall()


@router.post("/questions/{question_id}/answer")
def answer(question_id: Id, reply: Answer, request: Request):
    """Say whether two messages are about the same people. "same" merges them."""
    try:
        link_id = change(
            request,
            lambda db: incidents.answer_question(
                db, question_id, reply.answer, reply.resolved_by, reply.note
            ),
        )
    except LookupError:
        raise HTTPException(404, "There is no question with this id.") from None
    return {"question_id": question_id, "answer": reply.answer, "link_id": link_id}
