"""
Undo/Redo command classes backed by Qt's QUndoStack.

Every annotation lifecycle action (create, move, resize, edit text,
change style, delete, clear all) is encapsulated as a reversible QUndoCommand.
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QUndoCommand
from PyQt6.QtWidgets import QGraphicsItem, QGraphicsScene


class AddItemCommand(QUndoCommand):
    """Add an annotation item to the scene."""

    def __init__(
        self,
        scene: QGraphicsScene,
        item: QGraphicsItem,
        description: str = "Add Annotation",
    ) -> None:
        super().__init__(description)
        self._scene = scene
        self._item = item

    def redo(self) -> None:
        if self._item.scene() is None:
            self._scene.addItem(self._item)
        if hasattr(self._item, "on_added_to_scene"):
            self._item.on_added_to_scene()

    def undo(self) -> None:
        if self._item.scene() is self._scene:
            self._item.setSelected(False)
            self._scene.removeItem(self._item)


class DeleteItemsCommand(QUndoCommand):
    """Remove one or more annotation items from the scene."""

    def __init__(
        self,
        scene: QGraphicsScene,
        items: Sequence[QGraphicsItem],
        description: str = "Delete Annotation",
    ) -> None:
        super().__init__(description)
        self._scene = scene
        self._items = list(items)

    def redo(self) -> None:
        for item in self._items:
            if item.scene() is self._scene:
                item.setSelected(False)
                self._scene.removeItem(item)

    def undo(self) -> None:
        for item in self._items:
            if item.scene() is None:
                self._scene.addItem(item)
            if hasattr(item, "on_added_to_scene"):
                item.on_added_to_scene()


class MoveItemsCommand(QUndoCommand):
    """Move one or more items from old positions to new positions."""

    def __init__(
        self,
        moves: list[tuple[QGraphicsItem, QPointF, QPointF]],
        description: str = "Move Annotation",
    ) -> None:
        super().__init__(description)
        self._moves = [(item, QPointF(old_p), QPointF(new_p)) for item, old_p, new_p in moves]

    def redo(self) -> None:
        for item, _, new_p in self._moves:
            item.setPos(new_p)

    def undo(self) -> None:
        for item, old_p, _ in self._moves:
            item.setPos(old_p)


class GeometryChangeCommand(QUndoCommand):
    """Undoable resize or endpoint adjustment for any item implementing get/set_geometry_state."""

    def __init__(
        self,
        item: Any,
        old_state: Any,
        new_state: Any,
        description: str = "Resize Annotation",
    ) -> None:
        super().__init__(description)
        self._item = item
        self._old_state = old_state
        self._new_state = new_state

    def redo(self) -> None:
        self._item.set_geometry_state(self._new_state)

    def undo(self) -> None:
        self._item.set_geometry_state(self._old_state)


class PropertyChangeCommand(QUndoCommand):
    """Undoable style/property mutation across one or more items."""

    def __init__(
        self,
        items: Sequence[Any],
        prop_name: str,
        old_values: list[Any],
        new_value: Any,
        on_applied: Callable[[], None] | None = None,
        description: str | None = None,
    ) -> None:
        super().__init__(description or f"Change {prop_name}")
        self._items = list(items)
        self._prop_name = prop_name
        self._old_values = list(old_values)
        self._new_value = new_value
        self._on_applied = on_applied

    def redo(self) -> None:
        for item in self._items:
            if hasattr(item, "set_annotation_property"):
                item.set_annotation_property(self._prop_name, self._new_value)
        if self._on_applied:
            self._on_applied()

    def undo(self) -> None:
        for item, old_val in zip(self._items, self._old_values):
            if hasattr(item, "set_annotation_property"):
                item.set_annotation_property(self._prop_name, old_val)
        if self._on_applied:
            self._on_applied()


class TextEditCommand(QUndoCommand):
    """Undoable inline text content change."""

    def __init__(
        self,
        item: Any,
        old_text: str,
        new_text: str,
        description: str = "Edit Text",
    ) -> None:
        super().__init__(description)
        self._item = item
        self._old_text = old_text
        self._new_text = new_text

    def redo(self) -> None:
        self._item.setPlainText(self._new_text)

    def undo(self) -> None:
        self._item.setPlainText(self._old_text)
