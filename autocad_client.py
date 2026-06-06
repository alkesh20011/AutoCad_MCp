"""
AutoCAD Client Interface — Production Grade.

Handles COM communication with AutoCAD via win32com.client on Windows.
All COM calls use proper VARIANT SafeArray types (via com_helpers).
All methods acquire the STA thread lock before accessing COM objects.

Bug Fixes Applied:
  B3: All point/array arguments now use to_variant_point() / to_variant_doubles()
  B4: com_retry uses functools.wraps to preserve function metadata
  B5: CoInitialize called once at connect time, CoUninitialize on cleanup

Provides full MockCADEngine fallback for macOS/Linux/offline development.
"""

import functools
import logging
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("AutoCADClient")

# Import COM dependencies dynamically
_win32_available = False
if sys.platform == "win32":
    try:
        import win32com.client  # type: ignore
        import pythoncom  # type: ignore
        _win32_available = True
        logger.info("pywin32 loaded. Live AutoCAD COM mode available.")
    except ImportError as e:
        logger.warning(f"pywin32 not installed on Windows: {e}. Falling back to mock mode.")

# Import our helpers
from com_helpers import _com_lock, to_variant_point, to_variant_doubles, to_variant_int_array, to_variant_string_array, com_point_to_list
from config import config


# ---------------------------------------------------------------------------
# Retry Decorator
# ---------------------------------------------------------------------------

def com_retry(max_retries: int = 5, delay: float = 0.5):
    """
    Decorator that retries COM calls when AutoCAD is busy (RPC call rejection).
    
    Catches:
      0x80010001 — RPC_E_CALL_REJECTED (AutoCAD is executing a command)
      0x8001010A — RPC_E_SERVERCALL_RETRYLATER (server wants caller to retry)
      0x80010100 — RPC_E_SYS_CALL_FAILED (transient system error)
    
    Bug Fix (B4): Uses functools.wraps to preserve function metadata.
    Bug Fix (B5): CoInitialize is NOT called here — it is called once in connect().
    """
    def decorator(func):
        @functools.wraps(func)  # B4 Fix: preserve __name__, __doc__, etc.
        def wrapper(*args, **kwargs):
            last_err = None
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_err = e
                    err_str = str(e).lower()

                    is_busy = any(code in err_str for code in [
                        "80010001", "8001010a", "80010100",
                        "call rejected", "busy", "retrylater",
                    ])

                    if is_busy and attempt < max_retries - 1:
                        wait = delay * (1.5 ** attempt)  # Exponential backoff
                        logger.warning(
                            f"AutoCAD busy — retrying '{func.__name__}' "
                            f"in {wait:.1f}s (attempt {attempt + 1}/{max_retries})"
                        )
                        time.sleep(wait)
                    else:
                        raise
            if last_err:
                raise last_err
        return wrapper
    return decorator


# ---------------------------------------------------------------------------
# Mock CAD Engine
# ---------------------------------------------------------------------------

class MockCADEngine:
    """
    In-memory CAD entity database for non-Windows / offline testing.
    Faithfully simulates AutoCAD layer management, entity CRUD, and extents.
    """

    def __init__(self, load_sample: bool = True):
        self.layers: Dict[str, Dict[str, Any]] = {
            "0": {"color": 7, "linetype": "Continuous", "lineweight": 0.25, "frozen": False, "locked": False},
            "A-WALL": {"color": 2, "linetype": "Continuous", "lineweight": 0.50, "frozen": False, "locked": False},
            "A-DOOR": {"color": 4, "linetype": "Continuous", "lineweight": 0.25, "frozen": False, "locked": False},
            "A-GLAZ": {"color": 3, "linetype": "Continuous", "lineweight": 0.18, "frozen": False, "locked": False},
            "S-COLS": {"color": 1, "linetype": "Continuous", "lineweight": 0.70, "frozen": False, "locked": False},
            "S-GRID": {"color": 8, "linetype": "CENTER", "lineweight": 0.18, "frozen": False, "locked": False},
            "A-ANNO-DIMS": {"color": 6, "linetype": "Continuous", "lineweight": 0.18, "frozen": False, "locked": False},
            "A-ANNO-TEXT": {"color": 7, "linetype": "Continuous", "lineweight": 0.18, "frozen": False, "locked": False},
            "A-WALL-PATT": {"color": 9, "linetype": "Continuous", "lineweight": 0.13, "frozen": False, "locked": False},
            "I-FURN": {"color": 5, "linetype": "Continuous", "lineweight": 0.13, "frozen": False, "locked": False},
            "A-ANNO-NOTE": {"color": 7, "linetype": "Continuous", "lineweight": 0.13, "frozen": False, "locked": False},
        }
        self.entities: Dict[str, Dict[str, Any]] = {}
        self._handle_counter: int = 0x100
        self.drawing_units: str = "mm"
        self.insunits: int = 4  # mm
        self.layouts: Dict[str, Dict[str, Any]] = {
            "Model": {"active": True},
            "Layout1": {"active": False},
            "Layout2": {"active": False}
        }
        self.active_layout: str = "Model"

        if load_sample:
            self._load_sample_drawing()

    def _next_handle(self) -> str:
        h = f"{self._handle_counter:X}"
        self._handle_counter += 1
        return h

    def _load_sample_drawing(self) -> None:
        """Creates a realistic 10m × 8m building outline with structural columns."""
        # Outer boundary wall (as a closed polyline representing the building envelope)
        h = self._next_handle()
        self.entities[h] = {
            "handle": h, "type": "Polyline", "layer": "A-WALL",
            "vertices": [[0,0,0],[10000,0,0],[10000,8000,0],[0,8000,0]],
            "closed": True, "thickness": 200.0,
            "bounding_box": {"min_point": [0,0,0], "max_point": [10000,8000,0]},
        }
        # Structural columns at 5m grid intersections
        for x in [0.0, 5000.0, 10000.0]:
            for y in [0.0, 4000.0, 8000.0]:
                h = self._next_handle()
                self.entities[h] = {
                    "handle": h, "type": "Block", "layer": "S-COLS",
                    "block_name": "Column_300x300",
                    "insertion_point": [x, y, 0.0],
                    "scale": [1.0, 1.0, 1.0], "rotation": 0.0,
                    "bounding_box": {
                        "min_point": [x-150, y-150, 0],
                        "max_point": [x+150, y+150, 0],
                    },
                }
        # Front entry door
        h = self._next_handle()
        self.entities[h] = {
            "handle": h, "type": "Block", "layer": "A-DOOR",
            "block_name": "Door_Single_900",
            "insertion_point": [2500.0, 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0], "rotation": 0.0,
            "bounding_box": {
                "min_point": [2500, -900, 0],
                "max_point": [3400, 0, 0],
            },
        }

    def get_extents(self) -> Tuple[List[float], List[float]]:
        """Returns [min_x, min_y, min_z], [max_x, max_y, max_z] of all entities."""
        if not self.entities:
            return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]

        min_x = min_y = min_z = float("inf")
        max_x = max_y = max_z = float("-inf")

        for ent in self.entities.values():
            bbox = ent.get("bounding_box")
            if bbox:
                mn, mx = bbox["min_point"], bbox["max_point"]
                min_x, min_y, min_z = min(min_x, mn[0]), min(min_y, mn[1]), min(min_z, mn[2])
                max_x, max_y, max_z = max(max_x, mx[0]), max(max_y, mx[1]), max(max_z, mx[2])

        if min_x == float("inf"):
            return [0.0, 0.0, 0.0], [1000.0, 1000.0, 0.0]

        return [min_x, min_y, min_z], [max_x, max_y, max_z]

    def compute_bbox(self, vertices: List[List[float]]) -> Dict[str, List[float]]:
        if not vertices:
            return {"min_point": [0,0,0], "max_point": [0,0,0]}
        xs = [v[0] for v in vertices]
        ys = [v[1] for v in vertices]
        zs = [v[2] if len(v) > 2 else 0.0 for v in vertices]
        return {
            "min_point": [min(xs), min(ys), min(zs)],
            "max_point": [max(xs), max(ys), max(zs)],
        }


# ---------------------------------------------------------------------------
# AutoCAD Client
# ---------------------------------------------------------------------------

class AutoCADClient:
    """
    Production-grade AutoCAD client with COM mode (Windows) and Mock fallback.
    
    All COM operations:
      - Acquire _com_lock before calling any COM method
      - Use to_variant_point() / to_variant_doubles() for coordinate arguments
      - Are decorated with @com_retry for busy-state resilience
    """

    def __init__(self, force_mock: bool = False):
        self.force_mock = force_mock or (os.environ.get("AUTOCAD_MOCK") == "1")
        self.is_mock = True
        self._app: Any = None
        self._doc: Any = None
        self._model: Any = None
        self.mock: Optional[MockCADEngine] = None
        self._com_initialized: bool = False

    # ------------------------------------------------------------------
    # Connection Management
    # ------------------------------------------------------------------

    def connect(self) -> bool:
        """
        Connects to the active AutoCAD instance (Windows COM) or initialises Mock.
        
        Bug Fix (B5): CoInitialize is called ONCE here, not inside the retry loop.
        Connection is kept-alive checked before re-initialising.
        """
        if self.force_mock or not _win32_available:
            if self.mock is None:
                load_sample = config.get("mock.load_sample_drawing", True)
                self.mock = MockCADEngine(load_sample=load_sample)
                self.is_mock = True
                logger.warning("AutoCAD Client: Running in MOCK/SIMULATION mode.")
            return True

        # Keep-alive check for existing COM connection
        if self._doc is not None:
            try:
                _ = self._doc.Name  # Lightweight ping
                return True
            except Exception:
                logger.info("COM connection lost. Reconnecting...")
                self._app = self._doc = self._model = None

        try:
            # B5 Fix: Initialize COM apartment once, not in every retry
            if not self._com_initialized:
                pythoncom.CoInitialize()
                self._com_initialized = True

            with _com_lock:
                try:
                    self._app = win32com.client.GetActiveObject("AutoCAD.Application")
                    logger.info("Connected to running AutoCAD instance via COM.")
                except Exception:
                    logger.info("No running AutoCAD found. Dispatching new instance...")
                    self._app = win32com.client.Dispatch("AutoCAD.Application")
                    self._app.Visible = True

                self._doc = self._app.ActiveDocument
                self._model = self._doc.ModelSpace

            self.is_mock = False

            # Sync unit engine with drawing's INSUNITS setting
            self._sync_unit_engine()
            return True

        except Exception as e:
            logger.error(f"COM connection failed: {e}. Switching to mock mode.")
            if self.mock is None:
                self.mock = MockCADEngine(load_sample=config.get("mock.load_sample_drawing", True))
            self.is_mock = True
            return True

    def _sync_unit_engine(self) -> None:
        """Reads INSUNITS from the connected drawing and updates the unit engine."""
        try:
            from unit_engine import unit_engine
            insunits_val = self._doc.GetVariable("INSUNITS")
            unit_engine.set_drawing_unit_from_insunits(
                int(insunits_val),
                fallback=config.get("units.fallback_drawing_unit", "mm")
            )
            preferred = config.get("units.preferred_input", "mm")
            unit_engine.set_preferred_input_unit(preferred)
            logger.info(f"Unit engine synced: drawing={unit_engine.drawing_unit}, input={unit_engine.preferred_input_unit}")
        except Exception as e:
            logger.warning(f"Could not sync unit engine: {e}")

    def cleanup(self) -> None:
        """Releases COM resources properly."""
        if _win32_available and self._com_initialized:
            try:
                pythoncom.CoUninitialize()
                self._com_initialized = False
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Layer Management
    # ------------------------------------------------------------------

    @com_retry()
    def ensure_layer_exists(self, layer_name: str) -> bool:
        """Creates a layer if it doesn't already exist."""
        self.connect()
        if self.is_mock:
            if layer_name not in self.mock.layers:
                self.mock.layers[layer_name] = {
                    "color": 7, "linetype": "Continuous",
                    "lineweight": 0.25, "frozen": False, "locked": False,
                }
            return True

        with _com_lock:
            for lyr in self._doc.Layers:
                if lyr.Name.lower() == layer_name.lower():
                    return True
            self._doc.Layers.Add(layer_name)
            logger.info(f"Created layer: {layer_name}")
        return True

    @com_retry()
    def set_layer_properties(
        self,
        layer_name: str,
        color: Optional[int] = None,
        linetype: Optional[str] = None,
        lineweight: Optional[float] = None,
        is_frozen: Optional[bool] = None,
        is_locked: Optional[bool] = None,
        is_off: Optional[bool] = None,
    ) -> bool:
        """Sets visual properties on a layer."""
        self.connect()
        self.ensure_layer_exists(layer_name)

        if self.is_mock:
            lyr = self.mock.layers[layer_name]
            if color is not None:
                lyr["color"] = color
            if linetype is not None:
                lyr["linetype"] = linetype
            if lineweight is not None:
                lyr["lineweight"] = lineweight
            if is_frozen is not None:
                lyr["frozen"] = is_frozen
            if is_locked is not None:
                lyr["locked"] = is_locked
            return True

        with _com_lock:
            for lyr in self._doc.Layers:
                if lyr.Name.lower() == layer_name.lower():
                    if color is not None:
                        lyr.Color = int(color)
                    if linetype is not None:
                        try:
                            lyr.Linetype = linetype
                        except Exception:
                            # Load linetype first if not loaded
                            try:
                                self._doc.Linetypes.Load(linetype, "acad.lin")
                                lyr.Linetype = linetype
                            except Exception as e:
                                logger.warning(f"Could not set linetype '{linetype}': {e}")
                    if lineweight is not None:
                        # Convert mm to AutoCAD lineweight enum (nearest valid value)
                        lyr.Lineweight = _mm_to_acad_lineweight(lineweight)
                    if is_frozen is not None:
                        lyr.Freeze = is_frozen
                    if is_locked is not None:
                        lyr.Lock = is_locked
                    if is_off is not None:
                        lyr.LayerOn = not is_off
                    return True
        return False

    @com_retry()
    def load_linetype(self, linetype_name: str) -> bool:
        """Loads a linetype from acad.lin into the drawing."""
        self.connect()
        if self.is_mock:
            return True
        with _com_lock:
            try:
                self._doc.Linetypes.Load(linetype_name, "acad.lin")
                logger.info(f"Loaded linetype: {linetype_name}")
                return True
            except Exception as e:
                logger.error(f"Failed to load linetype '{linetype_name}': {e}")
                return False

    # ------------------------------------------------------------------
    # Drawing Summary & Query
    # ------------------------------------------------------------------

    @com_retry()
    def get_summary(self) -> Dict[str, Any]:
        """Returns drawing metadata: layers, entity count, extents, unit info."""
        self.connect()

        if self.is_mock:
            mn, mx = self.mock.get_extents()
            return {
                "connection_mode": "Simulation/Mock (Offline)",
                "active_layers": list(self.mock.layers.keys()),
                "total_entities": len(self.mock.entities),
                "model_space_extents": {"min_point": mn, "max_point": mx},
                "drawing_units": self.mock.drawing_units,
            }

        with _com_lock:
            layers = [lyr.Name for lyr in self._doc.Layers]
            total = self._model.Count
            try:
                ext_min = list(self._doc.GetVariable("EXTMIN"))
                ext_max = list(self._doc.GetVariable("EXTMAX"))
            except Exception:
                ext_min = ext_max = [0.0, 0.0, 0.0]
            try:
                insunits = int(self._doc.GetVariable("INSUNITS"))
            except Exception:
                insunits = 4

        from unit_engine import unit_engine
        return {
            "connection_mode": "AutoCAD COM (Live Windows)",
            "active_layers": layers,
            "total_entities": total,
            "model_space_extents": {"min_point": ext_min, "max_point": ext_max},
            "drawing_units": unit_engine.drawing_unit,
            "insunits_code": insunits,
        }

    @com_retry()
    def get_unit_info(self) -> Dict[str, Any]:
        """Returns the current unit system information."""
        self.connect()
        from unit_engine import unit_engine
        return unit_engine.get_info()

    @com_retry()
    def query_entities(
        self,
        layer_name: Optional[str] = None,
        entity_type: Optional[str] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        """Queries model space entities with optional layer/type filtering."""
        self.connect()
        results = []

        if self.is_mock:
            for ent in self.mock.entities.values():
                if layer_name and ent.get("layer", "").lower() != layer_name.lower():
                    continue
                if entity_type and ent.get("type", "").lower() != entity_type.lower():
                    continue
                results.append(dict(ent))
                if len(results) >= limit:
                    break
            return results

        with _com_lock:
            try:
                count = self._model.Count
                for i in range(min(count, limit * 2)):
                    try:
                        entity = self._model.Item(i)
                    except Exception:
                        continue

                    obj_name = entity.ObjectName
                    mapped_type = _map_entity_type(obj_name)
                    ent_layer = entity.Layer

                    if layer_name and ent_layer.lower() != layer_name.lower():
                        continue
                    if entity_type and mapped_type.lower() != entity_type.lower():
                        continue

                    ent_data: Dict[str, Any] = {
                        "handle": entity.Handle,
                        "type": mapped_type,
                        "layer": ent_layer,
                        "color": entity.Color,
                        "bounding_box": None,
                    }

                    # Get bounding box using proper COM out-param handling
                    try:
                        min_pt, max_pt = entity.GetBoundingBox()
                        ent_data["bounding_box"] = {
                            "min_point": com_point_to_list(min_pt),
                            "max_point": com_point_to_list(max_pt),
                        }
                    except Exception:
                        pass

                    # Type-specific data
                    try:
                        if mapped_type == "Line":
                            ent_data["start"] = com_point_to_list(entity.StartPoint)
                            ent_data["end"] = com_point_to_list(entity.EndPoint)
                        elif mapped_type == "Polyline":
                            raw = list(entity.Coordinates)
                            elev = getattr(entity, "Elevation", 0.0)
                            ent_data["vertices"] = [
                                [raw[k], raw[k+1], elev] for k in range(0, len(raw), 2)
                            ]
                            ent_data["closed"] = entity.Closed
                        elif mapped_type == "Block":
                            ent_data["block_name"] = entity.Name
                            ent_data["insertion_point"] = com_point_to_list(entity.InsertionPoint)
                            ent_data["scale"] = [entity.XScaleFactor, entity.YScaleFactor, entity.ZScaleFactor]
                            ent_data["rotation"] = math.degrees(entity.Rotation)
                        elif mapped_type == "Circle":
                            ent_data["center"] = com_point_to_list(entity.Center)
                            ent_data["radius"] = entity.Radius
                        elif mapped_type == "Arc":
                            ent_data["center"] = com_point_to_list(entity.Center)
                            ent_data["radius"] = entity.Radius
                            ent_data["start_angle"] = math.degrees(entity.StartAngle)
                            ent_data["end_angle"] = math.degrees(entity.EndAngle)
                        elif mapped_type == "Text":
                            ent_data["text"] = entity.TextString
                            ent_data["insertion_point"] = com_point_to_list(entity.InsertionPoint)
                            ent_data["height"] = entity.Height
                    except Exception as ex:
                        ent_data["_read_error"] = str(ex)

                    results.append(ent_data)
                    if len(results) >= limit:
                        break

            except Exception as e:
                logger.error(f"query_entities COM error: {e}")
                return [{"error": str(e)}]

        return results

    @com_retry()
    def query_entities_fast(
        self,
        layer_name: Optional[str] = None,
        entity_type: Optional[str] = None,
        bounding_box: Optional[List[List[float]]] = None,
        block_name: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        High-performance entity query using AutoCAD SelectionSets with DXF filters.
        Avoids iterating all entities; filters server-side using AutoCAD's selection engine.
        """
        self.connect()

        # Mock mode: delegate to regular query with in-memory filtering
        if self.is_mock:
            results = self.query_entities(layer_name=layer_name, entity_type=entity_type, limit=limit)
            if block_name:
                results = [r for r in results if r.get("block_name", "").lower() == block_name.lower()]
            if bounding_box:
                mn = bounding_box[0]
                mx = bounding_box[1]
                filtered = []
                for r in results:
                    bb = r.get("bounding_box")
                    if bb:
                        if (bb["max_point"][0] >= mn[0] and bb["min_point"][0] <= mx[0] and
                                bb["max_point"][1] >= mn[1] and bb["min_point"][1] <= mx[1]):
                            filtered.append(r)
                    else:
                        filtered.append(r)
                results = filtered
            return results[:limit]

        with _com_lock:
            # Build DXF filter arrays for AutoCAD SelectionSet
            filter_types = []
            filter_data = []

            if entity_type:
                dxf_type = _type_to_dxf(entity_type)
                if dxf_type:
                    filter_types.append(0)
                    filter_data.append(dxf_type)

            if layer_name:
                filter_types.append(8)
                filter_data.append(layer_name)

            if block_name:
                filter_types.append(2)
                filter_data.append(block_name)

            try:
                # Clean up any previous temp selection set
                try:
                    old_ss = self._doc.SelectionSets.Item("_MCPQuery")
                    old_ss.Delete()
                except Exception:
                    pass

                ss = self._doc.SelectionSets.Add("_MCPQuery")

                if filter_types:
                    vt_types = to_variant_int_array(filter_types)
                    vt_data = to_variant_string_array(filter_data)
                    if bounding_box:
                        pt1 = to_variant_point(bounding_box[0])
                        pt2 = to_variant_point(bounding_box[1])
                        ss.SelectByPolygon(1, pt1, pt2, vt_types, vt_data)  # acSelectionSetWindow
                    else:
                        ss.Select(0, FilterType=vt_types, FilterData=vt_data)  # acSelectionSetAll
                else:
                    if bounding_box:
                        pt1 = to_variant_point(bounding_box[0])
                        pt2 = to_variant_point(bounding_box[1])
                        ss.SelectByPolygon(1, pt1, pt2)
                    else:
                        ss.Select(0)

                results = []
                for i in range(min(ss.Count, limit)):
                    try:
                        entity = ss.Item(i)
                        results.append(self._extract_entity_data(entity))
                    except Exception:
                        continue

                ss.Delete()
                return results

            except Exception as e:
                logger.error(f"query_entities_fast COM error: {e}")
                return [{"error": str(e)}]

    def _extract_entity_data(self, entity: Any) -> Dict[str, Any]:
        """Extracts serializable data from a COM entity object."""
        obj_name = entity.ObjectName
        mapped_type = _map_entity_type(obj_name)
        ent_data: Dict[str, Any] = {
            "handle": entity.Handle,
            "type": mapped_type,
            "layer": entity.Layer,
            "color": entity.Color,
            "bounding_box": None,
        }
        try:
            min_pt, max_pt = entity.GetBoundingBox()
            ent_data["bounding_box"] = {
                "min_point": com_point_to_list(min_pt),
                "max_point": com_point_to_list(max_pt),
            }
        except Exception:
            pass

        try:
            if mapped_type == "Line":
                ent_data["start"] = com_point_to_list(entity.StartPoint)
                ent_data["end"] = com_point_to_list(entity.EndPoint)
            elif mapped_type == "Polyline":
                raw = list(entity.Coordinates)
                elev = getattr(entity, "Elevation", 0.0)
                ent_data["vertices"] = [[raw[k], raw[k+1], elev] for k in range(0, len(raw), 2)]
                ent_data["closed"] = entity.Closed
            elif mapped_type == "Block":
                ent_data["block_name"] = entity.Name
                ent_data["insertion_point"] = com_point_to_list(entity.InsertionPoint)
                ent_data["rotation"] = math.degrees(entity.Rotation)
        except Exception:
            pass

        return ent_data

    # ------------------------------------------------------------------
    # Drawing Primitives
    # ------------------------------------------------------------------

    @com_retry()
    def draw_line(self, start: List[float], end: List[float], layer: str = "0") -> str:
        """Draws a line entity."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            s3 = [start[0], start[1], start[2] if len(start) > 2 else 0.0]
            e3 = [end[0], end[1], end[2] if len(end) > 2 else 0.0]
            self.mock.entities[h] = {
                "handle": h, "type": "Line", "layer": layer,
                "start": s3, "end": e3,
                "bounding_box": self.mock.compute_bbox([s3, e3]),
            }
            return h

        with _com_lock:
            sp = to_variant_point(start)
            ep = to_variant_point(end)
            line = self._model.AddLine(sp, ep)
            line.Layer = layer
            line.Update()
            return line.Handle

    @com_retry()
    def draw_polyline(
        self,
        points: List[List[float]],
        layer: str = "0",
        is_closed: bool = False,
    ) -> str:
        """Draws a lightweight polyline."""
        self.connect()
        self.ensure_layer_exists(layer)

        if not points or len(points) < 2:
            raise ValueError("Polyline requires at least 2 points.")

        if self.is_mock:
            h = self.mock._next_handle()
            verts = [[p[0], p[1], p[2] if len(p) > 2 else 0.0] for p in points]
            self.mock.entities[h] = {
                "handle": h, "type": "Polyline", "layer": layer,
                "vertices": verts, "closed": is_closed, "thickness": 0.0,
                "bounding_box": self.mock.compute_bbox(verts),
            }
            return h

        with _com_lock:
            flat = []
            for p in points:
                flat.extend([float(p[0]), float(p[1])])
            # B3 Fix: wrap in VARIANT SafeArray
            v_pts = to_variant_doubles(flat)
            poly = self._model.AddLightWeightPolyline(v_pts)
            poly.Layer = layer
            poly.Closed = is_closed
            poly.Update()
            return poly.Handle

    @com_retry()
    def draw_circle(self, center: List[float], radius: float, layer: str = "0") -> str:
        """Draws a circle."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            cx, cy = center[0], center[1]
            cz = center[2] if len(center) > 2 else 0.0
            self.mock.entities[h] = {
                "handle": h, "type": "Circle", "layer": layer,
                "center": [cx, cy, cz], "radius": radius,
                "bounding_box": {
                    "min_point": [cx - radius, cy - radius, cz],
                    "max_point": [cx + radius, cy + radius, cz],
                },
            }
            return h

        with _com_lock:
            cp = to_variant_point(center)
            circle = self._model.AddCircle(cp, float(radius))
            circle.Layer = layer
            circle.Update()
            return circle.Handle

    @com_retry()
    def draw_arc(
        self,
        center: List[float],
        radius: float,
        start_angle_deg: float,
        end_angle_deg: float,
        layer: str = "0",
    ) -> str:
        """Draws an arc. Angles in degrees, CCW from East."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            cx, cy = center[0], center[1]
            cz = center[2] if len(center) > 2 else 0.0
            self.mock.entities[h] = {
                "handle": h, "type": "Arc", "layer": layer,
                "center": [cx, cy, cz], "radius": radius,
                "start_angle": start_angle_deg,
                "end_angle": end_angle_deg,
                "bounding_box": {
                    "min_point": [cx - radius, cy - radius, cz],
                    "max_point": [cx + radius, cy + radius, cz],
                },
            }
            return h

        with _com_lock:
            cp = to_variant_point(center)
            arc = self._model.AddArc(
                cp, float(radius),
                math.radians(start_angle_deg),
                math.radians(end_angle_deg),
            )
            arc.Layer = layer
            arc.Update()
            return arc.Handle

    # ------------------------------------------------------------------
    # Block Operations
    # ------------------------------------------------------------------

    @com_retry()
    def insert_block(
        self,
        block_name: str,
        point: List[float],
        rotation_degrees: float = 0.0,
        scale: float = 1.0,
        layer: Optional[str] = None,
    ) -> str:
        """Inserts a block reference. Auto-loads from block library if needed."""
        self.connect()
        ins_pt = [float(point[0]), float(point[1]), float(point[2]) if len(point) > 2 else 0.0]

        if self.is_mock:
            # Ensure block is available (mock just logs it)
            from block_library import block_library
            block_library.ensure_block_loaded(block_name, is_mock=True)

            h = self.mock._next_handle()
            self.mock.entities[h] = {
                "handle": h, "type": "Block", "block_name": block_name,
                "insertion_point": ins_pt,
                "scale": [scale, scale, scale],
                "rotation": rotation_degrees,
                "layer": layer or "0",
                "bounding_box": {
                    "min_point": [ins_pt[0] - 500 * scale, ins_pt[1] - 500 * scale, ins_pt[2]],
                    "max_point": [ins_pt[0] + 500 * scale, ins_pt[1] + 500 * scale, ins_pt[2]],
                },
            }
            return h

        with _com_lock:
            # Ensure block definition exists in drawing
            from block_library import block_library
            if not block_library.ensure_block_loaded(block_name, doc=self._doc, is_mock=False):
                raise RuntimeError(
                    f"Block '{block_name}' not found in drawing or block library. "
                    f"Use list_available_blocks() to see what's available."
                )

            # B3 Fix: insertion point must be VARIANT
            v_pt = to_variant_point(ins_pt)
            rot_rad = math.radians(rotation_degrees)
            ref = self._model.InsertBlock(v_pt, block_name, float(scale), float(scale), float(scale), rot_rad)
            if layer:
                ref.Layer = layer
            ref.Update()
            logger.info(f"Inserted block '{block_name}' at {ins_pt}")
            return ref.Handle

    @com_retry()
    def update_entity_geometry(self, entity_id: str, new_points: List[List[float]]) -> bool:
        """
        Updates the vertices/endpoints of an existing Line or Polyline.
        For lines, new_points must have 2 points.
        """
        self.connect()
        if self.is_mock:
            if entity_id not in self.mock.entities:
                return False
            ent = self.mock.entities[entity_id]
            t = ent.get("type", "").lower()
            if t == "line" and len(new_points) == 2:
                ent["start"] = new_points[0]
                ent["end"] = new_points[1]
                return True
            elif t == "polyline":
                # Only update vertices, leave closed status alone
                ent["vertices"] = new_points
                return True
            return False

        with _com_lock:
            try:
                entity = self._doc.HandleToObject(entity_id)
            except Exception:
                return False

            obj_name = entity.ObjectName
            try:
                if obj_name == "AcDbLine":
                    if len(new_points) >= 2:
                        entity.StartPoint = to_variant_point(new_points[0])
                        entity.EndPoint = to_variant_point(new_points[1])
                        entity.Update()
                        return True
                elif obj_name in ("AcDbPolyline", "AcDb2dPolyline"):
                    coords = []
                    for pt in new_points:
                        coords.extend([pt[0], pt[1]])
                    entity.Coordinates = to_variant_doubles(coords)
                    entity.Update()
                    return True
                elif obj_name == "AcDb3dPolyline":
                    coords = []
                    for pt in new_points:
                        coords.extend([pt[0], pt[1], pt[2] if len(pt)>2 else 0.0])
                    entity.Coordinates = to_variant_doubles(coords)
                    entity.Update()
                    return True
            except Exception as e:
                logger.error(f"update_entity_geometry error: {e}")
            return False

    # ------------------------------------------------------------------
    # Modification Operations
    # ------------------------------------------------------------------

    @com_retry()
    def modify_entity(
        self,
        entity_id: str,
        action: str,
        parameters: Dict[str, Any],
    ) -> bool:
        """Moves, scales, rotates, deletes, or relayers an entity by handle."""
        self.connect()
        action = action.lower()

        if self.is_mock:
            return self._mock_modify(entity_id, action, parameters)

        with _com_lock:
            try:
                entity = self._doc.HandleToObject(entity_id)
            except Exception as e:
                logger.error(f"Handle '{entity_id}' not found: {e}")
                return False

            try:
                if action == "delete":
                    entity.Delete()
                    self._doc.Regen(1)
                    return True

                elif action == "move":
                    # B3 Fix: both points must be VARIANT
                    sp = to_variant_point(parameters["start_point"])
                    ep = to_variant_point(parameters["end_point"])
                    entity.Move(sp, ep)
                    entity.Update()
                    return True

                elif action == "scale":
                    bp = to_variant_point(parameters["base_point"])
                    entity.ScaleEntity(bp, float(parameters["scale_factor"]))
                    entity.Update()
                    return True

                elif action == "rotate":
                    bp = to_variant_point(parameters["base_point"])
                    entity.Rotate(bp, math.radians(float(parameters["rotation_degrees"])))
                    entity.Update()
                    return True

                elif action == "set_layer":
                    lyr = parameters["layer_name"]
                    self.ensure_layer_exists(lyr)
                    entity.Layer = lyr
                    entity.Update()
                    return True

                else:
                    logger.warning(f"Unknown action: '{action}'")
                    return False

            except Exception as e:
                logger.error(f"modify_entity '{action}' on '{entity_id}' failed: {e}")
                return False

    def _mock_modify(self, entity_id: str, action: str, parameters: Dict[str, Any]) -> bool:
        """Mock mode implementation of entity modification."""
        if entity_id not in self.mock.entities:
            logger.warning(f"Entity '{entity_id}' not found in mock space.")
            return False

        ent = self.mock.entities[entity_id]

        if action == "delete":
            del self.mock.entities[entity_id]
            return True

        elif action == "move":
            start = parameters["start_point"]
            end = parameters["end_point"]
            dx = end[0] - start[0]
            dy = end[1] - start[1]
            dz = (end[2] - start[2]) if (len(end) > 2 and len(start) > 2) else 0.0
            _translate_entity(ent, dx, dy, dz)
            return True

        elif action == "scale":
            base = parameters["base_point"]
            factor = float(parameters["scale_factor"])
            _scale_entity(ent, base, factor)
            return True

        elif action == "rotate":
            # Rotation in mock: update the rotation attribute for blocks
            # For polylines, transform vertices around base point
            base = parameters["base_point"]
            angle_deg = float(parameters["rotation_degrees"])
            angle_rad = math.radians(angle_deg)
            if "rotation" in ent:
                ent["rotation"] = (ent["rotation"] + angle_deg) % 360.0
            if "vertices" in ent:
                bx, by = base[0], base[1]
                new_verts = []
                for v in ent["vertices"]:
                    rx = (v[0] - bx) * math.cos(angle_rad) - (v[1] - by) * math.sin(angle_rad) + bx
                    ry = (v[0] - bx) * math.sin(angle_rad) + (v[1] - by) * math.cos(angle_rad) + by
                    new_verts.append([rx, ry, v[2]])
                ent["vertices"] = new_verts
                ent["bounding_box"] = self.mock.compute_bbox(new_verts)
            return True

        elif action == "set_layer":
            lyr = parameters["layer_name"]
            self.ensure_layer_exists(lyr)
            ent["layer"] = lyr
            return True

        return False

    @com_retry()
    def copy_entity(self, entity_id: str, from_point: List[float], to_point: List[float]) -> str:
        """Copies an entity by displacement vector."""
        self.connect()

        if self.is_mock:
            if entity_id not in self.mock.entities:
                raise ValueError(f"Entity '{entity_id}' not found.")
            import copy as copy_mod
            new_ent = copy_mod.deepcopy(self.mock.entities[entity_id])
            h = self.mock._next_handle()
            new_ent["handle"] = h
            dx = to_point[0] - from_point[0]
            dy = to_point[1] - from_point[1]
            dz = (to_point[2] - from_point[2]) if (len(to_point) > 2 and len(from_point) > 2) else 0.0
            _translate_entity(new_ent, dx, dy, dz)
            self.mock.entities[h] = new_ent
            return h

        with _com_lock:
            entity = self._doc.HandleToObject(entity_id)
            fp = to_variant_point(from_point)
            tp = to_variant_point(to_point)
            new_obj = entity.Copy()
            new_obj.Move(fp, tp)
            new_obj.Update()
            return new_obj.Handle

    @com_retry()
    def mirror_entity(
        self,
        entity_id: str,
        mirror_line_start: List[float],
        mirror_line_end: List[float],
        delete_original: bool = False,
    ) -> str:
        """Mirrors an entity across a line."""
        self.connect()

        if self.is_mock:
            if entity_id not in self.mock.entities:
                raise ValueError(f"Entity '{entity_id}' not found.")
            import copy as copy_mod
            new_ent = copy_mod.deepcopy(self.mock.entities[entity_id])
            h = self.mock._next_handle()
            new_ent["handle"] = h
            # Perform mirror transformation
            _mirror_entity_mock(new_ent, mirror_line_start, mirror_line_end)
            self.mock.entities[h] = new_ent
            if delete_original:
                del self.mock.entities[entity_id]
            return h

        with _com_lock:
            entity = self._doc.HandleToObject(entity_id)
            mls = to_variant_point(mirror_line_start)
            mle = to_variant_point(mirror_line_end)
            mirrored = entity.Mirror(mls, mle)
            mirrored.Update()
            if delete_original:
                entity.Delete()
            return mirrored.Handle

    @com_retry()
    def array_rectangular(
        self,
        entity_id: str,
        rows: int,
        cols: int,
        row_spacing: float,
        col_spacing: float,
    ) -> List[str]:
        """Creates a rectangular array of an entity."""
        self.connect()
        handles = []

        if self.is_mock:
            if entity_id not in self.mock.entities:
                raise ValueError(f"Entity '{entity_id}' not found.")
            import copy as copy_mod
            for row in range(rows):
                for col in range(cols):
                    if row == 0 and col == 0:
                        continue
                    new_ent = copy_mod.deepcopy(self.mock.entities[entity_id])
                    h = self.mock._next_handle()
                    new_ent["handle"] = h
                    _translate_entity(new_ent, col * col_spacing, row * row_spacing, 0.0)
                    self.mock.entities[h] = new_ent
                    handles.append(h)
            return handles

        with _com_lock:
            entity = self._doc.HandleToObject(entity_id)
            arr = entity.ArrayRectangular(rows, cols, 1, float(row_spacing), float(col_spacing), 0.0)
            for i in range(arr.Count):
                try:
                    handles.append(arr.Item(i).Handle)
                except Exception:
                    pass
            return handles

    # ------------------------------------------------------------------
    # Annotation Operations
    # ------------------------------------------------------------------

    @com_retry()
    def add_text(
        self,
        text: str,
        insertion_point: List[float],
        height: float = 250.0,
        rotation: float = 0.0,
        layer: str = "A-ANNO-TEXT",
    ) -> str:
        """Adds single-line text."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            ip = [insertion_point[0], insertion_point[1], insertion_point[2] if len(insertion_point) > 2 else 0.0]
            self.mock.entities[h] = {
                "handle": h, "type": "Text", "layer": layer,
                "text": text, "insertion_point": ip,
                "height": height, "rotation": rotation,
                "bounding_box": {
                    "min_point": [ip[0], ip[1], ip[2]],
                    "max_point": [ip[0] + len(text) * height * 0.6, ip[1] + height, ip[2]],
                },
            }
            return h

        with _com_lock:
            ip = to_variant_point(insertion_point)
            txt = self._model.AddText(text, ip, float(height))
            txt.Rotation = math.radians(rotation)
            txt.Layer = layer
            txt.Update()
            return txt.Handle

    @com_retry()
    def add_mtext(
        self,
        text: str,
        insertion_point: List[float],
        width: float = 2000.0,
        height: float = 250.0,
        layer: str = "A-ANNO-TEXT",
    ) -> str:
        """Adds multi-line text."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            ip = [insertion_point[0], insertion_point[1], insertion_point[2] if len(insertion_point) > 2 else 0.0]
            self.mock.entities[h] = {
                "handle": h, "type": "MText", "layer": layer,
                "text": text, "insertion_point": ip,
                "width": width, "height": height,
                "bounding_box": {
                    "min_point": [ip[0], ip[1], ip[2]],
                    "max_point": [ip[0] + width, ip[1] + height * 3, ip[2]],
                },
            }
            return h

        with _com_lock:
            ip = to_variant_point(insertion_point)
            mtext = self._model.AddMText(ip, float(width), text)
            mtext.Height = float(height)
            mtext.Layer = layer
            mtext.Update()
            return mtext.Handle

    @com_retry()
    def add_linear_dimension(
        self,
        point1: List[float],
        point2: List[float],
        text_position: List[float],
        layer: str = "A-ANNO-DIMS",
    ) -> str:
        """Adds a linear dimension."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            self.mock.entities[h] = {
                "handle": h, "type": "Dimension", "layer": layer,
                "dim_type": "linear",
                "point1": point1, "point2": point2, "text_position": text_position,
                "bounding_box": self.mock.compute_bbox([point1, point2, text_position]),
            }
            return h

        with _com_lock:
            p1 = to_variant_point(point1)
            p2 = to_variant_point(point2)
            tp = to_variant_point(text_position)
            dim = self._model.AddDimRotated(p1, p2, tp, 0.0)  # 0 rotation = auto H or V
            dim.Layer = layer
            dim.Update()
            return dim.Handle

    @com_retry()
    def add_aligned_dimension(
        self,
        point1: List[float],
        point2: List[float],
        text_position: List[float],
        layer: str = "A-ANNO-DIMS",
    ) -> str:
        """Adds an aligned dimension."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            self.mock.entities[h] = {
                "handle": h, "type": "Dimension", "layer": layer,
                "dim_type": "aligned",
                "point1": point1, "point2": point2, "text_position": text_position,
                "bounding_box": self.mock.compute_bbox([point1, point2, text_position]),
            }
            return h

        with _com_lock:
            p1 = to_variant_point(point1)
            p2 = to_variant_point(point2)
            tp = to_variant_point(text_position)
            dim = self._model.AddDimAligned(p1, p2, tp)
            dim.Layer = layer
            dim.Update()
            return dim.Handle

    @com_retry()
    def add_hatch(
        self,
        boundary_handles: List[str],
        pattern_name: str = "ANSI31",
        pattern_scale: float = 1.0,
        pattern_angle: float = 0.0,
        layer: str = "A-WALL-PATT",
    ) -> str:
        """Adds a hatch pattern to enclosed boundary entities."""
        self.connect()
        self.ensure_layer_exists(layer)

        if self.is_mock:
            h = self.mock._next_handle()
            self.mock.entities[h] = {
                "handle": h, "type": "Hatch", "layer": layer,
                "pattern_name": pattern_name, "pattern_scale": pattern_scale,
                "boundary_handles": boundary_handles,
                "bounding_box": {"min_point": [0,0,0], "max_point": [0,0,0]},
            }
            return h

        with _com_lock:
            hatch = self._model.AddHatch(0, pattern_name, True)  # 0=acHatchPatternTypePreDefined
            hatch.PatternScale = float(pattern_scale)
            hatch.PatternAngle = math.radians(pattern_angle)
            hatch.Layer = layer

            # Add boundary loops from entity handles
            for handle in boundary_handles:
                try:
                    boundary_ent = self._doc.HandleToObject(handle)
                    outer_loop = hatch.AppendOuterLoop([boundary_ent])
                except Exception as e:
                    logger.warning(f"Could not add hatch boundary '{handle}': {e}")

            hatch.Evaluate()
            hatch.Update()
            return hatch.Handle

    # ------------------------------------------------------------------
    # File I/O
    # ------------------------------------------------------------------

    @com_retry()
    def save_drawing(self) -> bool:
        """Saves the active document."""
        self.connect()
        if self.is_mock:
            logger.info("Mock: save_drawing() called.")
            return True
        with _com_lock:
            self._doc.Save()
            logger.info("Drawing saved.")
            return True

    @com_retry()
    def save_drawing_as(self, filepath: str, format_code: int = 12) -> bool:
        """
        Saves drawing to a new path.
        format_code: 12=DWG2018, 14=DXF2018, 0=DWG2000, etc.
        """
        self.connect()
        if self.is_mock:
            logger.info(f"Mock: save_drawing_as('{filepath}') called.")
            return True
        with _com_lock:
            self._doc.SaveAs(filepath, format_code)
            logger.info(f"Drawing saved as: {filepath}")
            return True

    @com_retry()
    def open_drawing(self, filepath: str) -> bool:
        """Opens an existing .dwg file."""
        self.connect()
        if self.is_mock:
            logger.info(f"Mock: open_drawing('{filepath}') called.")
            return True
        filepath = os.path.abspath(filepath)
        if not os.path.exists(filepath):
            raise FileNotFoundError(f"Drawing file not found: {filepath}")
        with _com_lock:
            self._doc = self._app.Documents.Open(filepath)
            self._model = self._doc.ModelSpace
            self._sync_unit_engine()
            logger.info(f"Opened drawing: {filepath}")
            return True

    @com_retry()
    def new_drawing(self, template_path: Optional[str] = None) -> bool:
        """Creates a new drawing, optionally from a template."""
        self.connect()
        if self.is_mock:
            self.mock = MockCADEngine(load_sample=False)
            logger.info("Mock: new_drawing() created fresh mock engine.")
            return True
        with _com_lock:
            if template_path and os.path.exists(template_path):
                self._doc = self._app.Documents.Add(template_path)
            else:
                self._doc = self._app.Documents.Add()
            self._model = self._doc.ModelSpace
            self._sync_unit_engine()
            logger.info(f"New drawing created (template: {template_path or 'none'})")
            return True

    @com_retry()
    def export_to_pdf(self, filepath: str, layout_name: str = "Model") -> bool:
        """Exports the drawing to PDF using AutoCAD's plot engine."""
        self.connect()
        if self.is_mock:
            logger.info(f"Mock: export_to_pdf('{filepath}') called.")
            return True
        # PDF export via AutoCAD requires using the PlotEngine or a PC3 plotter config
        # Using the SendCommand approach which is reliable across versions
        with _com_lock:
            try:
                self._doc.SendCommand(
                    f'PLOT\nYes\n{layout_name}\nDWG To PDF.pc3\nISO_A1\nMillimeters\n'
                    f'Landscape\nNo\nWindow\nNo\nCenter\nYes\nYes\n{filepath}\nYes\n\n\n'
                )
                logger.info(f"PDF export initiated: {filepath}")
                return True
            except Exception as e:
                # Fallback: Use PlotToDevice if available
                logger.error(f"PDF export via SendCommand failed: {e}")
                return False

    # ------------------------------------------------------------------
    # Purge
    # ------------------------------------------------------------------

    @com_retry()
    def purge(self) -> bool:
        """Purges all unused drawing definitions."""
        self.connect()
        if self.is_mock:
            logger.info("Mock: purge() called.")
            return True
        with _com_lock:
            self._doc.PurgeAll()
            logger.info("PurgeAll executed.")
            return True

    # ------------------------------------------------------------------
    # Phase 6: Construction Documents
    # ------------------------------------------------------------------

    @com_retry()
    def create_layout(self, layout_name: str) -> Dict[str, Any]:
        """Creates a new layout in paper space."""
        self.connect()
        if self.is_mock:
            if layout_name in self.mock.layouts:
                return {"status": "error", "error": f"Layout '{layout_name}' already exists"}
            self.mock.layouts[layout_name] = {"active": False}
            return {"status": "success", "layout_name": layout_name}

        with _com_lock:
            try:
                layout = self._doc.Layouts.Add(layout_name)
                return {"status": "success", "layout_name": layout_name}
            except Exception as e:
                logger.error(f"create_layout error: {e}")
                return {"status": "error", "error": str(e)}

    @com_retry()
    def switch_to_layout(self, layout_name: str) -> Dict[str, Any]:
        """Switches active space layout."""
        self.connect()
        if self.is_mock:
            if layout_name not in self.mock.layouts:
                return {"status": "error", "error": f"Layout '{layout_name}' does not exist"}
            for name in self.mock.layouts:
                self.mock.layouts[name]["active"] = (name == layout_name)
            self.mock.active_layout = layout_name
            return {"status": "success", "layout_name": layout_name}

        with _com_lock:
            try:
                layout = self._doc.Layouts.Item(layout_name)
                self._doc.ActiveLayout = layout
                if layout_name.lower() == "model":
                    self._doc.ActiveSpace = 1 # acModelSpace
                else:
                    self._doc.ActiveSpace = 0 # acPaperSpace
                return {"status": "success", "layout_name": layout_name}
            except Exception as e:
                logger.error(f"switch_to_layout error: {e}")
                return {"status": "error", "error": str(e)}

    @com_retry()
    def create_viewport(
        self,
        layout_name: str,
        center: List[float],
        width: float,
        height: float,
        scale: float,
    ) -> Dict[str, Any]:
        """Creates a viewport in paper space with custom scaling."""
        self.connect()
        if self.is_mock:
            if layout_name not in self.mock.layouts:
                return {"status": "error", "error": f"Layout '{layout_name}' does not exist"}
            h = self.mock._next_handle()
            vp_ent = {
                "handle": h,
                "type": "Viewport",
                "layout_name": layout_name,
                "center": center,
                "width": width,
                "height": height,
                "scale": scale,
                "bounding_box": {
                    "min_point": [center[0] - width/2, center[1] - height/2, 0.0],
                    "max_point": [center[0] + width/2, center[1] + height/2, 0.0]
                }
            }
            self.mock.entities[h] = vp_ent
            return {"status": "success", "handle": h, "layout_name": layout_name}

        with _com_lock:
            try:
                layout = self._doc.Layouts.Item(layout_name)
                self._doc.ActiveLayout = layout
                self._doc.ActiveSpace = 0 # acPaperSpace
                
                var_center = to_variant_point(center)
                vp = self._doc.PaperSpace.AddPViewport(var_center, float(width), float(height))
                vp.ViewportOn = True
                if scale > 0:
                    vp.CustomScale = 1.0 / scale
                else:
                    vp.CustomScale = 1.0
                vp.Update()
                return {"status": "success", "handle": vp.Handle, "layout_name": layout_name}
            except Exception as e:
                logger.error(f"create_viewport error: {e}")
                return {"status": "error", "error": str(e)}

    @com_retry()
    def insert_title_block(
        self,
        layout_name: str,
        block_name: str,
        insertion_point: List[float],
        scale: float,
    ) -> Dict[str, Any]:
        """Inserts a title block in paper space."""
        self.connect()
        ins_pt = [float(insertion_point[0]), float(insertion_point[1]), float(insertion_point[2]) if len(insertion_point) > 2 else 0.0]
        if self.is_mock:
            if layout_name not in self.mock.layouts:
                return {"status": "error", "error": f"Layout '{layout_name}' does not exist"}
            h = self.mock._next_handle()
            self.mock.entities[h] = {
                "handle": h,
                "type": "Block",
                "block_name": block_name,
                "insertion_point": ins_pt,
                "scale": [scale, scale, scale],
                "rotation": 0.0,
                "layout_name": layout_name,
                "is_title_block": True,
                "bounding_box": {
                    "min_point": ins_pt,
                    "max_point": [ins_pt[0] + 841 * scale, ins_pt[1] + 594 * scale, ins_pt[2]]
                }
            }
            return {"status": "success", "handle": h, "layout_name": layout_name}

        with _com_lock:
            try:
                layout = self._doc.Layouts.Item(layout_name)
                self._doc.ActiveLayout = layout
                self._doc.ActiveSpace = 0 # acPaperSpace
                
                # Check block reference exists
                from block_library import block_library
                if not block_library.ensure_block_loaded(block_name, doc=self._doc, is_mock=False):
                    raise RuntimeError(f"Block '{block_name}' not found.")

                var_ins = to_variant_point(ins_pt)
                ref = self._doc.PaperSpace.InsertBlock(var_ins, block_name, float(scale), float(scale), float(scale), 0.0)
                ref.Update()
                return {"status": "success", "handle": ref.Handle, "layout_name": layout_name}
            except Exception as e:
                logger.error(f"insert_title_block error: {e}")
                return {"status": "error", "error": str(e)}

    @com_retry()
    def insert_block_with_attributes(
        self,
        block_name: str,
        insertion_point: List[float],
        attributes: Dict[str, str],
        scale: float = 1.0,
        rotation: float = 0.0,
        layer: str = "0",
    ) -> Dict[str, Any]:
        """Inserts a block reference and populates attribute tag-value pairs."""
        self.connect()
        ins_pt = [float(insertion_point[0]), float(insertion_point[1]), float(insertion_point[2]) if len(insertion_point) > 2 else 0.0]
        if self.is_mock:
            from block_library import block_library
            block_library.ensure_block_loaded(block_name, is_mock=True)

            h = self.mock._next_handle()
            self.mock.entities[h] = {
                "handle": h,
                "type": "Block",
                "block_name": block_name,
                "insertion_point": ins_pt,
                "scale": [scale, scale, scale],
                "rotation": rotation,
                "layer": layer,
                "attributes": attributes,
                "bounding_box": {
                    "min_point": [ins_pt[0] - 500 * scale, ins_pt[1] - 500 * scale, ins_pt[2]],
                    "max_point": [ins_pt[0] + 500 * scale, ins_pt[1] + 500 * scale, ins_pt[2]]
                }
            }
            return {"status": "success", "handle": h, "block_name": block_name}

        with _com_lock:
            try:
                from block_library import block_library
                if not block_library.ensure_block_loaded(block_name, doc=self._doc, is_mock=False):
                    raise RuntimeError(f"Block '{block_name}' not found.")

                var_ins = to_variant_point(ins_pt)
                rot_rad = math.radians(rotation)
                ref = self._model.InsertBlock(var_ins, block_name, float(scale), float(scale), float(scale), rot_rad)
                ref.Layer = layer
                if ref.HasAttributes:
                    attribs = ref.GetAttributes()
                    if attribs:
                        for attr in attribs:
                            tag = attr.TagString
                            if tag in attributes:
                                attr.TextString = attributes[tag]
                                attr.Update()
                ref.Update()
                return {"status": "success", "handle": ref.Handle, "block_name": block_name}
            except Exception as e:
                logger.error(f"insert_block_with_attributes error: {e}")
                return {"status": "error", "error": str(e)}

    @com_retry()
    def generate_block_schedule(
        self,
        output_csv_path: str,
        insert_table: bool = True,
        insertion_point: List[float] = [0.0, 0.0, 0.0],
    ) -> Dict[str, Any]:
        """Queries drawing blocks, aggregates attributes, writes CSV and creates CAD table."""
        self.connect()
        blocks = []
        if self.is_mock:
            for ent in self.mock.entities.values():
                if ent.get("type") == "Block":
                    blocks.append({
                        "handle": ent.get("handle"),
                        "block_name": ent.get("block_name"),
                        "layer": ent.get("layer", "0"),
                        "insertion_point": ent.get("insertion_point"),
                        "attributes": ent.get("attributes", {})
                    })
        else:
            with _com_lock:
                count = self._model.Count
                for i in range(count):
                    try:
                        entity = self._model.Item(i)
                        mapped_type = _map_entity_type(entity.ObjectName)
                        if mapped_type == "Block":
                            attrs = {}
                            if entity.HasAttributes:
                                attribs = entity.GetAttributes()
                                if attribs:
                                    for attr in attribs:
                                        attrs[attr.TagString] = attr.TextString
                            blocks.append({
                                "handle": entity.Handle,
                                "block_name": entity.Name,
                                "layer": entity.Layer,
                                "insertion_point": com_point_to_list(entity.InsertionPoint),
                                "attributes": attrs
                            })
                    except Exception as e:
                        logger.warning(f"Error reading block for schedule: {e}")
                        continue

        import csv
        headers = ["Handle", "Block Name", "Layer", "X", "Y", "Z", "Attributes"]
        rows = []
        for b in blocks:
            ip = b["insertion_point"]
            x = ip[0] if len(ip) > 0 else 0.0
            y = ip[1] if len(ip) > 1 else 0.0
            z = ip[2] if len(ip) > 2 else 0.0
            attrs_str = ";".join([f"{k}={v}" for k, v in b["attributes"].items()])
            rows.append([b["handle"], b["block_name"], b["layer"], f"{x:.2f}", f"{y:.2f}", f"{z:.2f}", attrs_str])

        try:
            with open(output_csv_path, mode="w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                writer.writerows(rows)
        except Exception as e:
            logger.error(f"generate_block_schedule CSV write error: {e}")
            return {"status": "error", "error": f"CSV write error: {e}"}

        table_handle = None
        if insert_table:
            num_rows = len(rows) + 2
            num_cols = len(headers)
            if self.is_mock:
                table_handle = self.mock._next_handle()
                self.mock.entities[table_handle] = {
                    "handle": table_handle,
                    "type": "Table",
                    "insertion_point": insertion_point,
                    "num_rows": num_rows,
                    "num_cols": num_cols,
                    "headers": headers,
                    "rows": rows,
                    "bounding_box": {
                        "min_point": [insertion_point[0], insertion_point[1] - num_rows * 250, 0.0],
                        "max_point": [insertion_point[0] + num_cols * 1000, insertion_point[1], 0.0]
                    }
                }
            else:
                with _com_lock:
                    try:
                        var_ins = to_variant_point(insertion_point)
                        table = self._model.AddTable(var_ins, num_rows, num_cols, 250.0, 1000.0)
                        table.SetText(0, 0, "Block Schedule")
                        for c, h_name in enumerate(headers):
                            table.SetText(1, c, h_name)
                        for r, row in enumerate(rows):
                            for c, val in enumerate(row):
                                table.SetText(r + 2, c, val)
                        table.Update()
                        table_handle = table.Handle
                    except Exception as e:
                        logger.error(f"generate_block_schedule CAD table creation error: {e}")

        return {
            "status": "success",
            "csv_path": output_csv_path,
            "table_inserted": insert_table,
            "table_handle": table_handle,
            "record_count": len(rows),
        }

    @com_retry()
    def generate_room_area_schedule(
        self,
        output_csv_path: str,
        insert_table: bool = True,
        insertion_point: List[float] = [0.0, 0.0, 0.0],
    ) -> Dict[str, Any]:
        """Queries room text labels, aggregates names and areas, writes CSV and creates CAD table."""
        self.connect()
        rooms = []
        if self.is_mock:
            for ent in self.mock.entities.values():
                if ent.get("type") in ("Text", "MText"):
                    txt_val = ent.get("text", "")
                    name, area = parse_room_label(txt_val)
                    if name != "Unknown" or area > 0:
                        rooms.append({
                            "handle": ent.get("handle"),
                            "room_name": name,
                            "area_sqm": area,
                            "layer": ent.get("layer", "A-ANNO-TEXT")
                        })
        else:
            with _com_lock:
                count = self._model.Count
                for i in range(count):
                    try:
                        entity = self._model.Item(i)
                        mapped_type = _map_entity_type(entity.ObjectName)
                        if mapped_type in ("Text", "MText"):
                            txt_val = entity.TextString
                            name, area = parse_room_label(txt_val)
                            if name != "Unknown" or area > 0:
                                rooms.append({
                                    "handle": entity.Handle,
                                    "room_name": name,
                                    "area_sqm": area,
                                    "layer": entity.Layer
                                })
                    except Exception as e:
                        logger.warning(f"Error reading room text for schedule: {e}")
                        continue

        import csv
        headers = ["Room Name", "Area (sqm)"]
        rows = [[r["room_name"], f"{r['area_sqm']:.2f}"] for r in rooms]

        try:
            with open(output_csv_path, mode="w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                writer.writerows(rows)
        except Exception as e:
            logger.error(f"generate_room_area_schedule CSV write error: {e}")
            return {"status": "error", "error": f"CSV write error: {e}"}

        table_handle = None
        if insert_table:
            num_rows = len(rows) + 2
            num_cols = len(headers)
            if self.is_mock:
                table_handle = self.mock._next_handle()
                self.mock.entities[table_handle] = {
                    "handle": table_handle,
                    "type": "Table",
                    "insertion_point": insertion_point,
                    "num_rows": num_rows,
                    "num_cols": num_cols,
                    "headers": headers,
                    "rows": rows,
                    "bounding_box": {
                        "min_point": [insertion_point[0], insertion_point[1] - num_rows * 250, 0.0],
                        "max_point": [insertion_point[0] + num_cols * 1000, insertion_point[1], 0.0]
                    }
                }
            else:
                with _com_lock:
                    try:
                        var_ins = to_variant_point(insertion_point)
                        table = self._model.AddTable(var_ins, num_rows, num_cols, 250.0, 1000.0)
                        table.SetText(0, 0, "Room Area Schedule")
                        for c, h_name in enumerate(headers):
                            table.SetText(1, c, h_name)
                        for r, row in enumerate(rows):
                            for c, val in enumerate(row):
                                table.SetText(r + 2, c, val)
                        table.Update()
                        table_handle = table.Handle
                    except Exception as e:
                        logger.error(f"generate_room_area_schedule CAD table creation error: {e}")

        return {
            "status": "success",
            "csv_path": output_csv_path,
            "table_inserted": insert_table,
            "table_handle": table_handle,
            "record_count": len(rows),
        }


def parse_room_label(text_val: str) -> Tuple[str, float]:
    """Parses a room label text string into (room_name, area_sqm).
    
    Only returns a valid result if the text contains a recognisable area value
    (a number followed by m² or sqm, OR a second line containing a numeric value).
    Generic text with no area info returns ("Unknown", 0.0).
    """
    import re
    # AutoCAD MText newline is often \P or \n.
    cleaned = text_val.replace("\\P", "\n").strip()
    # Remove standard formatting like {\fArial|b0|i0|c0|p34;Room Name\nArea m²}
    cleaned = re.sub(r"\\[A-Za-z0-9_]+(;?)", "", cleaned)
    cleaned = re.sub(r"[{}]", "", cleaned)
    
    lines = [line.strip() for line in cleaned.split("\n") if line.strip()]
    if len(lines) >= 2:
        name = lines[0]
        area_str = lines[1]
        # Only accept area line if it contains a number (area value)
        match = re.search(r"([\d\.,]+)", area_str)
        if match:
            try:
                area = float(match.group(1).replace(",", ""))
                return name, area
            except ValueError:
                pass
        # Two lines but no parseable area — not a room label
        return "Unknown", 0.0
    elif len(lines) == 1:
        # Must explicitly have m² or sqm to be recognised as a room label
        match = re.search(r"^(.*?)\s+([\d\.,]+)\s*m[²2]", lines[0])
        if match:
            try:
                area = float(match.group(2).replace(",", ""))
                return match.group(1).strip(), area
            except ValueError:
                pass
        # Single line with no area marker — not a room label
        return "Unknown", 0.0
    return "Unknown", 0.0



# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------

def _map_entity_type(obj_name: str) -> str:
    """Maps AutoCAD ObjectName to a human-readable type string."""
    if "LWPolyline" in obj_name or "Polyline2d" in obj_name:
        return "Polyline"
    if "Polyline" in obj_name:
        return "Polyline"
    if "BlockReference" in obj_name:
        return "Block"
    if "Line" in obj_name:
        return "Line"
    if "Circle" in obj_name:
        return "Circle"
    if "Arc" in obj_name:
        return "Arc"
    if "MText" in obj_name:
        return "MText"
    if "Text" in obj_name:
        return "Text"
    if "Hatch" in obj_name:
        return "Hatch"
    if "Dim" in obj_name:
        return "Dimension"
    return obj_name.replace("AcDb", "")


def _type_to_dxf(entity_type: str) -> Optional[str]:
    """Maps human-readable type to AutoCAD DXF entity type string for SelectionSet filters."""
    mapping = {
        "polyline": "LWPOLYLINE",
        "line": "LINE",
        "circle": "CIRCLE",
        "arc": "ARC",
        "block": "INSERT",
        "text": "TEXT",
        "mtext": "MTEXT",
        "hatch": "HATCH",
        "dimension": "DIMENSION",
    }
    return mapping.get(entity_type.lower())


def _mm_to_acad_lineweight(mm: float) -> int:
    """
    Maps a lineweight in mm to the nearest AutoCAD ACI lineweight enum value.
    AutoCAD only allows specific discrete values.
    """
    valid = [0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211]
    # AutoCAD lineweight is in 100ths of mm (e.g. 25 = 0.25mm)
    target = int(mm * 100)
    return min(valid, key=lambda v: abs(v - target))


def _translate_entity(ent: Dict[str, Any], dx: float, dy: float, dz: float) -> None:
    """Translates a mock entity by (dx, dy, dz)."""
    if "vertices" in ent:
        for v in ent["vertices"]:
            v[0] += dx; v[1] += dy; v[2] += dz
    elif "insertion_point" in ent:
        ent["insertion_point"][0] += dx
        ent["insertion_point"][1] += dy
        ent["insertion_point"][2] += dz
    elif "start" in ent and "end" in ent:
        for key in ("start", "end"):
            ent[key][0] += dx; ent[key][1] += dy; ent[key][2] += dz
    elif "center" in ent:
        ent["center"][0] += dx; ent["center"][1] += dy; ent["center"][2] += dz

    if "bounding_box" in ent and ent["bounding_box"]:
        ent["bounding_box"]["min_point"][0] += dx
        ent["bounding_box"]["min_point"][1] += dy
        ent["bounding_box"]["max_point"][0] += dx
        ent["bounding_box"]["max_point"][1] += dy


def _scale_entity(ent: Dict[str, Any], base: List[float], factor: float) -> None:
    """Scales a mock entity around a base point."""
    bx, by = base[0], base[1]

    def scale_pt(pt):
        pt[0] = bx + (pt[0] - bx) * factor
        pt[1] = by + (pt[1] - by) * factor

    if "vertices" in ent:
        for v in ent["vertices"]:
            scale_pt(v)
    elif "insertion_point" in ent:
        scale_pt(ent["insertion_point"])
        if "scale" in ent:
            ent["scale"] = [s * factor for s in ent["scale"]]
    elif "start" in ent and "end" in ent:
        scale_pt(ent["start"]); scale_pt(ent["end"])
    elif "center" in ent:
        scale_pt(ent["center"])
        if "radius" in ent:
            ent["radius"] *= factor

    if "bounding_box" in ent and ent["bounding_box"]:
        scale_pt(ent["bounding_box"]["min_point"])
        scale_pt(ent["bounding_box"]["max_point"])


def _mirror_entity_mock(ent: Dict[str, Any], line_start: List[float], line_end: List[float]) -> None:
    """Mirrors a mock entity across a line defined by two points."""
    def mirror_pt(pt):
        x, y = pt[0], pt[1]
        ax, ay = line_start[0], line_start[1]
        bx, by = line_end[0], line_end[1]
        dx = bx - ax
        dy = by - ay
        t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)
        fx = ax + t * dx
        fy = ay + t * dy
        pt[0] = 2 * fx - x
        pt[1] = 2 * fy - y

    if "vertices" in ent:
        for v in ent["vertices"]:
            mirror_pt(v)
    elif "insertion_point" in ent:
        mirror_pt(ent["insertion_point"])
    elif "start" in ent and "end" in ent:
        mirror_pt(ent["start"]); mirror_pt(ent["end"])
    elif "center" in ent:
        mirror_pt(ent["center"])
