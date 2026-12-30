"""An invented water network: village points joined by straight links.

The village points are real, from data/map/alappuzha_places.json and
OpenStreetMap. The links are made up. Never use them to steer a boat.
"""

import heapq
import math
from dataclasses import dataclass

FARTHEST_KM = 5  # a guess: beyond this, a place is not reachable from the network


def distance_km(a, b):
    """Straight-line distance between two (lat, lon) points."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


@dataclass(frozen=True)
class Route:
    km: float
    points: tuple  # (lat, lon) pairs, from the boat to the incident


class Network:
    def __init__(self, points, links):
        """points: name -> (lat, lon). links: link id -> (name, name)."""
        self.points = points
        self.links = links
        for link_id, ends in links.items():
            missing = [name for name in ends if name not in points]
            if missing:
                raise ValueError(f"{link_id} uses unknown points: {missing}")

    def route(self, start, target, blocked=()):
        """The shortest open route to a (lat, lon) target, or None if there is none."""
        last, gap = min(
            ((name, distance_km(point, target)) for name, point in self.points.items()),
            key=lambda pair: (pair[1], pair[0]),
        )
        if gap > FARTHEST_KM:
            return None

        neighbours = {name: [] for name in self.points}
        for link_id, (a, b) in self.links.items():
            if link_id not in blocked:
                km = distance_km(self.points[a], self.points[b])
                neighbours[a].append((b, km))
                neighbours[b].append((a, km))

        queue, done = [(0.0, start, (start,))], set()
        while queue:
            km, name, path = heapq.heappop(queue)
            if name == last:
                return Route(km + gap, (*(self.points[n] for n in path), tuple(target)))
            if name in done:
                continue
            done.add(name)
            for other, step in neighbours[name]:
                if other not in done:
                    heapq.heappush(queue, (km + step, other, (*path, other)))
        return None
