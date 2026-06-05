"""
Unit Tests for unit_engine.py
Tests unit detection, conversion, and display formatting.
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unit_engine import UnitEngine


class TestUnitConversion(unittest.TestCase):

    def setUp(self):
        self.engine = UnitEngine(fallback_unit="mm", preferred_input="mm")

    def test_mm_to_mm_no_op(self):
        self.assertAlmostEqual(self.engine.convert(1000.0, "mm", "mm"), 1000.0)

    def test_meters_to_mm(self):
        self.assertAlmostEqual(self.engine.convert(1.0, "m", "mm"), 1000.0)
        self.assertAlmostEqual(self.engine.convert(4.5, "m", "mm"), 4500.0)

    def test_feet_to_mm(self):
        self.assertAlmostEqual(self.engine.convert(1.0, "feet", "mm"), 304.8)
        self.assertAlmostEqual(self.engine.convert(10.0, "ft", "mm"), 3048.0)

    def test_inches_to_mm(self):
        self.assertAlmostEqual(self.engine.convert(1.0, "inches", "mm"), 25.4)
        self.assertAlmostEqual(self.engine.convert(12.0, "in", "mm"), 304.8)

    def test_mm_to_meters(self):
        self.assertAlmostEqual(self.engine.convert(4500.0, "mm", "m"), 4.5)

    def test_unknown_unit_raises(self):
        with self.assertRaises(ValueError):
            self.engine.convert(1.0, "parsecs", "mm")


class TestUnitEngineDrawingConversion(unittest.TestCase):

    def test_mm_drawing_meters_input(self):
        engine = UnitEngine(fallback_unit="mm", preferred_input="m")
        result = engine.to_drawing_units(4.5)
        self.assertAlmostEqual(result, 4500.0)

    def test_feet_drawing_inches_input(self):
        engine = UnitEngine(fallback_unit="feet", preferred_input="inches")
        result = engine.to_drawing_units(12.0)  # 12 inches → 1 foot
        self.assertAlmostEqual(result, 1.0)

    def test_same_unit_passthrough(self):
        engine = UnitEngine(fallback_unit="mm", preferred_input="mm")
        self.assertAlmostEqual(engine.to_drawing_units(500.0), 500.0)


class TestINSUNITSMapping(unittest.TestCase):

    def setUp(self):
        self.engine = UnitEngine()

    def test_insunits_4_is_mm(self):
        unit = self.engine.set_drawing_unit_from_insunits(4)
        self.assertEqual(unit, "mm")

    def test_insunits_1_is_inches(self):
        unit = self.engine.set_drawing_unit_from_insunits(1)
        self.assertEqual(unit, "inches")

    def test_insunits_2_is_feet(self):
        unit = self.engine.set_drawing_unit_from_insunits(2)
        self.assertEqual(unit, "feet")

    def test_insunits_6_is_meters(self):
        unit = self.engine.set_drawing_unit_from_insunits(6)
        self.assertEqual(unit, "m")

    def test_insunits_0_uses_fallback(self):
        unit = self.engine.set_drawing_unit_from_insunits(0, fallback="inches")
        self.assertEqual(unit, "inches")


class TestUnitEngineFormatting(unittest.TestCase):

    def test_integer_display(self):
        engine = UnitEngine(fallback_unit="mm", preferred_input="mm")
        result = engine.format_for_display(4500.0)
        self.assertEqual(result, "4500 mm")

    def test_decimal_display(self):
        engine = UnitEngine(fallback_unit="mm", preferred_input="m")
        result = engine.format_for_display(4500.0)
        self.assertEqual(result, "4.50 m")


class TestGetInfo(unittest.TestCase):

    def test_info_dict_keys(self):
        engine = UnitEngine(fallback_unit="mm", preferred_input="m")
        info = engine.get_info()
        self.assertIn("drawing_unit", info)
        self.assertIn("preferred_input_unit", info)
        self.assertIn("conversion_factor", info)
        self.assertIn("description", info)
        self.assertIn("valid_units", info)

    def test_conversion_factor(self):
        engine = UnitEngine(fallback_unit="mm", preferred_input="m")
        info = engine.get_info()
        # 1 meter = 1000 mm → factor = 1000
        self.assertAlmostEqual(info["conversion_factor"], 1000.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
