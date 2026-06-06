"""
Additional stress and boundary check tests for coordinate_utils.py and wall_solver.py.
Ensures no NameError or unexpected crashes are raised on degenerate inputs,
extreme miter angles, and overlapping parallel walls.
"""

import math
import unittest
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coordinate_utils import (
    snap_point_to_grid,
    calculate_relative_point,
    get_distance,
    get_distance_2d,
    find_closest_point_on_segment,
    get_polygon_area,
    get_polygon_centroid,
    snap_to_entities,
    align_block_to_wall,
    calculate_wall_corners,
    offset_segment,
    offset_points,
    trim_segment,
    extend_segment,
)
from wall_solver import (
    _line_segment_intersection,
    _wall_to_centerline,
    _wall_thickness_from_vertices,
    _build_wall_polyline_vertices,
    classify_junction,
    solve_wall_junctions,
)


class TestCoordinateUtilsExtraHardening(unittest.TestCase):

    def test_offset_segment_degenerate(self):
        """Test offset_segment with degenerate segment (start == end)."""
        p1 = (1.0, 2.0, 3.0)
        p2 = (1.0, 2.0, 3.0)
        # Should return p1, p2 unchanged
        res1, res2 = offset_segment(p1, p2, 10.0)
        self.assertEqual(res1, p1)
        self.assertEqual(res2, p2)

    def test_offset_points_empty_and_single(self):
        """Test offset_points with empty or single-point list."""
        self.assertEqual(offset_points([], 5.0), [])
        self.assertEqual(offset_points([(1.0, 2.0, 3.0)], 5.0), [(1.0, 2.0, 3.0)])

    def test_offset_points_extremely_sharp_corner(self):
        """Test offset_points with an extremely sharp corner (almost 180 degrees turn)."""
        # P1 -> P2 -> P3 where P2 is a sharp corner
        pts = [(0.0, 0.0, 0.0), (10.0, 0.1, 0.0), (0.0, 0.2, 0.0)]
        res = offset_points(pts, 2.0)
        self.assertEqual(len(res), 4) # Should miter limit cut it into 4 points
        for pt in res:
            self.assertTrue(math.isfinite(pt[0]))
            self.assertTrue(math.isfinite(pt[1]))
            self.assertEqual(pt[2], 0.0)

    def test_trim_segment_degenerate(self):
        """Test trim_segment with degenerate target segment or cutting edge."""
        seg = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        cut = ((-5.0, 0.0, 0.0), (5.0, 0.0, 0.0))
        keep = (0.0, 0.0, 0.0)
        # Should return None since seg has 0 length and doesn't intersect
        self.assertIsNone(trim_segment(seg, cut, keep))

    def test_extend_segment_degenerate(self):
        """Test extend_segment with degenerate target segment or boundary edge."""
        seg = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        boundary = ((-5.0, 5.0, 0.0), (5.0, 5.0, 0.0))
        # Should return seg unchanged or None
        self.assertEqual(extend_segment(seg, boundary), seg)

    def test_get_polygon_centroid_degenerate_n_3(self):
        """Test get_polygon_centroid on a degenerate polygon with >=3 vertices."""
        # Collinear points forming a line
        verts = [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0)]
        cx, cy = get_polygon_centroid(verts)
        self.assertAlmostEqual(cx, 5.0)
        self.assertAlmostEqual(cy, 0.0)


class TestWallSolverExtraHardening(unittest.TestCase):

    def test_line_segment_intersection_degenerate(self):
        """Test _line_segment_intersection where one segment is degenerate."""
        # Crossing point would be (5,5) but seg1 has length 0
        seg1_start = (5.0, 5.0)
        seg1_end = (5.0, 5.0)
        seg2_start = (0.0, 5.0)
        seg2_end = (10.0, 5.0)
        # Parallel or degenerate should return None
        self.assertIsNone(_line_segment_intersection(seg1_start, seg1_end, seg2_start, seg2_end))

    def test_solve_wall_junctions_different_thicknesses(self):
        """Test solve_wall_junctions with overlapping parallel walls of different thicknesses."""
        wall_a = {
            "handle": "WA",
            "type": "Polyline",
            "vertices": [[0.0, 100.0, 0.0], [1000.0, 100.0, 0.0], [1000.0, -100.0, 0.0], [0.0, -100.0, 0.0]],
            "closed": True,
        }
        # Wall B has thickness 400 (perpendicular vertices: +200 to -200)
        wall_b = {
            "handle": "WB",
            "type": "Polyline",
            "vertices": [[500.0, 200.0, 0.0], [1500.0, 200.0, 0.0], [1500.0, -200.0, 0.0], [500.0, -200.0, 0.0]],
            "closed": True,
        }
        modified = solve_wall_junctions([wall_a, wall_b])
        self.assertEqual(len(modified), 2)
        mod_dict = {w["handle"]: w for w in modified}
        # Verify both walls are updated and handles are preserved
        self.assertIn("WA", mod_dict)
        self.assertIn("WB", mod_dict)


if __name__ == "__main__":
    unittest.main()
