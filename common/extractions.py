"""Saves the facts from one extraction, made by the model or by a person."""

from psycopg.types.json import Jsonb


def save_reports(db, extraction_id, reports):
    for position, report in enumerate(reports, start=1):
        values = report.model_dump()
        values["evidence"] = Jsonb(values["evidence"])
        db.execute(
            """
            INSERT INTO extracted_reports
                (extraction_id, position, people_min, people_max, has_children,
                 has_elderly, has_limited_mobility, place_words, needs, danger,
                 danger_and_time_words, evidence)
            VALUES (%(extraction_id)s, %(position)s, %(people_min)s, %(people_max)s,
                    %(has_children)s, %(has_elderly)s, %(has_limited_mobility)s,
                    %(place_words)s, %(needs)s, %(danger)s,
                    %(danger_and_time_words)s, %(evidence)s)
            """,
            values | {"extraction_id": extraction_id, "position": position},
        )
