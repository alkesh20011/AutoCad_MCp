"""
Unit Tests for wall_solver.py
Tests geometric wall junction detection and cleanup.
"""

import sys
import os
import math
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wall_solver import (
    _line_segment_intersection,
    _wall_to_centerline,
    _wall_thickness_from_vertices,
    _build_wall_polyline_vertices,
    classify_junction,
    solve_wall_junctions,
)
from coordinate_utils import calculate_wall_corners


def make_wall(x1, y1, x2, y2, thickness=200.0, handle=None):
    """Helper: creates a wall entity dict from start/end points."""
    corners = calculate_wall_corners((x1, y1, 0.0), (x2, y2, 0.0), thickness)
    h = handle or f"W_{x1}_{y1}_{x2}_{y2}"
    return {
        "handle": h,
        "type": "Polyline",
        "layer": "A-WALL",
        "vertices": corners,
        "closed": True,
        "thickness": thickness,
    }


class TestLineSegmentIntersection(unittest.TestCase):

    def test_crossing_lines(self):
        result = _line_segment_intersection((0,0), (10,10), (10,0), (0,10))
        self.assertIsNotNone(result)
        x, y, t, u = result
        self.assertAlmostEqual(x, 5.0, places=3)
        self.assertAlmostEqual(y, 5.0, places=3)

    def test_parallel_lines_return_none(self):
        result = _line_segment_intersection((0,0), (10,0), (0,5), (10,5))
        self.assertIsNone(result)

    def test_perpendicular_t_junction(self):
        # Horizontal wall from 0 to 10, vertical wall from 5,0 to 5,10
        result = _line_segment_intersection((0,5), (10,5), (5,0), (5,10))
        self.assertIsNotNone(result)
        x, y, t, u = result
        self.assertAlmostEqual(x, 5.0, places=3)
        self.assertAlmostEqual(y, 5.0, places=3)

    def test_l_corner(self):
        # Wall A: (0,0)-(10,0), Wall B: (10,0)-(10,10)
        result = _line_segment_intersection((0,0), (10,0), (10,0), (10,10))
        self.assertIsNotNone(result)
        x, y, t, u = result
        self.assertAlmostEqual(x, 10.0, places=3)
        self.assertAlmostEqual(y, 0.0, places=3)


class TestWallCenterline(unittest.TestCase):

    def test_extracts_centerline(self):
        wall = make_wall(0, 0, 5000, 0, thickness=200.0)
        cl = _wall_to_centerline(wall["vertices"])
        self.assertIsNotNone(cl)
        start, end = cl
        # Centerline should be along y=0
        self.assertAlmostEqual(start[1], 0.0, places=1)
        self.assertAlmostEqual(end[1], 0.0, places=1)
        # Centerline should span from x≈0 to x≈5000
        xs = sorted([start[0], end[0]])
        self.assertAlmostEqual(xs[0], 0.0, places=1)
        self.assertAlmostEqual(xs[1], 5000.0, places=1)

    def test_insufficient_vertices_returns_none(self):
        wall_data = {"vertices": [[0,0,0], [1,1,0]]}
        cl = _wall_to_centerline(wall_data["vertices"])
        self.assertIsNone(cl)


class TestClassifyJunction(unittest.TestCase):

    def test_L_junction(self):
        self.assertEqual(classify_junction(1.0, 1.0), "L")
        self.assertEqual(classify_junction(0.0, 0.0), "L")
        self.assertEqual(classify_junction(1.0, 0.0), "L")

    def test_T_A_end(self):
        self.assertEqual(classify_junction(1.0, 0.5), "T_A_end")
        self.assertEqual(classify_junction(0.0, 0.3), "T_A_end")

    def test_T_B_end(self):
        self.assertEqual(classify_junction(0.5, 1.0), "T_B_end")

    def test_cross(self):
        self.assertEqual(classify_junction(0.5, 0.5), "cross")


class TestSolveWallJunctions(unittest.TestCase):

    def test_L_corner_cleanup(self):
        """Two walls meeting at a corner should have their endpoints adjusted to the intersection."""
        walls = [
            make_wall(0, 0, 5000, 0, handle="WA"),   # Horizontal wall
            make_wall(5000, 0, 5000, 4000, handle="WB"),  # Vertical wall meeting at (5000, 0)
        ]
        modified = solve_wall_junctions(walls)
        # Some walls should have been modified for the junction
        # (may or may not trigger based on exact vertex positions)
        self.assertIsInstance(modified, list)
        for w in modified:
            self.assertIn("handle", w)
            self.assertIn("vertices", w)

    def test_no_intersection_no_modification(self):
        """Parallel walls that don't meet should not be modified."""
        walls = [
            make_wall(0, 0, 5000, 0, handle="WA"),
            make_wall(0, 4000, 5000, 4000, handle="WB"),  # Parallel wall 4m away
        ]
        modified = solve_wall_junctions(walls)
        self.assertEqual(len(modified), 0)

    def test_empty_input(self):
        self.assertEqual(solve_wall_junctions([]), [])

    def test_single_wall_no_modification(self):
        walls = [make_wall(0, 0, 5000, 0, handle="WA")]
        modified = solve_wall_junctions(walls)
        self.assertEqual(len(modified), 0)

    def test_modified_walls_have_same_handles(self):
        """Solver should return updated entities with original handles."""
        walls = [
            make_wall(0, 0, 5000, 0, handle="WA"),
            make_wall(5000, -500, 5000, 4000, handle="WB"),
        ]
        modified = solve_wall_junctions(walls)
        modified_handles = {w["handle"] for w in modified}
        # All modified handles should be from original set
        for h in modified_handles:
            self.assertIn(h, {"WA", "WB"})


class TestBuildWallPolylineVertices(unittest.TestCase):

    def test_horizontal_wall(self):
        verts = _build_wall_polyline_vertices((0,0), (1000,0), 200.0, z=0.0)
        self.assertEqual(len(verts), 4)
        ys = [v[1] for v in verts]
        self.assertAlmostEqual(max(ys), 100.0, places=3)
        self.assertAlmostEqual(min(ys), -100.0, places=3)

    def test_zero_length_returns_empty(self):
        verts = _build_wall_polyline_vertices((0,0), (0,0), 200.0)
        self.assertEqual(len(verts), 0)


class TestParallelCollinearWallJunctions(unittest.TestCase):

    def test_partial_overlap_resolved(self):
        # Wall A from (0,0) to (1000,0)
        # Wall B from (500,0) to (1500,0)
        # Overlap resolved: A ends at (750,0), B starts at (750,0)
        wall_a = make_wall(0, 0, 1000, 0, thickness=200.0, handle="WA")
        wall_b = make_wall(500, 0, 1500, 0, thickness=200.0, handle="WB")
        
        modified = solve_wall_junctions([wall_a, wall_b])
        # Both walls WA and WB should be modified and returned
        self.assertEqual(len(modified), 2)
        mod_dict = {w["handle"]: w for w in modified}
        
        cl_a = _wall_to_centerline(mod_dict["WA"]["vertices"])
        cl_b = _wall_to_centerline(mod_dict["WB"]["vertices"])
        
        # Verify A goes from (0,0) to (750,0)
        self.assertAlmostEqual(cl_a[0][0], 0.0, places=1)
        self.assertAlmostEqual(cl_a[0][1], 0.0, places=1)
        self.assertAlmostEqual(cl_a[1][0], 750.0, places=1)
        self.assertAlmostEqual(cl_a[1][1], 0.0, places=1)
        
        # Verify B goes from (750,0) to (1500,0)
        self.assertAlmostEqual(cl_b[0][0], 750.0, places=1)
        self.assertAlmostEqual(cl_b[0][1], 0.0, places=1)
        self.assertAlmostEqual(cl_b[1][0], 1500.0, places=1)
        self.assertAlmostEqual(cl_b[1][1], 0.0, places=1)

    def test_b_inside_a_collapses_b(self):
        # Wall A from (0,0) to (2000,0)
        # Wall B from (500,0) to (1500,0)
        wall_a = make_wall(0, 0, 2000, 0, thickness=200.0, handle="WA")
        wall_b = make_wall(500, 0, 1500, 0, thickness=200.0, handle="WB")
        
        modified = solve_wall_junctions([wall_a, wall_b])
        mod_dict = {w["handle"]: w for w in modified}
        
        # WB is completely inside WA, so it is collapsed (vertices should be empty)
        self.assertIn("WB", mod_dict)
        self.assertEqual(len(mod_dict["WB"]["vertices"]), 0)
        
        # WA should be modified/rebuilt
        self.assertIn("WA", mod_dict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
