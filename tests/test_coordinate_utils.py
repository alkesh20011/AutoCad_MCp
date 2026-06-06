"""
Unit Tests for coordinate_utils.py
Tests geometry math, snap functions, and wall corner calculations.
"""

import math
import sys
import os
import unittest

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
)


class TestSnapPointToGrid(unittest.TestCase):

    def test_already_on_grid(self):
        result = snap_point_to_grid((1000.0, 2000.0, 0.0), 1000.0, 1000.0)
        self.assertAlmostEqual(result[0], 1000.0)
        self.assertAlmostEqual(result[1], 2000.0)

    def test_snaps_to_nearest(self):
        result = snap_point_to_grid((1300.0, 1700.0, 0.0), 1000.0, 1000.0)
        self.assertAlmostEqual(result[0], 1000.0)  # Closer to 1000 than 2000
        self.assertAlmostEqual(result[1], 2000.0)  # Closer to 2000 than 1000

    def test_z_preserved(self):
        result = snap_point_to_grid((500.0, 500.0, 3500.0), 1000.0, 1000.0)
        self.assertAlmostEqual(result[2], 3500.0)

    def test_invalid_grid_raises(self):
        with self.assertRaises(ValueError):
            snap_point_to_grid((100.0, 100.0, 0.0), 0.0, 1000.0)


class TestCalculateRelativePoint(unittest.TestCase):

    def test_east(self):
        result = calculate_relative_point((0.0, 0.0, 0.0), 1000.0, 0.0)
        self.assertAlmostEqual(result[0], 1000.0, places=5)
        self.assertAlmostEqual(result[1], 0.0, places=5)

    def test_north(self):
        result = calculate_relative_point((0.0, 0.0, 0.0), 1000.0, 90.0)
        self.assertAlmostEqual(result[0], 0.0, places=5)
        self.assertAlmostEqual(result[1], 1000.0, places=5)

    def test_northwest_45(self):
        result = calculate_relative_point((0.0, 0.0, 0.0), math.sqrt(2) * 1000, 135.0)
        self.assertAlmostEqual(result[0], -1000.0, places=3)
        self.assertAlmostEqual(result[1], 1000.0, places=3)


class TestGetDistance(unittest.TestCase):

    def test_origin_distance(self):
        self.assertAlmostEqual(get_distance((0,0,0), (3,4,0)), 5.0)

    def test_3d_distance(self):
        self.assertAlmostEqual(get_distance((0,0,0), (1,1,1)), math.sqrt(3))

    def test_2d_distance(self):
        self.assertAlmostEqual(get_distance_2d((0,0), (3,4)), 5.0)


class TestFindClosestPointOnSegment(unittest.TestCase):

    def test_projection_on_segment(self):
        closest, dist = find_closest_point_on_segment(
            (5.0, 0.0, 0.0), (0.0, 0.0, 0.0), (10.0, 0.0, 0.0)
        )
        self.assertAlmostEqual(closest[0], 5.0)
        self.assertAlmostEqual(dist, 0.0)

    def test_clamped_to_start(self):
        closest, dist = find_closest_point_on_segment(
            (-5.0, 0.0, 0.0), (0.0, 0.0, 0.0), (10.0, 0.0, 0.0)
        )
        self.assertAlmostEqual(closest[0], 0.0)

    def test_clamped_to_end(self):
        closest, dist = find_closest_point_on_segment(
            (15.0, 0.0, 0.0), (0.0, 0.0, 0.0), (10.0, 0.0, 0.0)
        )
        self.assertAlmostEqual(closest[0], 10.0)


class TestPolygonArea(unittest.TestCase):

    def test_unit_square(self):
        verts = [(0, 0), (1, 0), (1, 1), (0, 1)]
        self.assertAlmostEqual(get_polygon_area(verts), 1.0)

    def test_rectangle(self):
        verts = [(0, 0), (5000, 0), (5000, 4000), (0, 4000)]
        self.assertAlmostEqual(get_polygon_area(verts), 20_000_000.0)

    def test_too_few_vertices(self):
        self.assertAlmostEqual(get_polygon_area([(0,0), (1,1)]), 0.0)


class TestPolygonCentroid(unittest.TestCase):

    def test_unit_square_centroid(self):
        verts = [(0, 0), (4, 0), (4, 4), (0, 4)]
        cx, cy = get_polygon_centroid(verts)
        self.assertAlmostEqual(cx, 2.0)
        self.assertAlmostEqual(cy, 2.0)


class TestAlignBlockToWall(unittest.TestCase):

    def test_horizontal_wall_midpoint(self):
        ins_pt, rot_deg = align_block_to_wall(
            wall_start=(0.0, 0.0, 0.0),
            wall_end=(10000.0, 0.0, 0.0),
            block_offset_ratio=0.5,
            wall_thickness=200.0,
            block_width=900.0,
            side="center",
        )
        self.assertAlmostEqual(ins_pt[0], 5000.0, places=2)
        self.assertAlmostEqual(ins_pt[1], 0.0, places=2)
        self.assertAlmostEqual(rot_deg, 0.0, places=2)

    def test_angle_preserved(self):
        """Verify rotation angle matches wall direction."""
        ins_pt, rot_deg = align_block_to_wall(
            wall_start=(0.0, 0.0, 0.0),
            wall_end=(0.0, 10000.0, 0.0),
            block_offset_ratio=0.5,
            wall_thickness=200.0,
            block_width=900.0,
        )
        self.assertAlmostEqual(rot_deg, 90.0, places=2)

    def test_bug_B2_no_math_corruption(self):
        """Verify the B2 bug is fixed: math module is NOT monkey-patched."""
        align_block_to_wall(
            wall_start=(0.0, 0.0, 0.0),
            wall_end=(5000.0, 5000.0, 0.0),
            block_offset_ratio=0.5,
            wall_thickness=200.0,
            block_width=900.0,
        )
        # math.degrees should still be callable (not corrupted to a float)
        self.assertTrue(callable(math.degrees), "math.degrees was monkey-patched — B2 bug still present!")
        # math.to_degrees should NOT exist on the math module
        self.assertFalse(hasattr(math, "to_degrees"), "math.to_degrees was set — B2 bug still present!")


class TestCalculateWallCorners(unittest.TestCase):

    def test_horizontal_wall_corners(self):
        corners = calculate_wall_corners((0.0, 0.0, 0.0), (1000.0, 0.0, 0.0), 200.0)
        self.assertEqual(len(corners), 4)
        # Check perpendicular offset is 100mm each side
        y_values = [c[1] for c in corners]
        self.assertAlmostEqual(max(y_values), 100.0)
        self.assertAlmostEqual(min(y_values), -100.0)

    def test_zero_length_raises(self):
        with self.assertRaises(ValueError):
            calculate_wall_corners((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), 200.0)


class TestSnapToEntities(unittest.TestCase):

    def setUp(self):
        self.entities = [
            {
                "handle": "A1", "type": "Line", "layer": "A-WALL",
                "start": [0.0, 0.0, 0.0], "end": [5000.0, 0.0, 0.0],
            },
            {
                "handle": "A2", "type": "Block", "layer": "A-DOOR",
                "block_name": "Door_Single_900",
                "insertion_point": [2500.0, 0.0, 0.0],
            },
            {
                "handle": "A3", "type": "Circle", "layer": "S-COLS",
                "center": [0.0, 0.0, 0.0], "radius": 150.0,
            },
        ]

    def test_endpoint_snap(self):
        pt, ent, mode = snap_to_entities((50.0, 0.0, 0.0), self.entities, ["endpoint"], tolerance=100.0)
        self.assertEqual(mode, "endpoint")
        self.assertAlmostEqual(pt[0], 0.0)
        self.assertAlmostEqual(pt[1], 0.0)

    def test_midpoint_snap(self):
        pt, ent, mode = snap_to_entities((2490.0, 5.0, 0.0), self.entities, ["midpoint"], tolerance=100.0)
        self.assertEqual(mode, "midpoint")
        self.assertAlmostEqual(pt[0], 2500.0)
        self.assertAlmostEqual(pt[1], 0.0)

    def test_center_snap(self):
        pt, ent, mode = snap_to_entities((5.0, 5.0, 0.0), self.entities, ["center"], tolerance=100.0)
        self.assertEqual(mode, "center")
        self.assertAlmostEqual(pt[0], 0.0)

    def test_no_snap_within_tolerance(self):
        pt, ent, mode = snap_to_entities((10000.0, 10000.0, 0.0), self.entities, ["endpoint"], tolerance=10.0)
        self.assertIsNone(ent)
        self.assertIsNone(mode)


class TestDraftingGeometry(unittest.TestCase):
    def test_offset_segment_positive(self):
        from coordinate_utils import offset_segment, trim_segment, extend_segment
        # Line from (0,0) to (10,0)
        p1, p2 = offset_segment((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), 5.0)
        self.assertAlmostEqual(p1[0], 0.0)
        self.assertAlmostEqual(p1[1], -5.0) # Right side of +X axis is -Y
        self.assertAlmostEqual(p2[0], 10.0)
        self.assertAlmostEqual(p2[1], -5.0)

    def test_offset_segment_negative(self):
        from coordinate_utils import offset_segment
        p1, p2 = offset_segment((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), -5.0)
        self.assertAlmostEqual(p1[1], 5.0)
        self.assertAlmostEqual(p2[1], 5.0)

    def test_trim_segment(self):
        from coordinate_utils import trim_segment
        # Segment from (0,-5) to (0,5). Crosses X axis.
        seg = ((0.0, -5.0, 0.0), (0.0, 5.0, 0.0))
        # Cutting edge along X axis
        cut = ((-10.0, 0.0, 0.0), (10.0, 0.0, 0.0))
        # Keep point at (0, 4) - i.e., keep the top half
        keep = (0.0, 4.0, 0.0)
        
        trimmed = trim_segment(seg, cut, keep)
        self.assertIsNotNone(trimmed)
        self.assertAlmostEqual(trimmed[0][1], 0.0) # new start point at origin
        self.assertAlmostEqual(trimmed[1][1], 5.0) # original end point

    def test_extend_segment(self):
        from coordinate_utils import extend_segment
        # Segment from (0,0) to (0,5).
        seg = ((0.0, 0.0, 0.0), (0.0, 5.0, 0.0))
        # Boundary edge at Y=10
        boundary = ((-10.0, 10.0, 0.0), (10.0, 10.0, 0.0))
        
        extended = extend_segment(seg, boundary)
        self.assertIsNotNone(extended)
        self.assertAlmostEqual(extended[0][1], 0.0) # original start
        self.assertAlmostEqual(extended[1][1], 10.0) # new end at boundary

    def test_find_closest_point_on_segment_epsilon_guard(self):
        # Extremely short segment (length < 1e-6)
        closest, dist = find_closest_point_on_segment(
            (5.0, 5.0, 0.0), (0.0, 0.0, 0.0), (1e-13, 1e-13, 0.0)
        )
        self.assertEqual(closest, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(dist, 0.0)

    def test_extend_segment_parametric_no_crop(self):
        from coordinate_utils import extend_segment
        # Segment from (0,0) to (10,0).
        seg = ((0.0, 0.0, 0.0), (10.0, 0.0, 0.0))
        # Boundary edge intersects at (5,0) which is inside seg (t = 0.5)
        boundary = ((5.0, -5.0, 0.0), (5.0, 5.0, 0.0))
        
        extended = extend_segment(seg, boundary)
        self.assertIsNotNone(extended)
        self.assertAlmostEqual(extended[0][0], 0.0)
        self.assertAlmostEqual(extended[1][0], 10.0) # Should be unmodified

    def test_offset_points_miter_limit_bevel(self):
        from coordinate_utils import offset_points
        # 3 points forming a very sharp corner
        pts = [(0.0, 0.0, 0.0), (1.0, 100.0, 0.0), (2.0, 0.0, 0.0)]
        
        # With a large enough distance, miter limit is triggered
        offset_pts = offset_points(pts, distance=10.0, is_closed=False)
        # With miter limit fallback to bevel joint, we should get 4 vertices
        self.assertEqual(len(offset_pts), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
