"""
Configuration Manager for AutoCAD MCP Server.
Loads and provides access to config.yaml settings, with sensible hardcoded fallbacks
if the YAML file is not present or a key is missing.
"""

import os
import logging
from typing import Any, Dict, List, Optional
from pathlib import Path

logger = logging.getLogger("AutoCAD_Config")

# Hardcoded fallback defaults (mirrors config.yaml)
_DEFAULTS: Dict[str, Any] = {
    "autocad": {
        "connection_timeout_seconds": 30,
        "busy_retry_max": 5,
        "busy_retry_delay_seconds": 0.5,
    },
    "units": {
        "preferred_input": "mm",
        "fallback_drawing_unit": "mm",
    },
    "architecture": {
        "default_wall_thickness": 200.0,
        "default_door_width": 900.0,
        "default_window_width": 1200.0,
        "default_grid_spacing_x": 6000.0,
        "default_grid_spacing_y": 6000.0,
        "snap_tolerance": 10.0,
        "min_wall_length": 100.0,
    },
    "layers": {
        "walls": "A-WALL",
        "doors": "A-DOOR",
        "windows": "A-GLAZ",
        "columns": "S-COLS",
        "structural_grid": "S-GRID",
        "dimensions": "A-ANNO-DIMS",
        "text": "A-ANNO-TEXT",
        "hatch": "A-WALL-PATT",
        "furniture": "I-FURN",
        "annotations": "A-ANNO-NOTE",
    },
    "block_library": {
        "search_paths": ["./blocks/"],
    },
    "mock": {
        "force_mock": False,
        "load_sample_drawing": True,
    },
}


class Config:
    """Singleton configuration manager. Loads from config.yaml if available."""

    _instance: Optional["Config"] = None
    _data: Dict[str, Any] = {}

    def __new__(cls) -> "Config":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._loaded = False
        return cls._instance

    def load(self, config_path: Optional[str] = None) -> None:
        """
        Loads configuration from YAML file. Falls back to defaults if file is missing.
        """
        if config_path is None:
            # Look for config.yaml next to this module
            config_path = str(Path(__file__).parent / "config.yaml")

        self._data = _deep_copy(_DEFAULTS)
        # Set _loaded=True BEFORE calling _expand_env_vars to prevent recursion
        self._loaded = True

        try:
            import yaml  # type: ignore
            if os.path.exists(config_path):
                with open(config_path, "r", encoding="utf-8") as f:
                    user_config = yaml.safe_load(f) or {}
                _deep_merge(self._data, user_config)
                logger.info(f"Configuration loaded from: {config_path}")
            else:
                logger.warning(f"config.yaml not found at '{config_path}'. Using defaults.")
        except ImportError:
            logger.warning("PyYAML not installed. Using hardcoded defaults. Run: pip install pyyaml")
        except Exception as e:
            logger.error(f"Failed to load config: {e}. Using defaults.")

        self._expand_env_vars()

    def _expand_env_vars(self) -> None:
        """Expands ${ENV_VAR} syntax in string config values."""
        # Read _data directly (NOT via self.get()) to avoid recursion during load()
        bl = self._data.get("block_library", {})
        search_paths = bl.get("search_paths", [])
        expanded = []
        for path in search_paths:
            if "${" in path:
                # Extract variable name
                try:
                    start = path.index("${") + 2
                    end = path.index("}")
                    var_name = path[start:end]
                    env_val = os.environ.get(var_name, "")
                    if env_val:
                        expanded.append(path.replace(f"${{{var_name}}}", env_val))
                    # Skip paths with undefined env vars
                except ValueError:
                    expanded.append(path)
            else:
                expanded.append(path)
        self._set("block_library.search_paths", expanded)

    def get(self, key_path: str, default: Any = None) -> Any:
        """
        Gets a config value by dot-separated key path.
        Example: config.get("architecture.default_wall_thickness")
        """
        if not self._loaded:
            self.load()

        parts = key_path.split(".")
        current = self._data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return default
        return current

    def _set(self, key_path: str, value: Any) -> None:
        """Internal setter for config values."""
        parts = key_path.split(".")
        current = self._data
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        current[parts[-1]] = value

    def layer(self, name: str) -> str:
        """Shortcut: config.layer('walls') → 'A-WALL'"""
        return self.get(f"layers.{name}", name)

    def arch(self, key: str) -> Any:
        """Shortcut: config.arch('default_wall_thickness') → 200.0"""
        return self.get(f"architecture.{key}")


def _deep_copy(d: Dict) -> Dict:
    """Deep copies a dictionary."""
    import copy
    return copy.deepcopy(d)


def _deep_merge(base: Dict, override: Dict) -> None:
    """Recursively merges override into base (in-place)."""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


# Global singleton instance
config = Config()
config.load()
