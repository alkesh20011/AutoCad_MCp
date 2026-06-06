"""
Wall Junction Solver for AutoCAD MCP Server.

When walls meet at corners or T-intersections, their polyline boundaries overlap,
creating messy intersections that look unprofessional. This module detects wall
intersections and calculates clean trimmed/extended endpoints.

Junction Types:
  L-corner: Two walls meet at a right angle corner
  T-intersection: One wall terminates into the face of another
  Cross: Two walls intersect, all four ends continue past the intersection

The solver operates on wall centerlines (axis lines), computes intersection points,
then recalculates the 4-corner polyline vertices for each wall at the junction.
"""

import math
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("WallSolver")

# Tolerance for point equality and intersection detection
EPSILON = 0.1  # mm


def _line_segment_intersection(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    p4: Tuple[float, float],
) -> Optional[Tuple[float, float, float, float]]:
    """
    Computes the intersection of line segment p1-p2 and line segment p3-p4.
    Returns (x, y, t, u) where:
        (x, y) is the intersection point
        t is the parameter along p1-p2 (0=p1, 1=p2)
        u is the parameter along p3-p4 (0=p3, 1=p4)
    Returns None if lines are parallel or don't intersect.
    
    Uses extended line intersection (not clamped to segment) so walls that almost
    but don't quite reach can still be extended to meet.
    """
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4

    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-10:
        return None  # Parallel or coincident

    len1 = math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)
    len2 = math.sqrt((x4 - x3) ** 2 + (y4 - y3) ** 2)
    if len1 > 1e-10 and len2 > 1e-10:
        sin_theta = abs(denom) / (len1 * len2)
        if sin_theta < 1e-5:
            return None

    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / denom

    x = x1 + t * (x2 - x1)
    y = y1 + t * (y2 - y1)

    return x, y, t, u


def _wall_to_centerline(vertices: List[List[float]]) -> Optional[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """
    Extracts the centerline (axis) of a wall from its 4-corner polyline vertices.
    Assumes the draw_wall() convention: v0-v1 is one face, v2-v3 is opposite face.
    Returns (start, end) of centerline as 2D tuples.
    """
    if len(vertices) < 4:
        return None

    v = vertices
    # Centerline start: midpoint of v0 and v3
    start = ((v[0][0] + v[3][0]) / 2, (v[0][1] + v[3][1]) / 2)
    # Centerline end: midpoint of v1 and v2
    end = ((v[1][0] + v[2][0]) / 2, (v[1][1] + v[2][1]) / 2)
    return start, end


def _wall_thickness_from_vertices(vertices: List[List[float]]) -> float:
    """Calculates wall thickness from the 4-corner polyline vertices."""
    if len(vertices) < 2:
        return 200.0  # Default

    # Distance between v0 and v3 (perpendicular span)
    dx = vertices[3][0] - vertices[0][0]
    dy = vertices[3][1] - vertices[0][1]
    return math.sqrt(dx * dx + dy * dy)


def _build_wall_polyline_vertices(
    centerline_start: Tuple[float, float],
    centerline_end: Tuple[float, float],
    thickness: float,
    z: float = 0.0,
) -> List[List[float]]:
    """
    Builds 4-corner polyline vertices for a wall given its centerline and thickness.
    Returns [p1, p2, p3, p4] in the draw_wall() convention.
    """
    x1, y1 = centerline_start
    x2, y2 = centerline_end

    dx = x2 - x1
    dy = y2 - y1
    length = math.sqrt(dx * dx + dy * dy)
    if length < EPSILON:
        return []

    # Unit vector along wall
    ux, uy = dx / length, dy / length
    # Orthogonal unit vector (perpendicular)
    ox = -uy * (thickness / 2.0)
    oy = ux * (thickness / 2.0)

    p1 = [x1 + ox, y1 + oy, z]
    p2 = [x2 + ox, y2 + oy, z]
    p3 = [x2 - ox, y2 - oy, z]
    p4 = [x1 - ox, y1 - oy, z]
    return [p1, p2, p3, p4]


def classify_junction(
    t: float,
    u: float,
    tolerance: float = 0.05,
) -> str:
    """
    Classifies the junction type based on parametric intersection positions.
    
    t: position along wall A (0=start, 1=end)
    u: position along wall B (0=start, 1=end)
    
    Returns: "L", "T_A_end", "T_B_end", "cross", "none"
    """
    import math
    # Guard against NaN or infinite inputs — treat as cross junction
    if not math.isfinite(t) or not math.isfinite(u):
        return "cross"

    a_at_end = abs(t) < tolerance or abs(t - 1.0) < tolerance
    b_at_end = abs(u) < tolerance or abs(u - 1.0) < tolerance

    if a_at_end and b_at_end:
        return "L"  # Corner — both walls meet at endpoints
    elif a_at_end and not b_at_end:
        return "T_A_end"  # Wall A terminates into Wall B
    elif not a_at_end and b_at_end:
        return "T_B_end"  # Wall B terminates into Wall A
    else:
        return "cross"  # Both walls cross each other



def solve_wall_junctions(
    walls: List[Dict[str, Any]],
    junction_types_filter: str = "auto",
) -> List[Dict[str, Any]]:
    """
    Analyzes and solves wall junctions for a list of wall entities.
    
    Args:
        walls: List of wall entity dicts (from query_entities). Each must have 'vertices'.
        junction_types_filter: "auto" to handle all, or "L", "T", "cross" to filter.
        
    Returns:
        List of updated entity dicts with corrected vertices, preserving handles.
        Only returns entities that were modified.
    """
    modified: Dict[str, Dict[str, Any]] = {}
    working_walls = {w["handle"]: w for w in walls if w.get("vertices") and len(w["vertices"]) >= 4}

    handles = list(working_walls.keys())

    for i in range(len(handles)):
        for j in range(i + 1, len(handles)):
            h_a = handles[i]
            h_b = handles[j]

            wall_a = working_walls[h_a]
            wall_b = working_walls[h_b]

            cl_a = _wall_to_centerline(wall_a["vertices"])
            cl_b = _wall_to_centerline(wall_b["vertices"])

            if cl_a is None or cl_b is None:
                continue

            x1, y1 = cl_a[0]
            x2, y2 = cl_a[1]
            x3, y3 = cl_b[0]
            x4, y4 = cl_b[1]

            dx1 = x2 - x1
            dy1 = y2 - y1
            l1 = math.sqrt(dx1 * dx1 + dy1 * dy1)

            dx2 = x4 - x3
            dy2 = y4 - y3
            l2 = math.sqrt(dx2 * dx2 + dy2 * dy2)

            if l1 < 1e-10 or l2 < 1e-10:
                continue

            denom = dx1 * dy2 - dy1 * dx2
            sin_theta = abs(denom) / (l1 * l2)

            if sin_theta < 1e-5:
                # Parallel handling
                perp_dist = abs((x1 - x3) * dy2 - (y1 - y3) * dx2) / l2
                if perp_dist < 1.0:
                    t3 = ((x3 - x1) * dx1 + (y3 - y1) * dy1) / (l1 * l1)
                    t4 = ((x4 - x1) * dx1 + (y4 - y1) * dy1) / (l1 * l1)
                    t_min, t_max = min(t3, t4), max(t3, t4)
                    
                    if t_max > 0.0 and t_min < 1.0:
                        o_mid = (max(0.0, t_min) + min(1.0, t_max)) / 2.0
                        P_mid = (x1 + o_mid * dx1, y1 + o_mid * dy1)
                        
                        new_cl_a_start, new_cl_a_end = cl_a[0], cl_a[1]
                        new_cl_b_start, new_cl_b_end = cl_b[0], cl_b[1]
                        
                        if t_min >= 0.0 and t_max <= 1.0:
                            new_cl_b_start = P_mid
                            new_cl_b_end = P_mid
                        elif t_min <= 0.0 and t_max >= 1.0:
                            new_cl_a_start = P_mid
                            new_cl_a_end = P_mid
                        else:
                            if o_mid < 0.5:
                                new_cl_a_start = P_mid
                            else:
                                new_cl_a_end = P_mid
                            
                            u_mid = ((P_mid[0] - x3) * dx2 + (P_mid[1] - y3) * dy2) / (l2 * l2)
                            if u_mid < 0.5:
                                new_cl_b_start = P_mid
                            else:
                                new_cl_b_end = P_mid
                        
                        thick_a = _wall_thickness_from_vertices(wall_a["vertices"])
                        thick_b = _wall_thickness_from_vertices(wall_b["vertices"])
                        z_a = wall_a["vertices"][0][2] if wall_a["vertices"] else 0.0
                        z_b = wall_b["vertices"][0][2] if wall_b["vertices"] else 0.0
                        
                        new_verts_a = _build_wall_polyline_vertices(new_cl_a_start, new_cl_a_end, thick_a, z_a)
                        new_verts_b = _build_wall_polyline_vertices(new_cl_b_start, new_cl_b_end, thick_b, z_b)
                        
                        updated_a = dict(working_walls[h_a])
                        updated_a["vertices"] = new_verts_a
                        working_walls[h_a] = updated_a
                        modified[h_a] = updated_a

                        updated_b = dict(working_walls[h_b])
                        updated_b["vertices"] = new_verts_b
                        working_walls[h_b] = updated_b
                        modified[h_b] = updated_b
                continue

            result = _line_segment_intersection(cl_a[0], cl_a[1], cl_b[0], cl_b[1])
            if result is None:
                continue

            ix, iy, t, u = result

            # Only process intersections within or near the wall segments
            # Allow 50% extension beyond endpoints to catch walls that nearly meet
            if not (-0.5 <= t <= 1.5) or not (-0.5 <= u <= 1.5):
                continue

            junction = classify_junction(t, u)
            if junction == "none":
                continue

            if junction_types_filter != "auto" and not junction.startswith(junction_types_filter.upper()):
                continue

            logger.debug(f"Junction detected: {junction} between {h_a} and {h_b} at ({ix:.1f}, {iy:.1f})")

            thick_a = _wall_thickness_from_vertices(wall_a["vertices"])
            thick_b = _wall_thickness_from_vertices(wall_b["vertices"])
            z = wall_a["vertices"][0][2] if wall_a["vertices"] else 0.0

            cl_a_start, cl_a_end = cl_a
            cl_b_start, cl_b_end = cl_b

            # Compute new centerline endpoints at intersection point
            new_cl_a_start = cl_a_start
            new_cl_a_end = cl_a_end
            new_cl_b_start = cl_b_start
            new_cl_b_end = cl_b_end

            if junction == "L":
                # Both walls terminate at the corner — trim to intersection
                # t near 1 → end of A meets B; t near 0 → start of A meets B
                if abs(t - 1.0) < 0.5:
                    new_cl_a_end = (ix, iy)
                else:
                    new_cl_a_start = (ix, iy)

                if abs(u - 1.0) < 0.5:
                    new_cl_b_end = (ix, iy)
                else:
                    new_cl_b_start = (ix, iy)

            elif junction == "T_A_end":
                # Wall A terminates into Wall B — trim/extend A to intersection
                if abs(t - 1.0) < 0.5:
                    new_cl_a_end = (ix, iy)
                else:
                    new_cl_a_start = (ix, iy)
                # Wall B is NOT trimmed — it continues through

            elif junction == "T_B_end":
                # Wall B terminates into Wall A — trim/extend B to intersection
                if abs(u - 1.0) < 0.5:
                    new_cl_b_end = (ix, iy)
                else:
                    new_cl_b_start = (ix, iy)
                # Wall A is NOT trimmed

            elif junction == "cross":
                # Both walls cross — keep them both but no vertex changes needed
                # (Cross junctions in architectural drawings are usually intentional)
                continue

            # Rebuild wall polyline vertices from new centerlines
            new_verts_a = _build_wall_polyline_vertices(new_cl_a_start, new_cl_a_end, thick_a, z)
            new_verts_b = _build_wall_polyline_vertices(new_cl_b_start, new_cl_b_end, thick_b, z)

            if new_verts_a:
                updated_a = dict(working_walls[h_a])
                updated_a["vertices"] = new_verts_a
                working_walls[h_a] = updated_a
                modified[h_a] = updated_a

            if new_verts_b:
                updated_b = dict(working_walls[h_b])
                updated_b["vertices"] = new_verts_b
                working_walls[h_b] = updated_b
                modified[h_b] = updated_b

    return list(modified.values())
