"""Sphinx configuration for the ENDFview documentation."""

import sys
from pathlib import Path

# the ENDFview modules, for the API reference
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

project = "ENDFview"
author = "ENDFview contributors"
copyright = "2026, ENDFview contributors"

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
]

source_suffix = {".md": "markdown"}
exclude_patterns = ["_build"]

# stand-ins for heavy or compiled dependencies, so the API reference builds
# without ENDFtk or a GUI stack
autodoc_mock_imports = ["ENDFtk", "PySide6", "matplotlib"]
autodoc_member_order = "bysource"
autodoc_typehints = "description"

myst_heading_anchors = 3

html_theme = "sphinx_rtd_theme"
html_title = "ENDFview"
html_static_path: list[str] = []
