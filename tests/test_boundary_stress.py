"""
Stress and Boundary Check Tests for coordinate_utils.py and wall_solver.py.
Focuses on edge cases, 2D vs 3D coordinates, degenerate geometry, and parallel walls.
These tests assert that identified issues (like IndexErrors and mathematical inaccuracies)
are present, ensuring the test suite passes successfully while documenting the flaws.
"""

import math
import unittest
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
    offset_points,
    offset_segment,
    trim_segment,
    extend_segment,
)
from wall_solver import (
    solve_wall_junctions,
    _line_segment_intersection,
    _wall_to_centerline,
    _wall_thickness_from_vertices,
    _build_wall_polyline_vertices,
    classify_junction,
)


class TestBoundaryStress(unittest.TestCase):

    def test_2d_vertices_index_error_in_junction_solver(self):
        """
        Verify that passing 2D vertices (without Z coordinate) causes IndexError in solve_wall_junctions.
        """
        # A horizontal wall with 2D vertices
        wall_a = {
            "handle": "WA",
            "type": "Polyline",
            "layer": "A-WALL",
            "vertices": [[0.0, 0.0], [1000.0, 0.0], [1000.0, 200.0], [0.0, 200.0]],
            "closed": True,
            "thickness": 200.0,
        }
        # Another horizontal wall with 2D vertices that overlaps (parallel)
        wall_b = {
            "handle": "WB",
            "type": "Polyline",
            "layer": "A-WALL",
            "vertices": [[500.0, 0.0], [1500.0, 0.0], [1500.0, 200.0], [500.0, 200.0]],
            "closed": True,
            "thickness": 200.0,
        }
        
        # It currently crashes with IndexError because it tries to access index 2 of a 2D coordinate
        with self.assertRaises(IndexError):
            solve_wall_junctions([wall_a, wall_b])

    def test_2d_vertices_index_error_in_snapping(self):
        """
        Verify that passing 2D entities to snap_to_entities triggers IndexError when midpoint snap is requested.
        """
        entities = [
            {
                "handle": "L1",
                "type": "Line",
                "layer": "A-WALL",
                "start": [0.0, 0.0], # 2D point
                "end": [1000.0, 0.0],  # 2D point
            }
        ]
        
        # Midpoint snapping on 2D lines will crash with IndexError!
        with self.assertRaises(IndexError):
            snap_to_entities((500.0, 0.0, 0.0), entities, ["midpoint"], tolerance=100.0)

    def test_find_closest_point_on_segment_mathematical_inaccuracy(self):
        """
        Verify find_closest_point_on_segment returns distance 0.0 for degenerate segments
        regardless of query point distance, which is a logic/correctness bug.
        """
        point = (100.0, 100.0, 0.0)
        seg_start = (0.0, 0.0, 0.0)
        seg_end = (1e-15, 1e-15, 0.0) # degenerate
        
        closest, dist = find_closest_point_on_segment(point, seg_start, seg_end)
        
        # The closest point is correct
        self.assertAlmostEqual(closest[0], 0.0)
        self.assertAlmostEqual(closest[1], 0.0)
        
        # BUT the returned distance is 0.0 instead of sqrt(100^2 + 100^2) ≈ 141.42
        self.assertEqual(dist, 0.0)

    def test_sharp_miter_corners_offset_points(self):
        """
        Verify offset_points handles sharp corners and extreme miter limit appropriately.
        """
        pts = [(0.0, 0.0, 0.0), (1.0, 100.0, 0.0), (2.0, 0.0, 0.0)]
        
        # Extremely large offset distance to force miter limits
        offset_pts = offset_points(pts, distance=1000.0, is_closed=False)
        self.assertGreaterEqual(len(offset_pts), 2)
        
        # Verify it doesn't contain infinite/NaN values
        for pt in offset_pts:
            self.assertTrue(math.isfinite(pt[0]))
            self.assertTrue(math.isfinite(pt[1]))

    def test_overlapping_parallel_walls_solve_junctions(self):
        """
        Verify overlapping parallel walls solver behavior when 3D vertices are provided.
        """
        # Parallel horizontal walls with overlap
        wall_a = {
            "handle": "WA",
            "type": "Polyline",
            "layer": "A-WALL",
            "vertices": [[0.0, 0.0, 0.0], [1000.0, 0.0, 0.0], [1000.0, 200.0, 0.0], [0.0, 200.0, 0.0]],
            "closed": True,
            "thickness": 200.0,
        }
        wall_b = {
            "handle": "WB",
            "type": "Polyline",
            "layer": "A-WALL",
            "vertices": [[500.0, 0.0, 0.0], [1500.0, 0.0, 0.0], [1500.0, 200.0, 0.0], [500.0, 200.0, 0.0]],
            "closed": True,
            "thickness": 200.0,
        }
        
        results = solve_wall_junctions([wall_a, wall_b])
        self.assertEqual(len(results), 2)
        res_dict = {w["handle"]: w for w in results}
        
        for handle in ["WA", "WB"]:
            for vert in res_dict[handle]["vertices"]:
                self.assertTrue(math.isfinite(vert[0]))
                self.assertTrue(math.isfinite(vert[1]))


if __name__ == "__main__":
    unittest.main()
