"""Window showing generated Python code, with copy and save."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
    QWidget,
)


class CodeDialog(QDialog):
    def __init__(self, parent: QWidget | None, title: str, code: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(820, 620)

        self.text = QPlainTextEdit(code)
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copy = QPushButton("Copy")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.text.toPlainText()))
        save = QPushButton("Save as…")
        save.clicked.connect(self._save)
        buttons.addButton(copy, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(save, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.close)

        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(buttons)

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Python code", "endfview_script.py",
                                              "Python (*.py)")
        if not path:
            return
        try:
            Path(path).write_text(self.text.toPlainText())
        except OSError as error:
            QMessageBox.warning(self, "ENDFview", f"Could not save {path}:\n\n{error}")


def show_code(parent: QWidget, title: str, code: str) -> CodeDialog:
    """Open a non-modal code window."""
    dialog = CodeDialog(parent, title, code)
    dialog.show()
    return dialog
