"""One group of people in one message, with its possible places, read for comparing."""

from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property

from psycopg.rows import dict_row

from common.message_words import details_of


@dataclass(frozen=True)
class Place:
    """One possible place for a report, from the location worker."""

    osm_id: str
    name: str
    type: str
    lat: float
    lon: float
    circle: int
    confidence: str


@dataclass
class Report:
    """What one message says about one group of people. None means it did not say."""

    id: int
    message_id: int
    received_at: datetime
    text: str = ""
    external_id: str = ""
    source: str = "sms"
    sender_id: str | None = None
    people_min: int | None = None
    people_max: int | None = None
    has_children: bool | None = None
    has_elderly: bool | None = None
    has_limited_mobility: bool | None = None
    place_words: list = field(default_factory=list)
    needs: list = field(default_factory=list)
    danger: int | None = None
    places: list = field(default_factory=list)  # best first
    evidence: list = field(default_factory=list)

    @cached_property
    def details(self):
        return details_of(self.place_words, [place.name for place in self.places])

    @property
    def people(self):
        """(least, most), or None if the message gave no number."""
        low, high = self.people_min, self.people_max
        if low is None and high is None:
            return None
        return (low if low is not None else high, high if high is not None else low)


SELECT = """
    SELECT r.id, e.message_id, m.external_id, m.source, m.sender_id, m.received_at,
           t.text, r.people_min, r.people_max, r.has_children, r.has_elderly,
           r.has_limited_mobility, r.place_words, r.needs, r.danger, r.evidence,
           coalesce(l.places, '[]') AS places
    FROM extracted_reports r
    JOIN extractions e ON e.id = r.extraction_id
    JOIN messages m ON m.id = e.message_id
    JOIN message_texts t ON t.message_id = m.id
    LEFT JOIN LATERAL (
        SELECT (SELECT jsonb_agg(jsonb_build_object(
                    'osm_id', osm_id, 'name', name, 'type', type,
                    'lat', ST_Y(point::geometry), 'lon', ST_X(point::geometry),
                    'circle', circle_metres, 'confidence', confidence) ORDER BY rank)
                FROM location_candidates WHERE result_id = n.id) AS places
        FROM location_results n WHERE n.report_id = r.id ORDER BY n.id DESC LIMIT 1
    ) l ON true
    WHERE r.id = ANY(%s) ORDER BY m.received_at, r.id
"""


def load_reports(db, ids):
    """The reports with these ids, oldest message first."""
    with db.cursor(row_factory=dict_row) as rows:
        found = rows.execute(SELECT, [list(ids)]).fetchall()
    return [Report(**row | {"places": [Place(**p) for p in row["places"]]}) for row in found]
