"""Interactive covariance, correlation and standard-deviation plots."""

from __future__ import annotations

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.colors import CenteredNorm, Normalize
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from codegen import Script, covariance_code
from covariance import CovarianceEntry, CovarianceMatrix, CovarianceUnavailable
from introspection import EndftkError, call_endftk

VIEWS = ("Covariance", "Correlation", "Standard deviation")
SCALES = ("log", "linear")
COLOR_MAP = "RdBu_r"


def _locate(edges: np.ndarray | None, size: int, coordinate: float) -> int:
    """Row/column index under a plot coordinate, or -1."""
    if edges is None:
        index = int(np.floor(coordinate + 0.5))
        return index if 0 <= index < size else -1
    index = int(np.searchsorted(edges, coordinate, side="right")) - 1
    return index if 0 <= index < size else -1


class CovariancePanel(QWidget):
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._entries: list[CovarianceEntry] = []
        self._built: dict[int, CovarianceMatrix | str] = {}
        self._script = Script()

        self.choice = QComboBox()
        self.choice.currentIndexChanged.connect(self.redraw)
        self.view = QComboBox()
        self.view.addItems(VIEWS)
        self.view.currentTextChanged.connect(self.redraw)
        self.scale = QComboBox()
        self.scale.addItems(SCALES)
        self.scale.setToolTip("Scale of energy axes")
        self.scale.currentTextChanged.connect(self.redraw)
        self.notes = QLabel()
        self.notes.setWordWrap(True)

        controls = QGridLayout()
        controls.addWidget(QLabel("Matrix"), 0, 0)
        controls.addWidget(self.choice, 0, 1, 1, 3)
        controls.addWidget(QLabel("Show"), 1, 0)
        controls.addWidget(self.view, 1, 1)
        controls.addWidget(QLabel("energy axes"), 1, 2)
        controls.addWidget(self.scale, 1, 3)
        self.code_button = QPushButton("Python code")
        self.code_button.setToolTip("Python code that builds this matrix and makes this plot")
        controls.addWidget(self.code_button, 1, 4)
        controls.setColumnStretch(1, 1)

        self.figure = Figure(layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        layout = QVBoxLayout(self)
        layout.addLayout(controls)
        layout.addWidget(self.notes)
        layout.addWidget(NavigationToolbar2QT(self.canvas, self))
        layout.addWidget(self.canvas, 1)
        self.show_entries([])

    def show_entries(self, entries: list[CovarianceEntry], script: Script | None = None) -> None:
        """Offer ``entries``; ``script`` binds the variables their code refers to."""
        self._entries = entries
        self._built = {}
        self._script = script if script is not None else Script()
        self.choice.blockSignals(True)
        self.choice.clear()
        self.choice.addItems([entry.title for entry in entries])
        self.choice.blockSignals(False)
        self.redraw()

    def code(self) -> str | None:
        """Script rebuilding and plotting the shown matrix, or None."""
        matrix = self._matrix()
        if isinstance(matrix, str):
            return None
        return covariance_code(self._script, matrix, self.choice.currentText(),
                               self.view.currentText(), self.scale.currentText())

    def _matrix(self) -> CovarianceMatrix | str:
        index = self.choice.currentIndex()
        if index < 0:
            return "Select a covariance section (MF31-35, MF40, GENDF MF33/34) or a part of it."
        if index not in self._built:
            entry = self._entries[index]
            try:
                self._built[index], _ = call_endftk(entry.build)
            except EndftkError as error:
                cause = error.__cause__
                self._built[index] = (str(cause) if isinstance(cause, CovarianceUnavailable)
                                      else str(error))
        return self._built[index]

    # drawing ---------------------------------------------------------------

    def _message(self, text: str) -> None:
        axes = self.figure.add_subplot()
        axes.text(0.5, 0.5, text, ha="center", va="center", wrap=True,
                  transform=axes.transAxes)
        axes.set_axis_off()

    def redraw(self) -> None:
        self.figure.clear()
        self.status_message.emit("")
        matrix = self._matrix()
        if isinstance(matrix, str):
            self.notes.setText("")
            self._message(matrix)
            self.canvas.draw_idle()
            return
        rows, columns = matrix.values.shape
        self.notes.setText("  ".join((f"{matrix.quantity}, {rows} × {columns}.",
                                      *matrix.notes)))
        try:
            if self.view.currentText() == "Standard deviation":
                self._draw_deviation(matrix)
            else:
                self._draw_matrix(matrix, correlation=self.view.currentText() == "Correlation")
        except CovarianceUnavailable as reason:
            self.figure.clear()
            self._message(str(reason))
        self.canvas.draw_idle()

    def _display_edges(self, edges: np.ndarray) -> np.ndarray:
        """Edges to draw; on log axes a first edge at zero is moved below the second."""
        if self.scale.currentText() != "log" or edges[0] > 0:
            return edges
        shown = edges.copy()
        shown[0] = shown[1] / 10.0
        self.status_message.emit(
            f"The first interval starts at {edges[0]:g} eV; drawn from {shown[0]:.3g} eV on "
            "log axes")
        return shown

    def _draw_matrix(self, matrix: CovarianceMatrix, correlation: bool) -> None:
        values = matrix.correlation() if correlation else matrix.values
        if correlation:
            norm: Normalize = Normalize(-1.0, 1.0)
            label = "correlation"
        else:
            if not np.any(values):
                raise CovarianceUnavailable("All matrix elements are zero.")
            norm = CenteredNorm()
            label = matrix.quantity
        axes = self.figure.add_subplot()
        if matrix.row_edges is not None and matrix.column_edges is not None:
            column_edges = self._display_edges(matrix.column_edges)
            row_edges = self._display_edges(matrix.row_edges)
            image = axes.pcolormesh(column_edges, row_edges, values,
                                    cmap=COLOR_MAP, norm=norm, shading="flat", rasterized=True)
            axes.set_xscale(self.scale.currentText())
            axes.set_yscale(self.scale.currentText())
        else:
            image = axes.imshow(values, cmap=COLOR_MAP, norm=norm, origin="lower",
                                interpolation="nearest", aspect="auto")
        axes.set_xlabel(matrix.axis_label)
        axes.set_ylabel(matrix.axis_label)
        axes.set_title(self.choice.currentText(), fontsize="medium")
        self.figure.colorbar(image, ax=axes, label=label)

        def describe(index: int, edges: np.ndarray | None) -> str:
            if edges is not None:
                return f"{edges[index]:.6g}–{edges[index + 1]:.6g} eV"
            if matrix.index_label is not None:
                return matrix.index_label(index)
            return str(index)

        def format_coord(x: float, y: float) -> str:
            row = _locate(matrix.row_edges, values.shape[0], y)
            column = _locate(matrix.column_edges, values.shape[1], x)
            if row < 0 or column < 0:
                return ""
            return (f"row {describe(row, matrix.row_edges)} | "
                    f"column {describe(column, matrix.column_edges)} | "
                    f"{label} {values[row, column]:.6g}")

        axes.format_coord = format_coord

    def _draw_deviation(self, matrix: CovarianceMatrix) -> None:
        deviation = matrix.standard_deviation()
        axes = self.figure.add_subplot()
        if matrix.relative:
            deviation = 100.0 * deviation
            label = "relative standard deviation (%)"
        else:
            label = "standard deviation"
        edges = matrix.row_edges
        if edges is not None:
            axes.stairs(deviation, self._display_edges(edges))
            axes.set_xscale(self.scale.currentText())
        else:
            axes.stairs(deviation, np.arange(deviation.size + 1) - 0.5)
        axes.set_xlabel(matrix.axis_label)
        axes.set_ylabel(label)
        axes.set_title(self.choice.currentText(), fontsize="medium")
        axes.grid(True, which="both", alpha=0.3)
