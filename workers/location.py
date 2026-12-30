"""The location worker: finds places for saved facts that have no location yet.

It uses fixed rules and the saved map, so it runs free:
    python -m workers.location
"""

import logging
import os
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg_pool import ConnectionPool

from workers.matcher import RULES_VERSION, match

log = logging.getLogger("location")

LOOK_AGAIN = 2  # seconds to wait when there is nothing to do
NO_MAP_WAIT = 30


class LocationWorker:
    def __init__(self, pool):
        self.pool = pool
        self.failed = set()  # tried again after a restart

    def run_once(self):
        """Handle one report. Returns what happened, or None if there is nothing to do."""
        with self.pool.connection() as db:
            map_date = db.execute(
                "SELECT max(map_date) FROM places WHERE EXISTS (SELECT FROM place_names)"
            ).fetchone()[0]
            if map_date is None:
                return "no map"  # saving "not on the map" now would be wrong
            report = db.execute(
                """
                SELECT r.id, r.place_words FROM extracted_reports r
                WHERE r.id <> ALL(%s) AND NOT EXISTS (
                    SELECT FROM location_results l
                    WHERE l.report_id = r.id AND l.rules_version = %s AND l.map_date = %s
                )
                ORDER BY r.id LIMIT 1
                """,
                [list(self.failed), RULES_VERSION, map_date],
            ).fetchone()
        if report is None:
            return None

        report_id, place_words = report
        try:
            # The result and its candidates are saved together, or not at all.
            with self.pool.connection() as db:
                return self.locate(db, report_id, place_words, map_date)
        except psycopg.OperationalError:
            raise
        except Exception:
            # One bad report must not stop the others.
            log.exception("Report %s could not be located", report_id)
            self.failed.add(report_id)
            return "failed"

    def locate(self, db, report_id, place_words, map_date):
        found = match(db, place_words)
        row = db.execute(
            "INSERT INTO location_results (report_id, rules_version, map_date, note)"
            " VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
            [report_id, RULES_VERSION, map_date, found.note],
        ).fetchone()
        if row is None:
            return "skipped"  # another worker was faster
        for rank, c in enumerate(found.candidates, start=1):
            db.execute(
                """
                INSERT INTO location_candidates
                    (result_id, rank, osm_id, name, type, point, circle_metres,
                     confidence, reason)
                VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s, %s, %s)
                """,
                [row[0], rank, c.osm_id, c.name, c.type, c.lon, c.lat, c.circle]
                + [c.confidence, c.reason],
            )
        log.info("Report %s: %s", report_id, found.note or f"{len(found.candidates)} places")
        return "located"

    def run(self):
        while True:
            try:
                result = self.run_once()
            except psycopg.OperationalError as error:
                log.error("The database is not available: %s", error)
                result = None
            if result == "no map":
                log.error("No map yet. Run: python -m workers.map_data load")
                time.sleep(NO_MAP_WAIT)
            elif result is None:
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
        log.info("Looking for reports without a location. Press Ctrl+C to stop.")
        try:
            LocationWorker(pool).run()
        except KeyboardInterrupt:
            log.info("Stopped.")


if __name__ == "__main__":
    main()
