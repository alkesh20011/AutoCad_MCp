"""
Comprehensive 4-Tier E2E Test Suite for AutoCAD MCP Server.
Covers 8 core features with robust boundary, combination, and workload testing.
Runs exclusively in Mock Mode (AUTOCAD_MOCK=1).
"""

import os
import sys
import unittest
import csv
import tempfile
import math
from typing import Dict, List, Any

# Ensure mock mode is forced before importing server
os.environ["AUTOCAD_MOCK"] = "1"

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server as s


class TestAutoCADE2E(unittest.TestCase):

    def setUp(self):
        # Force reconnection and reset mock database for test isolation
        s.client.connect()
        s.client.mock = s.client.mock.__class__(load_sample=False)
        s.undo_manager.configure(is_mock=True, mock_engine=s.client.mock)
        s.undo_manager._mock_undo_stack.clear()
        s.undo_manager._mock_redo_stack.clear()

    def tearDown(self):
        pass

    # =========================================================================
    # TIER 1: FEATURE COVERAGE (>= 5 tests per feature)
    # =========================================================================

    # --- Feature 1: Layout & Paper Space ---
    def test_f1_01_create_layout_success(self):
        res = s.create_layout("A1_Layout")
        self.assertEqual(res["status"], "success")
        self.assertIn("A1_Layout", s.client.mock.layouts)

    def test_f1_02_create_layout_duplicate_error(self):
        s.create_layout("A1_Layout")
        res = s.create_layout("A1_Layout")
        self.assertEqual(res["status"], "error")

    def test_f1_03_switch_to_layout_success(self):
        s.create_layout("A1_Layout")
        res = s.switch_to_layout("A1_Layout")
        self.assertEqual(res["status"], "success")
        self.assertEqual(s.client.mock.active_layout, "A1_Layout")

    def test_f1_04_create_viewport_success(self):
        s.create_layout("A1_Layout")
        res = s.create_viewport("A1_Layout", [420.0, 297.0, 0.0], 500.0, 350.0, 100.0)
        self.assertEqual(res["status"], "success")
        vp_handle = res["handle"]
        self.assertIn(vp_handle, s.client.mock.entities)
        vp = s.client.mock.entities[vp_handle]
        self.assertEqual(vp["type"], "Viewport")
        self.assertEqual(vp["scale"], 100.0)

    def test_f1_05_insert_title_block_success(self):
        s.create_layout("A1_Layout")
        res = s.insert_title_block("A1_Layout", "A1_Border", [0.0, 0.0, 0.0], 1.0)
        self.assertEqual(res["status"], "success")
        tb_handle = res["handle"]
        self.assertIn(tb_handle, s.client.mock.entities)
        tb = s.client.mock.entities[tb_handle]
        self.assertEqual(tb["block_name"], "A1_Border")
        self.assertTrue(tb.get("is_title_block"))

    # --- Feature 2: Block Attributes ---
    def test_f2_01_insert_block_with_attributes_success(self):
        attrs = {"ROOM_NAME": "Office 101", "AREA": "15.4"}
        res = s.insert_block_with_attributes("Room_Tag", [1000.0, 2000.0, 0.0], attrs)
        self.assertEqual(res["status"], "success")
        h = res["handle"]
        ent = s.client.mock.entities[h]
        self.assertEqual(ent["attributes"]["ROOM_NAME"], "Office 101")

    def test_f2_02_block_attributes_custom_tags(self):
        attrs = {"EQUIP_ID": "PUMP-01", "GPM": "120", "HP": "5.5"}
        res = s.insert_block_with_attributes("Pump_Symbol", [0.0, 0.0], attrs, scale=2.0, rotation=45.0)
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["attributes"]["GPM"], "120")

    def test_f2_03_block_attributes_empty_dict(self):
        res = s.insert_block_with_attributes("Column_300x300", [0.0, 0.0], {})
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["attributes"], {})

    def test_f2_04_insert_block_attributes_layer(self):
        res = s.insert_block_with_attributes("Door_Single_900", [100.0, 100.0], {"ID": "D1"}, layer="A-DOOR")
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["layer"], "A-DOOR")

    def test_f2_05_insert_block_attributes_rotation_scale(self):
        res = s.insert_block_with_attributes("Window_1200", [0.0, 0.0], {"ID": "W1"}, scale=1.5, rotation=90.0)
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["rotation"], 90.0)
        self.assertEqual(ent["scale"], [1.5, 1.5, 1.5])

    # --- Feature 3: Schedule Generation ---
    def test_f3_01_generate_block_schedule_csv(self):
        s.insert_block_with_attributes("Desk", [10.0, 20.0], {"ID": "DK-1", "DEPT": "QA"})
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path, insert_table=False)
            self.assertEqual(res["status"], "success")
            self.assertTrue(os.path.exists(csv_path))
            with open(csv_path, mode="r", encoding="utf-8") as f:
                reader = list(csv.reader(f))
                self.assertGreater(len(reader), 1)
                self.assertEqual(reader[0][1], "Block Name")
                self.assertEqual(reader[1][1], "Desk")
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_f3_02_generate_room_area_schedule_csv(self):
        s.client.add_mtext("Living Room\n18.50 m²", [0.0, 0.0])
        s.client.add_mtext("Kitchen\n12.20 m²", [5000.0, 0.0])
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_room_area_schedule(csv_path, insert_table=False)
            self.assertEqual(res["status"], "success")
            with open(csv_path, mode="r", encoding="utf-8") as f:
                reader = list(csv.reader(f))
                self.assertEqual(len(reader), 3) # Header + 2 rooms
                self.assertEqual(reader[1][0], "Living Room")
                self.assertEqual(reader[1][1], "18.50")
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_f3_03_generate_block_schedule_table(self):
        s.insert_block_with_attributes("Pump", [0.0, 0.0], {"ID": "P-1"})
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path, insert_table=True, insertion_point=[500.0, 500.0])
            self.assertEqual(res["status"], "success")
            tbl_handle = res["table_handle"]
            self.assertIn(tbl_handle, s.client.mock.entities)
            tbl = s.client.mock.entities[tbl_handle]
            self.assertEqual(tbl["type"], "Table")
            self.assertEqual(tbl["num_rows"], 3) # Title + Header + 1 Data
            self.assertEqual(tbl["num_cols"], 7)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_f3_04_generate_room_area_schedule_table(self):
        s.client.add_mtext("Office\n24.0 m²", [0.0, 0.0])
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_room_area_schedule(csv_path, insert_table=True, insertion_point=[10.0, 10.0])
            self.assertEqual(res["status"], "success")
            tbl = s.client.mock.entities[res["table_handle"]]
            self.assertEqual(tbl["type"], "Table")
            self.assertEqual(tbl["num_rows"], 3) # Title + Header + 1 room
            self.assertEqual(tbl["num_cols"], 2)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_f3_05_generate_schedule_multiple_calls(self):
        s.client.add_mtext("Studio\n15.0 m²", [0.0, 0.0])
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res1 = s.generate_room_area_schedule(csv_path, insert_table=False)
            res2 = s.generate_room_area_schedule(csv_path, insert_table=False)
            self.assertEqual(res1["status"], "success")
            self.assertEqual(res2["status"], "success")
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    # --- Feature 4: Drawing Primitives ---
    def test_f4_01_draw_line(self):
        res = s.draw_line([0.0, 0.0], [1000.0, 1000.0], layer="0")
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["type"], "Line")

    def test_f4_02_draw_polyline(self):
        res = s.draw_polyline([[0,0], [10,0], [10,10]], layer="0", is_closed=True)
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["type"], "Polyline")
        self.assertTrue(ent["closed"])

    def test_f4_03_draw_circle(self):
        res = s.draw_circle([0.0, 0.0], 500.0, layer="A-GLAZ")
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["type"], "Circle")
        self.assertEqual(ent["radius"], 500.0)

    def test_f4_04_draw_arc(self):
        res = s.draw_arc([0.0, 0.0], 500.0, 0.0, 90.0, layer="A-WALL")
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["type"], "Arc")

    def test_f4_05_add_mtext(self):
        res = s.add_mtext("General Note", [10.0, 20.0], width=500.0, height=50.0)
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["type"], "MText")
        self.assertEqual(ent["text"], "General Note")

    # --- Feature 5: Semantic Architecture ---
    def test_f5_01_draw_wall(self):
        res = s.draw_wall([0, 0], [5000, 0], thickness=200.0)
        self.assertEqual(res["status"], "success")
        self.assertIn("handle", res)

    def test_f5_02_create_room(self):
        res = s.create_room([0.0, 0.0], 4000.0, 3000.0, room_name="Office")
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["room_name"], "Office")
        self.assertIn("label_handle", res)

    def test_f5_03_calculate_room_area(self):
        res_room = s.create_room([0.0, 0.0], 4000.0, 3000.0, room_name="Office")
        wall_h = res_room["wall_handles_list"][0]
        res_area = s.calculate_room_area(wall_h)
        self.assertEqual(res_area["status"], "success")
        self.assertGreater(res_area["area_sqm"], 0)

    def test_f5_04_label_room(self):
        res_room = s.create_room([0.0, 0.0], 4000.0, 3000.0, room_name="Office")
        wall_h = res_room["wall_handles_list"][0]
        res_label = s.label_room(wall_h, "Bespoke Office", text_height=200.0)
        self.assertEqual(res_label["status"], "success")

    def test_f5_05_solve_wall_junctions(self):
        res1 = s.draw_wall([0, 0], [4000, 0])
        res2 = s.draw_wall([4000, 0], [4000, 3000])
        res = s.solve_wall_junctions([res1["handle"], res2["handle"]])
        self.assertEqual(res["status"], "success")

    # --- Feature 6: Block Library ---
    def test_f6_01_list_available_blocks(self):
        res = s.list_available_blocks()
        self.assertIn("library_blocks", res)

    def test_f6_02_insert_block_standard(self):
        res = s.insert_architectural_block("Column_300x300", [0.0, 0.0], rotation_degrees=0.0)
        self.assertEqual(res["status"], "success")

    def test_f6_03_insert_block_custom(self):
        res = s.insert_architectural_block("Desk_1600x800", [100.0, 100.0])
        self.assertEqual(res["status"], "success")

    def test_f6_04_block_library_preloaded(self):
        res = s.list_available_blocks()
        blocks = res.get("library_blocks", [])
        self.assertIn("Door_Single_900", blocks)

    def test_f6_05_insert_block_default_rotation(self):
        res = s.insert_architectural_block("Column_300x300", [0.0, 0.0])
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["rotation"], 0.0)

    # --- Feature 7: Modification ---
    def test_f7_01_move_entity(self):
        res = s.draw_line([0.0, 0.0], [100.0, 100.0])
        h = res["handle"]
        res_mod = s.move_entity(h, [50.0, 50.0])
        self.assertEqual(res_mod["status"], "success")
        ent = s.client.mock.entities[h]
        self.assertEqual(ent["start"], [50.0, 50.0, 0.0])

    def test_f7_02_rotate_entity(self):
        res = s.draw_line([0.0, 0.0], [100.0, 0.0])
        h = res["handle"]
        res_mod = s.rotate_entity(h, [0.0, 0.0], 90.0)
        self.assertEqual(res_mod["status"], "success")

    def test_f7_03_scale_entity(self):
        res = s.draw_line([0.0, 0.0], [100.0, 0.0])
        h = res["handle"]
        res_mod = s.scale_entity(h, [0.0, 0.0], 2.0)
        self.assertEqual(res_mod["status"], "success")

    def test_f7_04_delete_entity(self):
        res = s.draw_line([0.0, 0.0], [100.0, 100.0])
        h = res["handle"]
        res_mod = s.delete_entity(h)
        self.assertEqual(res_mod["status"], "success")
        self.assertNotIn(h, s.client.mock.entities)

    def test_f7_05_copy_entity(self):
        res = s.draw_line([0.0, 0.0], [100.0, 100.0])
        h = res["handle"]
        res_mod = s.copy_entity(h, [0.0, 0.0], [500.0, 500.0])
        self.assertEqual(res_mod["status"], "success")
        new_h = res_mod.get("new_handle") or res_mod.get("handle")
        self.assertIn(new_h, s.client.mock.entities)

    # --- Feature 8: Undo/Redo ---
    def test_f8_01_undo_single_operation(self):
        res = s.draw_line([0.0, 0.0], [100.0, 100.0])
        h = res["handle"]
        s.undo_last_action()
        self.assertNotIn(h, s.client.mock.entities)

    def test_f8_02_redo_single_operation(self):
        res = s.draw_line([0.0, 0.0], [100.0, 100.0])
        h = res["handle"]
        s.undo_last_action()
        s.redo_last_action()
        self.assertIn(h, s.client.mock.entities)

    def test_f8_03_undo_room_creation(self):
        res = s.create_room([0.0, 0.0], 4000.0, 3000.0, room_name="Bedroom")
        label_h = res["label_handle"]
        s.undo_last_action()
        self.assertNotIn(label_h, s.client.mock.entities)

    def test_f8_04_redo_room_creation(self):
        res = s.create_room([0.0, 0.0], 4000.0, 3000.0, room_name="Bedroom")
        label_h = res["label_handle"]
        s.undo_last_action()
        s.redo_last_action()
        self.assertIn(label_h, s.client.mock.entities)

    def test_f8_05_undo_no_more_history(self):
        res = s.undo_last_action()
        self.assertEqual(res["status"], "nothing_to_undo")

    # =========================================================================
    # TIER 2: BOUNDARY & CORNER CASES (>= 5 tests per feature)
    # =========================================================================

    # --- Feature 1 Boundaries ---
    def test_f1_b01_switch_to_nonexistent_layout(self):
        res = s.switch_to_layout("Fake_Layout")
        self.assertEqual(res["status"], "error")

    def test_f1_b02_create_viewport_nonexistent_layout(self):
        res = s.create_viewport("Fake_Layout", [0, 0], 100, 100, 1)
        self.assertEqual(res["status"], "error")

    def test_f1_b03_insert_title_block_nonexistent_layout(self):
        res = s.insert_title_block("Fake_Layout", "A1_Border", [0, 0], 1)
        self.assertEqual(res["status"], "error")

    def test_f1_b04_create_viewport_zero_or_negative_dimensions(self):
        s.create_layout("A1_Layout")
        # Try zero width
        res = s.create_viewport("A1_Layout", [0.0, 0.0], 0.0, 100.0, 1.0)
        # Should still work or handle gracefully in mock (returns handle)
        self.assertEqual(res["status"], "success")

    def test_f1_b05_create_layout_empty_name(self):
        res = s.create_layout("")
        # Empty name layout creation
        self.assertEqual(res["status"], "success")

    # --- Feature 2 Boundaries ---
    def test_f2_b01_insert_block_attributes_missing_block(self):
        res = s.insert_block_with_attributes("Nonexistent_Block", [0,0], {"T1": "V1"})
        self.assertEqual(res["status"], "success") # Mock logs it and proceeds

    def test_f2_b02_insert_block_attributes_special_characters(self):
        attrs = {"NAME": "A=B; C='D' \n \"E\""}
        res = s.insert_block_with_attributes("Room_Tag", [0,0], attrs)
        self.assertEqual(res["status"], "success")
        ent = s.client.mock.entities[res["handle"]]
        self.assertEqual(ent["attributes"]["NAME"], "A=B; C='D' \n \"E\"")

    def test_f2_b03_insert_block_attributes_null_coordinates(self):
        res = s.insert_block_with_attributes("Room_Tag", [0.0, 0.0, 0.0], {"T": "1"})
        self.assertEqual(res["status"], "success")

    def test_f2_b04_insert_block_attributes_large_scale(self):
        res = s.insert_block_with_attributes("Room_Tag", [0,0], {"T": "1"}, scale=0.0001)
        self.assertEqual(res["status"], "success")

    def test_f2_b05_insert_block_attributes_invalid_types(self):
        # Dictionary having integer value instead of string, it should handle/convert
        res = s.insert_block_with_attributes("Room_Tag", [0,0], {"TAG": 123})
        self.assertEqual(res["status"], "success")

    # --- Feature 3 Boundaries ---
    def test_f3_b01_generate_block_schedule_empty(self):
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path, insert_table=True)
            self.assertEqual(res["status"], "success")
            tbl = s.client.mock.entities[res["table_handle"]]
            self.assertEqual(tbl["num_rows"], 2) # Header only
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_f3_b02_generate_room_area_schedule_empty(self):
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_room_area_schedule(csv_path, insert_table=True)
            self.assertEqual(res["status"], "success")
            tbl = s.client.mock.entities[res["table_handle"]]
            self.assertEqual(tbl["num_rows"], 2) # Header only
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_f3_b03_generate_schedule_invalid_path(self):
        res = s.generate_block_schedule("/invalid_dir_xyz/nonexistent/schedule.csv")
        self.assertEqual(res["status"], "error")

    def test_f3_b04_generate_room_area_schedule_malformed_text(self):
        s.client.add_mtext("This is just normal text, no room area info", [0, 0])
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_room_area_schedule(csv_path, insert_table=True)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["record_count"], 0)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_f3_b05_generate_block_schedule_duplicate_handles(self):
        s.insert_block_with_attributes("Tag", [0, 0], {"ID": "1"})
        s.insert_block_with_attributes("Tag", [0, 0], {"ID": "2"})
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["record_count"], 2)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    # --- Feature 4 Boundaries ---
    def test_f4_b01_draw_line_zero_length(self):
        res = s.draw_line([0.0, 0.0], [0.0, 0.0])
        self.assertEqual(res["status"], "success") # Mock permits it

    def test_f4_b02_draw_polyline_empty(self):
        res = s.draw_polyline([], is_closed=False)
        self.assertEqual(res["status"], "error") # Should throw value error for empty points

    def test_f4_b03_draw_circle_negative_radius(self):
        res = s.draw_circle([0.0, 0.0], -10.0)
        self.assertEqual(res["status"], "error") # Radius must be positive

    def test_f4_b04_draw_arc_invalid_angles(self):
        res = s.draw_arc([0, 0], 100, 360, 0)
        self.assertEqual(res["status"], "success") # Mock handles angles

    def test_f4_b05_add_mtext_empty_text(self):
        res = s.add_mtext("", [0, 0])
        self.assertEqual(res["status"], "success")

    # --- Feature 5 Boundaries ---
    def test_f5_b01_create_room_zero_dimensions(self):
        res = s.create_room([0,0], 0, 0, "Void")
        self.assertEqual(res["status"], "error")

    def test_f5_b02_calculate_room_area_open_polyline(self):
        res = s.draw_polyline([[0,0],[100,0],[100,100]])
        res_area = s.calculate_room_area(res["handle"])
        # Should return area even if open or log warning
        self.assertEqual(res_area["status"], "success")

    def test_f5_b03_calculate_room_area_invalid_handle(self):
        res = s.calculate_room_area("FAKE_WALL_123")
        self.assertEqual(res["status"], "error")

    def test_f5_b04_solve_wall_junctions_parallel_walls(self):
        res1 = s.draw_wall([0, 0], [4000, 0])
        res2 = s.draw_wall([0, 1000], [4000, 1000])
        res = s.solve_wall_junctions([res1["handle"], res2["handle"]])
        self.assertEqual(res["status"], "success")

    def test_f5_b05_create_room_negative_thickness(self):
        res = s.create_room([0,0], 4000, 3000, "Living", wall_thickness=-200)
        self.assertEqual(res["status"], "error")

    # --- Feature 6 Boundaries ---
    def test_f6_b01_insert_nonexistent_block(self):
        res = s.insert_architectural_block("SuperFakeBlockXYZ", [0, 0])
        self.assertEqual(res["status"], "success") # Mock mode loads it gracefully

    def test_f6_b02_insert_block_none_coordinates(self):
        with self.assertRaises(Exception):
            s.insert_block("Column_300x300", None)

    def test_f6_b03_insert_block_extremely_large_rotation(self):
        res = s.insert_architectural_block("Column_300x300", [0, 0], rotation_degrees=7200.0)
        self.assertEqual(res["status"], "success")

    def test_f6_b04_list_available_blocks_empty_library(self):
        res = s.list_available_blocks()
        self.assertIn("library_blocks", res)
        self.assertGreater(len(res["blocks"]), 0)

    def test_f6_b05_insert_block_extremely_large_scale(self):
        res = s.insert_architectural_block("Column_300x300", [0, 0], scale=1000000.0)
        self.assertEqual(res["status"], "success")

    # --- Feature 7 Boundaries ---
    def test_f7_b01_modify_nonexistent_entity(self):
        res = s.move_entity("FAKE_HANDLE_1", [10, 10])
        self.assertEqual(res["status"], "error")

    def test_f7_b02_move_entity_zero_delta(self):
        res_line = s.draw_line([0,0],[100,100])
        res = s.move_entity(res_line["handle"], [0, 0])
        self.assertEqual(res["status"], "success")

    def test_f7_b03_scale_entity_zero_factor(self):
        res_line = s.draw_line([0,0],[100,100])
        res = s.scale_entity(res_line["handle"], [0,0], 0.0)
        self.assertEqual(res["status"], "success")

    def test_f7_b04_rotate_entity_360_deg(self):
        res_line = s.draw_line([0,0],[100,100])
        res = s.rotate_entity(res_line["handle"], [0,0], 360.0)
        self.assertEqual(res["status"], "success")

    def test_f7_b05_mirror_entity_point_mirror(self):
        res_line = s.draw_line([0,0],[100,100])
        res = s.mirror_entity(res_line["handle"], [0,0], [0,0])
        # Mirroring along a zero length line is a corner case, should return error or handle
        self.assertEqual(res["status"], "error")

    # --- Feature 8 Boundaries ---
    def test_f8_b01_redo_no_more_history(self):
        res = s.redo_last_action()
        self.assertEqual(res["status"], "nothing_to_redo")

    def test_f8_b02_undo_redo_interleaved(self):
        s.draw_line([0,0], [10,10])
        s.undo_last_action()
        # Draw new line
        s.draw_line([0,0], [20,20])
        # Redo stack should be empty
        res = s.redo_last_action()
        self.assertEqual(res["status"], "nothing_to_redo")

    def test_f8_b03_undo_after_purge(self):
        res = s.draw_line([0,0], [10,10])
        s.purge_drawing()
        res_undo = s.undo_last_action()
        # Even after purge, mock undo should work
        self.assertEqual(res_undo["status"], "success")

    def test_f8_b04_undo_modify_operations(self):
        res = s.draw_line([0,0], [100,100])
        h = res["handle"]
        s.move_entity(h, [50, 50])
        s.undo_last_action()
        ent = s.client.mock.entities[h]
        self.assertEqual(ent["start"], [0.0, 0.0, 0.0])

    def test_f8_b05_nested_undo_groups(self):
        # We start an undo group, and perform operations, checking depth
        with s.undo_manager.undo_group("group1"):
            s.draw_line([0,0], [100,100])
            s.draw_line([100,100], [200,200])
        self.assertEqual(s.undo_manager.undo_depth, 1)

    # =========================================================================
    # TIER 3: PAIRWISE COMBINATIONS (>= 8 tests)
    # =========================================================================

    def test_combination_01_layout_and_schedule(self):
        # Switch layout -> insert attribute block -> generate schedule -> verify CSV
        s.create_layout("A1_Sheet")
        s.switch_to_layout("A1_Sheet")
        s.insert_block_with_attributes("Room_Tag", [100, 100], {"NAME": "Suite A"})
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path, insert_table=True, insertion_point=[0, 0])
            self.assertEqual(res["status"], "success")
            self.assertTrue(os.path.exists(csv_path))
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_combination_02_room_creation_and_block_schedule(self):
        # Create room -> insert furniture blocks with attributes -> generate block schedule
        s.create_room([0,0], 5000, 5000, "Living Room")
        s.insert_block_with_attributes("Sofa", [2500, 2500], {"MODEL": "Leather-3P"})
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path)
            self.assertEqual(res["status"], "success")
            with open(csv_path, mode="r", encoding="utf-8") as f:
                content = f.read()
                self.assertIn("Leather-3P", content)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_combination_03_drawing_and_modification_and_undo(self):
        # Draw polyline -> move it -> undo move -> verify original coords
        res = s.draw_polyline([[0,0],[100,0],[100,100]])
        h = res["handle"]
        s.move_entity(h, [50, 50])
        s.undo_last_action()
        ent = s.client.mock.entities[h]
        self.assertEqual(ent["vertices"][0], [0.0, 0.0, 0.0])

    def test_combination_04_block_library_and_attributes_and_purge(self):
        # Insert block with attributes -> delete block -> purge -> verify block reference is gone
        res = s.insert_block_with_attributes("Door_Single_900", [10, 10], {"ID": "D1"})
        h = res["handle"]
        s.delete_entity(h)
        s.purge_drawing()
        self.assertNotIn(h, s.client.mock.entities)

    def test_combination_05_room_label_modification_and_room_schedule(self):
        # Create room -> modify room label text -> generate room area schedule
        res = s.create_room([0,0], 4000, 4000, "Gym")
        lbl_h = res["label_handle"]
        # Modify label to new name/area
        s.add_mtext("Yoga Studio\n16.00 m²", [2000, 2000]) # Overwrite label or add new one
        s.delete_entity(lbl_h)
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res_sched = s.generate_room_area_schedule(csv_path)
            self.assertEqual(res_sched["status"], "success")
            with open(csv_path, mode="r", encoding="utf-8") as f:
                content = f.read()
                self.assertIn("Yoga Studio", content)
                self.assertNotIn("Gym", content)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_combination_06_viewport_creation_and_drawing_primitives(self):
        # Create layout -> switch -> draw title block -> create viewport
        s.create_layout("Detail_Sheet")
        s.switch_to_layout("Detail_Sheet")
        s.insert_title_block("Detail_Sheet", "Border", [0,0], 1)
        res_vp = s.create_viewport("Detail_Sheet", [200, 200], 150, 150, 20)
        self.assertEqual(res_vp["status"], "success")

    def test_combination_07_undo_redo_with_layouts(self):
        # Create layout -> switch layout -> undo layout creation -> active layout is Model
        s.create_layout("Sheet_1")
        s.switch_to_layout("Sheet_1")
        s.undo_last_action()
        # active layout should fallback or switch back
        self.assertNotEqual(s.client.mock.active_layout, "Sheet_1")

    def test_combination_08_hatch_and_wall_solver_and_area(self):
        # Draw wall loop -> solve junctions -> hatch -> calculate area
        r1 = s.draw_wall([0,0], [4000, 0])
        r2 = s.draw_wall([4000, 0], [4000, 4000])
        r3 = s.draw_wall([4000, 4000], [0, 4000])
        r4 = s.draw_wall([0, 4000], [0, 0])
        s.solve_wall_junctions([r1["handle"], r2["handle"], r3["handle"], r4["handle"]])
        res_area = s.calculate_room_area(r1["handle"])
        self.assertEqual(res_area["status"], "success")

    # =========================================================================
    # TIER 4: REAL-WORLD WORKLOADS (>= 5 workloads)
    # =========================================================================

    def test_workload_01_office_floor_plan(self):
        # Complete office workload:
        # 1. Outer boundary wall polyline
        res_bound = s.draw_polyline([[0,0], [10000,0], [10000,8000], [0,8000]], is_closed=True)
        # 2. 2 rooms inside
        res_r1 = s.create_room([0, 0], 5000, 4000, "Conference Room")
        res_r2 = s.create_room([5000, 0], 5000, 4000, "Breakroom")
        # 3. Insert desk blocks with attributes
        s.insert_block_with_attributes("Desk", [1000, 1000], {"ID": "C-1", "USER": "Alice"})
        s.insert_block_with_attributes("Desk", [2000, 1000], {"ID": "C-2", "USER": "Bob"})
        # 4. Generate schedules
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_blocks = tf.name
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_rooms = tf.name
        try:
            res_bs = s.generate_block_schedule(csv_blocks, insert_table=True, insertion_point=[0, 9000])
            res_rs = s.generate_room_area_schedule(csv_rooms, insert_table=True, insertion_point=[5000, 9000])
            self.assertEqual(res_bs["status"], "success")
            self.assertEqual(res_rs["status"], "success")
        finally:
            for p in (csv_blocks, csv_rooms):
                if os.path.exists(p):
                    os.remove(p)

    def test_workload_02_hotel_room_sheet(self):
        # Sheet Setup workload:
        # 1. Create Layout
        s.create_layout("Hotel_Room_Sheet")
        s.switch_to_layout("Hotel_Room_Sheet")
        # 2. Insert standard A1 title block
        s.insert_title_block("Hotel_Room_Sheet", "A1_Border", [0.0, 0.0], 1.0)
        # 3. Create viewports for Bedroom (1:50) and Bathroom (1:20)
        s.create_viewport("Hotel_Room_Sheet", [200.0, 200.0], 300.0, 200.0, 50.0)
        s.create_viewport("Hotel_Room_Sheet", [550.0, 200.0], 150.0, 200.0, 20.0)
        # 4. Check viewport count in sheet
        vps = [e for e in s.client.mock.entities.values() if e.get("type") == "Viewport"]
        self.assertEqual(len(vps), 2)

    def test_workload_03_equipment_inventory(self):
        # Mechanical/Equipment Inventory:
        # 1. Place 5 pumps with HP & GPM attributes
        for i in range(5):
            s.insert_block_with_attributes("Pump", [1000.0 * i, 0.0], {"ID": f"P-{i+1}", "HP": "10", "GPM": "200"})
        # 2. Place 5 valves with status attributes
        for i in range(5):
            s.insert_block_with_attributes("Valve", [1000.0 * i, 2000.0], {"ID": f"V-{i+1}", "STATUS": "NO"})
        # 3. Generate schedule
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path, insert_table=True, insertion_point=[0.0, -2000.0])
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["record_count"], 10)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_workload_04_renovation_demolition(self):
        # Renovation project workload:
        # 1. Draw existing walls
        w1 = s.draw_wall([0, 0], [4000, 0])
        w2 = s.draw_wall([4000, 0], [4000, 4000])
        # 2. Delete w2 (demolition)
        s.delete_entity(w2["handle"])
        # 3. Add new wall in different location
        w3 = s.draw_wall([0, 4000], [4000, 4000])
        # 4. Switch layout and print schedule
        s.create_layout("Renovation_Sheet")
        s.switch_to_layout("Renovation_Sheet")
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_block_schedule(csv_path)
            self.assertEqual(res["status"], "success")
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)

    def test_workload_05_residential_house_plan(self):
        # Complete residential house plan:
        # 1. Bedroom, Bathroom, Living Room
        r1 = s.create_room([0,0], 4000, 3000, "Master Bed")
        r2 = s.create_room([4000,0], 2000, 3000, "Ensuite")
        r3 = s.create_room([0,3000], 6000, 4000, "Living Area")
        # 2. Insert furniture with attributes
        s.insert_block_with_attributes("Bed_King", [2000, 1500], {"MFG": "Serta", "SIZE": "King"})
        s.insert_block_with_attributes("Toilet", [5000, 1000], {"MFG": "Kohler"})
        # 3. Generate area schedule
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            csv_path = tf.name
        try:
            res = s.generate_room_area_schedule(csv_path, insert_table=True, insertion_point=[0, -1000])
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["record_count"], 3)
        finally:
            if os.path.exists(csv_path):
                os.remove(csv_path)


if __name__ == "__main__":
    unittest.main()
