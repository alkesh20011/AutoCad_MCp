"""
Full MCP Tool Tests in Mock Mode.
Tests all ~40 MCP tools running against the Mock CAD Engine.
These tests verify tool logic, parameter handling, undo/redo, and response format.
No AutoCAD installation required.
"""

import os
import sys
import unittest

os.environ["AUTOCAD_MOCK"] = "1"  # Force mock mode before importing server
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import the tool functions directly (not through MCP transport)
import server as s


class TestGetDrawingSummary(unittest.TestCase):

    def test_returns_required_keys(self):
        result = s.get_drawing_summary()
        self.assertIn("connection_mode", result)
        self.assertIn("active_layers", result)
        self.assertIn("total_entities", result)
        self.assertIn("model_space_extents", result)

    def test_contains_default_layers(self):
        result = s.get_drawing_summary()
        layers = result["active_layers"]
        self.assertIn("A-WALL", layers)
        self.assertIn("S-COLS", layers)

    def test_entity_count_positive(self):
        result = s.get_drawing_summary()
        self.assertGreater(result["total_entities"], 0)


class TestGetDrawingUnits(unittest.TestCase):

    def test_returns_unit_info(self):
        result = s.get_drawing_units()
        self.assertIn("drawing_unit", result)
        self.assertIn("preferred_input_unit", result)
        self.assertIn("conversion_factor", result)


class TestQueryEntities(unittest.TestCase):

    def test_returns_list(self):
        result = s.query_entities()
        self.assertIsInstance(result, list)
        self.assertGreater(len(result), 0)

    def test_layer_filter(self):
        result = s.query_entities(layer_name="A-WALL")
        for ent in result:
            self.assertEqual(ent.get("layer"), "A-WALL")

    def test_type_filter(self):
        result = s.query_entities(entity_type="Block")
        for ent in result:
            self.assertEqual(ent.get("type"), "Block")

    def test_limit_respected(self):
        result = s.query_entities(limit=2)
        self.assertLessEqual(len(result), 2)


class TestDrawWall(unittest.TestCase):

    def test_draws_horizontal_wall(self):
        result = s.draw_wall([0, 0], [5000, 0], thickness=200.0)
        self.assertEqual(result["status"], "success")
        self.assertIn("handle", result)
        self.assertAlmostEqual(result["wall_length"], 5000.0)

    def test_returns_layer(self):
        result = s.draw_wall([0, 0], [3000, 0])
        self.assertEqual(result["status"], "success")
        self.assertIn("A-WALL", result["layer"])

    def test_zero_length_wall_rejected(self):
        result = s.draw_wall([0, 0], [0, 0])
        self.assertEqual(result["status"], "error")

    def test_entity_exists_in_mock(self):
        result = s.draw_wall([100, 0], [4000, 0])
        handle = result["handle"]
        entities = s.query_entities()
        handles = [e["handle"] for e in entities]
        self.assertIn(handle, handles)


class TestDrawLine(unittest.TestCase):

    def test_draws_line(self):
        result = s.draw_line([0, 0], [5000, 0])
        self.assertEqual(result["status"], "success")
        self.assertIn("handle", result)

    def test_layer_assigned(self):
        result = s.draw_line([0, 0], [1000, 0], layer="S-GRID")
        entities = s.query_entities(layer_name="S-GRID")
        handles = [e["handle"] for e in entities]
        self.assertIn(result["handle"], handles)


class TestDrawCircle(unittest.TestCase):

    def test_draws_circle(self):
        result = s.draw_circle([0, 0], 500.0)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["radius"], 500.0)


class TestDrawArc(unittest.TestCase):

    def test_draws_arc(self):
        result = s.draw_arc([0, 0], 1000.0, 0.0, 90.0)
        self.assertEqual(result["status"], "success")
        self.assertIn("handle", result)


class TestDrawRectangle(unittest.TestCase):

    def test_draws_rectangle(self):
        result = s.draw_rectangle([0, 0], [3000, 2000])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["width"], 3000.0)
        self.assertEqual(result["height"], 2000.0)


class TestCreateRoom(unittest.TestCase):

    def test_creates_4_walls(self):
        result = s.create_room([0, 0], 5000, 4000, room_name="Living Room")
        self.assertEqual(result["status"], "success")
        self.assertIn("wall_handles", result)
        self.assertEqual(len(result["wall_handles"]), 4)

    def test_all_wall_directions_present(self):
        result = s.create_room([0, 0], 5000, 4000, room_name="Bedroom")
        for direction in ["north", "south", "east", "west"]:
            self.assertIn(direction, result["wall_handles"])

    def test_area_calculated(self):
        result = s.create_room([0, 0], 5000, 4000, room_name="Study")
        self.assertIn("area_sqm", result)
        self.assertGreater(result["area_sqm"], 0)

    def test_with_door(self):
        result = s.create_room(
            [0, 0], 4000, 3000, room_name="Office",
            doors=[{"wall": "south", "offset_ratio": 0.5, "width": 900, "block": "Door_Single_900"}]
        )
        self.assertEqual(result["status"], "success")
        self.assertGreater(len(result.get("door_handles", [])), 0)

    def test_label_handle_returned(self):
        result = s.create_room([10000, 0], 3000, 2000, room_name="WC")
        self.assertIn("label_handle", result)
        self.assertIsNotNone(result["label_handle"])


class TestInsertBlock(unittest.TestCase):

    def test_inserts_block(self):
        result = s.insert_architectural_block("Column_300x300", [3000, 3000])
        self.assertEqual(result["status"], "success")
        self.assertIn("handle", result)

    def test_auto_layer_assignment_door(self):
        result = s.insert_architectural_block("Door_Single_900", [1000, 0])
        self.assertEqual(result["status"], "success")
        self.assertIn("A-DOOR", result["layer"])

    def test_auto_layer_assignment_column(self):
        result = s.insert_architectural_block("Column_300x300", [0, 0])
        self.assertEqual(result["status"], "success")
        self.assertIn("S-COLS", result["layer"])


class TestModifyEntity(unittest.TestCase):

    def setUp(self):
        res = s.draw_wall([20000, 0], [25000, 0])
        self.handle = res["handle"]

    def test_set_layer(self):
        result = s.modify_entity(self.handle, "set_layer", {"layer_name": "0"})
        self.assertEqual(result["status"], "success")

    def test_delete(self):
        result = s.modify_entity(self.handle, "delete", {})
        self.assertEqual(result["status"], "success")
        # Verify deleted
        entities = s.query_entities()
        handles = [e["handle"] for e in entities]
        self.assertNotIn(self.handle, handles)

    def test_move(self):
        result = s.modify_entity(self.handle, "move", {
            "start_point": [0, 0, 0],
            "end_point": [1000, 0, 0],
        })
        self.assertEqual(result["status"], "success")

    def test_invalid_action(self):
        result = s.modify_entity(self.handle, "teleport", {})
        self.assertEqual(result["status"], "error")

    def test_invalid_handle(self):
        result = s.modify_entity("NONEXISTENT_HANDLE_999", "delete", {})
        self.assertEqual(result["status"], "error")


class TestCopyEntity(unittest.TestCase):

    def test_copy_creates_new_entity(self):
        res = s.draw_line([30000, 0], [35000, 0])
        initial_count = len(s.query_entities())
        copy_res = s.copy_entity(res["handle"], [0, 0], [1000, 1000])
        self.assertEqual(copy_res["status"], "success")
        after_count = len(s.query_entities())
        self.assertEqual(after_count, initial_count + 1)

    def test_copy_returns_new_handle(self):
        res = s.draw_line([40000, 0], [45000, 0])
        copy_res = s.copy_entity(res["handle"], [0, 0], [2000, 0])
        self.assertNotEqual(copy_res["new_handle"], res["handle"])


class TestUndoRedo(unittest.TestCase):

    def test_undo_removes_entity(self):
        initial_count = len(s.query_entities())
        s.draw_wall([60000, 0], [65000, 0])
        after_draw = len(s.query_entities())
        self.assertGreater(after_draw, initial_count)

        result = s.undo_last_action()
        self.assertEqual(result["status"], "success")
        after_undo = len(s.query_entities())
        self.assertEqual(after_undo, initial_count)

    def test_redo_restores_entity(self):
        s.draw_wall([70000, 0], [75000, 0])
        count_after_draw = len(s.query_entities())
        s.undo_last_action()
        count_after_undo = len(s.query_entities())
        self.assertLess(count_after_undo, count_after_draw)

        result = s.redo_last_action()
        self.assertEqual(result["status"], "success")
        count_after_redo = len(s.query_entities())
        self.assertEqual(count_after_redo, count_after_draw)

    def test_undo_empty_stack(self):
        # Drain the undo stack first
        for _ in range(50):
            s.undo_last_action()
        result = s.undo_last_action()
        self.assertIn(result["status"], ["nothing_to_undo", "success"])


class TestAnnotationTools(unittest.TestCase):

    def test_add_text(self):
        result = s.add_text("BEDROOM 1", [1000, 1000], height=250.0)
        self.assertEqual(result["status"], "success")

    def test_add_mtext(self):
        result = s.add_mtext("Living Room\n24.5 m²", [2000, 2000])
        self.assertEqual(result["status"], "success")

    def test_add_linear_dimension(self):
        result = s.add_linear_dimension([0, 0], [5000, 0], [2500, -500])
        self.assertEqual(result["status"], "success")

    def test_add_aligned_dimension(self):
        result = s.add_aligned_dimension([0, 0], [3000, 4000], [1500, 2000])
        self.assertEqual(result["status"], "success")

    def test_add_hatch(self):
        # First create a closed boundary
        rect_res = s.draw_rectangle([0, 0], [1000, 1000])
        hatch_res = s.add_hatch([rect_res["handle"]], "ANSI31")
        self.assertEqual(hatch_res["status"], "success")


class TestLayerTools(unittest.TestCase):

    def test_set_layer_color(self):
        result = s.set_layer_properties("A-WALL", color=1)
        self.assertEqual(result["status"], "success")

    def test_load_linetype(self):
        result = s.load_linetype("DASHED")
        # Should succeed (mock just returns True)
        self.assertEqual(result["status"], "success")


class TestFileTools(unittest.TestCase):

    def test_save_drawing(self):
        result = s.save_drawing()
        self.assertEqual(result["status"], "success")

    def test_new_drawing(self):
        result = s.new_drawing()
        self.assertEqual(result["status"], "success")


class TestCalculateRoomArea(unittest.TestCase):

    def test_calculates_area(self):
        # Create a 5m × 4m room boundary
        result = s.draw_rectangle([0, 0], [5000, 4000])
        handle = result["handle"]
        # Mark it as closed in mock
        if handle in s.client.mock.entities:
            s.client.mock.entities[handle]["closed"] = True
        area_result = s.calculate_room_area(handle)
        self.assertEqual(area_result["status"], "success")
        self.assertAlmostEqual(area_result["area_sqm"], 20.0, places=0)

    def test_invalid_handle(self):
        result = s.calculate_room_area("NONEXISTENT")
        self.assertEqual(result["status"], "error")


class TestGetSpatialSummary(unittest.TestCase):

    def test_returns_grid(self):
        result = s.get_spatial_summary(grid_resolution=3)
        self.assertIn("grid", result)
        self.assertEqual(len(result["grid"]), 9)  # 3x3

    def test_default_resolution(self):
        result = s.get_spatial_summary()
        self.assertIn("grid", result)
        self.assertEqual(len(result["grid"]), 25)  # 5x5


class TestApplyArchitecturalTemplate(unittest.TestCase):

    def test_aia_standard_template(self):
        result = s.apply_architectural_template("AIA_STANDARD")
        self.assertEqual(result["status"], "success")
        self.assertIn("layers_configured", result)
        self.assertGreater(len(result["layers_configured"]), 5)

    def test_invalid_template(self):
        result = s.apply_architectural_template("NONEXISTENT_TEMPLATE")
        self.assertEqual(result["status"], "error")


class TestListAvailableBlocks(unittest.TestCase):

    def test_returns_dict(self):
        result = s.list_available_blocks()
        self.assertIn("library_blocks", result)
        self.assertIn("drawing_blocks", result)


class TestSnapBlockToGrid(unittest.TestCase):

    def test_snaps_to_grid(self):
        result = s.snap_block_to_grid("Desk_1500x750", [1490, 2010], 1000, 1000)
        self.assertEqual(result["status"], "success")
        pt = result["snapped_point"]
        self.assertEqual(pt, [1000.0, 2000.0, 0.0])

class TestDraftingTools(unittest.TestCase):
    def test_offset_entity(self):
        # Draw a line
        line_res = s.draw_line([0, 0], [1000, 0])
        handle = line_res["handle"]
        # Offset it
        off_res = s.offset_entity(handle, 500)
        self.assertEqual(off_res["status"], "success")
        self.assertIn("new_handle", off_res)
        
    def test_trim_entity(self):
        h_line = s.draw_line([-500, 0], [500, 0])["handle"]
        v_line = s.draw_line([0, -500], [0, 500])["handle"]
        # Trim v_line using h_line, keeping the top part (point at 0, 200)
        trim_res = s.trim_entity(v_line, h_line, [0, 200])
        self.assertEqual(trim_res["status"], "success")
        
    def test_extend_entity(self):
        h_line = s.draw_line([-500, 500], [500, 500])["handle"]
        v_line = s.draw_line([0, 0], [0, 200])["handle"]
        # Extend v_line to h_line
        ext_res = s.extend_entity(v_line, h_line)
        self.assertEqual(ext_res["status"], "success")

if __name__ == "__main__":
    unittest.main(verbosity=2)
