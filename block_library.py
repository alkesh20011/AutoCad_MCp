"""
Block Library Manager for AutoCAD MCP Server.

Manages discovery and importing of .dwg block definition files into the active drawing.
Solves G4: insert_block("Door_Single_900") failing on fresh drawings where the block
is not yet defined in the Block Table.

On insert_block, the AutoCAD COM client calls library_manager.ensure_block_loaded()
which checks if the block exists in the drawing; if not, it finds and imports the .dwg file.
"""

import os
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("BlockLibrary")

# Standard architectural block name aliases
# Maps friendly names to canonical file names
BLOCK_ALIASES: Dict[str, str] = {
    # Doors
    "door": "Door_Single_900",
    "door_single": "Door_Single_900",
    "door_double": "Door_Double_1800",
    "door_sliding": "Door_Sliding_1200",
    "door_bifold": "Door_Bifold_900",
    # Windows
    "window": "Window_Fixed_1200",
    "window_fixed": "Window_Fixed_1200",
    "window_casement": "Window_Casement_900",
    "window_sliding": "Window_Sliding_1800",
    # Structural
    "column": "Column_300x300",
    "column_round": "Column_Round_300",
    # Furniture
    "chair": "Chair_Office",
    "desk": "Desk_1800x900",
    "table": "Table_Round_1200",
    "sofa": "Sofa_3Seat_2100",
    "bed_single": "Bed_Single_900x2000",
    "bed_double": "Bed_Double_1500x2000",
    # Sanitary fixtures
    "toilet": "Toilet_WC",
    "sink": "Sink_Basin",
    "bathtub": "Bathtub_1700",
    "shower": "Shower_900x900",
    "urinal": "Urinal",
    # Stairs
    "stair": "Stair_Straight_1200",
    "stair_l": "Stair_L_Shape",
    # Parking
    "parking_space": "Parking_Bay_Standard",
}


class BlockLibraryManager:
    """
    Manages discovery, caching, and importing of block definitions.
    
    Architecture:
    - On startup, scans `search_paths` and builds a catalogue of available .dwg files.
    - When `ensure_block_loaded()` is called, checks if block is already in the drawing.
    - If not, finds the matching .dwg file and imports the block definition.
    - Works with both live COM AutoCAD and mock engine.
    """

    def __init__(self, search_paths: Optional[List[str]] = None):
        self._search_paths: List[Path] = []
        self._catalogue: Dict[str, Path] = {}  # block_name → file path
        self._loaded_blocks: set = set()  # block names confirmed in current drawing

        if search_paths:
            self.add_search_paths(search_paths)

    def add_search_paths(self, paths: List[str]) -> None:
        """Adds directories to search for block .dwg files."""
        for p in paths:
            path = Path(p).expanduser()
            if path.exists() and path.is_dir():
                self._search_paths.append(path)
                self._scan_directory(path)
                logger.info(f"Block library path added: {path}")
            else:
                logger.debug(f"Block library path not found (skipping): {path}")

    def _scan_directory(self, directory: Path) -> None:
        """Scans a directory and registers all .dwg files as available blocks."""
        for dwg_file in directory.glob("*.dwg"):
            block_name = dwg_file.stem  # filename without extension
            self._catalogue[block_name.lower()] = dwg_file
            self._catalogue[block_name] = dwg_file  # also store with original case
            logger.debug(f"Registered block: {block_name} → {dwg_file}")

    def find_block_file(self, block_name: str) -> Optional[Path]:
        """
        Searches the catalogue for a block by name.
        Tries:
        1. Exact match
        2. Case-insensitive match
        3. Alias lookup
        4. Partial match (block_name is a substring)
        """
        # 1. Exact match
        if block_name in self._catalogue:
            return self._catalogue[block_name]

        # 2. Case-insensitive
        lower = block_name.lower()
        if lower in self._catalogue:
            return self._catalogue[lower]

        # 3. Alias lookup
        alias = BLOCK_ALIASES.get(lower)
        if alias and alias in self._catalogue:
            return self._catalogue[alias]
        if alias and alias.lower() in self._catalogue:
            return self._catalogue[alias.lower()]

        # 4. Partial match
        for name, path in self._catalogue.items():
            if lower in name.lower():
                logger.debug(f"Partial block match: '{block_name}' → '{name}'")
                return path

        return None

    def list_available_blocks(self) -> List[Dict[str, str]]:
        """Returns all blocks available in the library (deduplicated).
        Falls back to built-in canonical block names when no .dwg files are found."""
        seen = set()
        result = []
        for name, path in self._catalogue.items():
            if path not in seen:
                seen.add(path)
                result.append({
                    "block_name": path.stem,
                    "file_path": str(path),
                })

        # If no .dwg files found on disk, return the built-in known block names
        if not result:
            canonical_names = sorted(set(BLOCK_ALIASES.values()))
            result = [{"block_name": n, "file_path": ""} for n in canonical_names]

        return sorted(result, key=lambda x: x["block_name"])

    def list_drawing_blocks(self, doc: Any) -> List[str]:
        """
        Returns all block definitions currently defined in the AutoCAD drawing.
        Works with live COM AutoCAD only.
        """
        names = []
        try:
            for block in doc.Blocks:
                # Skip model space, paper space, and anonymous blocks
                if not block.Name.startswith("*"):
                    names.append(block.Name)
        except Exception as e:
            logger.error(f"Could not read drawing block table: {e}")
        return names

    def ensure_block_loaded(self, block_name: str, doc: Any = None, is_mock: bool = True) -> bool:
        """
        Ensures a block definition is available in the drawing.
        
        If mock mode: just logs and returns True (mock engine accepts any block name).
        If live AutoCAD:
          1. Checks if block already exists in the drawing's block table.
          2. If not, finds the .dwg file and imports it.
          
        Returns True if block is ready to use, False if not found.
        """
        if is_mock:
            self._loaded_blocks.add(block_name)
            return True

        # Check if already in drawing
        if block_name in self._loaded_blocks:
            return True

        if doc is not None:
            try:
                # Check drawing's block table
                for blk in doc.Blocks:
                    if blk.Name.lower() == block_name.lower():
                        self._loaded_blocks.add(block_name)
                        return True
            except Exception as e:
                logger.warning(f"Could not check block table: {e}")

        # Try to find and import from library
        block_file = self.find_block_file(block_name)
        if block_file is None:
            logger.warning(
                f"Block '{block_name}' not found in drawing or library. "
                f"Available blocks: {[b['block_name'] for b in self.list_available_blocks()[:10]]}"
            )
            return False

        if doc is not None:
            return self._import_block_from_file(doc, block_name, block_file)

        return False

    def _import_block_from_file(self, doc: Any, block_name: str, block_file: Path) -> bool:
        """
        Imports a block definition from an external .dwg file into the current drawing.
        Uses AutoCAD's InsertBlock with an external filepath to import the definition
        without placing it in model space.
        """
        try:
            # Import block to [0,0,0] at scale 1 and rotation 0
            # Then immediately delete the placed reference — we only want the definition
            from com_helpers import to_variant_point
            origin = to_variant_point([0.0, 0.0, 0.0])

            ref = doc.ModelSpace.InsertBlock(origin, str(block_file), 1.0, 1.0, 1.0, 0.0)
            # Store the block name that got registered
            imported_name = ref.Name
            # Delete the temporary insertion (we only needed the block table entry)
            ref.Delete()

            self._loaded_blocks.add(block_name)
            self._loaded_blocks.add(imported_name)
            logger.info(f"Block '{block_name}' imported from: {block_file}")
            return True

        except Exception as e:
            logger.error(f"Failed to import block '{block_name}' from '{block_file}': {e}")
            return False


# Global block library manager instance
# Configured by server.py after loading config
block_library = BlockLibraryManager()
