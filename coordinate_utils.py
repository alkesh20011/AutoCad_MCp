"""
Coordinate Mapping and Snapping Utilities for AutoCAD Agent-Driven Workflows.

Bridges the gap between LLM spatial reasoning (coarse/qualitative) and AutoCAD's
strict absolute coordinate requirements.

Bug Fix (B2): Line 178 original had `angle_deg = math.to_degrees = math.degrees(angle_rad)`
which monkey-patched the math module. Fixed to `angle_deg = math.degrees(angle_rad)`.
"""

import math
from typing import Any, Dict, List, Optional, Tuple


def snap_point_to_grid(
    point: Tuple[float, float, float],
    grid_x: float,
    grid_y: float,
) -> Tuple[float, float, float]:
    """
    Snaps a 3D point to the nearest grid intersection.
    
    Args:
        point: (x, y, z) coordinate to snap
        grid_x: Grid interval along X axis (e.g. 1000.0 for 1m structural grid)
        grid_y: Grid interval along Y axis
        
    Returns:
        (snapped_x, snapped_y, z) — Z is preserved unchanged
    """
    x, y, z = point
    if grid_x <= 0 or grid_y <= 0:
        raise ValueError(f"Grid spacing must be positive. Got grid_x={grid_x}, grid_y={grid_y}")
    snapped_x = round(x / grid_x) * grid_x
    snapped_y = round(y / grid_y) * grid_y
    return (snapped_x, snapped_y, z)


def calculate_relative_point(
    base_point: Tuple[float, float, float],
    distance: float,
    angle_degrees: float,
) -> Tuple[float, float, float]:
    """
    Calculates a point at a given distance and angle from a base point.
    
    Args:
        base_point: (x, y, z) origin
        distance: Distance from origin
        angle_degrees: Angle in degrees (0=East/+X, 90=North/+Y, CCW positive)
        
    Returns:
        (x, y, z) of the new point (Z preserved from base_point)
    """
    x, y, z = base_point
    angle_rad = math.radians(angle_degrees)
    new_x = x + distance * math.cos(angle_rad)
    new_y = y + distance * math.sin(angle_rad)
    return (new_x, new_y, z)


def get_distance(
    p1: Tuple[float, float, float],
    p2: Tuple[float, float, float],
) -> float:
    """Calculates Euclidean 3D distance between two points."""
    return math.sqrt((p1[0] - p2[0]) ** 2 + (p1[1] - p2[1]) ** 2 + (p1[2] - p2[2]) ** 2)


def get_distance_2d(
    p1: Tuple[float, ...],
    p2: Tuple[float, ...],
) -> float:
    """Calculates 2D Euclidean distance, ignoring Z."""
    return math.sqrt((p1[0] - p2[0]) ** 2 + (p1[1] - p2[1]) ** 2)


def find_closest_point_on_segment(
    point: Tuple[float, float, float],
    seg_start: Tuple[float, float, float],
    seg_end: Tuple[float, float, float],
) -> Tuple[Tuple[float, float, float], float]:
    """
    Finds the closest point on line segment [seg_start, seg_end] to a given point.
    
    Returns:
        (closest_point, distance_to_closest_point)
    """
    px, py, _ = point
    sx, sy, sz = seg_start
    ex, ey, _ = seg_end

    dx = ex - sx
    dy = ey - sy

    if dx * dx + dy * dy < 1e-12:
        return (seg_start, 0.0)
    else:
        # Projection factor t: clamped to [0,1] to stay on segment
        t = ((px - sx) * dx + (py - sy) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        closest = (sx + t * dx, sy + t * dy, sz)

    dist = get_distance(point, closest)
    return closest, dist


def get_polygon_area(vertices: List[Tuple[float, float]]) -> float:
    """
    Calculates the area of a polygon using the Shoelace formula.
    
    Args:
        vertices: List of (x, y) tuples in order (CW or CCW)
        
    Returns:
        Area (always positive)
    """
    n = len(vertices)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += vertices[i][0] * vertices[j][1]
        area -= vertices[j][0] * vertices[i][1]
    return abs(area) / 2.0


def get_polygon_centroid(vertices: List[Tuple[float, float]]) -> Tuple[float, float]:
    """
    Calculates the centroid (geometric center) of a polygon.
    
    Args:
        vertices: List of (x, y) tuples
        
    Returns:
        (cx, cy) centroid coordinates
    """
    n = len(vertices)
    if n == 0:
        return (0.0, 0.0)
    if n == 1:
        return (vertices[0][0], vertices[0][1])
    if n == 2:
        return ((vertices[0][0] + vertices[1][0]) / 2, (vertices[0][1] + vertices[1][1]) / 2)

    area = get_polygon_area(vertices)
    if area < 1e-10:
        # Degenerate polygon — return simple average
        cx = sum(v[0] for v in vertices) / n
        cy = sum(v[1] for v in vertices) / n
        return (cx, cy)

    cx = cy = 0.0
    for i in range(n):
        j = (i + 1) % n
        cross = vertices[i][0] * vertices[j][1] - vertices[j][0] * vertices[i][1]
        cx += (vertices[i][0] + vertices[j][0]) * cross
        cy += (vertices[i][1] + vertices[j][1]) * cross

    factor = 1.0 / (6.0 * area)
    return (abs(cx * factor), abs(cy * factor))


def snap_to_entities(
    point: Tuple[float, float, float],
    entities: List[Dict[str, Any]],
    snap_modes: List[str],
    tolerance: float = 10.0,
) -> Tuple[Tuple[float, float, float], Optional[Dict[str, Any]], Optional[str]]:
    """
    Snaps a point to the nearest characteristic point on nearby entities.
    
    Supported snap modes:
    - "endpoint": polyline vertices, line start/end, block insertion points
    - "midpoint": midpoints of line segments
    - "center": circle/arc centers
    - "insertion": block insertion points (alias for endpoint on blocks)
    
    Args:
        point: The query point to snap from
        entities: List of entity dicts from query_entities()
        snap_modes: List of active snap modes
        tolerance: Maximum snap distance
        
    Returns:
        (snapped_point, snapped_entity, snap_mode_name)
        Returns (original_point, None, None) if nothing is within tolerance.
    """
    best_point = point
    best_dist = tolerance
    best_entity = None
    best_mode = None

    for entity in entities:
        ent_type = entity.get("type", "").lower()
        candidates: List[Tuple[str, Tuple[float, float, float]]] = []

        if ent_type == "line":
            start = tuple(entity.get("start", [0.0, 0.0, 0.0]))
            end = tuple(entity.get("end", [0.0, 0.0, 0.0]))
            if "endpoint" in snap_modes:
                candidates.append(("endpoint", start))
                candidates.append(("endpoint", end))
            if "midpoint" in snap_modes:
                mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, (start[2] + end[2]) / 2)
                candidates.append(("midpoint", mid))

        elif ent_type == "polyline":
            vertices = [tuple(v) for v in entity.get("vertices", [])]
            if not vertices:
                continue
            if "endpoint" in snap_modes:
                for v in vertices:
                    candidates.append(("endpoint", v))
            if "midpoint" in snap_modes:
                segs = len(vertices) - 1
                is_closed = entity.get("closed", False)
                if is_closed:
                    segs += 1
                for i in range(segs):
                    v1 = vertices[i]
                    v2 = vertices[(i + 1) % len(vertices)]
                    mid = ((v1[0] + v2[0]) / 2, (v1[1] + v2[1]) / 2, (v1[2] + v2[2]) / 2)
                    candidates.append(("midpoint", mid))

        elif ent_type in ("circle", "arc"):
            center = tuple(entity.get("center", [0.0, 0.0, 0.0]))
            if "center" in snap_modes:
                candidates.append(("center", center))

        elif ent_type == "block":
            ins_pt = tuple(entity.get("insertion_point", [0.0, 0.0, 0.0]))
            if "insertion" in snap_modes or "endpoint" in snap_modes:
                candidates.append(("insertion", ins_pt))

        for mode, candidate_pt in candidates:
            d = get_distance(point, candidate_pt)
            if d < best_dist:
                best_dist = d
                best_point = candidate_pt
                best_entity = entity
                best_mode = mode

    return best_point, best_entity, best_mode


def align_block_to_wall(
    wall_start: Tuple[float, float, float],
    wall_end: Tuple[float, float, float],
    block_offset_ratio: float,
    wall_thickness: float,
    block_width: float,
    side: str = "center",
) -> Tuple[Tuple[float, float, float], float]:
    """
    Calculates the insertion point and rotation angle for a block (door/window)
    placed along a wall segment.
    
    Args:
        wall_start: (x, y, z) start of wall centerline
        wall_end: (x, y, z) end of wall centerline
        block_offset_ratio: Position along wall, 0.0=start, 0.5=middle, 1.0=end
        wall_thickness: Wall perpendicular thickness
        block_width: Block width along wall axis (used for context, not offset calc)
        side: "center" (on axis), "left" (offset left), "right" (offset right)
        
    Returns:
        (insertion_point, rotation_degrees)
        Rotation angle follows AutoCAD convention: 0=East, CCW positive.
    """
    x1, y1, z1 = wall_start
    x2, y2, _ = wall_end

    dx = x2 - x1
    dy = y2 - y1
    wall_len = math.sqrt(dx * dx + dy * dy)

    if wall_len < 1e-6:
        return wall_start, 0.0

    angle_rad = math.atan2(dy, dx)
    # BUG FIX (B2): Previously was `angle_deg = math.to_degrees = math.degrees(angle_rad)`
    # which monkey-patched the math module. Now correctly:
    angle_deg = math.degrees(angle_rad)

    # Position along the wall centerline
    target_dist = wall_len * block_offset_ratio
    cx = x1 + target_dist * math.cos(angle_rad)
    cy = y1 + target_dist * math.sin(angle_rad)

    # Perpendicular offset for side placement
    ortho_angle = angle_rad + math.pi / 2.0
    offset_dist = 0.0
    if side == "left":
        offset_dist = wall_thickness / 2.0
    elif side == "right":
        offset_dist = -wall_thickness / 2.0

    ins_x = cx + offset_dist * math.cos(ortho_angle)
    ins_y = cy + offset_dist * math.sin(ortho_angle)

    return (ins_x, ins_y, z1), angle_deg


def calculate_wall_corners(
    start: Tuple[float, float, float],
    end: Tuple[float, float, float],
    thickness: float,
) -> List[List[float]]:
    """
    Calculates the 4 corner vertices of a wall polyline from its centerline and thickness.
    Returns [p1, p2, p3, p4] where p1-p2 is one face and p3-p4 is the other.
    """
    x1, y1, z = start[0], start[1], start[2]
    x2, y2 = end[0], end[1]

    dx = x2 - x1
    dy = y2 - y1
    length = math.sqrt(dx * dx + dy * dy)
    if length < 1e-6:
        raise ValueError("Wall start and end points are identical — length is zero.")

    # Unit wall direction
    ux = dx / length
    uy = dy / length

    # Perpendicular offset for wall thickness
    ox = -uy * (thickness / 2.0)
    oy = ux * (thickness / 2.0)

    p1 = [x1 + ox, y1 + oy, z]
    p2 = [x2 + ox, y2 + oy, z]
    p3 = [x2 - ox, y2 - oy, z]
    p4 = [x1 - ox, y1 - oy, z]
    return [p1, p2, p3, p4]


# ---------------------------------------------------------------------------
# Phase 5: Advanced Drafting Geometry (Pure Python)
# ---------------------------------------------------------------------------

def _line_intersection_2d(
    p1: Tuple[float, float], p2: Tuple[float, float],
    p3: Tuple[float, float], p4: Tuple[float, float],
    infinite_lines: bool = False
) -> Optional[Tuple[float, float]]:
    """
    Finds the intersection of two 2D lines/segments.
    Returns (x, y) or None if parallel/non-intersecting.
    """
    x1, y1 = p1[0], p1[1]
    x2, y2 = p2[0], p2[1]
    x3, y3 = p3[0], p3[1]
    x4, y4 = p4[0], p4[1]

    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-10:
        return None  # Parallel

    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den

    if infinite_lines or (0.0 - 1e-6 <= t <= 1.0 + 1e-6 and 0.0 - 1e-6 <= u <= 1.0 + 1e-6):
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def offset_segment(
    p1: Tuple[float, float, float], 
    p2: Tuple[float, float, float], 
    distance: float
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """
    Offsets a single line segment by `distance`. 
    Positive distance is to the "right" (looking from p1 to p2).
    """
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    length = math.sqrt(dx * dx + dy * dy)
    if length < 1e-10:
        return p1, p2
    
    # Perpendicular vector to the right
    nx = (dy / length) * distance
    ny = (-dx / length) * distance

    return (
        (p1[0] + nx, p1[1] + ny, p1[2]),
        (p2[0] + nx, p2[1] + ny, p2[2])
    )


def offset_points(
    points: List[Tuple[float, float, float]], 
    distance: float, 
    is_closed: bool = False
) -> List[Tuple[float, float, float]]:
    """
    Calculates the offset vertices of a polyline.
    Handles miter joints at vertices. Does not handle complex self-intersections.
    """
    if len(points) < 2:
        return points

    # Offset each segment
    segments = []
    for i in range(len(points) - 1):
        segments.append(offset_segment(points[i], points[i+1], distance))
    if is_closed:
        segments.append(offset_segment(points[-1], points[0], distance))

    result = []
    miter_limit = 4.0 * abs(distance)
    
    # Find intersections of adjacent offset segments to form the new vertices
    for i in range(len(segments)):
        seg1 = segments[i]
        seg2 = segments[(i + 1) % len(segments)] if is_closed else None
        
        if i == 0 and not is_closed:
            result.append(seg1[0])
            
        if seg2:
            # Intersect seg1 and seg2 as infinite lines to find the corner
            intersect = _line_intersection_2d(
                (seg1[0][0], seg1[0][1]), (seg1[1][0], seg1[1][1]),
                (seg2[0][0], seg2[0][1]), (seg2[1][0], seg2[1][1]),
                infinite_lines=True
            )
            if intersect:
                orig_pt = points[(i+1) % len(points)]
                dist_val = math.sqrt((orig_pt[0] - intersect[0])**2 + (orig_pt[1] - intersect[1])**2)
                if dist_val > miter_limit:
                    result.append(seg1[1])
                    result.append(seg2[0])
                else:
                    result.append((intersect[0], intersect[1], orig_pt[2]))
            else:
                # Parallel (collinear) segments
                result.append(seg1[1])
        else:
            if i < len(segments) - 1:
                seg2_open = segments[i+1]
                intersect = _line_intersection_2d(
                    (seg1[0][0], seg1[0][1]), (seg1[1][0], seg1[1][1]),
                    (seg2_open[0][0], seg2_open[0][1]), (seg2_open[1][0], seg2_open[1][1]),
                    infinite_lines=True
                )
                if intersect:
                    orig_pt = points[i+1]
                    dist_val = math.sqrt((orig_pt[0] - intersect[0])**2 + (orig_pt[1] - intersect[1])**2)
                    if dist_val > miter_limit:
                        result.append(seg1[1])
                        result.append(seg2_open[0])
                    else:
                        result.append((intersect[0], intersect[1], orig_pt[2]))
                else:
                    result.append(seg1[1])
            else:
                result.append(seg1[1])

    return result


def trim_segment(
    segment: Tuple[Tuple[float, float, float], Tuple[float, float, float]],
    cutting_edge: Tuple[Tuple[float, float, float], Tuple[float, float, float]],
    keep_point: Tuple[float, float, float]
) -> Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float]]]:
    """
    Trims `segment` using `cutting_edge`.
    `keep_point` determines which side of the segment to keep.
    Returns the new trimmed segment, or None if no valid trim.
    """
    intersect = _line_intersection_2d(
        (segment[0][0], segment[0][1]), (segment[1][0], segment[1][1]),
        (cutting_edge[0][0], cutting_edge[0][1]), (cutting_edge[1][0], cutting_edge[1][1]),
        infinite_lines=True
    )
    if not intersect:
        return None
        
    ix, iy = intersect
    z = segment[0][2] if len(segment[0]) > 2 else 0.0
    int_pt = (ix, iy, z)
    
    # Check if intersection actually falls on the segment
    dist1 = get_distance(segment[0], int_pt)
    dist2 = get_distance(segment[1], int_pt)
    seg_len = get_distance(segment[0], segment[1])
    if dist1 + dist2 > seg_len + 1e-5:
        return None # Intersection is outside the segment
        
    # Ensure keep_point is 3D
    kp = (keep_point[0], keep_point[1], keep_point[2] if len(keep_point) > 2 else 0.0)
        
    # Which end to keep? Compare distance from keep_point to original endpoints
    d_to_p1 = get_distance(kp, segment[0])
    d_to_p2 = get_distance(kp, segment[1])
    
    if d_to_p1 < d_to_p2:
        return (segment[0], int_pt)
    else:
        return (int_pt, segment[1])


def extend_segment(
    segment: Tuple[Tuple[float, float, float], Tuple[float, float, float]],
    boundary_edge: Tuple[Tuple[float, float, float], Tuple[float, float, float]]
) -> Optional[Tuple[Tuple[float, float, float], Tuple[float, float, float]]]:
    """
    Extends `segment` to intersect `boundary_edge`.
    Returns the new extended segment, or None if they don't intersect.
    For degenerate (zero-length) segments, returns the segment unchanged.
    """
    # Guard: exactly degenerate segment (true zero-length) — cannot extend, return unchanged
    dx0 = segment[1][0] - segment[0][0]
    dy0 = segment[1][1] - segment[0][1]
    if dx0 * dx0 + dy0 * dy0 == 0.0:
        return segment

    intersect = _line_intersection_2d(
        (segment[0][0], segment[0][1]), (segment[1][0], segment[1][1]),
        (boundary_edge[0][0], boundary_edge[0][1]), (boundary_edge[1][0], boundary_edge[1][1]),
        infinite_lines=True
    )
    if not intersect:
        return None

        
    ix, iy = intersect
    z = segment[0][2] if len(segment[0]) > 2 else 0.0
    int_pt = (ix, iy, z)
    
    p0 = segment[0]
    p1 = segment[1]
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    denom = dx * dx + dy * dy
    if denom < 1e-12:
        # Near-degenerate segment — cannot compute parametric position, return None
        return None

        
    t = ((ix - p0[0]) * dx + (iy - p0[1]) * dy) / denom
    if t < -1e-6:
        return (int_pt, segment[1])
    elif t > 1.0 + 1e-6:
        return (segment[0], int_pt)
    else:
        return segment

