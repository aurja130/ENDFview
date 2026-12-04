"""Lazy Qt item model over the ENDFview node tree."""

from __future__ import annotations

from typing import Any, TypeAlias

from PySide6.QtCore import QAbstractItemModel, QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QBrush, QColor

import numpy as np

from introspection import ErrorNode, MethodNode, Node, RootNode

# a string, so the alias is never evaluated (annotations are not evaluated either)
Index: TypeAlias = "QModelIndex | QPersistentModelIndex"


class EndfTreeModel(QAbstractItemModel):
    """Opened files at the top level; children are created when a node is expanded."""

    COLUMNS = ("Name", "Value", "Type")

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._roots: list[RootNode] = []

    def add_root(self, root: RootNode) -> QModelIndex:
        row = len(self._roots)
        root.row = row
        self.beginInsertRows(QModelIndex(), row, row)
        self._roots.append(root)
        self.endInsertRows()
        return self.index(row, 0)

    def node(self, index: Index) -> Node | None:
        return index.internalPointer() if index.isValid() else None

    def _children(self, parent: Index) -> list[Node]:
        node = self.node(parent)
        if node is None:
            return list(self._roots)
        return node.children or []

    # structure -------------------------------------------------------------

    def index(self, row: int, column: int, parent: Index = QModelIndex()) -> QModelIndex:
        children = self._children(parent)
        if 0 <= row < len(children) and 0 <= column < len(self.COLUMNS):
            return self.createIndex(row, column, children[row])
        return QModelIndex()

    def parent(self, index: Index = QModelIndex()) -> QModelIndex:  # type: ignore[override]
        node = self.node(index)
        if node is None or node.parent is None:
            return QModelIndex()
        return self.createIndex(node.parent.row, 0, node.parent)

    def rowCount(self, parent: Index = QModelIndex()) -> int:
        if parent.column() > 0:
            return 0
        return len(self._children(parent))

    def columnCount(self, parent: Index = QModelIndex()) -> int:
        return len(self.COLUMNS)

    def hasChildren(self, parent: Index = QModelIndex()) -> bool:
        node = self.node(parent)
        return bool(self._roots) if node is None else node.has_children

    def canFetchMore(self, parent: Index) -> bool:
        node = self.node(parent)
        return node is not None and node.children is None

    def fetchMore(self, parent: Index) -> None:
        node = self.node(parent)
        if node is None or node.children is not None:
            return
        children = node.load_children()
        if not children:
            node.set_children([])
            return
        self.beginInsertRows(parent, 0, len(children) - 1)
        node.set_children(children)
        self.endInsertRows()

    def call_method(self, index: Index, arguments: tuple[Any, ...]) -> QModelIndex:
        """Call the method at ``index`` and append the result as its child (or return the
        existing child for the same arguments)."""
        node = self.node(index)
        assert isinstance(node, MethodNode)
        parent = self.createIndex(node.row, 0, node)
        if node.children is None:
            self.fetchMore(parent)
        assert node.children is not None
        label = node.call_label(arguments)
        for child in node.children:
            if child.label == label:
                return self.createIndex(child.row, 0, child)
        result = node.call(arguments)
        row = len(node.children)
        result.row = row
        self.beginInsertRows(parent, row, row)
        node.children.append(result)
        self.endInsertRows()
        return self.createIndex(row, 0, result)

    # data ------------------------------------------------------------------

    def data(self, index: Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        node = self.node(index)
        if node is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return (node.label, node.summary, node.type_name)[index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return node.tooltip or None
        if role == Qt.ItemDataRole.ForegroundRole and isinstance(node, ErrorNode):
            return QBrush(QColor("firebrick"))
        return None

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLUMNS[section]
        return None


class ArrayTableModel(QAbstractTableModel):
    """Columns of equal-length arrays shown side by side."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._columns: list[tuple[str, np.ndarray]] = []

    def set_columns(self, columns: list[tuple[str, np.ndarray]]) -> None:
        self.beginResetModel()
        self._columns = columns
        self.endResetModel()

    def rowCount(self, parent: Index = QModelIndex()) -> int:
        return 0 if parent.isValid() else max((values.size for _, values in self._columns), default=0)

    def columnCount(self, parent: Index = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def data(self, index: Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role != Qt.ItemDataRole.DisplayRole or not index.isValid():
            return None
        values = self._columns[index.column()][1]
        if index.row() >= values.size:
            return None
        return repr(values[index.row()].item())

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self._columns[section][0]
        return section
