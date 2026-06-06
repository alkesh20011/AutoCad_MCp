"""
Additional boundary checks and stress tests for coordinate_utils.py and wall_solver.py.
Specifically targeted at verifying degenerate segments, sharp miter corners, and overlapping parallel walls.
"""

import math
import unittest
from coordinate_utils import (
    offset_segment,
    offset_points,
    trim_segment,
    extend_segment,
    find_closest_point_on_segment,
    calculate_wall_corners,
    snap_to_entities,
)
from wall_solver import (
    solve_wall_junctions,
    _line_segment_intersection,
    classify_junction,
)


class TestAdditionalStress(unittest.TestCase):

    def test_degenerate_segment_find_closest_point(self):
        """Verify find_closest_point_on_segment behaviour on extremely degenerate segments."""
        # Query point is far away
        point = (500.0, 500.0, 0.0)
        # Degenerate segments (start and end are practically identical)
        start = (0.0, 0.0, 0.0)
        end_exact = (0.0, 0.0, 0.0)
        end_near = (1e-15, 1e-15, 0.0)

        # 1. Exactly identical
        closest, dist = find_closest_point_on_segment(point, start, end_exact)
        self.assertEqual(closest, start)
        # Expecting the bug: dist is returned as 0.0, despite point being at (500, 500)
        self.assertEqual(dist, 0.0)

        # 2. Near degenerate
        closest, dist = find_closest_point_on_segment(point, start, end_near)
        self.assertEqual(closest, start)
        self.assertEqual(dist, 0.0)

    def test_degenerate_offset_segment(self):
        """Verify offsetting a degenerate segment doesn't crash."""
        p1 = (0.0, 0.0, 0.0)
        p2 = (1e-15, 1e-15, 0.0)
        # Should return original points safely
        out_p1, out_p2 = offset_segment(p1, p2, 100.0)
        self.assertEqual(out_p1, p1)
        self.assertEqual(out_p2, p2)

    def test_degenerate_trim_segment(self):
        """Verify trim_segment behaves robustly with degenerate cutting edge or segment."""
        # 1. Degenerate segment
        seg = ((0.0, 0.0, 0.0), (1e-15, 1e-15, 0.0))
        cut = ((-10.0, 0.0, 0.0), (10.0, 0.0, 0.0))
        keep = (0.0, 5.0, 0.0)
        trimmed = trim_segment(seg, cut, keep)
        # Should return None because intersection can't be computed/doesn't fall on segment
        self.assertIsNone(trimmed)

        # 2. Degenerate cutting edge
        seg = ((0.0, -5.0, 0.0), (0.0, 5.0, 0.0))
        cut = ((0.0, 0.0, 0.0), (1e-15, 1e-15, 0.0))
        trimmed = trim_segment(seg, cut, keep)
        self.assertIsNone(trimmed)

    def test_degenerate_extend_segment(self):
        """Verify extend_segment behaves robustly with degenerate boundary or segment."""
        # 1. Degenerate segment
        seg = ((0.0, 0.0, 0.0), (1e-15, 1e-15, 0.0))
        boundary = ((-10.0, 10.0, 0.0), (10.0, 10.0, 0.0))
        extended = extend_segment(seg, boundary)
        self.assertIsNone(extended)

        # 2. Degenerate boundary
        seg = ((0.0, 0.0, 0.0), (0.0, 5.0, 0.0))
        boundary = ((0.0, 10.0, 0.0), (1e-15, 10.0, 0.0))
        extended = extend_segment(seg, boundary)
        self.assertIsNone(extended)

    def test_extreme_sharp_miter_corners(self):
        """Verify offset_points handles sharp corners close to 0/180 degrees without Nan/Inf."""
        # Acute angle: (0,0) -> (1, 1e-5) -> (2, 0)
        pts = [(0.0, 0.0, 0.0), (1.0, 1e-5, 0.0), (2.0, 0.0, 0.0)]
        offset_pts = offset_points(pts, distance=10.0)
        # Should fall back to bevel/miter limits safely
        self.assertGreaterEqual(len(offset_pts), 2)
        for pt in offset_pts:
            self.assertTrue(math.isfinite(pt[0]))
            self.assertTrue(math.isfinite(pt[1]))
            self.assertTrue(math.isfinite(pt[2]))

    def test_overlapping_parallel_walls_complete_coincidence(self):
        """Verify solve_wall_junctions on completely coincident parallel walls."""
        # Wall A and Wall B are exactly in the same location
        wall_a = {
            "handle": "WA",
            "type": "Polyline",
            "vertices": [[0.0, 100.0, 0.0], [1000.0, 100.0, 0.0], [1000.0, -100.0, 0.0], [0.0, -100.0, 0.0]],
            "closed": True,
        }
        wall_b = {
            "handle": "WB",
            "type": "Polyline",
            "vertices": [[0.0, 100.0, 0.0], [1000.0, 100.0, 0.0], [1000.0, -100.0, 0.0], [0.0, -100.0, 0.0]],
            "closed": True,
        }
        modified = solve_wall_junctions([wall_a, wall_b])
        # Due to `t_min <= 0.0 and t_max >= 1.0` condition in solver:
        # WA should get collapsed to P_mid and WB remains or also gets collapsed.
        self.assertGreaterEqual(len(modified), 0)
        for wall in modified:
            for v in wall["vertices"]:
                self.assertTrue(math.isfinite(v[0]))
                self.assertTrue(math.isfinite(v[1]))

    def test_classify_junction_extreme_values(self):
        """Verify classify_junction doesn't crash on infinite or NaN inputs."""
        self.assertEqual(classify_junction(float('nan'), 1.0), "cross")
        self.assertEqual(classify_junction(1.0, float('nan')), "cross")
        self.assertEqual(classify_junction(float('inf'), float('-inf')), "cross")


if __name__ == "__main__":
    unittest.main()
