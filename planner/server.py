"""A small server for the dashboard. Needs no database, no Docker and no internet.

Start it with: python -m planner.server
"""

import mimetypes
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from planner.desk import Desk, Refused
from planner.plan import NoPlan
from planner.sample import SampleDay

DASHBOARD = Path(__file__).resolve().parents[1] / "web" / "built"
PORT = 8010

# Some Windows computers label .js files as plain text, and browsers then refuse them.
mimetypes.add_type("text/javascript", ".js")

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


def create_app(make_day=SampleDay, dashboard=DASHBOARD):
    app = FastAPI(title="CrisisFusion dashboard (sample data)")
    # Other websites open in the same browser must not be able to reach this server.
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )
    lock = threading.RLock()

    def start_day():
        app.state.day = day = make_day()
        app.state.desk = Desk(day, day.boats, day.network)
        app.state.change = {"cause": "The first message arrived.", "lines": []}

    start_day()

    @app.exception_handler(Refused)
    def refused(request: Request, error: Refused):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(NoPlan)
    def no_plan(request: Request, error: NoPlan):
        return JSONResponse({"detail": str(error)}, status_code=503)

    def state():
        day, desk = app.state.day, app.state.desk
        plan, warnings = desk.plan(), desk.warnings()
        return {
            "now": day.now(),
            "message_number": day.shown,
            "message_count": len(day.messages),
            "newest_message_id": day.messages[day.shown - 1]["message_id"],
            "incidents": day.incidents(),
            "boats": [
                b.model_dump()
                | {
                    "position": day.network.points[b.at],
                    "available": b.boat_id not in desk.unavailable(),
                }
                for b in desk.boats
            ],
            "links": [
                {
                    "link_id": id,
                    "ends": ends,
                    "points": [day.network.points[name] for name in ends],
                    "blocked": id in desk.blocked(),
                }
                for id, ends in day.network.links.items()
            ],
            "points": day.network.points,
            "plan": asdict(plan) | {"version": plan.version},
            "dispatches": [
                asdict(d) | {"warning": warnings.get(d.number)} for d in desk.dispatches()
            ],
            "log": [asdict(d) for d in desk.log],
            "last_change": app.state.change,
        }

    def change(cause, action):
        """Do one thing, then note how the suggested plan moved."""
        with lock:
            before = app.state.desk.plan()
            decision = action()
            after = app.state.desk.plan()
            app.state.change = {
                "cause": cause or decision.text,
                "lines": describe_changes(before, after, app.state.day.incidents()),
            }
            return state()

    @app.get("/api/state")
    def show_state():
        with lock:
            return state()

    @app.post("/api/next-message")
    def next_message(body: Body):
        """Play the next invented message. It can change the plan, never a dispatch."""

        def action():
            try:
                app.state.day.next_message()
            except ValueError as error:
                raise Refused(str(error)) from None

        with lock:
            coming = app.state.day.messages[app.state.day.shown :][:1]
            cause = f"{coming[0]['message_id']} arrived." if coming else None
            return change(cause, action)

    @app.post("/api/start-over")
    def start_over(body: Body):
        """Go back to the first message and forget every decision."""
        with lock:
            start_day()
            return state()

    @app.post("/api/approve")
    def approve(body: Approve):
        return change(None, lambda: app.state.desk.approve(**body.model_dump()))

    @app.post("/api/reject")
    def reject(body: Reject):
        return change(None, lambda: app.state.desk.reject(**body.model_dump()))

    @app.post("/api/block-route")
    def block_route(body: BlockRoute):
        return change(None, lambda: app.state.desk.block_route(**body.model_dump()))

    @app.post("/api/undo-merge")
    def undo_merge(body: UndoMerge):
        return change(None, lambda: app.state.desk.undo_merge(**body.model_dump()))

    @app.post("/api/undo")
    def undo(body: Undo):
        return change(None, lambda: app.state.desk.undo(**body.model_dump()))

    if dashboard.is_dir():
        app.mount("/", StaticFiles(directory=dashboard, html=True))
    return app


def main():
    print(f"\nOpen http://127.0.0.1:{PORT} in your browser. Press Ctrl+C here to stop.\n")
    uvicorn.run(create_app(), host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
