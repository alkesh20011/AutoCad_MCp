"""
Undo/Redo Group Manager for AutoCAD MCP Server.

Wraps every MCP tool call in AutoCAD StartUndoMark/EndUndoMark pairs.
This groups all geometry created by a single tool call into one undo step,
so the LLM or user can undo/redo entire actions atomically.

This is non-negotiable for professional use — architects cannot tolerate
an AI mistake that has no recovery path.
"""

import logging
from contextlib import contextmanager
from typing import Any, Optional

logger = logging.getLogger("UndoManager")


class UndoManager:
    """
    Manages AutoCAD undo groups for MCP tool calls.
    
    For live AutoCAD COM:
      - Uses StartUndoMark() / EndUndoMark() to group operations
      - Uses SendCommand("U\n") to trigger undo
      - Uses SendCommand("MREDO 1\n") to trigger redo
      
    For mock mode:
      - Maintains an in-memory undo stack of entity snapshots
    """

    def __init__(self):
        self._doc: Any = None  # AutoCAD Document COM object
        self._is_mock: bool = True
        self._mock_undo_stack: list = []  # List of entity state snapshots
        self._mock_redo_stack: list = []
        self._mock_engine: Any = None
        self._group_depth: int = 0  # Nesting counter (0 = not in any group)

    def configure(self, doc: Any = None, is_mock: bool = True, mock_engine: Any = None) -> None:
        """Configure with actual AutoCAD document or mock engine."""
        self._doc = doc
        self._is_mock = is_mock
        self._mock_engine = mock_engine
        self._group_depth = 0  # Reset nesting depth on reconfigure

    @contextmanager
    def undo_group(self, action_name: str = "MCP Action"):
        """
        Context manager that wraps a block of operations in an undo group.
        
        Usage:
            with undo_manager.undo_group("draw_wall"):
                # ... AutoCAD operations ...
        
        If an exception is raised inside the block, the undo mark is still
        ended properly to keep AutoCAD's undo stack consistent.
        """
        started = False
        try:
            self._begin_group(action_name)
            started = True
            yield
        except Exception:
            raise
        finally:
            if started:
                self._end_group()

    def _begin_group(self, name: str) -> None:
        """Starts an undo mark group in AutoCAD."""
        self._group_depth += 1
        if self._group_depth > 1:
            # Already in an outer group — nested groups not supported, skip
            return

        if self._is_mock:
            # Snapshot current entity state for mock undo
            if self._mock_engine is not None:
                import copy
                snapshot = {
                    "action": name,
                    "entities": copy.deepcopy(self._mock_engine.entities),
                    "layers": copy.deepcopy(self._mock_engine.layers),
                    "active_layout": self._mock_engine.active_layout,
                    "layouts": copy.deepcopy(self._mock_engine.layouts),
                }
                self._mock_undo_stack.append(snapshot)
                self._mock_redo_stack.clear()
                logger.debug(f"Mock undo snapshot: '{name}' (stack depth: {len(self._mock_undo_stack)})")
        else:
            try:
                self._doc.StartUndoMark()
                logger.debug(f"AutoCAD undo group started: '{name}'")
            except Exception as e:
                logger.warning(f"Could not start undo mark: {e}")

    def _end_group(self) -> None:
        """Ends the current undo mark group."""
        if self._group_depth > 0:
            self._group_depth -= 1

        if self._group_depth > 0:
            # Still inside an outer group — don't actually end the mark yet
            return

        if self._is_mock:
            pass  # Mock snapshot already captured at begin
        else:
            try:
                self._doc.EndUndoMark()
                logger.debug("AutoCAD undo group ended.")
            except Exception as e:
                logger.warning(f"Could not end undo mark: {e}")

    def undo(self) -> bool:
        """Undoes the last grouped action."""
        if self._is_mock:
            if not self._mock_undo_stack:
                logger.info("Nothing to undo.")
                return False

            # Save current state to redo stack
            if self._mock_engine is not None:
                import copy
                current_snapshot = {
                    "action": "redo_target",
                    "entities": copy.deepcopy(self._mock_engine.entities),
                    "layers": copy.deepcopy(self._mock_engine.layers),
                    "active_layout": self._mock_engine.active_layout,
                    "layouts": copy.deepcopy(self._mock_engine.layouts),
                }
                self._mock_redo_stack.append(current_snapshot)

                # Restore previous state
                prev = self._mock_undo_stack.pop()
                self._mock_engine.entities = prev["entities"]
                self._mock_engine.layers = prev["layers"]
                self._mock_engine.active_layout = prev.get("active_layout", "Model")
                self._mock_engine.layouts = prev.get("layouts", self._mock_engine.layouts)
                logger.info(f"Undone action: '{prev['action']}'")
                return True
            return False
        else:
            try:
                # AutoCAD's U command undoes the last undo group
                self._doc.SendCommand("U\n")
                logger.info("AutoCAD: Sent UNDO command.")
                return True
            except Exception as e:
                logger.error(f"Undo failed: {e}")
                return False

    def redo(self) -> bool:
        """Redoes the last undone action."""
        if self._is_mock:
            if not self._mock_redo_stack:
                logger.info("Nothing to redo.")
                return False

            if self._mock_engine is not None:
                import copy
                # Save current state back to undo stack
                current_snapshot = {
                    "action": "undo_target",
                    "entities": copy.deepcopy(self._mock_engine.entities),
                    "layers": copy.deepcopy(self._mock_engine.layers),
                }
                self._mock_undo_stack.append(current_snapshot)

                # Restore redo state
                redo_state = self._mock_redo_stack.pop()
                self._mock_engine.entities = redo_state["entities"]
                self._mock_engine.layers = redo_state["layers"]
                logger.info("Redo applied.")
                return True
            return False
        else:
            try:
                self._doc.SendCommand("MREDO 1\n")
                logger.info("AutoCAD: Sent REDO command.")
                return True
            except Exception as e:
                logger.error(f"Redo failed: {e}")
                return False

    @property
    def undo_depth(self) -> int:
        """Returns number of undo steps available (mock mode only)."""
        return len(self._mock_undo_stack)

    @property
    def redo_depth(self) -> int:
        """Returns number of redo steps available (mock mode only)."""
        return len(self._mock_redo_stack)


# Global undo manager instance
undo_manager = UndoManager()
