"""The incident worker: puts each saved report in an incident.

It uses fixed rules, so it runs free:
    python -m workers.incidents
"""

import logging
import os
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg_pool import ConnectionPool

from common import incidents
from common.report import load_reports
from workers.grouping import FAR_APART, RULES_VERSION, TIME_GAP, choose

log = logging.getLogger("incidents")

LOOK_AGAIN = 2  # seconds to wait when there is nothing to do

# The oldest message first. A report waits until the location worker has seen it.
# If a person redid a message's facts, only their version counts.
NEXT_REPORT = """
    SELECT r.id FROM extracted_reports r
    JOIN extractions e ON e.id = r.extraction_id
    JOIN messages m ON m.id = e.message_id
    WHERE r.id <> ALL(%s)
      AND NOT EXISTS (SELECT FROM incident_reports WHERE report_id = r.id)
      AND EXISTS (SELECT FROM location_results WHERE report_id = r.id)
      AND e.id = (SELECT id FROM extractions WHERE message_id = m.id
                  ORDER BY made_by = 'person' DESC, id DESC LIMIT 1)
      AND NOT EXISTS (SELECT FROM incident_reports ir
                      JOIN extracted_reports o ON o.id = ir.report_id
                      JOIN extractions oe ON oe.id = o.extraction_id
                      WHERE oe.message_id = m.id AND oe.id <> e.id)
    ORDER BY m.received_at, r.id LIMIT 1
"""

# Incidents that are near in time, and either near in space, from the same sender,
# or without a known place on one side.
NEARBY = """
    WITH new AS (
        SELECT m.received_at, m.sender_id,
               ARRAY(SELECT c.point FROM location_candidates c WHERE c.result_id =
                     (SELECT max(id) FROM location_results WHERE report_id = r.id)) AS points
        FROM extracted_reports r JOIN extractions e ON e.id = r.extraction_id
        JOIN messages m ON m.id = e.message_id WHERE r.id = %(id)s
    ), recent AS (
        SELECT ir.incident_id, ir.report_id, m.sender_id
        FROM new, messages m
        JOIN extractions e ON e.message_id = m.id
        JOIN extracted_reports r ON r.extraction_id = e.id
        JOIN incident_reports ir ON ir.report_id = r.id
        WHERE m.received_at BETWEEN new.received_at - %(gap)s AND new.received_at + %(gap)s
    ), close AS (
        SELECT DISTINCT recent.incident_id FROM new, recent
        LEFT JOIN location_candidates c ON c.result_id =
            (SELECT max(id) FROM location_results WHERE report_id = recent.report_id)
        WHERE recent.sender_id = new.sender_id OR c.point IS NULL OR new.points = '{}'
           OR EXISTS (SELECT FROM unnest(new.points) AS p (point)
                      WHERE ST_DWithin(p.point, c.point, %(far)s))
    )
    SELECT ir.incident_id, array_agg(ir.report_id)
    FROM close JOIN incident_reports ir USING (incident_id) GROUP BY 1 ORDER BY 1
"""


def nearby_incidents(db, report_id):
    """{incident id: its reports, oldest first}"""
    rows = db.execute(NEARBY, {"id": report_id, "gap": TIME_GAP, "far": FAR_APART}).fetchall()
    reports = {r.id: r for r in load_reports(db, [id for _, ids in rows for id in ids])}
    return {incident: [r for id, r in reports.items() if id in set(ids)] for incident, ids in rows}


def place_report(db, report_id):
    """Join or start an incident for one report, and save any questions."""
    (new,) = load_reports(db, [report_id])
    choice = choose(new, nearby_incidents(db, report_id))
    if choice.join:
        found = choice.comparison
        incidents.join_incident(
            db, report_id, found.matched.id, found.reason, found.evidence, RULES_VERSION
        )
        return "joined"
    incidents.start_incident(db, report_id)
    for _, found in choice.questions:
        incidents.ask(db, report_id, found.matched.id, found.reason, found.evidence, RULES_VERSION)
    return "asked" if choice.questions else "started"


class IncidentWorker:
    def __init__(self, pool):
        self.pool = pool
        self.failed = set()  # tried again after a restart

    def run_once(self):
        """Handle one report. Returns what happened, or None if there is nothing to do."""
        report_id = None
        try:
            # The incident, its merge and its questions are saved together, or not at all.
            with self.pool.connection() as db:
                incidents.lock(db)
                row = db.execute(NEXT_REPORT, [list(self.failed)]).fetchone()
                if row is None:
                    return None
                report_id = row[0]
                result = place_report(db, report_id)
        except psycopg.OperationalError:
            raise
        except Exception:
            if report_id is None:
                raise
            # One bad report must not stop the others.
            log.exception("Report %s could not be placed", report_id)
            self.failed.add(report_id)
            return "failed"
        log.info("Report %s: %s", report_id, result)
        return result

    def run(self):
        while True:
            try:
                result = self.run_once()
            except psycopg.OperationalError as error:
                log.error("The database is not available: %s", error)
                result = None
            if result is None:
                time.sleep(LOOK_AGAIN)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    with ConnectionPool(
        os.environ["DATABASE_URL"],
        min_size=1,
        timeout=5,
        check=ConnectionPool.check_connection,
    ) as pool:
        log.info("Looking for reports without an incident. Press Ctrl+C to stop.")
        try:
            IncidentWorker(pool).run()
        except KeyboardInterrupt:
            log.info("Stopped.")


if __name__ == "__main__":
    main()
