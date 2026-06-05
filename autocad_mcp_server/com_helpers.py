"""
COM VARIANT Type Helpers for AutoCAD win32com Integration.

CRITICAL: AutoCAD's COM interface is strictly typed. Python lists cannot be passed
directly to COM methods that expect coordinate points or coordinate arrays.
All such data must be wrapped in win32com.client.VARIANT SafeArrays.

This module centralizes all coordinate-to-VARIANT conversions so no raw Python
list ever reaches a COM method — fixing the B3 crash bug.

Also provides the global STA thread lock (_com_lock) that must be held during
all COM operations to prevent concurrent access crashes in async runtimes.
"""

import sys
import threading
import logging
from typing import List, Tuple, Union, Sequence

logger = logging.getLogger("COM_Helpers")

# Global lock for serializing all COM calls.
# AutoCAD COM runs in an STA (Single-Threaded Apartment) — concurrent access
# will crash. Every COM interaction must acquire this lock first.
_com_lock = threading.Lock()

if sys.platform == "win32":
    try:
        import win32com.client  # type: ignore
        import pythoncom  # type: ignore

        _VT_POINT = pythoncom.VT_ARRAY | pythoncom.VT_R8
        _WINDOWS_COM_AVAILABLE = True

        def to_variant_point(point: Sequence) -> object:
            """
            Converts a 2D or 3D point (list/tuple of floats) to a VARIANT
            SafeArray of doubles (VT_ARRAY | VT_R8), as required by AutoCAD COM
            methods like Move(), Rotate(), ScaleEntity(), InsertBlock(), etc.
            
            Args:
                point: A sequence of 2 or 3 floats [x, y] or [x, y, z]
                
            Returns:
                A win32com VARIANT SafeArray
            """
            if len(point) == 2:
                coords = [float(point[0]), float(point[1]), 0.0]
            else:
                coords = [float(point[0]), float(point[1]), float(point[2])]
            return win32com.client.VARIANT(_VT_POINT, coords)

        def to_variant_doubles(values: Sequence) -> object:
            """
            Converts a flat sequence of floats to a VARIANT SafeArray of doubles.
            Used for AddLightWeightPolyline's flat coordinate array.
            
            Args:
                values: Flat sequence [x1, y1, x2, y2, ...] or [x1, y1, z1, x2, y2, z2, ...]
                
            Returns:
                A win32com VARIANT SafeArray
            """
            return win32com.client.VARIANT(_VT_POINT, [float(v) for v in values])

        def to_variant_int_array(values: Sequence) -> object:
            """
            Converts a sequence of integers to a VARIANT SafeArray of shorts.
            Used for SelectionSet DXF filter type arrays.
            """
            _VT_INT_ARRAY = pythoncom.VT_ARRAY | pythoncom.VT_I2
            return win32com.client.VARIANT(_VT_INT_ARRAY, [int(v) for v in values])

        def to_variant_string_array(values: Sequence) -> object:
            """
            Converts a sequence of strings to a VARIANT SafeArray of BSTRs.
            Used for SelectionSet DXF filter data arrays.
            """
            _VT_STR_ARRAY = pythoncom.VT_ARRAY | pythoncom.VT_BSTR
            return win32com.client.VARIANT(_VT_STR_ARRAY, [str(v) for v in values])

        def com_point_to_list(variant_point) -> List[float]:
            """
            Converts a COM VARIANT point returned from AutoCAD back to a Python list.
            Handles both tuple and list returns from pywin32.
            """
            if hasattr(variant_point, '__iter__'):
                return [float(v) for v in variant_point]
            return [float(variant_point)]

        logger.debug("COM helpers initialized in LIVE Windows mode.")

    except ImportError as e:
        logger.warning(f"pywin32 import failed even on Windows: {e}. Using mock COM stubs.")
        _WINDOWS_COM_AVAILABLE = False

        def to_variant_point(point):
            return [float(p) for p in (list(point) + [0.0])[:3]]

        def to_variant_doubles(values):
            return [float(v) for v in values]

        def to_variant_int_array(values):
            return [int(v) for v in values]

        def to_variant_string_array(values):
            return [str(v) for v in values]

        def com_point_to_list(variant_point):
            return list(variant_point) if hasattr(variant_point, '__iter__') else [float(variant_point)]

else:
    # Non-Windows: Always use mock stubs
    _WINDOWS_COM_AVAILABLE = False

    def to_variant_point(point: Sequence) -> List[float]:
        """Mock stub: returns plain list (passthrough for mock CAD engine)."""
        coords = list(point)
        if len(coords) == 2:
            coords.append(0.0)
        return [float(c) for c in coords[:3]]

    def to_variant_doubles(values: Sequence) -> List[float]:
        """Mock stub: returns plain list."""
        return [float(v) for v in values]

    def to_variant_int_array(values: Sequence) -> List[int]:
        """Mock stub: returns plain list."""
        return [int(v) for v in values]

    def to_variant_string_array(values: Sequence) -> List[str]:
        """Mock stub: returns plain list."""
        return [str(v) for v in values]

    def com_point_to_list(variant_point) -> List[float]:
        """Mock stub: passthrough."""
        return list(variant_point) if hasattr(variant_point, '__iter__') else [float(variant_point)]

    logger.debug("COM helpers initialized in MOCK/non-Windows mode.")
