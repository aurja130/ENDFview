"""Interactive x/y plot of arrays chosen in the tree; several series can be overlaid."""

from __future__ import annotations

import re
from dataclasses import dataclass

import matplotlib
import numpy as np
from matplotlib.colors import to_hex
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget,
)

from ace import ace_energy_unit, to_ev
from codegen import NO_CONVERSION, Conversion, PlotSeries, plot_code
from introspection import ArrayNode

SCALES = ("linear", "log", "symlog")
STYLES = ("Lines", "Markers", "Lines + markers", "Steps (histogram)")

# sibling arrays preferred as the x axis when a y series is chosen
X_NAME_PATTERN = re.compile(r"energ|^x$|^e$|cosine|^mu$", re.IGNORECASE)
ENERGY_NAME_PATTERN = re.compile(r"energ", re.IGNORECASE)


def series_label(node: ArrayNode, unit: str | None = None) -> str:
    """Path of an array in its section or ACE table (and its unit, when known), with that
    origin on a second line."""
    origin = node.origin
    return (node.relative_path() + (f" [{unit}]" if unit else "")
            + (f"\n({origin})" if origin else ""))


def automatic_x(node: ArrayNode) -> ArrayNode | None:
    """A same-length sibling of ``node`` that looks like its x axis (an energy grid)."""
    preferred = [sibling for sibling in node.siblings()
                 if any(X_NAME_PATTERN.search(name) for name in sibling.names)]
    return preferred[0] if preferred else None


@dataclass
class Series:
    y: ArrayNode
    x: ArrayNode | None = None
    x_automatic: bool = False  # x was picked by automatic_x, not by the user

    @property
    def valid(self) -> bool:
        return self.x is None or self.x.values.size == self.y.values.size


class PlotPanel(QWidget):
    status_message = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._series: list[Series] = []
        self._pending_x: ArrayNode | None = None  # x chosen before any y
        self._colors = [to_hex(color)
                        for color in matplotlib.rcParams["axes.prop_cycle"].by_key()["color"]]
        self.series_list = QListWidget()
        self.series_list.setMaximumHeight(120)
        self.series_list.currentRowChanged.connect(lambda _row: self._update_buttons())
        self.x_scale = QComboBox()
        self.y_scale = QComboBox()
        for combo in (self.x_scale, self.y_scale):
            combo.addItems(SCALES)
            combo.currentTextChanged.connect(lambda _text: self.redraw())
        self.style = QComboBox()
        self.style.addItems(STYLES)
        self.style.currentTextChanged.connect(lambda _text: self.redraw())
        self.ace_in_ev = QCheckBox("ACE energies in eV")
        self.ace_in_ev.setToolTip("ACE tables give energies in MeV, ENDF files in eV. When "
                                  "checked, the energies of ACE series are converted to eV "
                                  "(× 10⁶) so they can be compared with ENDF data.")
        self.ace_in_ev.toggled.connect(lambda _checked: self.redraw())
        self.clear_x_button = QPushButton("Clear X")
        self.clear_x_button.setToolTip("Plot the selected series against the index of y")
        self.clear_x_button.clicked.connect(self.clear_x)
        self.swap_button = QPushButton("Swap x ↔ y")
        self.swap_button.setToolTip("Exchange x and y of the selected series")
        self.swap_button.clicked.connect(self.swap)
        self.remove_button = QPushButton("Remove series")
        self.remove_button.setToolTip("Remove the selected series from the plot")
        self.remove_button.clicked.connect(self.remove_series)
        self.clear_button = QPushButton("Clear plot")
        self.clear_button.setToolTip("Remove all series")
        self.clear_button.clicked.connect(self.clear)
        self.code_button = QPushButton("Python code")
        self.code_button.setToolTip("Python code that extracts these arrays and makes this plot")

        buttons = QHBoxLayout()
        for button in (self.clear_x_button, self.swap_button, self.remove_button,
                       self.clear_button):
            buttons.addWidget(button)
        buttons.addStretch()
        options = QHBoxLayout()
        for text, combo in (("x scale", self.x_scale), ("y scale", self.y_scale),
                            ("style", self.style)):
            options.addWidget(QLabel(text))
            options.addWidget(combo)
        options.addWidget(self.ace_in_ev)
        options.addStretch()
        options.addWidget(self.code_button)
        controls = QGridLayout()
        controls.addWidget(QLabel("<b>Series</b>"), 0, 0)
        controls.addWidget(self.series_list, 0, 1)
        controls.addLayout(buttons, 1, 1)
        controls.addLayout(options, 2, 0, 1, 2)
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

    def _current(self) -> Series | None:
        row = self.series_list.currentRow()
        return self._series[row] if 0 <= row < len(self._series) else None

    def _new_series(self, node: ArrayNode) -> Series:
        """A series for y = ``node``, with the pending x if it fits, else an automatic x."""
        pending, self._pending_x = self._pending_x, None
        if pending is not None and pending.values.size == node.values.size:
            return Series(node, pending)
        x = automatic_x(node)
        return Series(node, x, x is not None)

    def set_x(self, node: ArrayNode) -> None:
        """Use ``node`` as x of the selected series (or of the next series added)."""
        current = self._current()
        if current is None:
            self._pending_x = node
        else:
            current.x, current.x_automatic = node, False
        self.redraw()

    def set_y(self, node: ArrayNode) -> None:
        """Replace y of the selected series, or start a plot with ``node`` as y.

        x is kept if the user chose it and it has the same length; otherwise a
        same-length sibling (preferably an energy grid) is used as x.
        """
        current = self._current()
        if current is None:
            self._add(self._new_series(node))
            return
        current.y = node
        if current.x is None or current.x_automatic or current.x.values.size != node.values.size:
            current.x = automatic_x(node)
            current.x_automatic = current.x is not None
        self.redraw()

    def add_y(self, node: ArrayNode) -> None:
        """Overlay ``node`` as a new series."""
        self._add(self._new_series(node))

    def _add(self, series: Series) -> None:
        self._series.append(series)
        self.redraw(select=len(self._series) - 1)

    def clear_x(self) -> None:
        current = self._current()
        if current is not None:
            current.x, current.x_automatic = None, False
        self.redraw()

    def swap(self) -> None:
        current = self._current()
        if current is not None and current.x is not None:
            current.x, current.y = current.y, current.x
            current.x_automatic = False
        self.redraw()

    def remove_series(self) -> None:
        row = self.series_list.currentRow()
        if 0 <= row < len(self._series):
            del self._series[row]
        self.redraw(select=min(row, len(self._series) - 1))

    def clear(self) -> None:
        self._series = []
        self._pending_x = None
        self.redraw()

    def code(self) -> str | None:
        """Script reproducing the current plot, or None when nothing is plotted."""
        shown = [series for series in self._series if series.valid]
        if not shown:
            return None
        return plot_code([PlotSeries(series.x, series.y,
                                     self._label(series.y).replace("\n", " "),
                                     self._conversion(series.x) if series.x is not None
                                     else NO_CONVERSION,
                                     self._conversion(series.y))
                          for series in shown],
                         self.x_scale.currentText(), self.y_scale.currentText(),
                         self.style.currentText(), *self._axis_labels(shown))

    # units -----------------------------------------------------------------

    def _unit(self, node: ArrayNode) -> str | None:
        """Unit of an array of ACE energies as plotted; None for other arrays."""
        unit = ace_energy_unit(node)
        if unit is not None and self.ace_in_ev.isChecked():
            return unit.replace("MeV", "eV")
        return unit

    def _conversion(self, node: ArrayNode) -> Conversion:
        unit = ace_energy_unit(node)
        if unit is None or not self.ace_in_ev.isChecked():
            return NO_CONVERSION
        factor, offset = to_ev(unit)
        return Conversion(factor, offset, f"ACE energies: {unit} → {unit.replace('MeV', 'eV')}")

    def _values(self, node: ArrayNode) -> np.ndarray:
        conversion = self._conversion(node)
        return node.values.astype(float) * conversion.factor + conversion.offset

    def _label(self, node: ArrayNode) -> str:
        return series_label(node, self._unit(node))

    # drawing ---------------------------------------------------------------

    def _path(self, node: ArrayNode | None) -> str:
        if node is None:
            return "index"
        unit = self._unit(node)
        return node.relative_path() + (f" [{unit}]" if unit else "")

    def _axis_label(self, nodes: list[ArrayNode | None]) -> str:
        """Label of an axis shared by several series: the full label if they agree, else
        the paths of the arrays."""
        labels = list(dict.fromkeys(self._label(node) if node else "index" for node in nodes))
        if len(labels) == 1:
            return labels[0]
        return ", ".join(dict.fromkeys(self._path(node) for node in nodes))

    def _axis_labels(self, shown: list[Series]) -> tuple[str, str]:
        return (self._axis_label([series.x for series in shown]),
                self._axis_label([series.y for series in shown]))

    def _color(self, index: int) -> str:
        return self._colors[index % len(self._colors)]

    def _describe(self, series: Series) -> str:
        y = self._label(series.y).replace("\n", "  ")
        if series.x is None:
            return f"{y}  [{series.y.values.size}]   vs   index"
        x = self._label(series.x).replace("\n", "  ")
        text = f"{y}  [{series.y.values.size}]   vs   {x}" + ("  (auto)" if series.x_automatic
                                                             else "")
        if not series.valid:
            text = (f"⚠ {text} — x has {series.x.values.size} values but y has "
                    f"{series.y.values.size}")
        return text

    def _fill_list(self, select: int | None) -> None:
        row = self.series_list.currentRow() if select is None else select
        self.series_list.blockSignals(True)
        self.series_list.clear()
        for index, series in enumerate(self._series):
            pixmap = QPixmap(12, 12)
            pixmap.fill(QColor(self._color(index)))
            item = QListWidgetItem(QIcon(pixmap), self._describe(series))
            item.setToolTip(self._describe(series))
            self.series_list.addItem(item)
        if self._series:
            self.series_list.setCurrentRow(max(0, min(row, len(self._series) - 1)))
        self.series_list.blockSignals(False)
        self._update_buttons()

    def _update_buttons(self) -> None:
        current = self._current()
        self.clear_x_button.setEnabled(current is not None and current.x is not None)
        self.swap_button.setEnabled(current is not None and current.x is not None)
        self.remove_button.setEnabled(current is not None)
        self.clear_button.setEnabled(bool(self._series) or self._pending_x is not None)
        self.ace_in_ev.setEnabled(any(
            ace_energy_unit(node) is not None
            for series in self._series for node in (series.x, series.y) if node is not None))

    @staticmethod
    def _mixes_ace_and_endf_energies(shown: list[Series]) -> bool:
        """Whether some series have ACE energies and others energies from ENDF files."""
        nodes = [node for series in shown for node in (series.x, series.y) if node is not None]
        ace = any(ace_energy_unit(node) is not None for node in nodes)
        other = any(ace_energy_unit(node) is None
                    and any(ENERGY_NAME_PATTERN.search(name) for name in node.names)
                    for node in nodes)
        return ace and other

    def redraw(self, select: int | None = None) -> None:
        self._fill_list(select)
        axes = self.axes
        axes.clear()
        shown = [(index, series) for index, series in enumerate(self._series) if series.valid]
        if not shown:
            if self._series:
                message = "x and y of every series differ in length"
            else:
                message = "Select an array in the tree and choose “Plot as Y”"
                if self._pending_x is not None:
                    message += (f"\n(x is set to an array with {self._pending_x.values.size} "
                                "values)")
            axes.text(0.5, 0.5, message, ha="center", va="center", transform=axes.transAxes)
            axes.set_axis_off()
            self.status_message.emit("")
            self.canvas.draw_idle()
            return
        axes.set_axis_on()
        style = self.style.currentText()
        hidden = 0
        for index, series in shown:
            y = self._values(series.y)
            x = (self._values(series.x) if series.x is not None
                 else np.arange(y.size, dtype=float))
            label = self._label(series.y).replace("\n", " ")
            if style == "Steps (histogram)":
                axes.step(x, y, where="post", color=self._color(index), label=label)
            else:
                axes.plot(x, y, {"Lines": "-", "Markers": "o", "Lines + markers": "-o"}[style],
                          markersize=3, color=self._color(index), label=label)
            hidden += sum(int(np.count_nonzero(values <= 0))
                          for values, scale in ((x, self.x_scale), (y, self.y_scale))
                          if scale.currentText() == "log")
        axes.set_xscale(self.x_scale.currentText())
        axes.set_yscale(self.y_scale.currentText())
        x_label, y_label = self._axis_labels([series for _, series in shown])
        axes.set_xlabel(x_label)
        axes.set_ylabel(y_label)
        axes.grid(True, which="both", alpha=0.3)
        if len(shown) > 1:
            axes.legend(fontsize="small")

        messages = []
        if hidden:
            messages.append(f"{hidden} non-positive value(s) not shown on log axes")
        if len(shown) < len(self._series):
            messages.append(f"{len(self._series) - len(shown)} series not drawn: x and y differ "
                            "in length")
        if not self.ace_in_ev.isChecked() and self._mixes_ace_and_endf_energies(
                [series for _, series in shown]):
            messages.append("ACE energies are in MeV and ENDF energies in eV: check “ACE "
                            "energies in eV” to compare them")
        self.status_message.emit("; ".join(messages))
        self.canvas.draw_idle()
