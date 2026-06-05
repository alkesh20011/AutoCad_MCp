"""
Offline Integration test for the AutoCAD MCP Server backend.
Validates the geometry, snapping, and entity modification routines.
"""

import sys
import os
import logging

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from autocad_client import AutoCADClient
import coordinate_utils

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("TestAutoCADBackend")

def run_test():
    logger.info("Initializing AutoCADClient in FORCE MOCK mode...")
    client = AutoCADClient(force_mock=True)
    
    # 1. Connect
    assert client.connect() is True, "Failed to connect to Mock CAD engine"
    logger.info("Connection test: PASSED")
    
    # 2. Get Drawing Summary
    summary = client.get_summary()
    logger.info(f"Drawing summary retrieved: {summary}")
    assert "connection_mode" in summary
    assert summary["total_entities"] > 0
    logger.info("Drawing summary test: PASSED")
    
    # 3. Draw Polyline (Wall boundary)
    logger.info("Drawing test polyline...")
    points = [[0.0, 0.0], [4000.0, 0.0], [4000.0, 3000.0], [0.0, 3000.0]]
    handle = client.draw_polyline(points, layer="Walls", is_closed=True)
    logger.info(f"Polyline created with handle: {handle}")
    assert handle is not None
    
    # Verify entity exists in database
    entities = client.query_entities(layer_name="Walls", entity_type="Polyline")
    logger.info(f"Walls polyline query results: {entities}")
    created_wall = next((e for e in entities if e["handle"] == handle), None)
    assert created_wall is not None, "Created polyline not found in query results"
    assert created_wall["closed"] is True
    assert len(created_wall["vertices"]) == 4
    logger.info("Polyline drawing and query test: PASSED")
    
    # 4. Snap to grid check
    logger.info("Testing grid snapping...")
    test_pt = (2995.0, 1010.0, 0.0)
    snapped = coordinate_utils.snap_point_to_grid(test_pt, 100.0, 100.0)
    logger.info(f"Original: {test_pt} -> Snapped to 100x100 grid: {snapped}")
    assert snapped == (3000.0, 1000.0, 0.0)
    logger.info("Grid snapping test: PASSED")
    
    # 5. Insert & Align Door Block to Wall Segment
    logger.info("Testing block placement and alignment along wall centerline...")
    # Using the wall we just drew: p0 is [0,0], p1 is [4000,0].
    # Let's align a 900mm door block at 30% of the wall segment (length = 4000)
    ins_pt, rot_deg = coordinate_utils.align_block_to_wall(
        wall_start=(0.0, 0.0, 0.0),
        wall_end=(4000.0, 0.0, 0.0),
        block_offset_ratio=0.3, # 1200 units along wall
        wall_thickness=200.0,
        block_width=900.0,
        side="center"
    )
    logger.info(f"Door aligned position: {ins_pt}, rotation: {rot_deg} degrees")
    assert ins_pt == (1200.0, 0.0, 0.0)
    assert rot_deg == 0.0 # Horizontal wall has 0 rotation
    
    # Place block in mock
    door_handle = client.insert_block(
        block_name="Door_Single_900",
        point=list(ins_pt),
        rotation_degrees=rot_deg,
        scale=1.0
    )
    logger.info(f"Door block inserted with handle: {door_handle}")
    assert door_handle is not None
    logger.info("Block alignment and insertion test: PASSED")
    
    # 6. Entity modification
    logger.info("Testing entity modification (moving door)...")
    move_params = {
        "start_point": [0.0, 0.0, 0.0],
        "end_point": [100.0, 50.0, 0.0]
    }
    modify_ok = client.modify_entity(entity_id=door_handle, action="move", parameters=move_params)
    assert modify_ok is True
    
    # Re-query door and assert new coordinate
    doors = client.query_entities(entity_type="Block")
    door_ent = next((e for e in doors if e["handle"] == door_handle), None)
    logger.info(f"Moved door entity data: {door_ent}")
    assert door_ent is not None
    assert door_ent["insertion_point"] == [1300.0, 50.0, 0.0]
    logger.info("Entity modification test: PASSED")
    
    # 7. Delete entity
    logger.info("Testing entity deletion...")
    del_ok = client.modify_entity(entity_id=door_handle, action="delete", parameters={})
    assert del_ok is True
    doors_after_del = client.query_entities(entity_type="Block")
    assert not any(e["handle"] == door_handle for e in doors_after_del)
    logger.info("Entity deletion test: PASSED")
    
    logger.info("\nALL BACKEND AUTOMATION TESTS PASSED SUCCESSFULLY! ✅")

if __name__ == "__main__":
    run_test()
