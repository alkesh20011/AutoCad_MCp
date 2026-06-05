"""
Unit Conversion Engine for AutoCAD MCP Server.

AutoCAD drawings can be in mm, inches, feet, meters, etc. determined by the INSUNITS
system variable. The LLM communicates in a preferred unit (configured in config.yaml),
and this module transparently converts between them.

AutoCAD INSUNITS code → unit name mapping:
  0 = Unitless, 1 = Inches, 2 = Feet, 3 = Miles,
  4 = Millimeters, 5 = Centimeters, 6 = Meters,
  7 = Kilometers, 8 = Microinches, 9 = Mils, 10 = Yards,
  11 = Angstroms, 12 = Nanometers, 13 = Microns,
  14 = Decimeters, 15 = Decameters, 16 = Hectometers,
  17 = Gigameters, 18 = Astronomical, 19 = Light-years, 20 = Parsecs
"""

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger("UnitEngine")

# All conversion factors relative to 1 millimeter
# factor = value_in_mm / 1_unit
_MM_PER_UNIT: Dict[str, float] = {
    "mm": 1.0,
    "millimeter": 1.0,
    "millimeters": 1.0,
    "cm": 10.0,
    "centimeter": 10.0,
    "centimeters": 10.0,
    "m": 1000.0,
    "meter": 1000.0,
    "meters": 1000.0,
    "km": 1_000_000.0,
    "kilometer": 1_000_000.0,
    "kilometers": 1_000_000.0,
    "in": 25.4,
    "inch": 25.4,
    "inches": 25.4,
    "ft": 304.8,
    "foot": 304.8,
    "feet": 304.8,
    "yd": 914.4,
    "yard": 914.4,
    "yards": 914.4,
    "mi": 1_609_344.0,
    "mile": 1_609_344.0,
    "miles": 1_609_344.0,
}

# AutoCAD INSUNITS integer code → unit string
_INSUNITS_TO_UNIT: Dict[int, str] = {
    0: "mm",         # Unitless — treated as mm per config fallback
    1: "inches",
    2: "feet",
    3: "miles",
    4: "mm",
    5: "cm",
    6: "m",
    7: "km",
    8: "inches",     # Microinches → treated as inches for architectural scale
    9: "inches",     # Mils → treated as inches
    10: "yd",
    11: "mm",        # Angstroms → not practically used, map to mm
    12: "mm",        # Nanometers → map to mm
    13: "mm",        # Microns → map to mm
    14: "cm",        # Decimeters → close to cm
    15: "m",         # Decameters → close to meters
    16: "m",         # Hectometers → close to meters
    17: "km",        # Gigameters → close to km
    18: "m",         # Astronomical → map to meters
    19: "m",         # Light-years → not practically used
    20: "m",         # Parsecs → not practically used
}


class UnitEngine:
    """
    Manages unit detection and conversion for a drawing session.
    
    Usage:
        engine = UnitEngine()
        engine.set_drawing_unit_from_insunits(4)  # 4 = mm
        engine.set_preferred_input_unit("m")      # LLM sends meters
        
        drawing_value = engine.to_drawing_units(4.5)  # 4.5m → 4500mm
    """

    def __init__(self, fallback_unit: str = "mm", preferred_input: str = "mm"):
        # The unit the drawing is actually in (read from INSUNITS)
        self._drawing_unit: str = fallback_unit.lower()
        # The unit the LLM is expected to use
        self._preferred_input_unit: str = preferred_input.lower()

    def set_drawing_unit_from_insunits(self, insunits_code: int, fallback: str = "mm") -> str:
        """
        Sets the drawing unit based on AutoCAD's INSUNITS variable value.
        Returns the detected unit name.
        """
        unit = _INSUNITS_TO_UNIT.get(insunits_code, fallback.lower())
        if insunits_code == 0:
            unit = fallback.lower()
            logger.info(f"INSUNITS=0 (Unitless). Using fallback unit: {unit}")
        self._drawing_unit = unit
        logger.info(f"Drawing unit set to: {unit} (INSUNITS={insunits_code})")
        return unit

    def set_preferred_input_unit(self, unit: str) -> None:
        """Sets the unit the LLM uses when specifying dimensions."""
        unit = unit.lower()
        if unit not in _MM_PER_UNIT:
            raise ValueError(f"Unknown unit: '{unit}'. Valid options: {list(_MM_PER_UNIT.keys())}")
        self._preferred_input_unit = unit
        logger.debug(f"LLM preferred input unit: {unit}")

    @property
    def drawing_unit(self) -> str:
        return self._drawing_unit

    @property
    def preferred_input_unit(self) -> str:
        return self._preferred_input_unit

    def to_drawing_units(self, value: float, from_unit: Optional[str] = None) -> float:
        """
        Converts a dimensional value from the LLM's preferred unit (or specified unit)
        into the drawing's native units.
        
        Args:
            value: The numeric value to convert
            from_unit: Source unit (defaults to preferred_input_unit)
            
        Returns:
            The value expressed in drawing units
            
        Example:
            Drawing is in mm. LLM sends 4.5 meters.
            to_drawing_units(4.5, "m") → 4500.0
        """
        source = (from_unit or self._preferred_input_unit).lower()
        target = self._drawing_unit

        if source == target:
            return float(value)

        # Convert source → mm → target
        mm_per_source = _MM_PER_UNIT.get(source)
        mm_per_target = _MM_PER_UNIT.get(target)

        if mm_per_source is None:
            raise ValueError(f"Unknown source unit: '{source}'")
        if mm_per_target is None:
            raise ValueError(f"Unknown target (drawing) unit: '{target}'")

        value_in_mm = float(value) * mm_per_source
        return value_in_mm / mm_per_target

    def from_drawing_units(self, value: float, to_unit: Optional[str] = None) -> float:
        """
        Converts a value from drawing units to the specified (or preferred) unit.
        Useful for reporting dimensions back to the LLM in human-readable form.
        """
        target = (to_unit or self._preferred_input_unit).lower()
        source = self._drawing_unit

        if source == target:
            return float(value)

        mm_per_source = _MM_PER_UNIT.get(source)
        mm_per_target = _MM_PER_UNIT.get(target)

        if mm_per_source is None or mm_per_target is None:
            return float(value)

        value_in_mm = float(value) * mm_per_source
        return value_in_mm / mm_per_target

    def convert(self, value: float, from_unit: str, to_unit: str) -> float:
        """
        General-purpose unit converter. Converts value from_unit to to_unit.
        """
        from_unit = from_unit.lower()
        to_unit = to_unit.lower()

        if from_unit == to_unit:
            return float(value)

        mm_per_from = _MM_PER_UNIT.get(from_unit)
        mm_per_to = _MM_PER_UNIT.get(to_unit)

        if mm_per_from is None:
            raise ValueError(f"Unknown unit: '{from_unit}'")
        if mm_per_to is None:
            raise ValueError(f"Unknown unit: '{to_unit}'")

        return (float(value) * mm_per_from) / mm_per_to

    def format_for_display(self, value_in_drawing_units: float) -> str:
        """
        Formats a drawing-unit value as a human-readable string with unit suffix.
        E.g., 4500.0 mm → "4500 mm" or 304.8 mm → "1 ft"
        """
        display_val = self.from_drawing_units(value_in_drawing_units)
        unit = self._preferred_input_unit
        if abs(display_val) == int(abs(display_val)):
            return f"{int(display_val)} {unit}"
        return f"{display_val:.2f} {unit}"

    def get_info(self) -> Dict[str, Any]:
        """Returns the current unit configuration as a dictionary."""
        scale = 1.0
        src = _MM_PER_UNIT.get(self._preferred_input_unit, 1.0)
        tgt = _MM_PER_UNIT.get(self._drawing_unit, 1.0)
        if tgt > 0:
            scale = src / tgt

        return {
            "drawing_unit": self._drawing_unit,
            "preferred_input_unit": self._preferred_input_unit,
            "conversion_factor": scale,
            "description": (
                f"1 {self._preferred_input_unit} = {scale} {self._drawing_unit} in drawing"
            ),
            "valid_units": sorted(set(_MM_PER_UNIT.keys())),
        }


# Global unit engine instance — configured after connecting to AutoCAD
unit_engine = UnitEngine()
