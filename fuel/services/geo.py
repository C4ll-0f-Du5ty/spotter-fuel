"""Geospatial helpers: haversine distance and point-to-polyline projection.

The projection routine is what lets the API use **exactly one** routing call:
we fetch the route geometry once, then map thousands of fuel stations onto that
geometry locally with NumPy / SciPy instead of asking the routing service for a
detour to every station.
"""

from __future__ import annotations

import numpy as np

EARTH_RADIUS_MILES = 3958.7613
MILES_PER_DEG_LAT = 69.0547
MILES_PER_DEG_LON_AT_EQUATOR = 69.1720


def haversine_miles(
    lat1: np.ndarray | float,
    lon1: np.ndarray | float,
    lat2: np.ndarray | float,
    lon2: np.ndarray | float,
) -> np.ndarray:
    """Great-circle distance in miles.  Vectorised over NumPy arrays."""
    lat1_r = np.radians(lat1)
    lat2_r = np.radians(lat2)
    dlat = lat2_r - lat1_r
    dlon = np.radians(np.asarray(lon2) - np.asarray(lon1))
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1_r) * np.cos(lat2_r) * np.sin(dlon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def cumulative_distances_miles(lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    """Cumulative along-route distance (miles) at every vertex."""
    if len(lats) == 0:
        return np.zeros(0)
    segment = haversine_miles(lats[:-1], lons[:-1], lats[1:], lons[1:])
    return np.concatenate(([0.0], np.cumsum(segment)))


def _project_chunk(
    route_x: np.ndarray,
    route_y: np.ndarray,
    route_lat: np.ndarray,
    cumulative: np.ndarray,
    seg_len: np.ndarray,
    point_x: np.ndarray,
    point_y: np.ndarray,
    k: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Vectorised projection of a chunk of points onto the polyline."""
    from scipy.spatial import cKDTree

    tree = cKDTree(np.column_stack([route_x, route_y]))
    n_vertices = len(route_x)
    k = min(k, n_vertices)
    _, vertex_idx = tree.query(np.column_stack([point_x, point_y]), k=k)
    if k == 1:
        vertex_idx = vertex_idx[:, None]

    # For each nearby vertex consider the two segments that touch it.
    last_segment = n_vertices - 2
    seg_a = np.clip(vertex_idx - 1, 0, last_segment)
    seg_b = np.clip(vertex_idx, 0, last_segment)
    seg_idx = np.concatenate([seg_a, seg_b], axis=1)  # (m, 2k)

    ax, ay = route_x[seg_idx], route_y[seg_idx]
    bx, by = route_x[seg_idx + 1], route_y[seg_idx + 1]

    qx, qy = point_x[:, None], point_y[:, None]
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    safe = np.where(denom > 1e-12, denom, 1.0)
    t = np.clip(((qx - ax) * dx + (qy - ay) * dy) / safe, 0.0, 1.0)
    t = np.where(denom > 1e-12, t, 0.0)

    fx, fy = ax + t * dx, ay + t * dy
    dist = np.hypot(qx - fx, qy - fy)

    best = np.argmin(dist, axis=1)
    rows = np.arange(len(point_x))
    best_segment = seg_idx[rows, best]
    best_t = t[rows, best]
    offset = dist[rows, best]
    along = cumulative[best_segment] + best_t * seg_len[best_segment]
    return along, offset


def project_points_to_polyline(
    route_lonlat: np.ndarray,
    points_latlng: np.ndarray,
    *,
    k: int = 12,
    chunk_size: int = 4096,
) -> tuple[np.ndarray, np.ndarray]:
    """Project points onto a route.

    Args:
        route_lonlat: ``(n, 2)`` array of ``[lon, lat]`` route vertices.
        points_latlng: ``(m, 2)`` array of ``[lat, lon]`` points.
        k: nearby route vertices to inspect per point.
        chunk_size: controls peak memory.

    Returns:
        ``(along_miles, offset_miles)`` arrays aligned with ``points_latlng``.
    """
    route = np.asarray(route_lonlat, dtype=float)
    points = np.asarray(points_latlng, dtype=float)
    if len(points) == 0:
        empty = np.zeros(0)
        return empty, empty
    if len(route) < 2:
        # Degenerate route: fall back to distance to the single vertex.
        lat = route[0, 1] if len(route) else 0.0
        lon = route[0, 0] if len(route) else 0.0
        offset = haversine_miles(points[:, 0], points[:, 1], lat, lon)
        return np.zeros(len(points)), offset

    route_lat, route_lon = route[:, 1], route[:, 0]
    seg_len = haversine_miles(route_lat[:-1], route_lon[:-1], route_lat[1:], route_lon[1:])
    cumulative = np.concatenate(([0.0], np.cumsum(seg_len)))

    ref_lat = float(np.mean(route_lat))
    miles_per_deg_lon = MILES_PER_DEG_LON_AT_EQUATOR * np.cos(np.radians(ref_lat))
    route_x = route_lon * miles_per_deg_lon
    route_y = route_lat * MILES_PER_DEG_LAT

    point_x = points[:, 1] * miles_per_deg_lon
    point_y = points[:, 0] * MILES_PER_DEG_LAT

    along_parts: list[np.ndarray] = []
    offset_parts: list[np.ndarray] = []
    for start in range(0, len(points), chunk_size):
        stop = start + chunk_size
        along, offset = _project_chunk(
            route_x,
            route_y,
            route_lat,
            cumulative,
            seg_len,
            point_x[start:stop],
            point_y[start:stop],
            k,
        )
        along_parts.append(along)
        offset_parts.append(offset)
    return np.concatenate(along_parts), np.concatenate(offset_parts)


def decimate_polyline(coords: list[list[float]], max_points: int = 3000) -> list[list[float]]:
    """Evenly reduce a polyline for compact responses while keeping its shape.

    The full-resolution geometry is still used for station matching; only the
    payload sent to the client is reduced.
    """
    if len(coords) <= max_points:
        return coords
    step = (len(coords) - 1) / (max_points - 1)
    indices = [round(i * step) for i in range(max_points)]
    indices[-1] = len(coords) - 1
    return [coords[i] for i in indices]
