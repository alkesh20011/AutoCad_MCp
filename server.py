"""
AutoCAD MCP Server — Production Grade.
Exposes ~40 architectural CAD tools to LLMs via the Model Context Protocol.

Phase 1: Bug fixes + undo/redo + unit system
Phase 2: File I/O, primitives, block library, copy/mirror/array, layers, fast query
Phase 3: Dimensions, text, hatching, wall junctions, room area
Phase 4: Spatial summary, compound room builder, drawing templates
"""

import math
import os
import sys
import logging
from typing import Any, Dict, List, Optional

from mcp.server.fastmcp import FastMCP

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from autocad_client import AutoCADClient
from config import config
from undo_manager import undo_manager
from unit_engine import unit_engine
from block_library import block_library
import coordinate_utils as coord

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - [%(levelname)s] - %(message)s",
)
logger = logging.getLogger("AutoCAD_MCP_Server")

# Initialize the FastMCP server
mcp = FastMCP("AutoCAD_Architectural_Bridge")

# Initialize the AutoCAD client
force_mock = config.get("mock.force_mock", False) or (os.environ.get("AUTOCAD_MOCK") == "1")
client = AutoCADClient(force_mock=force_mock)

# Configure global managers once client connects
def _init_globals():
    client.connect()
    undo_manager.configure(
        doc=client._doc if not client.is_mock else None,
        is_mock=client.is_mock,
        mock_engine=client.mock,
    )
    block_library.add_search_paths(config.get("block_library.search_paths", ["./blocks/"]))

_init_globals()


# =============================================================================
# CONTEXT / QUERY TOOLS (Phase 1)
# =============================================================================

@mcp.tool()
def get_drawing_summary() -> Dict[str, Any]:
    """
    Returns the active drawing's layers, entity count, model space extents, and unit system.
    
    ALWAYS call this first to understand the coordinate space and scale before drawing anything.
    The extents tell you where existing geometry is so you can place new elements correctly.
    """
    logger.info("Tool: get_drawing_summary()")
    try:
        with undo_manager.undo_group("get_drawing_summary"):
            return client.get_summary()
    except Exception as e:
        logger.error(f"get_drawing_summary error: {e}")
        return {"error": str(e)}


@mcp.tool()
def get_drawing_units() -> Dict[str, Any]:
    """
    Returns the current drawing unit system (mm, inches, feet, meters).
    
    IMPORTANT: Call this before specifying any dimensions. If the drawing is in mm,
    a wall described as "4 meters" must be passed as 4000.0. The system will help
    convert if you specify from_unit in dimensional tools.
    
    Returns:
        drawing_unit: The unit AutoCAD uses internally
        preferred_input_unit: The unit you should use when passing dimensions
        conversion_factor: Multiply your input by this to get drawing units
    """
    logger.info("Tool: get_drawing_units()")
    try:
        return client.get_unit_info()
    except Exception as e:
        return {"error": str(e)}


@mcp.tool()
def query_entities(
    layer_name: Optional[str] = None,
    entity_type: Optional[str] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """
    Retrieves entities from model space with optional layer and type filters.
    
    Use this to 'see' what's in the drawing: identify walls, doors, columns, and their
    exact coordinates. Returns handles (IDs) you can use with modify_entity and other tools.
    
    Parameters:
        layer_name: Filter by layer (e.g. 'A-WALL', 'A-DOOR', 'S-COLS')
        entity_type: Filter by type: 'Polyline', 'Line', 'Block', 'Circle', 'Arc', 'Text'
        limit: Max entities to return (default 100 — keep low for large drawings)
        
    TIP: For large drawings, prefer query_entities_fast() which uses server-side filtering.
    """
    logger.info(f"Tool: query_entities(layer={layer_name}, type={entity_type}, limit={limit})")
    try:
        return client.query_entities(layer_name=layer_name, entity_type=entity_type, limit=limit)
    except Exception as e:
        logger.error(f"query_entities error: {e}")
        return [{"error": str(e)}]


@mcp.tool()
def query_entities_fast(
    layer_name: Optional[str] = None,
    entity_type: Optional[str] = None,
    bounding_box: Optional[List[List[float]]] = None,
    block_name: Optional[str] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """
    HIGH-PERFORMANCE entity query using AutoCAD's server-side SelectionSet filtering.
    Use this for large drawings (5000+ entities) where query_entities() is too slow.
    
    Parameters:
        layer_name: Filter by layer name
        entity_type: Filter by type ('Polyline', 'Block', 'Line', 'Circle', etc.)
        bounding_box: Spatial filter [[min_x, min_y], [max_x, max_y]] — only returns
                      entities within this rectangular region
        block_name: For Block type, filter by block definition name (e.g. 'Door_Single_900')
        limit: Max results (default 100)
    """
    logger.info(f"Tool: query_entities_fast(layer={layer_name}, type={entity_type}, bbox={bounding_box is not None})")
    try:
        return client.query_entities_fast(
            layer_name=layer_name,
            entity_type=entity_type,
            bounding_box=bounding_box,
            block_name=block_name,
            limit=limit,
        )
    except Exception as e:
        logger.error(f"query_entities_fast error: {e}")
        return [{"error": str(e)}]


@mcp.tool()
def get_spatial_summary(grid_resolution: int = 5) -> Dict[str, Any]:
    """
    Returns a high-level spatial map of the drawing divided into a grid.
    
    Use this instead of query_entities when you need to reason about 'what is in the
    north-west corner' or 'how densely populated is the center' without loading every
    entity coordinate. Essential for large drawings to stay within context limits.
    
    Parameters:
        grid_resolution: Number of grid cells along each axis (default 5 = 5×5 = 25 cells)
        
    Returns:
        grid: List of cells, each with bounds and entity type/count summary
        total_entities: Total entity count
        extents: Overall drawing bounds
    """
    logger.info(f"Tool: get_spatial_summary(resolution={grid_resolution})")
    try:
        summary = client.get_summary()
        extents = summary.get("model_space_extents", {})
        mn = extents.get("min_point", [0, 0, 0])
        mx = extents.get("max_point", [1000, 1000, 0])

        x_range = mx[0] - mn[0]
        y_range = mx[1] - mn[1]

        if x_range <= 0 or y_range <= 0:
            return {"error": "Drawing has no spatial extent.", "summary": summary}

        cell_w = x_range / grid_resolution
        cell_h = y_range / grid_resolution

        # Query all entities (limited)
        entities = client.query_entities(limit=2000)

        grid = []
        labels = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

        for row in range(grid_resolution):
            for col in range(grid_resolution):
                cell_min_x = mn[0] + col * cell_w
                cell_min_y = mn[1] + row * cell_h
                cell_max_x = cell_min_x + cell_w
                cell_max_y = cell_min_y + cell_h

                cell_label = f"{labels[row]}{col + 1}" if row < len(labels) else f"R{row}C{col}"

                # Count entities whose bounding box overlaps this cell
                type_counts: Dict[str, int] = {}
                for ent in entities:
                    bb = ent.get("bounding_box")
                    if bb:
                        emn, emx = bb["min_point"], bb["max_point"]
                        if (emx[0] >= cell_min_x and emn[0] <= cell_max_x and
                                emx[1] >= cell_min_y and emn[1] <= cell_max_y):
                            t = ent.get("type", "Unknown")
                            type_counts[t] = type_counts.get(t, 0) + 1

                contents = [f"{cnt} {t}{'s' if cnt > 1 else ''}" for t, cnt in sorted(type_counts.items())]
                grid.append({
                    "cell": cell_label,
                    "bounds": [cell_min_x, cell_min_y, cell_max_x, cell_max_y],
                    "contents": contents,
                    "entity_count": sum(type_counts.values()),
                })

        return {
            "grid": grid,
            "grid_resolution": f"{grid_resolution}x{grid_resolution}",
            "extents": extents,
            "total_entities": summary.get("total_entities", 0),
            "note": "Use cell 'bounds' to focus query_entities_fast() on specific areas.",
        }

    except Exception as e:
        logger.error(f"get_spatial_summary error: {e}")
        return {"error": str(e)}


# =============================================================================
# DRAWING TOOLS (Phase 2 — Primitives)
# =============================================================================

@mcp.tool()
def draw_line(
    start_point: List[float],
    end_point: List[float],
    layer: str = "0",
) -> Dict[str, Any]:
    """
    Draws a single line between two points.
    
    Parameters:
        start_point: [x, y] or [x, y, z] in drawing units
        end_point: [x, y] or [x, y, z] in drawing units
        layer: Layer name (default '0')
        
    Returns: {"status": "success", "handle": "A2F", "layer": "A-WALL"}
    """
    logger.info(f"Tool: draw_line(start={start_point}, end={end_point}, layer={layer})")
    try:
        with undo_manager.undo_group("draw_line"):
            handle = client.draw_line(start_point, end_point, layer)
        return {"status": "success", "handle": handle, "layer": layer}
    except Exception as e:
        logger.error(f"draw_line error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def draw_polyline(
    points_list: List[List[float]],
    layer: str = "0",
    is_closed: bool = False,
) -> Dict[str, Any]:
    """
    Draws a polyline through a sequence of points.
    
    Parameters:
        points_list: List of [x, y] or [x, y, z] coordinate lists.
                     Example: [[0, 0], [5000, 0], [5000, 4000], [0, 4000]]
        layer: Target layer (created if missing)
        is_closed: If True, connects last point back to first
        
    Returns: {"status": "success", "handle": "B3A", "layer": "A-WALL"}
    """
    logger.info(f"Tool: draw_polyline({len(points_list)} pts, layer={layer}, closed={is_closed})")
    try:
        with undo_manager.undo_group("draw_polyline"):
            handle = client.draw_polyline(points_list, layer=layer, is_closed=is_closed)
        return {"status": "success", "handle": handle, "layer": layer}
    except Exception as e:
        logger.error(f"draw_polyline error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def draw_circle(
    center: List[float],
    radius: float,
    layer: str = "0",
) -> Dict[str, Any]:
    """
    Draws a circle.
    
    Parameters:
        center: [x, y] or [x, y, z] center point
        radius: Radius in drawing units (mm)
        layer: Target layer
    """
    logger.info(f"Tool: draw_circle(center={center}, radius={radius}, layer={layer})")
    try:
        if radius <= 0:
            return {"status": "error", "error": f"Radius must be positive, got {radius}."}
        with undo_manager.undo_group("draw_circle"):
            handle = client.draw_circle(center, radius, layer)
        return {"status": "success", "handle": handle, "layer": layer, "radius": radius}
    except Exception as e:
        logger.error(f"draw_circle error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def draw_arc(
    center: List[float],
    radius: float,
    start_angle: float,
    end_angle: float,
    layer: str = "0",
) -> Dict[str, Any]:
    """
    Draws an arc.
    
    Parameters:
        center: [x, y] or [x, y, z] center point
        radius: Radius in drawing units
        start_angle: Start angle in DEGREES (0=East/+X, 90=North/+Y, CCW positive)
        end_angle: End angle in DEGREES
        layer: Target layer
        
    Example: A quarter-circle arc from East to North:
        start_angle=0, end_angle=90
    """
    logger.info(f"Tool: draw_arc(center={center}, r={radius}, {start_angle}°-{end_angle}°, layer={layer})")
    try:
        with undo_manager.undo_group("draw_arc"):
            handle = client.draw_arc(center, radius, start_angle, end_angle, layer)
        return {"status": "success", "handle": handle, "layer": layer}
    except Exception as e:
        logger.error(f"draw_arc error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def draw_rectangle(
    corner1: List[float],
    corner2: List[float],
    layer: str = "0",
) -> Dict[str, Any]:
    """
    Draws an axis-aligned rectangle as a closed polyline.
    
    Parameters:
        corner1: [x, y] first diagonal corner
        corner2: [x, y] opposite diagonal corner
        layer: Target layer
    """
    logger.info(f"Tool: draw_rectangle(c1={corner1}, c2={corner2}, layer={layer})")
    try:
        x1, y1 = corner1[0], corner1[1]
        x2, y2 = corner2[0], corner2[1]
        points = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
        with undo_manager.undo_group("draw_rectangle"):
            handle = client.draw_polyline(points, layer=layer, is_closed=True)
        return {"status": "success", "handle": handle, "layer": layer,
                "width": abs(x2 - x1), "height": abs(y2 - y1)}
    except Exception as e:
        logger.error(f"draw_rectangle error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# SEMANTIC ARCHITECTURE TOOLS (Phases 1 & 3)
# =============================================================================

@mcp.tool()
def draw_wall(
    start_point: List[float],
    end_point: List[float],
    thickness: float = 200.0,
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    HIGH-LEVEL TOOL: Draws a double-line architectural wall as a closed polyline.
    
    The wall is centered on the axis line between start_point and end_point.
    The polyline represents the wall boundary (not just the centerline).
    
    Parameters:
        start_point: [x, y] or [x, y, z] wall axis start (in drawing units, default mm)
        end_point: [x, y] or [x, y, z] wall axis end
        thickness: Wall thickness (default 200mm = 8 inches). Interior walls: 100-150mm.
                   Exterior walls: 200-350mm.
        layer: Layer name. Default uses config value ('A-WALL').
        
    Returns:
        handle: Entity handle for use with align_block_to_wall_segment, modify_entity, etc.
        wall_length: Calculated wall length
        wall_axis: The centerline start and end points
    """
    logger.info(f"Tool: draw_wall(start={start_point}, end={end_point}, thickness={thickness})")
    try:
        if layer is None:
            layer = config.layer("walls")

        x1, y1 = start_point[0], start_point[1]
        x2, y2 = end_point[0], end_point[1]
        dx = x2 - x1
        dy = y2 - y1
        length = math.sqrt(dx * dx + dy * dy)

        if length < config.arch("min_wall_length"):
            return {"status": "error", "error": f"Wall length {length:.1f} is shorter than minimum {config.arch('min_wall_length')}"}

        corners = coord.calculate_wall_corners(
            (x1, y1, start_point[2] if len(start_point) > 2 else 0.0),
            (x2, y2, end_point[2] if len(end_point) > 2 else 0.0),
            thickness,
        )

        with undo_manager.undo_group("draw_wall"):
            handle = client.draw_polyline(corners, layer=layer, is_closed=True)

        # Store thickness on the entity for later use by align_block_to_wall_segment
        if client.is_mock and handle in client.mock.entities:
            client.mock.entities[handle]["thickness"] = thickness

        return {
            "status": "success",
            "handle": handle,
            "layer": layer,
            "wall_length": round(length, 2),
            "wall_axis": {"start": start_point, "end": end_point},
            "thickness": thickness,
        }
    except Exception as e:
        logger.error(f"draw_wall error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def create_room(
    origin: List[float],
    width: float,
    height: float,
    room_name: str = "Room",
    wall_thickness: float = 200.0,
    doors: Optional[List[Dict[str, Any]]] = None,
    windows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    HIGH-LEVEL COMPOUND TOOL: Creates a complete room with walls, optional doors/windows,
    a room label, and area calculation — all in a single call.
    
    This replaces 8-10 individual tool calls (4 walls + doors + windows + label).
    
    Parameters:
        origin: [x, y] bottom-left corner of the room (external face)
        width: Room external width (along X axis) in drawing units
        height: Room external height/depth (along Y axis) in drawing units
        wall_thickness: Wall thickness (default 200mm)
        room_name: Label text for the room (e.g. "Living Room", "Bedroom 1")
        doors: List of door specs. Each is:
               {"wall": "south", "offset_ratio": 0.5, "width": 900, "block": "Door_Single_900"}
               wall options: "north", "south", "east", "west"
               offset_ratio: 0.0=start of wall, 0.5=middle, 1.0=end
        windows: List of window specs. Same format as doors but "block" defaults to "Window_Fixed_1200"
        
    Returns:
        wall_handles: Dict mapping wall direction to entity handle
        door_handles: List of inserted door block handles
        window_handles: List of inserted window block handles
        label_handle: Room name text handle
        area_sqm: Floor area in square meters (based on internal dimensions)
    """
    logger.info(f"Tool: create_room(origin={origin}, {width}x{height}, '{room_name}')")
    try:
        width = float(width)
        height = float(height)
        wall_thickness = float(wall_thickness)

        # Validate dimensions
        if width <= 0 or height <= 0:
            return {"status": "error", "error": f"Room dimensions must be positive. Got width={width}, height={height}."}
        if wall_thickness <= 0:
            return {"status": "error", "error": f"wall_thickness must be positive. Got {wall_thickness}."}
        ox, oy = origin[0], origin[1]
        oz = origin[2] if len(origin) > 2 else 0.0
        half_t = wall_thickness / 2.0

        # Define wall centerlines
        wall_axes = {
            "south": ([ox, oy, oz], [ox + width, oy, oz]),
            "east": ([ox + width, oy, oz], [ox + width, oy + height, oz]),
            "north": ([ox + width, oy + height, oz], [ox, oy + height, oz]),
            "west": ([ox, oy + height, oz], [ox, oy, oz]),
        }

        wall_layer = config.layer("walls")
        wall_handles: Dict[str, str] = {}

        with undo_manager.undo_group(f"create_room_{room_name}"):
            # Draw the four walls
            for direction, (start, end) in wall_axes.items():
                corners = coord.calculate_wall_corners(
                    tuple(start), tuple(end), wall_thickness
                )
                h = client.draw_polyline(corners, layer=wall_layer, is_closed=True)
                if client.is_mock and h in client.mock.entities:
                    client.mock.entities[h]["thickness"] = wall_thickness
                wall_handles[direction] = h

            door_handles = []
            if doors:
                for door_spec in doors:
                    wall_dir = door_spec.get("wall", "south")
                    offset = door_spec.get("offset_ratio", 0.5)
                    dw = door_spec.get("width", 900.0)
                    block = door_spec.get("block", "Door_Single_900")
                    wall_h = wall_handles.get(wall_dir)
                    if wall_h:
                        result = _insert_on_wall(client, wall_h, block, offset, dw, wall_thickness, "A-DOOR")
                        if result:
                            door_handles.append(result)

            window_handles = []
            if windows:
                for win_spec in windows:
                    wall_dir = win_spec.get("wall", "east")
                    offset = win_spec.get("offset_ratio", 0.5)
                    ww = win_spec.get("width", 1200.0)
                    block = win_spec.get("block", "Window_Fixed_1200")
                    wall_h = wall_handles.get(wall_dir)
                    if wall_h:
                        result = _insert_on_wall(client, wall_h, block, offset, ww, wall_thickness, "A-GLAZ")
                        if result:
                            window_handles.append(result)

            # Internal room dimensions
            internal_w = width - wall_thickness
            internal_h = height - wall_thickness
            area_sqm = round((internal_w * internal_h) / 1_000_000, 2)  # mm² → m²

            # Room label at centroid
            cx = ox + width / 2
            cy = oy + height / 2
            label_text = f"{room_name}\n{area_sqm} m²" if area_sqm > 0 else room_name
            text_height = min(width, height) * 0.08
            label_h = client.add_mtext(label_text, [cx, cy, oz], width=width * 0.6, height=text_height,
                                       layer=config.layer("text"))

        return {
            "status": "success",
            "room_name": room_name,
            "wall_handles": wall_handles,
            "wall_handles_list": list(wall_handles.values()),  # indexed access alias
            "door_handles": door_handles,
            "window_handles": window_handles,
            "label_handle": label_h,
            "dimensions": {"width": width, "height": height, "wall_thickness": wall_thickness},
            "area_sqm": area_sqm,
            "origin": origin,
        }

    except Exception as e:
        logger.error(f"create_room error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def cleanup_wall_junctions(
    wall_handles: List[str],
    junction_type: str = "auto",
) -> Dict[str, Any]:
    """
    PROFESSIONAL TOOL: Analyzes and cleans up where walls meet, creating professional junctions.
    
    Without this, intersecting walls overlap, creating messy corner conditions that violate
    professional drafting standards.
    
    Parameters:
        wall_handles: List of handles for walls you want to clean up (from draw_wall)
        junction_type: "auto" handles all junction types, or specify "L", "T", or "cross"
        
    Returns:
        modified_count: How many walls were adjusted
        updated_walls: List of wall handles that were modified
    """
    logger.info(f"Tool: cleanup_wall_junctions({len(wall_handles)} walls, type={junction_type})")
    try:
        from wall_solver import solve_wall_junctions

        # Fetch the wall entities
        all_entities = client.query_entities(entity_type="Polyline")
        target_walls = [e for e in all_entities if e.get("handle") in wall_handles]

        if not target_walls:
            return {"status": "error", "error": "None of the specified handles correspond to polyline wall entities."}

        updated_walls = solve_wall_junctions(target_walls, junction_types_filter=junction_type)

        with undo_manager.undo_group("cleanup_wall_junctions"):
            for wall in updated_walls:
                handle = wall["handle"]
                new_verts = wall["vertices"]

                if client.is_mock:
                    if handle in client.mock.entities:
                        client.mock.entities[handle]["vertices"] = new_verts
                        client.mock.entities[handle]["bounding_box"] = client.mock.compute_bbox(new_verts)
                else:
                    # Update vertices via COM: delete old, draw new
                    try:
                        with __import__("com_helpers")._com_lock:
                            ent = client._doc.HandleToObject(handle)
                            flat = []
                            for v in new_verts:
                                flat.extend([float(v[0]), float(v[1])])
                            from com_helpers import to_variant_doubles
                            ent.Coordinates = to_variant_doubles(flat)
                            ent.Update()
                    except Exception as ex:
                        logger.error(f"Could not update wall vertices for {handle}: {ex}")

        return {
            "status": "success",
            "modified_count": len(updated_walls),
            "updated_wall_handles": [w["handle"] for w in updated_walls],
        }

    except Exception as e:
        logger.error(f"cleanup_wall_junctions error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def solve_wall_junctions(
    wall_handles: List[str],
    junction_type: str = "auto",
) -> Dict[str, Any]:
    """
    Alias for cleanup_wall_junctions(). Analyzes and fixes where walls meet.

    Parameters:
        wall_handles: List of wall entity handles (from draw_wall)
        junction_type: \"auto\", \"L\", \"T\", or \"cross\"
    """
    return cleanup_wall_junctions(wall_handles, junction_type)


@mcp.tool()
def calculate_room_area(boundary_handle: str) -> Dict[str, Any]:
    """
    Calculates the floor area of a closed polyline boundary.
    
    Parameters:
        boundary_handle: Handle of a closed polyline representing the room boundary
        
    Returns:
        area_sqm: Area in square meters
        area_sqft: Area in square feet
        perimeter: Perimeter length in drawing units
        drawing_unit: The unit system detected
    """
    logger.info(f"Tool: calculate_room_area(handle={boundary_handle})")
    try:
        entities = client.query_entities(entity_type="Polyline")
        ent = next((e for e in entities if e.get("handle") == boundary_handle), None)

        if ent is None:
            return {"status": "error", "error": f"Polyline handle '{boundary_handle}' not found."}

        vertices = ent.get("vertices", [])
        if len(vertices) < 3:
            return {"status": "error", "error": "Need at least 3 vertices to calculate area."}

        verts_2d = [(v[0], v[1]) for v in vertices]
        area_drawing = coord.get_polygon_area(verts_2d)

        # Convert area from drawing units squared to m²
        drawing_unit = unit_engine.drawing_unit
        mm_per_unit = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inches": 25.4, "feet": 304.8}.get(drawing_unit, 1.0)
        area_mm2 = area_drawing * (mm_per_unit ** 2)
        area_sqm = area_mm2 / 1_000_000
        area_sqft = area_sqm * 10.7639

        # Perimeter
        perimeter = 0.0
        n = len(verts_2d)
        for i in range(n):
            j = (i + 1) % n
            dx = verts_2d[j][0] - verts_2d[i][0]
            dy = verts_2d[j][1] - verts_2d[i][1]
            perimeter += math.sqrt(dx * dx + dy * dy)

        return {
            "status": "success",
            "handle": boundary_handle,
            "area_sqm": round(area_sqm, 2),
            "area_sqft": round(area_sqft, 2),
            "perimeter_drawing_units": round(perimeter, 1),
            "drawing_unit": drawing_unit,
        }

    except Exception as e:
        logger.error(f"calculate_room_area error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def label_room(
    boundary_handle: str,
    room_name: str,
    show_area: bool = True,
    text_height: float = 250.0,
) -> Dict[str, Any]:
    """
    Places a room name label (and optionally area) at the centroid of a closed polyline.
    
    Parameters:
        boundary_handle: Handle of the closed polyline room boundary
        room_name: Room name (e.g. "Living Room", "Master Bedroom", "WC")
        show_area: Whether to include calculated area below the name
        text_height: Text height in drawing units (default 250mm)
    """
    logger.info(f"Tool: label_room(handle={boundary_handle}, name='{room_name}')")
    try:
        entities = client.query_entities(entity_type="Polyline")
        ent = next((e for e in entities if e.get("handle") == boundary_handle), None)
        if ent is None:
            return {"status": "error", "error": f"Handle '{boundary_handle}' not found."}

        vertices = ent.get("vertices", [])
        if len(vertices) < 3:
            return {"status": "error", "error": "Boundary has too few vertices."}

        verts_2d = [(v[0], v[1]) for v in vertices]
        cx, cy = coord.get_polygon_centroid(verts_2d)
        z = vertices[0][2] if vertices else 0.0

        label = room_name
        if show_area:
            area_result = calculate_room_area(boundary_handle)
            if area_result.get("status") == "success":
                label += f"\n{area_result['area_sqm']} m²"

        layer = config.layer("text")

        with undo_manager.undo_group(f"label_room_{room_name}"):
            handle = client.add_mtext(label, [cx, cy, z], width=text_height * 8, height=text_height, layer=layer)

        return {"status": "success", "handle": handle, "centroid": [cx, cy, z], "label": label}

    except Exception as e:
        logger.error(f"label_room error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def apply_architectural_template(template_name: str = "AIA_STANDARD") -> Dict[str, Any]:
    """
    Configures the drawing with standard architectural layers, colors, and linetypes.
    
    Templates:
        "AIA_STANDARD": AIA layer naming convention (A-WALL, A-DOOR, S-COLS, etc.)
        "ISO_BASIC": International basic layer set
        
    Returns: List of layers created and their properties.
    """
    logger.info(f"Tool: apply_architectural_template('{template_name}')")
    try:
        templates = {
            "AIA_STANDARD": [
                ("A-WALL", 2, "Continuous", 0.50),       # Yellow walls
                ("A-DOOR", 4, "Continuous", 0.25),        # Cyan doors
                ("A-GLAZ", 3, "Continuous", 0.18),        # Green windows
                ("A-ANNO-DIMS", 6, "Continuous", 0.18),   # Magenta dims
                ("A-ANNO-TEXT", 7, "Continuous", 0.18),   # White text
                ("A-WALL-PATT", 9, "Continuous", 0.13),   # Gray hatch
                ("A-ANNO-NOTE", 7, "Continuous", 0.13),   # Annotations
                ("S-COLS", 1, "Continuous", 0.70),         # Red structural
                ("S-GRID", 8, "CENTER", 0.13),             # Gray center lines
                ("I-FURN", 5, "Continuous", 0.13),         # Blue furniture
            ],
            "ISO_BASIC": [
                ("Walls", 2, "Continuous", 0.50),
                ("Doors", 4, "Continuous", 0.25),
                ("Windows", 3, "Continuous", 0.18),
                ("Dimensions", 6, "Continuous", 0.18),
                ("Text", 7, "Continuous", 0.18),
                ("Hatch", 9, "Continuous", 0.13),
                ("Structure", 1, "Continuous", 0.70),
                ("Furniture", 5, "Continuous", 0.13),
            ],
        }

        template = templates.get(template_name)
        if not template:
            return {"status": "error", "error": f"Unknown template '{template_name}'. Available: {list(templates.keys())}"}

        created = []
        with undo_manager.undo_group(f"apply_template_{template_name}"):
            for layer_name, color, linetype, lineweight in template:
                client.ensure_layer_exists(layer_name)
                client.set_layer_properties(
                    layer_name=layer_name,
                    color=color,
                    linetype=linetype,
                    lineweight=lineweight,
                )
                created.append({"name": layer_name, "color": color, "linetype": linetype, "lineweight": lineweight})

        return {
            "status": "success",
            "template": template_name,
            "layers_configured": created,
        }

    except Exception as e:
        logger.error(f"apply_architectural_template error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# BLOCK TOOLS (Phases 1 & 2)
# =============================================================================

@mcp.tool()
def insert_architectural_block(
    block_name: str,
    insertion_point: List[float],
    rotation: float = 0.0,
    rotation_degrees: Optional[float] = None,
    scale: float = 1.0,
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Inserts an architectural block (door, window, column, furniture) into the drawing.
    
    If the block is not yet defined in the drawing, it will be auto-loaded from the
    block library directory (./blocks/). Use list_available_blocks() to see what's available.
    
    Parameters:
        block_name: Block definition name (e.g. 'Door_Single_900', 'Column_300x300')
        insertion_point: [x, y] or [x, y, z] placement coordinates
        rotation: Rotation in DEGREES (0=East, CCW positive)
        scale: Uniform scale factor (1.0 = original size)
        layer: Override layer (default auto-detected from block name)
        
    Returns: {"status": "success", "handle": "C1F", "block_name": "Door_Single_900"}
    """
    logger.info(f"Tool: insert_architectural_block('{block_name}', at={insertion_point}, rot={rotation}°)")
    try:
        # rotation_degrees is an alias for rotation (both specify degrees)
        if rotation_degrees is not None:
            rotation = rotation_degrees
        # Auto-assign layer based on block name if not specified
        if layer is None:
            bn = block_name.lower()
            if "door" in bn:
                layer = config.layer("doors")
            elif "window" in bn or "glaz" in bn:
                layer = config.layer("windows")
            elif "column" in bn or "col" in bn:
                layer = config.layer("columns")
            elif "furn" in bn or "chair" in bn or "desk" in bn:
                layer = config.layer("furniture")
            else:
                layer = "0"

        with undo_manager.undo_group("insert_block"):
            handle = client.insert_block(block_name, insertion_point, rotation, scale, layer=layer)

        return {"status": "success", "handle": handle, "block_name": block_name, "layer": layer}

    except Exception as e:
        logger.error(f"insert_architectural_block error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def snap_block_to_grid(
    block_name: str,
    point: List[float],
    grid_x: float = 1000.0,
    grid_y: float = 1000.0,
    rotation: float = 0.0,
) -> Dict[str, Any]:
    """
    Snaps a point to the nearest structural grid intersection, then inserts a block there.
    
    Use for placing structural columns, grid markers, and elements that must align to
    the building's structural grid.
    
    Parameters:
        block_name: Block to insert
        point: Approximate [x, y] location — will be snapped to nearest grid point
        grid_x: Structural grid spacing along X (e.g. 6000 for 6m grid)
        grid_y: Structural grid spacing along Y
        rotation: Block rotation in degrees
        
    Returns: snapped_point, original_point, handle
    """
    logger.info(f"Tool: snap_block_to_grid('{block_name}', near={point}, grid={grid_x}x{grid_y})")
    try:
        p3d = (float(point[0]), float(point[1]), float(point[2]) if len(point) > 2 else 0.0)
        snapped = coord.snap_point_to_grid(p3d, grid_x, grid_y)

        with undo_manager.undo_group("snap_block_to_grid"):
            handle = client.insert_block(block_name, list(snapped), rotation)

        return {
            "status": "success",
            "handle": handle,
            "original_point": point,
            "snapped_point": list(snapped),
            "snap_delta": [snapped[0] - p3d[0], snapped[1] - p3d[1]],
        }

    except Exception as e:
        logger.error(f"snap_block_to_grid error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def align_block_to_wall_segment(
    block_name: str,
    wall_handle: str,
    offset_ratio: float,
    block_width: float,
    side: str = "center",
    scale: float = 1.0,
) -> Dict[str, Any]:
    """
    Places a block (door, window) on a wall at a specific fractional position.
    Automatically computes the correct rotation angle to match the wall direction.
    
    Parameters:
        block_name: Block to insert (e.g. 'Door_Single_900')
        wall_handle: Handle of the target wall polyline (from draw_wall)
        offset_ratio: Position along wall: 0.0=start, 0.5=middle, 1.0=end
        block_width: Width of the block element (e.g. 900 for a 900mm door)
        side: 'center' (on wall axis), 'left' (offset left), 'right' (offset right)
        scale: Block scale factor
    """
    logger.info(f"Tool: align_block_to_wall_segment('{block_name}', wall={wall_handle}, offset={offset_ratio})")
    try:
        entities = client.query_entities(entity_type="Polyline")
        wall_ent = next((e for e in entities if e.get("handle") == wall_handle), None)

        if not wall_ent:
            return {"status": "error", "error": f"Wall handle '{wall_handle}' not found."}

        v = wall_ent.get("vertices", [])
        if len(v) >= 4:
            # draw_wall() convention: midpoints of opposite faces = centerline
            start_pt = tuple([(v[0][i] + v[3][i]) / 2 for i in range(3)])
            end_pt = tuple([(v[1][i] + v[2][i]) / 2 for i in range(3)])
        elif len(v) >= 2:
            start_pt = tuple(v[0])
            end_pt = tuple(v[-1])
        else:
            return {"status": "error", "error": "Wall entity has insufficient vertices."}

        thickness = wall_ent.get("thickness", config.arch("default_wall_thickness"))

        ins_pt, rotation_deg = coord.align_block_to_wall(
            wall_start=start_pt,
            wall_end=end_pt,
            block_offset_ratio=offset_ratio,
            wall_thickness=thickness,
            block_width=block_width,
            side=side,
        )

        # Auto-assign layer
        bn = block_name.lower()
        layer = config.layer("doors") if "door" in bn else (config.layer("windows") if "window" in bn else "0")

        with undo_manager.undo_group("align_block_to_wall"):
            handle = client.insert_block(block_name, list(ins_pt), rotation_deg, scale, layer=layer)

        return {
            "status": "success",
            "handle": handle,
            "insertion_point": list(ins_pt),
            "rotation_degrees": round(rotation_deg, 2),
            "layer": layer,
        }

    except Exception as e:
        logger.error(f"align_block_to_wall_segment error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def list_available_blocks() -> Dict[str, Any]:
    """
    Lists all block definitions available: in the block library AND already in the drawing.
    
    Use this before calling insert_architectural_block to know what block names are valid.
    """
    logger.info("Tool: list_available_blocks()")
    try:
        library_blocks = block_library.list_available_blocks()
        drawing_blocks = []

        if not client.is_mock:
            drawing_blocks = block_library.list_drawing_blocks(client._doc)
        else:
            # In mock mode, show blocks from mock entities
            drawing_blocks = list(set(
                e.get("block_name", "") for e in client.mock.entities.values()
                if e.get("type") == "Block" and e.get("block_name")
            ))

        return {
            "library_blocks": [b["block_name"] for b in library_blocks],
            "blocks": [b["block_name"] for b in library_blocks],  # alias for backwards compat
            "drawing_blocks": drawing_blocks,
            "library_paths": [str(p) for p in block_library._search_paths],
            "total_library": len(library_blocks),
        }

    except Exception as e:
        logger.error(f"list_available_blocks error: {e}")
        return {"error": str(e)}


@mcp.tool()
def load_block_from_file(filepath: str, block_name: Optional[str] = None) -> Dict[str, Any]:
    """
    Loads a block definition from an external .dwg file into the current drawing.
    
    Parameters:
        filepath: Absolute or relative path to the .dwg file
        block_name: Optional name override (defaults to the filename stem)
    """
    logger.info(f"Tool: load_block_from_file('{filepath}')")
    try:
        from pathlib import Path
        path = Path(filepath)
        if not path.exists():
            return {"status": "error", "error": f"File not found: {filepath}"}

        name = block_name or path.stem

        if client.is_mock:
            block_library._catalogue[name] = path
            block_library._catalogue[name.lower()] = path
            return {"status": "success", "block_name": name, "message": "Mock: block registered in catalogue."}

        success = block_library._import_block_from_file(client._doc, name, path)
        if success:
            return {"status": "success", "block_name": name}
        else:
            return {"status": "error", "error": f"Failed to import block from '{filepath}'."}

    except Exception as e:
        logger.error(f"load_block_from_file error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# MODIFICATION TOOLS (Phases 1 & 2)
# =============================================================================

@mcp.tool()
def modify_entity(
    entity_id: str,
    action: str,
    parameters: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Modifies an existing entity by its handle ID.
    """
    logger.info(f"Tool: modify_entity(id={entity_id}, action={action})")
    try:
        with undo_manager.undo_group(f"modify_{action}"):
            success = client.modify_entity(entity_id, action, parameters)
        if success:
            return {"status": "success", "entity_id": entity_id, "action": action}
        return {"status": "error", "error": f"Action '{action}' failed on entity '{entity_id}'"}
    except Exception as e:
        logger.error(f"modify_entity error: {e}")
        return {"status": "error", "error": str(e)}

@mcp.tool()
def move_entity(entity_id: str, offset: List[float]) -> Dict[str, Any]:
    """Moves an entity by an offset [dx, dy, dz]."""
    # In modify_entity, "move" expects start_point and end_point.
    start = [0.0, 0.0, 0.0]
    end = [float(offset[0]), float(offset[1]), float(offset[2]) if len(offset) > 2 else 0.0]
    return modify_entity(entity_id, "move", {"start_point": start, "end_point": end})

@mcp.tool()
def rotate_entity(entity_id: str, base_point: List[float], rotation_degrees: float) -> Dict[str, Any]:
    """Rotates an entity around a base point."""
    return modify_entity(entity_id, "rotate", {"base_point": base_point, "rotation_degrees": float(rotation_degrees)})

@mcp.tool()
def scale_entity(entity_id: str, base_point: List[float], scale_factor: float) -> Dict[str, Any]:
    """Scales an entity around a base point."""
    return modify_entity(entity_id, "scale", {"base_point": base_point, "scale_factor": float(scale_factor)})

@mcp.tool()
def delete_entity(entity_id: str) -> Dict[str, Any]:
    """Deletes an entity by handle."""
    return modify_entity(entity_id, "delete", {})


# -----------------------------------------------------------------------------
# Phase 5: Advanced Drafting Tools
# -----------------------------------------------------------------------------

@mcp.tool()
def offset_entity(
    entity_id: str,
    distance: float,
    layer: Optional[str] = None
) -> Dict[str, Any]:
    """
    Creates a parallel copy of a line or polyline at a specified distance.
    Positive distance offsets to the "right" (based on drawing direction), negative to the "left".
    """
    logger.info(f"Tool: offset_entity(id={entity_id}, dist={distance})")
    try:
        entities = client.query_entities_fast(limit=1000)
        source_ent = next((e for e in entities if e["handle"] == entity_id), None)
        if not source_ent:
            return {"status": "error", "error": f"Entity '{entity_id}' not found."}
            
        ent_type = source_ent.get("type", "").lower()
        if ent_type == "line":
            pts = [source_ent["start"], source_ent["end"]]
            new_pts = coord.offset_points(pts, distance, False)
            with undo_manager.undo_group("offset_line"):
                h = client.draw_line(new_pts[0], new_pts[1], layer or source_ent.get("layer", "0"))
            return {"status": "success", "new_handle": h}
            
        elif ent_type == "polyline":
            pts = source_ent.get("vertices", [])
            is_closed = source_ent.get("closed", False)
            new_pts = coord.offset_points(pts, distance, is_closed)
            with undo_manager.undo_group("offset_polyline"):
                h = client.draw_polyline(new_pts, layer=layer or source_ent.get("layer", "0"), is_closed=is_closed)
            return {"status": "success", "new_handle": h}
            
        else:
            return {"status": "error", "error": f"offset_entity not supported for type {ent_type}"}
            
    except Exception as e:
        logger.error(f"offset_entity error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def trim_entity(
    entity_to_trim_id: str,
    cutting_edge_id: str,
    point_to_keep: List[float]
) -> Dict[str, Any]:
    """
    Trims a line segment against a cutting edge line segment.
    point_to_keep: (x,y,z) coordinate indicating which side of the trimmed line to keep.
    """
    logger.info(f"Tool: trim_entity(trim={entity_to_trim_id}, edge={cutting_edge_id})")
    try:
        entities = client.query_entities_fast(limit=1000)
        target = next((e for e in entities if e["handle"] == entity_to_trim_id), None)
        edge = next((e for e in entities if e["handle"] == cutting_edge_id), None)
        
        if not target or not edge:
            return {"status": "error", "error": "Target or cutting edge not found."}
            
        if target.get("type", "").lower() != "line" or edge.get("type", "").lower() != "line":
            return {"status": "error", "error": "trim_entity currently only supports Line entities."}
            
        target_seg = (tuple(target["start"]), tuple(target["end"]))
        edge_seg = (tuple(edge["start"]), tuple(edge["end"]))
        keep_pt = tuple(point_to_keep)
        
        new_seg = coord.trim_segment(target_seg, edge_seg, keep_pt)
        if not new_seg:
            return {"status": "error", "error": "Lines do not intersect or invalid trim parameters."}
            
        with undo_manager.undo_group("trim_entity"):
            success = client.update_entity_geometry(entity_to_trim_id, [list(new_seg[0]), list(new_seg[1])])
            
        if success:
            return {"status": "success", "entity_id": entity_to_trim_id, "action": "trimmed"}
        return {"status": "error", "error": "Failed to update entity geometry."}
        
    except Exception as e:
        logger.error(f"trim_entity error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def extend_entity(
    entity_to_extend_id: str,
    boundary_edge_id: str
) -> Dict[str, Any]:
    """
    Extends a line segment to meet a boundary edge line segment.
    """
    logger.info(f"Tool: extend_entity(extend={entity_to_extend_id}, boundary={boundary_edge_id})")
    try:
        entities = client.query_entities_fast(limit=1000)
        target = next((e for e in entities if e["handle"] == entity_to_extend_id), None)
        edge = next((e for e in entities if e["handle"] == boundary_edge_id), None)
        
        if not target or not edge:
            return {"status": "error", "error": "Target or boundary edge not found."}
            
        if target.get("type", "").lower() != "line" or edge.get("type", "").lower() != "line":
            return {"status": "error", "error": "extend_entity currently only supports Line entities."}
            
        target_seg = (tuple(target["start"]), tuple(target["end"]))
        edge_seg = (tuple(edge["start"]), tuple(edge["end"]))
        
        new_seg = coord.extend_segment(target_seg, edge_seg)
        if not new_seg:
            return {"status": "error", "error": "Lines will not intersect when extended."}
            
        with undo_manager.undo_group("extend_entity"):
            success = client.update_entity_geometry(entity_to_extend_id, [list(new_seg[0]), list(new_seg[1])])
            
        if success:
            return {"status": "success", "entity_id": entity_to_extend_id, "action": "extended"}
        return {"status": "error", "error": "Failed to update entity geometry."}
        
    except Exception as e:
        logger.error(f"extend_entity error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def copy_entity(
    entity_id: str,
    from_point: List[float],
    to_point: List[float],
) -> Dict[str, Any]:
    """
    Creates a copy of an entity displaced from from_point to to_point.
    
    The displacement vector is to_point - from_point. For example, to copy
    a wall 5000mm to the right: from_point=[0,0], to_point=[5000,0].
    """
    logger.info(f"Tool: copy_entity(id={entity_id})")
    try:
        with undo_manager.undo_group("copy_entity"):
            handle = client.copy_entity(entity_id, from_point, to_point)
        return {"status": "success", "new_handle": handle, "source_handle": entity_id}
    except Exception as e:
        logger.error(f"copy_entity error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def array_entity_rectangular(
    entity_id: str,
    rows: int,
    cols: int,
    row_spacing: float,
    col_spacing: float,
) -> Dict[str, Any]:
    """
    Creates a rectangular array (grid of copies) of an entity.
    
    Parameters:
        entity_id: Handle of the entity to array
        rows: Number of rows (Y direction)
        cols: Number of columns (X direction)
        row_spacing: Distance between rows in drawing units (can be negative for downward)
        col_spacing: Distance between columns in drawing units
        
    Example: 3 columns of chairs at 800mm spacing:
        array_entity_rectangular("A2F", rows=1, cols=3, row_spacing=0, col_spacing=800)
    """
    logger.info(f"Tool: array_rectangular(id={entity_id}, {rows}x{cols})")
    try:
        with undo_manager.undo_group("array_rectangular"):
            handles = client.array_rectangular(entity_id, rows, cols, row_spacing, col_spacing)
        return {"status": "success", "new_handles": handles, "count": len(handles)}
    except Exception as e:
        logger.error(f"array_entity_rectangular error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def mirror_entity(
    entity_id: str,
    mirror_line_start: List[float],
    mirror_line_end: List[float],
    delete_original: bool = False,
) -> Dict[str, Any]:
    """
    Creates a mirror copy of an entity across a line.
    
    Parameters:
        entity_id: Handle of the entity to mirror
        mirror_line_start: [x, y] first point defining the mirror axis
        mirror_line_end: [x, y] second point defining the mirror axis
        delete_original: If True, removes the original entity after mirroring
    """
    logger.info(f"Tool: mirror_entity(id={entity_id})")
    try:
        with undo_manager.undo_group("mirror_entity"):
            handle = client.mirror_entity(entity_id, mirror_line_start, mirror_line_end, delete_original)
        return {"status": "success", "new_handle": handle}
    except Exception as e:
        logger.error(f"mirror_entity error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# ANNOTATION TOOLS (Phase 3)
# =============================================================================

@mcp.tool()
def add_text(
    text: str,
    insertion_point: List[float],
    height: float = 250.0,
    rotation: float = 0.0,
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Adds a single-line text entity.
    
    Parameters:
        text: Text string to add
        insertion_point: [x, y] or [x, y, z] where to place the text
        height: Text height in drawing units (250mm typical for 1:100 drawings)
        rotation: Rotation angle in degrees
        layer: Layer (defaults to annotation text layer from config)
    """
    logger.info(f"Tool: add_text('{text[:30]}...', at={insertion_point})")
    try:
        lyr = layer or config.layer("text")
        with undo_manager.undo_group("add_text"):
            handle = client.add_text(text, insertion_point, height, rotation, lyr)
        return {"status": "success", "handle": handle, "layer": lyr}
    except Exception as e:
        logger.error(f"add_text error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def add_mtext(
    text: str,
    insertion_point: List[float],
    width: float = 2000.0,
    height: float = 250.0,
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Adds a multi-line text (MText) entity with automatic word wrapping.
    
    Use for room labels, notes, specifications, and any text that may wrap.
    Supports basic newline characters (\n) for manual line breaks.
    
    Parameters:
        text: Text content (use \n for line breaks)
        insertion_point: [x, y] top-left of the text box
        width: Maximum text column width before wrapping (drawing units)
        height: Text character height
        layer: Layer (defaults to text layer from config)
    """
    logger.info(f"Tool: add_mtext('{text[:30]}...', at={insertion_point})")
    try:
        lyr = layer or config.layer("text")
        with undo_manager.undo_group("add_mtext"):
            handle = client.add_mtext(text, insertion_point, width, height, lyr)
        return {"status": "success", "handle": handle, "layer": lyr}
    except Exception as e:
        logger.error(f"add_mtext error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def add_linear_dimension(
    point1: List[float],
    point2: List[float],
    text_position: List[float],
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Adds a linear dimension (horizontal or vertical) between two points.
    
    Dimensions are legally required on architectural drawings for contractor use.
    
    Parameters:
        point1: [x, y] first measurement point (e.g. corner of wall)
        point2: [x, y] second measurement point
        text_position: [x, y] where the dimension line and text should appear
                       (perpendicular offset from the measured line)
        layer: Layer (defaults to dimension layer from config)
    """
    logger.info(f"Tool: add_linear_dimension(p1={point1}, p2={point2})")
    try:
        lyr = layer or config.layer("dimensions")
        with undo_manager.undo_group("add_linear_dimension"):
            handle = client.add_linear_dimension(point1, point2, text_position, lyr)
        return {"status": "success", "handle": handle, "layer": lyr}
    except Exception as e:
        logger.error(f"add_linear_dimension error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def add_aligned_dimension(
    point1: List[float],
    point2: List[float],
    text_position: List[float],
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Adds an aligned dimension that follows the angle between two points.
    Use for diagonal walls, angled elements, or sloped geometry.
    
    Parameters:
        point1: [x, y] first point
        point2: [x, y] second point
        text_position: [x, y] offset position for the dimension line
        layer: Layer (defaults to dimension layer)
    """
    logger.info(f"Tool: add_aligned_dimension(p1={point1}, p2={point2})")
    try:
        lyr = layer or config.layer("dimensions")
        with undo_manager.undo_group("add_aligned_dimension"):
            handle = client.add_aligned_dimension(point1, point2, text_position, lyr)
        return {"status": "success", "handle": handle, "layer": lyr}
    except Exception as e:
        logger.error(f"add_aligned_dimension error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def add_hatch(
    boundary_handles: List[str],
    pattern_name: str = "ANSI31",
    pattern_scale: float = 1.0,
    pattern_angle: float = 0.0,
    layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Fills enclosed boundaries with a hatch/fill pattern.
    
    Common architectural patterns:
        "ANSI31"  — Standard cross-hatch (walls in section)
        "AR-CONC" — Concrete aggregate pattern
        "AR-SAND" — Sand/earth fill
        "AR-BRIK" — Brick coursing
        "GRASS"   — Landscape grass
        "DOTS"    — Insulation/acoustic material
        "SOLID"   — Solid fill
        
    Parameters:
        boundary_handles: List of closed polyline handles defining the boundary
        pattern_name: Hatch pattern name (case-sensitive)
        pattern_scale: Scale factor for the pattern (larger = more spread out)
        pattern_angle: Rotation of the pattern in degrees
        layer: Layer for the hatch entity
    """
    logger.info(f"Tool: add_hatch(pattern={pattern_name}, boundaries={boundary_handles})")
    try:
        lyr = layer or config.layer("hatch")
        with undo_manager.undo_group("add_hatch"):
            handle = client.add_hatch(boundary_handles, pattern_name, pattern_scale, pattern_angle, lyr)
        return {"status": "success", "handle": handle, "pattern": pattern_name, "layer": lyr}
    except Exception as e:
        logger.error(f"add_hatch error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# LAYER TOOLS (Phase 2)
# =============================================================================

@mcp.tool()
def set_layer_properties(
    layer_name: str,
    color: Optional[int] = None,
    linetype: Optional[str] = None,
    lineweight: Optional[float] = None,
    is_frozen: Optional[bool] = None,
    is_locked: Optional[bool] = None,
    is_off: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Sets visual properties for a drawing layer.
    
    Parameters:
        layer_name: Name of the layer to modify (created if missing)
        color: AutoCAD Color Index (ACI) 1-255. Common: 1=Red, 2=Yellow, 3=Green,
               4=Cyan, 5=Blue, 6=Magenta, 7=White/Black
        linetype: Linetype name: "Continuous", "DASHED", "CENTER", "HIDDEN", "PHANTOM"
        lineweight: Line width in mm: 0.13, 0.18, 0.25, 0.35, 0.50, 0.70, 1.00
        is_frozen: True to freeze layer (invisible, not regenerated)
        is_locked: True to lock layer (visible but not editable)
        is_off: True to turn layer off (invisible, still in drawing)
    """
    logger.info(f"Tool: set_layer_properties('{layer_name}', color={color})")
    try:
        success = client.set_layer_properties(
            layer_name=layer_name, color=color, linetype=linetype,
            lineweight=lineweight, is_frozen=is_frozen, is_locked=is_locked, is_off=is_off,
        )
        return {"status": "success" if success else "error", "layer": layer_name}
    except Exception as e:
        logger.error(f"set_layer_properties error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def load_linetype(linetype_name: str) -> Dict[str, Any]:
    """
    Loads a linetype definition into the drawing from AutoCAD's standard library.
    
    Common architectural linetypes:
        "DASHED"   — Dashed lines (hidden edges, concealed elements)
        "CENTER"   — Center lines (wall axes, structural grid)
        "HIDDEN"   — Hidden line style
        "PHANTOM"  — Long-dash short-dash (demolish lines)
        "DASHDOT"  — Dash-dot (boundary of site, setback lines)
    """
    logger.info(f"Tool: load_linetype('{linetype_name}')")
    try:
        success = client.load_linetype(linetype_name)
        return {"status": "success" if success else "error", "linetype": linetype_name}
    except Exception as e:
        logger.error(f"load_linetype error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# FILE I/O TOOLS (Phase 2)
# =============================================================================

@mcp.tool()
def save_drawing() -> Dict[str, Any]:
    """Saves the active drawing. Call frequently — the AI can make mistakes and Ctrl-Z requires a saved baseline."""
    logger.info("Tool: save_drawing()")
    try:
        client.save_drawing()
        return {"status": "success", "message": "Drawing saved."}
    except Exception as e:
        logger.error(f"save_drawing error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def save_drawing_as(filepath: str, format: str = "dwg") -> Dict[str, Any]:
    """
    Saves the drawing to a new file path.
    
    Parameters:
        filepath: Full file path including extension (e.g. 'C:/Projects/floor_plan.dwg')
        format: File format: 'dwg' (default), 'dxf', or 'dwt' (template)
    """
    logger.info(f"Tool: save_drawing_as('{filepath}', format={format})")
    try:
        fmt_map = {"dwg": 12, "dxf": 14, "dwt": 12}
        format_code = fmt_map.get(format.lower(), 12)
        client.save_drawing_as(filepath, format_code)
        return {"status": "success", "filepath": filepath, "format": format}
    except Exception as e:
        logger.error(f"save_drawing_as error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def open_drawing(filepath: str) -> Dict[str, Any]:
    """
    Opens an existing .dwg or .dxf file as the active document.
    After opening, call get_drawing_summary() to see what's in the drawing.
    
    Parameters:
        filepath: Full path to the drawing file
    """
    logger.info(f"Tool: open_drawing('{filepath}')")
    try:
        client.open_drawing(filepath)
        return {"status": "success", "filepath": filepath, "message": "Drawing opened. Call get_drawing_summary() next."}
    except Exception as e:
        logger.error(f"open_drawing error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def new_drawing(template_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Creates a new drawing, optionally from a .dwt template file.
    
    Parameters:
        template_path: Path to a .dwt template file. If None, uses AutoCAD default.
                      Templates pre-load layers, text styles, and dimension styles.
    """
    logger.info(f"Tool: new_drawing(template={template_path})")
    try:
        client.new_drawing(template_path)
        return {"status": "success", "message": "New drawing created."}
    except Exception as e:
        logger.error(f"new_drawing error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def export_to_pdf(filepath: str, layout_name: str = "Model") -> Dict[str, Any]:
    """
    Exports the drawing (or a specific layout/sheet) to a PDF file.
    
    Parameters:
        filepath: Output path for the PDF (e.g. 'C:/Projects/floor_plan.pdf')
        layout_name: Name of the layout tab to export ('Model' for model space)
    """
    logger.info(f"Tool: export_to_pdf('{filepath}', layout={layout_name})")
    try:
        client.export_to_pdf(filepath, layout_name)
        return {"status": "success", "filepath": filepath}
    except Exception as e:
        logger.error(f"export_to_pdf error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# UNDO / REDO TOOLS (Phase 1)
# =============================================================================

@mcp.tool()
def undo_last_action() -> Dict[str, Any]:
    """
    Undoes the last AI action. Each MCP tool call is grouped as a single undo step.
    
    Use this when:
    - You made a mistake (wrong coordinates, wrong layer)
    - The user says "undo that" or "go back"
    - You want to try a different approach
    """
    logger.info("Tool: undo_last_action()")
    try:
        success = undo_manager.undo()
        return {"status": "success" if success else "nothing_to_undo"}
    except Exception as e:
        logger.error(f"undo_last_action error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def redo_last_action() -> Dict[str, Any]:
    """Redoes the previously undone action. Reverses an undo_last_action() call."""
    logger.info("Tool: redo_last_action()")
    try:
        success = undo_manager.redo()
        return {"status": "success" if success else "nothing_to_redo"}
    except Exception as e:
        logger.error(f"redo_last_action error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# MAINTENANCE TOOLS
# =============================================================================

@mcp.tool()
def purge_drawing() -> Dict[str, Any]:
    """
    Purges all unused blocks, layers, linetypes, and text styles from the drawing.
    Run this after completing a session to clean up temporary definitions.
    """
    logger.info("Tool: purge_drawing()")
    try:
        success = client.purge()
        return {"status": "success" if success else "error"}
    except Exception as e:
        return {"status": "error", "error": str(e)}


# =============================================================================
# CONSTRUCTION DOCUMENTS TOOLS (Phase 6)
# =============================================================================

@mcp.tool()
def create_layout(layout_name: str) -> Dict[str, Any]:
    """
    Creates a new layout in paper space.
    
    Parameters:
        layout_name: The name of the layout to create (e.g., 'A1_Layout')
    """
    logger.info(f"Tool: create_layout(layout_name='{layout_name}')")
    try:
        with undo_manager.undo_group("create_layout"):
            return client.create_layout(layout_name)
    except Exception as e:
        logger.error(f"create_layout error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def switch_to_layout(layout_name: str) -> Dict[str, Any]:
    """
    Switches active space layout.
    
    Parameters:
        layout_name: The name of the layout to switch to (e.g., 'Model', 'A1_Layout')
    """
    logger.info(f"Tool: switch_to_layout(layout_name='{layout_name}')")
    try:
        with undo_manager.undo_group("switch_to_layout"):
            return client.switch_to_layout(layout_name)
    except Exception as e:
        logger.error(f"switch_to_layout error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def create_viewport(
    layout_name: str,
    center: List[float],
    width: float,
    height: float,
    scale: float,
) -> Dict[str, Any]:
    """
    Creates a viewport in paper space with custom scaling.
    
    Parameters:
        layout_name: The layout to add the viewport to
        center: [x, y] or [x, y, z] center point in paper space units
        width: Viewport width in paper space units
        height: Viewport height in paper space units
        scale: Viewport scale factor (e.g. 50.0 for 1:50, 100.0 for 1:100)
    """
    logger.info(f"Tool: create_viewport(layout_name='{layout_name}', center={center}, width={width}, height={height}, scale={scale})")
    try:
        with undo_manager.undo_group("create_viewport"):
            return client.create_viewport(layout_name, center, width, height, scale)
    except Exception as e:
        logger.error(f"create_viewport error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def insert_title_block(
    layout_name: str,
    block_name: str,
    insertion_point: List[float],
    scale: float,
) -> Dict[str, Any]:
    """
    Inserts a title block block reference in paper space.
    
    Parameters:
        layout_name: Layout name (must not be 'Model')
        block_name: Name of the title block (e.g. 'A1_Border')
        insertion_point: [x, y] or [x, y, z] placement point in paper space
        scale: Uniform scale factor
    """
    logger.info(f"Tool: insert_title_block(layout_name='{layout_name}', block_name='{block_name}', insertion_point={insertion_point}, scale={scale})")
    try:
        with undo_manager.undo_group("insert_title_block"):
            return client.insert_title_block(layout_name, block_name, insertion_point, scale)
    except Exception as e:
        logger.error(f"insert_title_block error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def insert_block_with_attributes(
    block_name: str,
    insertion_point: List[float],
    attributes: Dict[str, str],
    scale: float = 1.0,
    rotation: float = 0.0,
    layer: str = "0",
) -> Dict[str, Any]:
    """
    Inserts a block reference and populates attribute tag-value pairs.
    
    Parameters:
        block_name: Block definition name
        insertion_point: [x, y] or [x, y, z] insertion coordinates
        attributes: Dictionary of attribute tags and their text values
        scale: Uniform scale factor
        rotation: Rotation in degrees
        layer: Layer to place the block reference on
    """
    logger.info(f"Tool: insert_block_with_attributes(block_name='{block_name}', insertion_point={insertion_point}, attributes={attributes}, scale={scale}, rotation={rotation}, layer='{layer}')")
    try:
        with undo_manager.undo_group("insert_block_with_attributes"):
            return client.insert_block_with_attributes(block_name, insertion_point, attributes, scale, rotation, layer)
    except Exception as e:
        logger.error(f"insert_block_with_attributes error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def generate_block_schedule(
    output_csv_path: str,
    insert_table: bool = True,
    insertion_point: List[float] = [0.0, 0.0, 0.0],
) -> Dict[str, Any]:
    """
    Queries block entities, aggregates their attributes, and generates a CSV schedule.
    Optionally inserts a native AutoCAD Table at insertion_point.
    
    Parameters:
        output_csv_path: Absolute path to save the schedule CSV file
        insert_table: Whether to create a native CAD table entity in the drawing
        insertion_point: [x, y, z] coordinate to place the native table
    """
    logger.info(f"Tool: generate_block_schedule(output_csv_path='{output_csv_path}', insert_table={insert_table}, insertion_point={insertion_point})")
    try:
        with undo_manager.undo_group("generate_block_schedule"):
            return client.generate_block_schedule(output_csv_path, insert_table, insertion_point)
    except Exception as e:
        logger.error(f"generate_block_schedule error: {e}")
        return {"status": "error", "error": str(e)}


@mcp.tool()
def generate_room_area_schedule(
    output_csv_path: str,
    insert_table: bool = True,
    insertion_point: List[float] = [0.0, 0.0, 0.0],
) -> Dict[str, Any]:
    """
    Queries room annotation labels, aggregates names and areas, and generates a CSV schedule.
    Optionally inserts a native AutoCAD Table at insertion_point.
    
    Parameters:
        output_csv_path: Absolute path to save the schedule CSV file
        insert_table: Whether to create a native CAD table entity in the drawing
        insertion_point: [x, y, z] coordinate to place the native table
    """
    logger.info(f"Tool: generate_room_area_schedule(output_csv_path='{output_csv_path}', insert_table={insert_table}, insertion_point={insertion_point})")
    try:
        with undo_manager.undo_group("generate_room_area_schedule"):
            return client.generate_room_area_schedule(output_csv_path, insert_table, insertion_point)
    except Exception as e:
        logger.error(f"generate_room_area_schedule error: {e}")
        return {"status": "error", "error": str(e)}


# =============================================================================
# Internal Helpers
# =============================================================================

def _insert_on_wall(
    client_ref: AutoCADClient,
    wall_handle: str,
    block_name: str,
    offset_ratio: float,
    block_width: float,
    wall_thickness: float,
    layer: str,
) -> Optional[str]:
    """
    Internal helper: Inserts a block along a wall at an offset ratio.
    Used by create_room() for compound door/window placement.
    """
    entities = client_ref.query_entities(entity_type="Polyline")
    wall_ent = next((e for e in entities if e.get("handle") == wall_handle), None)
    if not wall_ent:
        return None

    v = wall_ent.get("vertices", [])
    if len(v) >= 4:
        start_pt = tuple([(v[0][i] + v[3][i]) / 2 for i in range(3)])
        end_pt = tuple([(v[1][i] + v[2][i]) / 2 for i in range(3)])
    elif len(v) >= 2:
        start_pt = tuple(v[0])
        end_pt = tuple(v[-1])
    else:
        return None

    ins_pt, rotation_deg = coord.align_block_to_wall(
        wall_start=start_pt,
        wall_end=end_pt,
        block_offset_ratio=offset_ratio,
        wall_thickness=wall_thickness,
        block_width=block_width,
        side="center",
    )

    try:
        return client_ref.insert_block(block_name, list(ins_pt), rotation_deg, 1.0, layer=layer)
    except Exception as e:
        logger.warning(f"Could not insert {block_name} on wall {wall_handle}: {e}")
        return None


# =============================================================================
# Entry Point
# =============================================================================

if __name__ == "__main__":
    logger.info(f"Starting AutoCAD MCP Server (mock={client.is_mock})...")
    logger.info("Transport: STDIO — waiting for MCP client connection.")
    mcp.run()
