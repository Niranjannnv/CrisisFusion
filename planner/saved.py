"""Incidents and decisions from the database, for the desk and the dashboard.

Merges are changed through common/incidents.py, so the dashboard, the API and the
incident worker all follow the same rules.
"""

from contextlib import contextmanager
from datetime import UTC, datetime

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from common import incidents, recordings, reviews
from common.pictures import build
from planner.desk import Decision
from planner.models import Evidence, Incident


# The names used in the facts, as the dashboard's form calls them.
PLAIN_WORDS = {
    "a phrase in place_words is not in the message": "these place words are not in the message",
    "people_min is above people_max": '"at least" is above "at most"',
    "report ": "Group ",
}


def shown(number):
    return None if number is None else f"I-{number}"


def number(shown_id):
    if shown_id is None:
        return None
    if not (shown_id.startswith("I-") and shown_id[2:].isdecimal()):
        raise ValueError(f"There is no incident called {shown_id}.")
    return int(shown_id[2:])


def allowed(change, *values):
    try:
        return change(*values)
    except incidents.CannotDo as problem:
        raise ValueError(str(problem)) from None


class DatabaseDay:
    """The incidents (IncidentSource) and the decisions (like desk.Memory)."""

    saved = True

    def __init__(self, pool):
        self.pool = pool
        self.db = None  # the connection of the open session

    @contextmanager
    def session(self, write=False):
        """One transaction. A session opened inside another one is part of it."""
        if self.db:
            yield
            return
        with self.pool.connection() as db:
            if write:
                incidents.lock(db)  # nobody else can change incidents meanwhile
            else:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            self.db = db
            try:
                yield
            finally:
                self.db = None

    def now(self):
        # Whole minutes, so the plan does not change every second.
        return datetime.now(UTC).replace(second=0, microsecond=0)

    def as_of(self):
        return datetime.now(UTC)

    def newest_message(self):
        with self.session():
            return self._rows(
                "SELECT external_id AS message_id, text, received_at"
                " FROM messages m JOIN message_texts t ON t.message_id = m.id WHERE text IS NOT NULL"
                " ORDER BY received_at DESC, id DESC LIMIT 1"
            )

    # Messages that wait for a person

    def waiting(self):
        with self.session():
            return reviews.overview(self.db)

    def resolve(self, review_id, decision):
        with self.session(write=True):
            try:
                return reviews.resolve(self.db, review_id, decision)["message_id"]
            except reviews.CannotResolve as problem:
                text = str(problem)
                for name, words in PLAIN_WORDS.items():
                    text = text.replace(name, words)
                raise ValueError(text) from None

    def recording(self, id):
        with self.session():
            return recordings.name_of(self.db, id)

    # Incidents

    def incidents(self):
        with self.session():
            return [self._incident(picture) for picture in build(self.db, as_of=self.as_of())]

    @staticmethod
    def _incident(picture):
        names = Incident.model_fields.keys() - {"incident_id", "messages", "possible_matches"}
        return Incident(
            incident_id=shown(picture["incident_id"]),
            possible_matches=[shown(id) for id in picture["possible_matches"]],
            messages=[
                Evidence(
                    can_undo_merge=message["link_id"] is not None,
                    **{
                        name: message[name]
                        for name in ("message_id", "text", "source", "received_at", "role")
                    },
                    reason=message["reason"],
                )
                for message in picture["messages"]
            ],
            **{name: picture[name] for name in names},
        )

    def current_id(self, incident_id):
        """An incident stays with the report that started it, wherever that is now."""
        with self.session():
            row = self.db.execute(
                "SELECT r.incident_id FROM incidents i"
                " JOIN incident_reports r ON r.report_id = i.first_report_id WHERE i.id = %s",
                [number(incident_id)],
            ).fetchone()
            return shown(row[0]) if row else incident_id

    def undo_merge(self, incident_id, message_id, by, reason):
        links = self.db.execute(
            """
            SELECT g.id FROM incident_reports r
            JOIN extracted_reports x ON x.id = r.report_id
            JOIN extractions e ON e.id = x.extraction_id
            JOIN messages m ON m.id = e.message_id
            LEFT JOIN merges g ON g.report_id = r.report_id AND g.undone_at IS NULL
            WHERE r.incident_id = %s AND m.external_id = %s
            """,
            [number(incident_id), message_id],
        ).fetchall()
        if not links:
            raise ValueError(f"{message_id} is not in {incident_id}.")
        if len(links) > 1:
            raise ValueError(f"{message_id} is in {incident_id} more than once. Use the API page.")
        merge_id = links[0][0]
        if merge_id is None:
            raise ValueError(f"{message_id} started this incident, so there is no merge to undo.")
        split_off = allowed(incidents.undo_merge, self.db, merge_id, by, reason)
        return {"other_incident_id": shown(split_off), "merge_id": merge_id}

    def put_back(self, decision, by, reason):
        report_id, joined_to, evidence = self.db.execute(
            "SELECT report_id, joined_to, evidence FROM merges WHERE id = %s", [decision.merge_id]
        ).fetchone()
        allowed(incidents.merge_incidents, self.db, joined_to, report_id, reason, evidence, by)

    # Unclear pairs

    def questions(self):
        with self.session():
            found = self._rows(
                """
                SELECT q.id AS question_id, q.reason,
                       a.incident_id, b.incident_id AS other_incident_id,
                       m.external_id AS message_id, mt.text,
                       n.external_id AS other_message_id, nt.text AS other_text
                FROM match_questions q
                JOIN incident_reports a ON a.report_id = q.report_id
                JOIN incident_reports b ON b.report_id = q.other_id
                JOIN extracted_reports x ON x.id = q.report_id
                JOIN extractions e ON e.id = x.extraction_id
                JOIN messages m ON m.id = e.message_id
                JOIN message_texts mt ON mt.message_id = m.id
                JOIN extracted_reports y ON y.id = q.other_id
                JOIN extractions f ON f.id = y.extraction_id
                JOIN messages n ON n.id = f.message_id
                JOIN message_texts nt ON nt.message_id = n.id
                WHERE q.answer IS NULL AND a.incident_id <> b.incident_id ORDER BY q.id
                """,
                many=True,
            )
        for row in found:
            row["incident_id"] = shown(row["incident_id"])
            row["other_incident_id"] = shown(row["other_incident_id"])
        return found

    def answer(self, question_id, same, by, reason):
        question = next((q for q in self.questions() if q["question_id"] == question_id), None)
        if not question:
            raise ValueError("This question is no longer open.")
        merge_id = allowed(
            incidents.answer_question,
            self.db,
            question_id,
            "same" if same else "different",
            by,
            reason,
        )
        return {
            "incident_id": question["incident_id"],
            "other_incident_id": question["other_incident_id"],
            "merge_id": merge_id,
        }

    def undo_answer(self, decision, by, reason):
        allowed(incidents.undo_merge, self.db, decision.merge_id, by, reason)

    # Decisions

    def decisions(self):
        with self.session():
            rows = self._rows(
                """
                SELECT d.id AS number, d.kind, d.person AS by, d.decided_for AS at,
                       d.summary AS text, d.reason, d.boat_id, d.incident_id, d.message_id,
                       d.route_id AS link_id, d.undoes, u.id AS undone_by, d.other_incident_id,
                       d.merge_id, d.plan_version, d.suggestion
                FROM boat_decisions d LEFT JOIN boat_decisions u ON u.undoes = d.id ORDER BY d.id
                """,
                many=True,
            )
        return [
            Decision(
                **row
                | {
                    "incident_id": shown(row["incident_id"]),
                    "other_incident_id": shown(row["other_incident_id"]),
                }
            )
            for row in rows
        ]

    def add(self, decision):
        id = self.db.execute(
            """
            INSERT INTO boat_decisions
                (kind, person, decided_for, summary, reason, boat_id, incident_id,
                 other_incident_id, message_id, merge_id, route_id, plan_version,
                 suggestion, undoes)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
            """,
            [
                decision.kind,
                decision.by,
                decision.at,
                decision.text,
                decision.reason,
                decision.boat_id,
                number(decision.incident_id),
                number(decision.other_incident_id),
                decision.message_id,
                decision.merge_id,
                decision.link_id,
                decision.plan_version,
                decision.suggestion and Jsonb(decision.suggestion),
                decision.undoes,
            ],
        ).fetchone()[0]
        return next(d for d in self.decisions() if d.number == id)

    def forget(self):
        """Saved decisions are never forgotten."""

    def _rows(self, query, many=False):
        with self.db.cursor(row_factory=dict_row) as rows:
            rows.execute(query)
            return rows.fetchall() if many else rows.fetchone()
