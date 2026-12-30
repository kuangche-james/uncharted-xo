"""Taipei City membership for AirBox. See docs/research/taipei-city-boundary.md."""

import hashlib
import json
from functools import cache
from importlib.resources import files
from itertools import pairwise

_SHA256 = "e89c278850877417a2d41d24615d277b944bf84c9489314357019502ba2467f5"
_SCALE = 1_000_000_000  # Match the bundled GeoJSON's nine decimal places.
_BAND = _SCALE // 100  # A hundredth of a degree of latitude.
type _Edge = tuple[int, int, int, int]


@cache
def _edges_by_latitude() -> dict[int, list[_Edge]]:
    """Index the single closed ring once. Each edge belongs to every band it touches."""
    text = files("analytics").joinpath("taipei.geojson").read_text(encoding="utf-8")
    # An empty or truncated ring would silently remove stored readings during upgrade.
    if hashlib.sha256(text.encode()).hexdigest() != _SHA256:
        raise ValueError("taipei.geojson does not match the pinned Taipei City boundary")
    data = json.loads(text)
    (feature,) = data["features"]
    (ring,) = feature["geometry"]["coordinates"]
    points = ((round(lon * _SCALE), round(lat * _SCALE)) for lon, lat in ring)
    bands: dict[int, list[_Edge]] = {}
    for a, b in pairwise(points):
        (x1, y1), (x2, y2) = (a, b) if a[1] <= b[1] else (b, a)
        for band in range(y1 // _BAND, y2 // _BAND + 1):
            bands.setdefault(band, []).append((x1, y1, x2, y2))
    return bands


def in_taipei_city(lat: float, lon: float) -> bool:
    """Include the boundary. Inside, a ray to the east crosses the ring an odd number of times."""
    x, y = round(lon * _SCALE), round(lat * _SCALE)
    inside = False
    for x1, y1, x2, y2 in _edges_by_latitude().get(y // _BAND, ()):
        if y1 <= y <= y2:
            # Edges run south to north, so a positive cross product puts the edge to the east.
            cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
            if cross == 0 and min(x1, x2) <= x <= max(x1, x2):
                return True
            # Count the lower endpoint only, so a shared vertex never creates a false crossing.
            if y < y2 and cross > 0:
                inside = not inside
    return inside
