"""The dashboard's server.

An invented morning, with no database, Docker or internet:
    python -m planner.server
The incidents in your main database, while the API and workers run:
    python -m planner.server --database
For the whole system in one window, see planner/demo.py.
"""

import argparse
import json
import mimetypes
import os
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import psycopg
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from api.decisions import AnyDecision
from api.voice import recording_reply
from planner.desk import Desk, Refused
from planner.plan import NoPlan
from planner.practice import results
from planner.sample import SampleDay, simulated_boats
from planner.saved import DatabaseDay

DASHBOARD = Path(__file__).resolve().parents[1] / "web" / "built"
PORT = 8010

# Some Windows computers label .js files as plain text, and browsers then refuse them.
mimetypes.add_type("text/javascript", ".js")


def online_address():
    """This page's own address on GitHub Codespaces, or None on your own computer."""
    name = os.environ.get("CODESPACE_NAME")
    domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN")
    return f"{name}-{PORT}.{domain}" if name and domain else None


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Signed(Body):
    by: Name


class Approve(Signed):
    boat_id: str
    incident_id: str
    plan_version: str


class Reject(Approve):
    why: Literal["not_this_boat", "boat_unavailable", "check_first"]
    note: Annotated[str, StringConstraints(max_length=500)] | None = None


class BlockRoute(Signed):
    link_id: str
    reason: Reason


class UndoMerge(Signed):
    incident_id: str
    message_id: str
    reason: Reason


class Answer(Signed):
    question_id: int
    same: bool
    reason: Reason


class Undo(Signed):
    number: int


def describe_changes(before, after, incidents):
    """Say in words how the suggested boats differ between two plans."""

    def boats(plan):
        result = {}
        for s in plan.suggestions:
            result.setdefault(s.incident_id, []).append(s.boat_id)
        return {id: " and ".join(sorted(names)) for id, names in result.items()}

    old, new = boats(before), boats(after)
    names = {i.incident_id: i.place_name or "place not stated" for i in incidents}
    lines = []
    for id in sorted(old.keys() | new.keys()):
        label = f"{id} ({names.get(id, 'no longer an incident')})"
        if id not in old:
            lines.append(f"{new[id]} is now suggested for {label}.")
        elif id not in new:
            lines.append(f"{old[id]} is no longer suggested for {label}.")
        elif old[id] != new[id]:
            lines.append(f"{label} now gets {new[id]} instead of {old[id]}.")
    return lines


def sample_desk():
    day = SampleDay()
    return Desk(day, day.boats, day.network)


def create_app(desk=None, dashboard=DASHBOARD):
    desk = desk or sample_desk()
    day, network = desk.source, desk.network
    # Only a prepared day has a "Next message" button. Real messages come by themselves.
    replay = hasattr(day, "next_message")
    can_practise = hasattr(day, "open_practice")

    app = FastAPI(title="CrisisFusion dashboard")
    # Other websites open in the same browser must not be able to reach this server.
    # The online copy has one address more. GitHub lets only its owner open that.
    online = online_address()
    own_names = ["127.0.0.1", "localhost", "testserver"] + ([online] if online else [])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=own_names)
    lock = threading.RLock()
    app.state.plan = None  # the last plan that was shown
    app.state.change = {"cause": "The dashboard was opened.", "lines": []}

    @app.exception_handler(Refused)
    def refused(request: Request, error: Refused):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(NoPlan)
    def no_plan(request: Request, error: NoPlan):
        return JSONResponse({"detail": str(error)}, status_code=503)

    @app.exception_handler(psycopg.OperationalError)
    def database_down(request: Request, error: psycopg.OperationalError):
        detail = "The database is not answering. Is Docker Desktop running?"
        return JSONResponse({"detail": detail}, status_code=503)

    def position():
        """How far a prepared day is, and how long after this message the next one came."""
        shown, gap = day.shown, None
        if shown < len(day.messages):
            times = [
                datetime.fromisoformat(m["received_at"])
                for m in day.messages[max(shown - 1, 0) : shown + 1]
            ]
            gap = max((times[-1] - times[0]).total_seconds(), 0)
        return {
            "number": shown,
            "count": len(day.messages),
            "seconds_to_next": gap,
            "can_practise": can_practise,
            "practice": getattr(day, "practice", None),
        }

    def pairs(plan):
        return {(s.boat_id, s.incident_id) for s in plan.suggestions}

    def state(cause=None):
        """Everything the page shows. cause: what was just done, if anything."""
        plan, warnings, incidents = desk.plan(), desk.warnings(), day.incidents()
        before, app.state.plan = app.state.plan, plan
        if cause and online:
            print(cause, flush=True)  # GitHub may stop a computer that looks unused
        if before and (cause or pairs(before) != pairs(plan)):
            app.state.change = {
                "cause": cause or "New information came in.",
                "lines": describe_changes(before, plan, incidents),
            }
        unavailable, blocked = desk.unavailable(), desk.blocked()
        return {
            "now": day.now(),
            "replay": position() if replay else None,
            "saved": desk.records.saved,
            "newest_message": day.newest_message(),
            "incidents": incidents,
            "questions": day.questions(),
            "waiting": day.waiting(),
            "boats": [
                b.model_dump()
                | {
                    "position": network.points[b.at],
                    "available": b.boat_id not in unavailable,
                }
                for b in desk.boats
            ],
            "links": [
                {
                    "link_id": id,
                    "ends": ends,
                    "points": [network.points[name] for name in ends],
                    "blocked": id in blocked,
                }
                for id, ends in network.links.items()
            ],
            "points": network.points,
            "plan": asdict(plan) | {"version": plan.version},
            "dispatches": [
                asdict(d) | {"warning": warnings.get(d.number)} for d in desk.dispatches()
            ],
            "log": [asdict(d) for d in desk.log],
            "last_change": app.state.change,
        }

    def change(action):
        """One decision and the new picture. If anything fails, nothing is saved."""
        with lock, desk.session(write=True):
            return state(action().text)

    @app.get("/api/state")
    def show_state():
        with lock, desk.session():
            return state()

    @app.get("/api/messages/{id}/recording")
    def play_recording(id: Annotated[int, Field(ge=1, lt=2**63)]):
        with lock:
            name = day.recording(id)
        return recording_reply(name)

    @app.post("/api/review/{review_id}")
    def answer_message(review_id: Annotated[int, Field(ge=1, lt=2**63)], decision: AnyDecision):
        """What a person decided about a waiting message. It never makes a dispatch."""
        with lock:
            try:
                message_id = day.resolve(review_id, decision)
            except ValueError as problem:
                raise Refused(str(problem)) from None
            if replay:
                day.catch_up()  # the demo has no other program that reads the answer
            with desk.session():
                return state(f"{message_id} was checked by {decision.resolved_by}.")

    if replay:

        @app.post("/api/next-message")
        def next_message(body: Body):
            """Play the next message. It can change the plan, never a dispatch."""
            with lock:
                try:
                    day.next_message()
                except ValueError as error:
                    raise Refused(str(error)) from None
                with desk.session():
                    return state(f"{day.newest_message()['message_id']} arrived.")

        @app.post("/api/start-over")
        def start_over(body: Body):
            """Go back to the beginning and forget every decision about this day."""
            with lock:
                desk.start_over()
                with desk.session():
                    return state("The day started over.")

    if can_practise:

        @app.post("/api/practice")
        def open_practice(file: dict):
            """Play the messages in this file instead. Opening it again continues it."""
            with lock:
                try:
                    day.open_practice(file)
                except ValueError as problem:
                    raise Refused(str(problem)) from None
                app.state.plan = None
                with desk.session():
                    return state(f"The practice {day.practice} was opened.")

        @app.get("/api/results")
        def save_results():
            """Everything that happened, as one file to download."""
            with lock:
                found = json.dumps(jsonable_encoder(results(day)), ensure_ascii=False, indent=1)
            return Response(
                found,
                media_type="application/json",
                headers={"Content-Disposition": 'attachment; filename="practice-results.json"'},
            )

    @app.post("/api/approve")
    def approve(body: Approve):
        return change(lambda: desk.approve(**body.model_dump()))

    @app.post("/api/reject")
    def reject(body: Reject):
        return change(lambda: desk.reject(**body.model_dump()))

    @app.post("/api/block-route")
    def block_route(body: BlockRoute):
        return change(lambda: desk.block_route(**body.model_dump()))

    @app.post("/api/undo-merge")
    def undo_merge(body: UndoMerge):
        return change(lambda: desk.undo_merge(**body.model_dump()))

    @app.post("/api/answer")
    def answer(body: Answer):
        return change(lambda: desk.answer(**body.model_dump()))

    @app.post("/api/undo")
    def undo(body: Undo):
        return change(lambda: desk.undo(**body.model_dump()))

    if dashboard.is_dir():
        app.mount("/", StaticFiles(directory=dashboard, html=True))
    return app


def serve(app):
    if not online_address():  # there, windows/launch.py shows the right address
        print(f"\nOpen http://127.0.0.1:{PORT} in your browser. Press Ctrl+C here to stop.\n")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


def main():
    parser = argparse.ArgumentParser(description="The CrisisFusion dashboard.")
    parser.add_argument(
        "--database", action="store_true", help="show the incidents in your main database"
    )
    if not parser.parse_args().database:
        serve(create_app())
        return
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    with ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        timeout=5,
        check=ConnectionPool.check_connection,
    ) as pool:
        day = DatabaseDay(pool)
        serve(create_app(Desk(day, *simulated_boats(), records=day)))


if __name__ == "__main__":
    main()
