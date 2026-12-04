#!/usr/bin/env python3
"""ENDFview: see what an ENDF tape or ACE file contains, plot its arrays and covariances.

Usage:
    python endfview.py [--gendf | --ace] [FILE ...]

Every field of every parsed section is discovered from the ENDFtk Python
bindings (ACEtk for ACE files), so the tree shows exactly what the library
exposes, together with its documentation and the Python expression that reaches
it. Covariance data (MF31-35, MF40 and GENDF MF33/34) can be shown as
covariance, correlation and standard-deviation plots.

Requires the ENDFtk Python bindings on the Python path, PySide6 and matplotlib;
ACE files also need ACEtk. Files are opened as ACE when their first line is an
ACE header and as GENDF when they end in .gendf/.gend, unless --gendf or --ace
says otherwise.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QAction, QFontDatabase, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QHeaderView, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QTableView, QTabWidget, QTreeView, QVBoxLayout,
    QWidget,
)

from ace import AceFileNode, ace_identifier, ace_text, text_owner
from code_dialog import show_code
from codegen import Script, access_code, text_code, values_code
from covariance import CovarianceEntry, covariance_entries, group_matrix, group_quantity
from covariance_panel import CovariancePanel
from detail_panel import DetailPanel
from introspection import (
    ArrayNode, EndftkError, FileNode, MaterialNode, MatrixNode, MethodNode, Node, ObjectNode,
    RootNode, SectionNode, SequenceNode, TapeNode, call_endftk, normalize,
)
from plot_panel import PlotPanel
from tree_model import ArrayTableModel, EndfTreeModel

import numpy as np

GENDF_SUFFIXES = {".gendf", ".gend"}
COVARIANCE_FILES = frozenset({31, 32, 33, 34, 35, 40})
GROUP_COVARIANCE_FILES = frozenset({33, 34})  # GENDF/ERRORR files holding group matrices


def _with_code_button(widget: QWidget, tooltip: str, on_click: Any) -> QWidget:
    """``widget`` with a "Python code" button above it."""
    button = QPushButton("Python code")
    button.setToolTip(tooltip)
    button.clicked.connect(on_click)
    row = QHBoxLayout()
    row.addStretch()
    row.addWidget(button)
    container = QWidget()
    layout = QVBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addLayout(row)
    layout.addWidget(widget, 1)
    return container


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("ENDFview")
        self.resize(1400, 850)

        self.model = EndfTreeModel(self)
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.doubleClicked.connect(self._double_clicked)
        header = self.tree.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.resizeSection(0, 340)
        header.resizeSection(1, 230)

        self.details = DetailPanel()
        self.details.plot_x_requested.connect(self.plot_as_x)
        self.details.plot_y_requested.connect(self.plot_as_y)
        self.details.plot_add_requested.connect(self.add_to_plot)
        self.details.call_requested.connect(self._call_method)
        self.details.covariance_requested.connect(self.show_covariance)
        self._group_structures: dict[int, np.ndarray | None] = {}
        self._node: Node | None = None

        self.values_model = ArrayTableModel(self)
        self.values = QTableView()
        self.values.setModel(self.values_model)

        self.endf_text = QPlainTextEdit()
        self.endf_text.setReadOnly(True)
        self.endf_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.endf_text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self._shown_text_owner: Node | None = None

        self.plot = PlotPanel()
        self.plot.status_message.connect(lambda text: self.statusBar().showMessage(text))
        self.plot.code_button.clicked.connect(self.show_tab_code)

        self.covariance = CovariancePanel()
        self.covariance.status_message.connect(lambda text: self.statusBar().showMessage(text))
        self.covariance.code_button.clicked.connect(self.show_tab_code)

        self.values_tab = _with_code_button(
            self.values, "Python code that extracts these arrays", self.show_tab_code)
        self.text_tab = _with_code_button(
            self.endf_text, "Python code that prints this text", self.show_tab_code)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.details, "Details")
        self.tabs.addTab(self.values_tab, "Values")
        self.tabs.addTab(self.text_tab, "ENDF text")
        self.tabs.addTab(self.plot, "Plot")
        self.tabs.addTab(self.covariance, "Covariance")

        splitter = QSplitter()
        splitter.addWidget(self.tree)
        splitter.addWidget(self.tabs)
        splitter.setSizes([650, 750])
        self.setCentralWidget(splitter)

        self.tree.selectionModel().currentChanged.connect(self._current_changed)
        self._build_menu()

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu("&File")
        open_endf = QAction("&Open ENDF…", self, shortcut=QKeySequence.StandardKey.Open)
        open_endf.triggered.connect(lambda: self._open_dialog("endf"))
        open_gendf = QAction("Open &GENDF…", self)
        open_gendf.triggered.connect(lambda: self._open_dialog("gendf"))
        open_ace = QAction("Open &ACE…", self)
        open_ace.triggered.connect(lambda: self._open_dialog("ace"))
        export = QAction("&Export plot…", self, shortcut=QKeySequence("Ctrl+E"))
        export.setToolTip("Save the figure of the Plot or Covariance tab as an image")
        export.triggered.connect(self.export_plot)
        code = QAction("&Python code for this tab…", self, shortcut=QKeySequence("Ctrl+Shift+P"))
        code.setToolTip("Python code that reproduces what the current tab shows")
        code.triggered.connect(self.show_tab_code)
        quit_action = QAction("&Quit", self, shortcut=QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        menu.addActions([open_endf, open_gendf, open_ace])
        menu.addSeparator()
        menu.addActions([export, code])
        menu.addSeparator()
        menu.addAction(quit_action)

    # exporting -------------------------------------------------------------------

    def export_plot(self) -> None:
        widget = self.tabs.currentWidget()
        if widget not in (self.plot, self.covariance):
            QMessageBox.information(self, "ENDFview",
                                    "Open the Plot or Covariance tab to export its figure.")
            return
        default = "endfview-plot.png" if widget is self.plot else "endfview-covariance.png"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export plot", default,
            "PNG image (*.png);;PDF document (*.pdf);;SVG image (*.svg)")
        if path:
            self.save_figure(widget.figure, Path(path))

    def save_figure(self, figure: Any, path: Path) -> None:
        if not path.suffix:
            path = path.with_suffix(".png")
        try:
            figure.savefig(path, dpi=200)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "ENDFview", f"Could not save {path}:\n\n{error}")
            return
        self.statusBar().showMessage(f"Saved {path}")

    # opening files -----------------------------------------------------------

    def _open_dialog(self, kind: str) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, f"Open {kind.upper()} file", "",
            "All files (*);;ENDF (*.endf *.pendf *.txt *.dat);;GENDF (*.gendf *.gend);;"
            "ACE (*.ace *c *t)")
        for path in paths:
            self.open_file(Path(path), kind)

    def open_file(self, path: Path, kind: str | None = None) -> None:
        """Open ``path`` as "endf", "gendf" or "ace"; None: decide from its first line and
        its suffix."""
        if kind is None:
            if ace_identifier(path) is not None:
                kind = "ace"
            else:
                kind = "gendf" if path.suffix.lower() in GENDF_SUFFIXES else "endf"
        start = time.perf_counter()
        try:
            root: RootNode = AceFileNode(path) if kind == "ace" else TapeNode(path, kind == "gendf")
        except (EndftkError, OSError) as error:
            QMessageBox.warning(self, "ENDFview", f"Could not read {path}:\n\n{error}")
            return
        index = self.model.add_root(root)
        self.tree.expand(index)
        self.tree.setCurrentIndex(index)
        action = "Read" if kind == "ace" else "Indexed"
        self.statusBar().showMessage(
            f"{action} {path.name} in {time.perf_counter() - start:.2f} s")

    # selection -----------------------------------------------------------------

    def _current_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        node = self.model.node(current)
        self._node = node
        has_covariance = self._has_covariance(node)
        self.details.set_node(node, has_covariance)
        if has_covariance and self.tabs.currentWidget() is self.covariance:
            self.show_covariance(node, switch_tab=False)
        self._show_values(node)
        self._show_text(node)

    def _show_values(self, node: Node | None) -> None:
        columns: list[tuple[str, np.ndarray]] = []
        if isinstance(node, ArrayNode):
            columns = [(node.label, node.values)]
            columns += [(sibling.label, sibling.values) for sibling in node.siblings()]
        elif isinstance(node, MatrixNode):
            columns = [(f"[{index}]", column) for index, column in enumerate(node.values.T)]
        elif isinstance(node, SequenceNode):
            arrays = [normalize(item) for item in node.sequence.items]
            if arrays and all(isinstance(array, np.ndarray) for array in arrays):
                columns = [(f"[{index}]", array) for index, array in enumerate(arrays)]
        self.values_model.set_columns(columns)

    def _show_text(self, node: Node | None) -> None:
        """ENDF records of the selected section or file, or the text of an ACE table/block."""
        ace = node is not None and isinstance(node.root_node(), AceFileNode)
        owner: Node | None
        if ace:
            owner = text_owner(node)
        else:
            owner = node.section_node() if node is not None else None
            if owner is None and isinstance(node, FileNode):
                owner = node
        self.tabs.setTabText(self.tabs.indexOf(self.text_tab), "ACE text" if ace else "ENDF text")
        if owner is not None and owner is self._shown_text_owner:
            return
        self._shown_text_owner = owner
        if owner is None:
            self.endf_text.setPlainText(
                "Select a table or one of its blocks to see its ACE text." if ace
                else "Select a file or section to see its ENDF records.")
        elif ace:
            self.endf_text.setPlainText(ace_text(owner))
        elif isinstance(owner, FileNode):
            self.endf_text.setPlainText(owner.file.content)
        else:
            assert isinstance(owner, SectionNode)
            self.endf_text.setPlainText(owner.section.content)

    # covariances ---------------------------------------------------------------

    @staticmethod
    def _has_covariance(node: Node | None) -> bool:
        if isinstance(node, MatrixNode):  # GENDF/ERRORR group matrix, e.g. covariance(mt)
            root, section = node.root_node(), node.section_node()
            return (isinstance(root, TapeNode) and root.gendf and section is not None
                    and section.section.MF in GROUP_COVARIANCE_FILES)
        if not isinstance(node, (SectionNode, ObjectNode, SequenceNode)):
            return False
        section = node.section_node()
        return section is not None and section.section.MF in COVARIANCE_FILES

    def _group_structure(self, node: Node) -> tuple[MaterialNode | None, np.ndarray | None]:
        """GENDF material of ``node`` and its neutron group boundaries (MF1 MT451)."""
        material = node
        while material is not None and not isinstance(material, MaterialNode):
            material = material.parent
        root = material.root_node() if material is not None else None
        if material is None or not isinstance(root, TapeNode) or not root.gendf:
            return None, None
        key = id(material)
        if key not in self._group_structures:
            structure = None
            if material.material.has_MF_MT(1, 451):
                try:
                    header, _ = call_endftk(material.material.MF(1).MT(451).parse)
                    structure = np.asarray(header.neutron_structure.to_list(), dtype=float)
                except (EndftkError, AttributeError):
                    structure = None
            self._group_structures[key] = structure
        return material, self._group_structures[key]

    def show_covariance(self, node: Node, switch_tab: bool = True) -> None:
        section = node.section_node()
        assert section is not None
        title = f"MT{section.section.MT}"
        script = Script()
        material, group_edges = self._group_structure(node)
        edges_code = None
        if material is not None and group_edges is not None:
            header = script.bind(script.reach(material) + ".MF(1).MT(451).parse()", "mf1_mt451")
            edges_code = f"np.array({header}.neutron_structure.to_list())"
        entries: list[CovarianceEntry] = []
        if isinstance(node, MatrixNode):  # a GENDF group matrix, e.g. covariance(18)
            expression = script.reach(node)
            quantity = group_quantity(section.parsed)
            entries.append(CovarianceEntry(
                f"{title} {node.relative_path()}",
                lambda: group_matrix(node.values, group_edges, quantity, expression, edges_code),
                node))
        roots: list[tuple[str, Any, str]] = []
        if isinstance(node, SectionNode):
            parsed = node.parsed
            if parsed is None:
                try:
                    parsed, _ = call_endftk(node.section.parse)
                except EndftkError as error:
                    self.statusBar().showMessage(f"Could not parse {section.context}: {error}")
                    return
            roots.append((title, parsed, script.section(node)))
        elif isinstance(node, ObjectNode):
            roots.append((title, node.value, script.reach(node)))
        elif isinstance(node, SequenceNode):
            expression = script.reach(node)
            if not node.sequence.subscriptable:
                expression += ".to_list()"
            roots += [(f"{title} #{index}", item, f"{expression}[{index}]")
                      for index, item in enumerate(node.sequence.items)]
        for root_title, root, expression in roots:
            entries += covariance_entries(root, root_title, expression, group_edges=group_edges,
                                          group_edges_code=edges_code)
        self.covariance.show_entries(entries, script)
        if not entries:
            self.statusBar().showMessage(f"No covariance matrices found in {node.label}")
        if switch_tab:
            self.tabs.setCurrentWidget(self.covariance)

    # Python code ---------------------------------------------------------------

    def _tab_code(self) -> tuple[str, str | None]:
        """Title and generated code for the current tab (None: nothing to show)."""
        widget = self.tabs.currentWidget()
        node = self._node
        if widget is self.plot:
            return "Python code: plot", self.plot.code()
        if widget is self.covariance:
            return "Python code: covariance", self.covariance.code()
        if node is None:
            return "Python code", None
        if widget is self.values_tab:
            return f"Python code: values of {node.label}", values_code(node)
        if widget is self.text_tab:
            owner = self._shown_text_owner
            return ("Python code: text", text_code(owner) if owner is not None else None)
        return f"Python code: {node.label}", access_code(node)

    def show_tab_code(self) -> None:
        title, code = self._tab_code()
        if code is None:
            self.statusBar().showMessage("Nothing to generate code for in this tab")
            return
        show_code(self, title, code)

    # actions -------------------------------------------------------------------

    def plot_as_x(self, node: ArrayNode) -> None:
        self.plot.set_x(node)
        self.tabs.setCurrentWidget(self.plot)

    def plot_as_y(self, node: ArrayNode) -> None:
        self.plot.set_y(node)
        self.tabs.setCurrentWidget(self.plot)

    def add_to_plot(self, node: ArrayNode) -> None:
        self.plot.add_y(node)
        self.tabs.setCurrentWidget(self.plot)

    def _double_clicked(self, index: QModelIndex) -> None:
        node = self.model.node(index)
        if isinstance(node, ArrayNode):
            self.plot_as_y(node)

    def _call_method(self, node: MethodNode, arguments: tuple) -> None:
        index = self.tree.currentIndex()
        if self.model.node(index) is not node:
            return
        result = self.model.call_method(index, arguments)
        self.tree.expand(index)
        self.tree.setCurrentIndex(result)

    def _context_menu(self, position) -> None:
        index = self.tree.indexAt(position)
        node = self.model.node(index)
        if node is None:
            return
        menu = QMenu(self)
        if isinstance(node, ArrayNode):
            menu.addAction("Plot as X", lambda: self.plot_as_x(node))
            menu.addAction("Plot as Y", lambda: self.plot_as_y(node))
            menu.addAction("Add to plot", lambda: self.add_to_plot(node))
            menu.addSeparator()
        if self._has_covariance(node):
            menu.addAction("Plot covariance", lambda: self.show_covariance(node))
            menu.addSeparator()
        menu.addAction("Copy Python access",
                       lambda: QGuiApplication.clipboard().setText(access_code(node)))
        menu.addAction("Show Python access…",
                       lambda: show_code(self, f"Python code: {node.label}", access_code(node)))
        menu.exec(self.tree.viewport().mapToGlobal(position))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="*", type=Path, help="ENDF, PENDF, GENDF or ACE files")
    kinds = parser.add_mutually_exclusive_group()
    kinds.add_argument("--gendf", action="store_const", const="gendf", dest="kind",
                       help="open the files as GENDF regardless of their suffix")
    kinds.add_argument("--ace", action="store_const", const="ace", dest="kind",
                       help="open the files as ACE files")
    arguments = parser.parse_args()

    application = QApplication(sys.argv[:1])
    window = MainWindow()
    for path in arguments.files:
        window.open_file(path, arguments.kind)
    window.show()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
