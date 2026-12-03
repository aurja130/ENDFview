"""Interactive x/y plot of two arrays chosen in the tree."""

from __future__ import annotations

import re

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from codegen import plot_code
from introspection import ArrayNode

SCALES = ("linear", "log", "symlog")
STYLES = ("Lines", "Markers", "Lines + markers", "Steps (histogram)")

# sibling arrays preferred as the x axis when a y series is chosen
X_NAME_PATTERN = re.compile(r"energ|^x$|^e$|cosine|^mu$", re.IGNORECASE)


def series_label(node: ArrayNode) -> str:
    section = node.section_node()
    context = f"\n({section.context})" if section is not None else ""
    return node.path_in_section() + context


class PlotPanel(QWidget):
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._x: ArrayNode | None = None
        self._y: ArrayNode | None = None
        self._x_automatic = False

        self.x_label = QLabel()
        self.y_label = QLabel()
        self.x_scale = QComboBox()
        self.y_scale = QComboBox()
        for combo in (self.x_scale, self.y_scale):
            combo.addItems(SCALES)
            combo.currentTextChanged.connect(self.redraw)
        self.style = QComboBox()
        self.style.addItems(STYLES)
        self.style.currentTextChanged.connect(self.redraw)
        self.clear_x_button = QPushButton("Clear X")
        self.clear_x_button.setToolTip("Remove the x array; y is then plotted against its index")
        self.clear_x_button.clicked.connect(self.clear_x)
        self.clear_y_button = QPushButton("Clear Y")
        self.clear_y_button.setToolTip("Remove the y array (and an x array chosen for it "
                                       "automatically)")
        self.clear_y_button.clicked.connect(self.clear_y)
        self.swap_button = QPushButton("Swap x ↔ y")
        self.swap_button.clicked.connect(self.swap)
        self.clear_button = QPushButton("Clear plot")
        self.clear_button.setToolTip("Remove both arrays")
        self.clear_button.clicked.connect(self.clear)
        self.code_button = QPushButton("Python code")
        self.code_button.setToolTip("Python code that extracts these arrays and makes this plot")

        controls = QGridLayout()
        controls.addWidget(QLabel("<b>X</b>"), 0, 0)
        controls.addWidget(self.x_label, 0, 1)
        controls.addWidget(QLabel("scale"), 0, 2)
        controls.addWidget(self.x_scale, 0, 3)
        controls.addWidget(self.clear_x_button, 0, 4)
        controls.addWidget(QLabel("<b>Y</b>"), 1, 0)
        controls.addWidget(self.y_label, 1, 1)
        controls.addWidget(QLabel("scale"), 1, 2)
        controls.addWidget(self.y_scale, 1, 3)
        controls.addWidget(self.clear_y_button, 1, 4)
        buttons = QHBoxLayout()
        buttons.addWidget(self.swap_button)
        buttons.addWidget(self.clear_button)
        buttons.addStretch()
        controls.addLayout(buttons, 2, 1)
        controls.addWidget(QLabel("style"), 2, 2)
        controls.addWidget(self.style, 2, 3)
        controls.addWidget(self.code_button, 2, 4)
        controls.setColumnStretch(1, 1)

        self.figure = Figure(layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.axes = self.figure.add_subplot()

        layout = QVBoxLayout(self)
        layout.addLayout(controls)
        layout.addWidget(NavigationToolbar2QT(self.canvas, self))
        layout.addWidget(self.canvas, 1)
        self.redraw()

    # series selection ------------------------------------------------------

    def set_x(self, node: ArrayNode) -> None:
        self._x = node
        self._x_automatic = False
        self.redraw()

    def set_y(self, node: ArrayNode) -> None:
        """Set y; pick a same-length sibling (preferably an energy grid) as x if needed."""
        self._y = node
        keep_x = (self._x is not None and not self._x_automatic
                  and self._x.values.size == node.values.size)
        if not keep_x:
            siblings = node.siblings()
            preferred = [sibling for sibling in siblings
                         if any(X_NAME_PATTERN.search(name) for name in sibling.names)]
            self._x = preferred[0] if preferred else None
            self._x_automatic = True
        self.redraw()

    def code(self) -> str | None:
        """Script reproducing the current plot, or None when nothing is plotted."""
        if self._y is None or (self._x is not None and self._x.values.size != self._y.values.size):
            return None
        return plot_code(self._x, self._y, self.x_scale.currentText(), self.y_scale.currentText(),
                         self.style.currentText(),
                         series_label(self._x) if self._x is not None else "index",
                         series_label(self._y))

    def clear_x(self) -> None:
        self._x = None
        self._x_automatic = False
        self.redraw()

    def clear_y(self) -> None:
        """Remove y, and x too when it was only chosen automatically for this y."""
        self._y = None
        if self._x_automatic:
            self._x = None
            self._x_automatic = False
        self.redraw()

    def clear(self) -> None:
        self._x = None
        self._y = None
        self._x_automatic = False
        self.redraw()

    def swap(self) -> None:
        if self._x is None or self._y is None:
            return
        self._x, self._y = self._y, self._x
        self._x_automatic = False
        self.redraw()

    # drawing ---------------------------------------------------------------

    def _describe(self, node: ArrayNode | None, automatic: bool = False) -> str:
        if node is None:
            return "none (index)" if self._y is not None else "none"
        text = series_label(node).replace("\n", "  ")
        return f"{text}  [{node.values.size}]" + ("  (auto)" if automatic else "")

    def redraw(self) -> None:
        self.x_label.setText(self._describe(self._x, self._x_automatic))
        self.y_label.setText(self._describe(self._y))
        self.clear_x_button.setEnabled(self._x is not None)
        self.clear_y_button.setEnabled(self._y is not None)
        self.swap_button.setEnabled(self._x is not None and self._y is not None)
        self.clear_button.setEnabled(self._x is not None or self._y is not None)
        axes = self.axes
        axes.clear()
        if self._y is None:
            message = "Select an array in the tree and choose “Plot as Y”"
            if self._x is not None:
                message += f"\n(an array with {self._x.values.size} values, to match x)"
            axes.text(0.5, 0.5, message, ha="center", va="center", transform=axes.transAxes)
            axes.set_axis_off()
            self.canvas.draw_idle()
            return
        axes.set_axis_on()
        y = self._y.values.astype(float)
        x = self._x.values.astype(float) if self._x is not None else np.arange(y.size, dtype=float)
        if x.size != y.size:
            axes.text(0.5, 0.5, f"x has {x.size} values but y has {y.size}",
                      ha="center", va="center", transform=axes.transAxes)
            self.status_message.emit("x and y arrays differ in length")
            self.canvas.draw_idle()
            return

        style = self.style.currentText()
        if style == "Steps (histogram)":
            axes.step(x, y, where="post")
        else:
            axes.plot(x, y, {"Lines": "-", "Markers": "o", "Lines + markers": "-o"}[style],
                      markersize=3)
        axes.set_xscale(self.x_scale.currentText())
        axes.set_yscale(self.y_scale.currentText())
        axes.set_xlabel(series_label(self._x) if self._x is not None else "index")
        axes.set_ylabel(series_label(self._y))
        axes.grid(True, which="both", alpha=0.3)

        hidden = sum(int(np.count_nonzero(values <= 0))
                     for values, scale in ((x, self.x_scale), (y, self.y_scale))
                     if scale.currentText() == "log")
        self.status_message.emit(
            f"{hidden} non-positive value(s) not shown on log axes" if hidden else "")
        self.canvas.draw_idle()
