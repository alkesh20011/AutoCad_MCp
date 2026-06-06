"""
Stress and Boundary tests for coordinate_utils.py and wall_solver.py.
Exposes potential NameError, IndexError, ValueError, and other crashes.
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


class TestCoordinateUtilsHardening(unittest.TestCase):

    def test_get_distance_with_2d_points(self):
        """get_distance should ideally handle 2D points, but raises IndexError currently."""
        p1 = (1.0, 2.0)
        p2 = (4.0, 6.0)
        # Verify that passing 2D points to 3D get_distance causes IndexError
        with self.assertRaises(IndexError):
            get_distance(p1, p2)

    def test_find_closest_point_on_segment_2d_points(self):
        """find_closest_point_on_segment raises ValueError/IndexError when given 2D points."""
        point = (1.0, 1.0)
        seg_start = (0.0, 0.0)
        seg_end = (5.0, 0.0)
        with self.assertRaises((ValueError, IndexError)):
            find_closest_point_on_segment(point, seg_start, seg_end)

    def test_snap_to_entities_2d_line_endpoints(self):
        """snap_to_entities with 'midpoint' mode crashes with IndexError if line start/end is 2D."""
        entities = [
            {
                "handle": "L1",
                "type": "line",
                "start": [0.0, 0.0],  # 2D coordinate
                "end": [10.0, 0.0],    # 2D coordinate
            }
        ]
        # In 'midpoint' mode, it does: (start[2] + end[2]) / 2, which raises IndexError
        with self.assertRaises(IndexError):
            snap_to_entities((1.0, 1.0, 0.0), entities, ["midpoint"], tolerance=10.0)

    def test_snap_to_entities_2d_polyline_vertices(self):
        """snap_to_entities with 'midpoint' mode crashes with IndexError if polyline vertices are 2D."""
        entities = [
            {
                "handle": "PL1",
                "type": "polyline",
                "vertices": [[0.0, 0.0], [10.0, 0.0]], # 2D vertices
                "closed": False
            }
        ]
        # v1[2] raises IndexError
        with self.assertRaises(IndexError):
            snap_to_entities((1.0, 1.0, 0.0), entities, ["midpoint"], tolerance=10.0)

    def test_align_block_to_wall_2d_points(self):
        """align_block_to_wall crashes with ValueError if start or end is 2D."""
        wall_start = (0.0, 0.0)
        wall_end = (10.0, 0.0)
        with self.assertRaises(ValueError):
            align_block_to_wall(
                wall_start=wall_start,
                wall_end=wall_end,
                block_offset_ratio=0.5,
                wall_thickness=200.0,
                block_width=900.0,
            )

    def test_calculate_wall_corners_2d_points(self):
        """calculate_wall_corners crashes with IndexError if start point is 2D."""
        start = (0.0, 0.0)
        end = (10.0, 0.0)
        with self.assertRaises(IndexError):
            calculate_wall_corners(start, end, 200.0)

    def test_offset_points_degenerate_and_miters(self):
        """Verify offset_points handles degenerate segment (zero length) and sharp corners."""
        # Collinear segments (180 degree turn)
        pts = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 0.0, 0.0)]
        offset_pts = offset_points(pts, distance=5.0)
        # Should return a list without raising ZeroDivisionError or NameError
        self.assertIsInstance(offset_pts, list)

    def test_trim_segment_2d_points_crash(self):
        """trim_segment raises IndexError because it calls get_distance which expects 3D."""
        seg = ((0.0, -5.0), (0.0, 5.0))
        cut = ((-10.0, 0.0), (10.0, 0.0))
        keep = (0.0, 4.0)
        # Calls get_distance(segment[0], int_pt) where segment[0] is 2D, causing IndexError
        with self.assertRaises(IndexError):
            trim_segment(seg, cut, keep)


class TestWallSolverHardening(unittest.TestCase):

    def test_wall_thickness_from_vertices_insufficient_vertices(self):
        """_wall_thickness_from_vertices crashes with IndexError if len(vertices) is 2 or 3."""
        verts_3 = [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]]
        # It tries to access vertices[3], causing IndexError
        with self.assertRaises(IndexError):
            _wall_thickness_from_vertices(verts_3)

    def test_solve_wall_junctions_2d_vertices_crash(self):
        """solve_wall_junctions crashes with IndexError if walls have 2D vertices."""
        # 2D vertices for Wall A (horizontal) and Wall B (vertical)
        # In AutoCAD, polylines are often 2D
        wall_a = {
            "handle": "WA",
            "type": "Polyline",
            "vertices": [[0.0, 100.0], [5000.0, 100.0], [5000.0, -100.0], [0.0, -100.0]],
            "closed": True,
        }
        wall_b = {
            "handle": "WB",
            "type": "Polyline",
            "vertices": [[5000.0, -100.0], [5000.0, 3900.0], [4800.0, 3900.0], [4800.0, -100.0]],
            "closed": True,
        }
        # In solve_wall_junctions, accessing wall_a["vertices"][0][2] raises IndexError
        with self.assertRaises(IndexError):
            solve_wall_junctions([wall_a, wall_b])

    def test_solve_wall_junctions_collinear_overlapping(self):
        """Verify parallel overlapping walls are resolved without crashes."""
        # Wall A: (0, 0) to (1000, 0), thickness 200
        # Wall B: (500, 0) to (1500, 0), thickness 200
        # They are parallel and collinear.
        wall_a = {
            "handle": "WA",
            "type": "Polyline",
            "vertices": [[0.0, 100.0, 0.0], [1000.0, 100.0, 0.0], [1000.0, -100.0, 0.0], [0.0, -100.0, 0.0]],
            "closed": True,
        }
        wall_b = {
            "handle": "WB",
            "type": "Polyline",
            "vertices": [[500.0, 100.0, 0.0], [1500.0, 100.0, 0.0], [1500.0, -100.0, 0.0], [500.0, -100.0, 0.0]],
            "closed": True,
        }
        modified = solve_wall_junctions([wall_a, wall_b])
        self.assertEqual(len(modified), 2)

    def test_solve_wall_junctions_sharp_angle(self):
        """Verify junctions meet at extremely sharp angles (almost parallel but not quite)."""
        # Wall A: horizontal (0, 0) to (10000, 0)
        # Wall B: from (10000, 0) to (0, 1) - angle is very small: atan2(1, -10000) ~ 179.99 degrees
        # Centerlines: A: (0,0)-(10000,0); B: (10000,0)-(0,1)
        wall_a = {
            "handle": "WA",
            "type": "Polyline",
            "vertices": [[0.0, 100.0, 0.0], [10000.0, 100.0, 0.0], [10000.0, -100.0, 0.0], [0.0, -100.0, 0.0]],
            "closed": True,
        }
        # Wall B start=(10000,0), end=(0,1)
        # Its corners:
        # dx = -10000, dy = 1, length ~ 10000
        # ux = -1, uy = 0
        # ox = 0, oy = -100 (for thickness 200)
        # vertices:
        # p1 = [10000, -100, 0], p2 = [0, -99, 0], p3 = [0, 101, 0], p4 = [10000, 100, 0]
        wall_b = {
            "handle": "WB",
            "type": "Polyline",
            "vertices": [[10000.0, -100.0, 0.0], [0.0, -99.0, 0.0], [0.0, 101.0, 0.0], [10000.0, 100.0, 0.0]],
            "closed": True,
        }
        
        # Should execute without throwing ZeroDivisionError or other crashes
        modified = solve_wall_junctions([wall_a, wall_b])
        self.assertIsInstance(modified, list)


if __name__ == "__main__":
    unittest.main()
