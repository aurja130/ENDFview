"""Panel describing the node selected in the tree."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from codegen import access_code
from introspection import ArrayNode, ErrorNode, MethodNode, Node, ScalarNode

INDEX_LIMIT = 2**31 - 1


def _monospace_text(maximum_height: int | None = None) -> QPlainTextEdit:
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    if maximum_height is not None:
        text.setMaximumHeight(maximum_height)
    return text


class DetailPanel(QWidget):
    plot_x_requested = Signal(object)
    plot_y_requested = Signal(object)
    call_requested = Signal(object, tuple)
    covariance_requested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._node: Node | None = None
        self._argument_editors: list[tuple[type, QWidget]] = []

        self.title = QLabel()
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        font = self.title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.title.setFont(font)

        self.kind = QLabel()
        self.names = QLabel()
        self.summary = QLabel()
        self.documentation = QLabel()
        for label in (self.kind, self.names, self.summary, self.documentation):
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form = QFormLayout()
        form.addRow("Type", self.kind)
        form.addRow("Python name(s)", self.names)
        form.addRow("Value", self.summary)
        form.addRow("Documentation", self.documentation)

        plot_x = QPushButton("Plot as X")
        plot_y = QPushButton("Plot as Y")
        plot_x.clicked.connect(lambda: self.plot_x_requested.emit(self._node))
        plot_y.clicked.connect(lambda: self.plot_y_requested.emit(self._node))
        self.plot_buttons = QWidget()
        plot_row = QHBoxLayout(self.plot_buttons)
        plot_row.setContentsMargins(0, 0, 0, 0)
        plot_row.addWidget(plot_x)
        plot_row.addWidget(plot_y)
        plot_row.addStretch()

        self.covariance_button = QPushButton("Plot covariance")
        self.covariance_button.setToolTip("Show the covariance matrices in or below this item")
        self.covariance_button.clicked.connect(lambda: self.covariance_requested.emit(self._node))

        self.call_box = QGroupBox("Call method")
        self.call_form = QFormLayout(self.call_box)

        self.text_box = QGroupBox()
        self.text = _monospace_text()
        QVBoxLayout(self.text_box).addWidget(self.text)

        self.snippet = _monospace_text()
        copy = QPushButton("Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.snippet.toPlainText()))
        snippet_box = QGroupBox("Access in Python")
        snippet_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        snippet_layout = QVBoxLayout(snippet_box)
        snippet_layout.addWidget(self.snippet)
        snippet_layout.addWidget(copy, alignment=Qt.AlignmentFlag.AlignRight)

        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        layout.addLayout(form)
        layout.addWidget(self.plot_buttons)
        layout.addWidget(self.covariance_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.call_box)
        layout.addWidget(snippet_box)
        layout.addWidget(self.text_box, 1)
        layout.addStretch()
        self.set_node(None)

    def set_node(self, node: Node | None, has_covariance: bool = False) -> None:
        self._node = node
        self.plot_buttons.setVisible(isinstance(node, ArrayNode))
        self.covariance_button.setVisible(has_covariance)
        self._build_call_form(node if isinstance(node, MethodNode) else None)
        if node is None:
            self.title.setText("Open an ENDF file (File → Open) and select an item")
            for label in (self.kind, self.names, self.summary, self.documentation):
                label.clear()
            self.snippet.clear()
            self.text_box.hide()
            return

        self.title.setText(node.label)
        self.kind.setText(node.type_name)
        self.names.setText(", ".join(node.names) or "—")
        self.summary.setText(node.summary or "—")
        self.documentation.setText(node.tooltip or "—")
        code = access_code(node)
        self.snippet.setPlainText(code)
        lines = min(code.count("\n") + 1, 16)
        self.snippet.setFixedHeight(lines * self.snippet.fontMetrics().lineSpacing() + 16)

        if isinstance(node, ScalarNode) and isinstance(node.value, str) and "\n" in node.value:
            self._show_text("Full value", node.value)
        elif node.messages:
            self._show_text("ENDFtk error" if isinstance(node, ErrorNode) else "ENDFtk messages",
                            node.messages)
        else:
            self.text_box.hide()

    def _show_text(self, title: str, text: str) -> None:
        self.text_box.setTitle(title)
        self.text.setPlainText(text)
        self.text_box.show()

    # method calls ------------------------------------------------------------

    def _build_call_form(self, node: MethodNode | None) -> None:
        while self.call_form.rowCount():
            self.call_form.removeRow(0)  # deletes the old editors and the call button
        self._argument_editors = []
        self.call_box.setVisible(node is not None)
        if node is None:
            return
        self.call_button = QPushButton("Call")
        self.call_button.clicked.connect(self._emit_call)
        if not node.is_callable:
            self.call_form.addRow(QLabel("Arguments of this type cannot be entered here."))
            return
        for parameter in node.parameters:
            editor = self._editor(parameter.python_type, node.parameter_limit(parameter.name),
                                  node.parameter_choices(parameter.name))
            self._argument_editors.append((parameter.python_type, editor))
            self.call_form.addRow(f"{parameter.name} ({parameter.type})", editor)
        self.call_form.addRow(self.call_button)

    @staticmethod
    def _editor(python_type: Any, limit: int | None, choices: list[Any] | None) -> QWidget:
        if choices is not None:
            combo = QComboBox()
            combo.addItems([str(choice) for choice in choices])
            return combo
        if python_type is int:
            spin = QSpinBox()
            spin.setRange(0 if limit else -INDEX_LIMIT, (limit - 1) if limit else INDEX_LIMIT)
            if limit:
                spin.setToolTip(f"0 … {limit - 1}")
            return spin
        if python_type is float:
            double = QDoubleSpinBox()
            double.setDecimals(6)
            double.setRange(-1e300, 1e300)
            return double
        if python_type is bool:
            return QCheckBox()
        return QLineEdit()

    def _emit_call(self) -> None:
        arguments: list[Any] = []
        for python_type, editor in self._argument_editors:
            if isinstance(editor, (QSpinBox, QDoubleSpinBox)):
                arguments.append(python_type(editor.value()))
            elif isinstance(editor, QComboBox):
                arguments.append(python_type(editor.currentText()))
            elif isinstance(editor, QCheckBox):
                arguments.append(editor.isChecked())
            elif isinstance(editor, QLineEdit):
                arguments.append(editor.text())
        self.call_requested.emit(self._node, tuple(arguments))
