"""Python code that reproduces what ENDFview shows.

The generated scripts use only ENDFtk or ACEtk, numpy and matplotlib (plus the
source of the covariance_math and ace functions they need), so they run outside
ENDFview.

ENDFtk objects taken from a parsed section do not keep the section alive, so a
chained expression such as ``tape.MAT(9437).MF(33).MT(18).parse().reactions[0]``
refers to freed memory once the statement ends. Generated code therefore binds
every parsed section to a variable before reaching into it.
"""

from __future__ import annotations

import inspect
import keyword
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

import numpy as np

from ace import AceFileNode, AceTableNode, ace_header_text, xss_text
from introspection import (
    ArrayNode, FileNode, MatrixNode, MethodNode, Node, RootNode, SectionNode, SequenceNode,
    describe_values, normalize,
)

DEFAULT_ARGUMENTS = {"int": "0", "float": "0.0", "bool": "False", "str": "''"}
LIBRARY_IMPORTS = ("import ENDFtk", "import ACEtk")


class Script:
    """A script under construction: imports, helper functions, setup and body."""

    def __init__(self) -> None:
        self._imports: list[str] = []
        self._helpers: list[str] = []
        self._setup: list[str] = []
        self._body: list[str] = []
        self._bound: dict[str, str] = {}
        self._names: set[str] = set()

    def copy(self) -> Script:
        duplicate = Script()
        duplicate._imports = list(self._imports)
        duplicate._helpers = list(self._helpers)
        duplicate._setup = list(self._setup)
        duplicate._body = list(self._body)
        duplicate._bound = dict(self._bound)
        duplicate._names = set(self._names)
        return duplicate

    def require(self, line: str) -> None:
        if line not in self._imports:
            self._imports.append(line)

    def name(self, preferred: str) -> str:
        """A new variable name based on ``preferred``."""
        base = re.sub(r"\W+", "_", preferred).strip("_") or "value"
        if base[0].isdigit() or keyword.iskeyword(base):
            base = f"value_{base}"
        candidate, number = base, 2
        while candidate in self._names:
            candidate, number = f"{base}_{number}", number + 1
        self._names.add(candidate)
        return candidate

    def bind(self, expression: str, preferred: str) -> str:
        """A variable holding ``expression``, defined once in the setup."""
        if expression not in self._bound:
            variable = self.name(preferred)
            self._setup.append(f"{variable} = {expression}")
            self._bound[expression] = variable
        return self._bound[expression]

    def root(self, root: RootNode) -> str:
        """Variable holding the opened file (``tape``, ``table``)."""
        self.require(f"import {root.opener.split('.')[0]}")
        return self.bind(root.opener, root.variable)

    def _from_root(self, node: Node) -> str:
        root = node.root_node()
        return self.root(root) + node.expression()[len(root.expression()):]

    def section(self, section: SectionNode) -> str:
        """Variable holding the parsed section."""
        return self.bind(self._from_root(section) + ".parse()",
                         f"mf{section.section.MF}_mt{section.section.MT}")

    def reach(self, node: Node) -> str:
        """Expression for ``node``, through variables for its parsed section and for any
        method result it is taken from."""
        expression = node.expression()
        result = node.parent
        while result is not None and not isinstance(result.parent, MethodNode):
            result = result.parent
        if result is not None and expression.startswith(result.expression()):
            assert isinstance(result.parent, MethodNode)  # what is taken from it
            variable = self.bind(self.reach(result), result.parent.name)
            return variable + expression[len(result.expression()):]
        section = node.section_node()
        if section is not None and node is not section:
            prefix = section.expression() + ".parse()"
            if expression.startswith(prefix):
                return self.section(section) + expression[len(prefix):]
        return self._from_root(node)

    def helper(self, function: Callable[..., Any]) -> None:
        source = inspect.getsource(function).rstrip()
        if source not in self._helpers:
            self._helpers.append(source)

    def add(self, *lines: str) -> None:
        self._body.extend(lines)

    def text(self) -> str:
        # the ENDFtk/ACEtk import first, then the others in the order they were required
        imports = sorted(self._imports, key=lambda line: line not in LIBRARY_IMPORTS)
        blocks = ["\n".join(imports), *self._helpers]
        code = "\n\n\n".join(blocks)
        tail = [part for part in ("\n".join(self._setup), "\n".join(self._body)) if part]
        separator = "\n\n\n" if self._helpers else "\n\n"
        return code + separator + "\n\n".join(tail) + "\n" if tail else code + "\n"


# --- Details: reaching one item -----------------------------------------------------


def access_code(node: Node) -> str:
    """Code that reaches ``node``; parsed sections are bound to a variable."""
    script = Script()
    if isinstance(node, RootNode):
        script.root(node)
    elif isinstance(node, SectionNode):
        script.section(node)
    elif isinstance(node, MethodNode):
        owner = script.reach(node)
        previous: tuple[Any, ...] = ()
        for position, parameter in enumerate(node.parameters):
            values = node.argument_values(position, previous)
            if values:
                previous += (values[0],)
                script.add(f"{parameter.name} = {values[0]!r}  # {parameter.type}: "
                           f"{describe_values(values)}")
            else:
                note = " (no valid value in this item)" if values is not None else ""
                script.add(f"{parameter.name} = "
                           f"{DEFAULT_ARGUMENTS.get(parameter.type, 'None')}  # {parameter.type}"
                           + note)
        arguments = ", ".join(parameter.name for parameter in node.parameters)
        script.add(f"value = {owner}.{node.name}({arguments})")
    else:
        script.add(f"value = {script.reach(node)}")
    return script.text()


# --- Values tab -----------------------------------------------------------------------


def values_code(node: Node) -> str | None:
    """Code that extracts the arrays shown in the Values tab."""
    script = Script()
    script.require("import numpy as np")
    if isinstance(node, ArrayNode):
        names = []
        for array in (node, *node.siblings()):
            variable = script.name(array.short_name)
            script.add(f"{variable} = np.array({script.reach(array)}[:])")
            names.append(variable)
        if len(names) == 1:
            script.add(f"print({names[0]})")
        else:
            script.add(f"table = np.column_stack([{', '.join(names)}])",
                       f'np.savetxt("values.txt", table, header="{" ".join(names)}")')
        return script.text()
    if isinstance(node, MatrixNode):
        variable = script.name(node.names[-1] if node.names else "matrix")
        script.add(f"{variable} = np.array([row[:] for row in {script.reach(node)}], dtype=float)",
                   f'np.savetxt("values.txt", {variable})')
        return script.text()
    if isinstance(node, SequenceNode) and node.sequence.items and all(
            isinstance(normalize(item), np.ndarray) for item in node.sequence.items):
        variable = script.name(node.names[-1] if node.names else "arrays")
        script.add(f"{variable} = [np.array(item[:]) for item in {script.reach(node)}]",
                   f"for index, values in enumerate({variable}):",
                   "    print(index, values)")
        return script.text()
    return None


# --- Text tab -------------------------------------------------------------------------


def text_code(owner: Node) -> str:
    """Code printing the ENDF records of a file or section, or the text of an ACE table
    or block (see ace.text_owner)."""
    script = Script()
    if isinstance(owner, (FileNode, SectionNode)):
        script.add(f"print({script.reach(owner)}.content)")
    elif isinstance(owner, (AceFileNode, AceTableNode)):
        script.helper(ace_header_text)
        script.add(f"print(ace_header_text({script.reach(owner)}))")
    else:
        script.helper(xss_text)
        script.add(f"print(xss_text({script.reach(owner)}.xss_array))")
    return script.text()


# --- Plot tab -------------------------------------------------------------------------


PLOT_FORMATS = {"Lines": "-", "Markers": "o", "Lines + markers": "-o"}


def _plot_call(style: str, x: str, y: str, label: str | None) -> str:
    legend = f", label={label!r}" if label is not None else ""
    if style == "Steps (histogram)":
        return f'axes.step({x}, {y}, where="post"{legend})'
    return f'axes.plot({x}, {y}, "{PLOT_FORMATS[style]}", markersize=3{legend})'


class Conversion(NamedTuple):
    """values * factor + offset, e.g. ACE energies from MeV to eV; ``note`` says which."""

    factor: float = 1.0
    offset: float = 0.0
    note: str = ""


NO_CONVERSION = Conversion()


@dataclass
class PlotSeries:
    """One series of the Plot tab; a series without x is drawn against the index of y."""

    x: ArrayNode | None
    y: ArrayNode
    label: str
    x_conversion: Conversion = NO_CONVERSION
    y_conversion: Conversion = NO_CONVERSION


def _array_code(script: Script, node: ArrayNode, conversion: Conversion) -> str:
    code = f"np.array({script.reach(node)}[:], dtype=float)"
    if conversion.factor != 1.0:
        code = f"{conversion.factor:g} * {code}"
    if conversion.offset:
        code += f" + {conversion.offset!r}"
    return code + (f"  # {conversion.note}" if conversion.note else "")


def plot_code(series: list[PlotSeries], x_scale: str, y_scale: str, style: str,
              x_label: str, y_label: str) -> str:
    """Code extracting every series and drawing them on one plot."""
    script = Script()
    script.require("import matplotlib.pyplot as plt")
    script.require("import numpy as np")
    calls: list[str] = []
    for line in series:
        y_name, x_name = script.name("y"), script.name("x")
        script.add(f"{y_name} = {_array_code(script, line.y, line.y_conversion)}")
        if line.x is None:
            script.add(f"{x_name} = np.arange({y_name}.size, dtype=float)")
        else:
            script.add(f"{x_name} = {_array_code(script, line.x, line.x_conversion)}")
        calls.append(_plot_call(style, x_name, y_name, line.label if len(series) > 1 else None))
    script.add("")
    script.add('figure, axes = plt.subplots(layout="constrained")', *calls)
    script.add(f'axes.set_xscale("{x_scale}")',
               f'axes.set_yscale("{y_scale}")',
               f"axes.set_xlabel({x_label!r})",
               f"axes.set_ylabel({y_label!r})",
               'axes.grid(True, which="both", alpha=0.3)')
    if len(series) > 1:
        script.add("axes.legend()")
    script.add("plt.show()")
    return script.text()


# --- Covariance tab ---------------------------------------------------------------


def _shift_zero_edge(script: Script, variable: str) -> None:
    script.add(f"if {variable}[0] <= 0.0:  # a log axis cannot show 0",
               f"    {variable} = {variable}.copy()",
               f"    {variable}[0] = {variable}[1] / 10.0")


def covariance_code(base: Script, matrix: Any, title: str, view: str, scale: str) -> str:
    """Code that rebuilds ``matrix`` (a covariance.CovarianceMatrix) and plots it."""
    from covariance_math import correlation, standard_deviation

    script = base.copy()
    script.require("import matplotlib.pyplot as plt")
    script.require("import numpy as np")
    for function in matrix.helpers:
        script.helper(function)
    script.add(*matrix.code)
    script.add("")
    edges = matrix.row_edges is not None and matrix.column_edges is not None
    log = scale == "log" and edges

    if view == "Standard deviation":
        script.helper(standard_deviation)
        script.add("deviation = standard_deviation(values)")
        label = "standard deviation"
        if matrix.relative:
            script.add("deviation = 100.0 * deviation")
            label = "relative standard deviation (%)"
        if log:
            _shift_zero_edge(script, "row_edges")
        script.add('figure, axes = plt.subplots(layout="constrained")')
        if edges:
            script.add("axes.stairs(deviation, row_edges)", f'axes.set_xscale("{scale}")')
        else:
            script.add("axes.stairs(deviation, np.arange(deviation.size + 1) - 0.5)")
        script.add(f"axes.set_xlabel({matrix.axis_label!r})", f"axes.set_ylabel({label!r})",
                   'axes.grid(True, which="both", alpha=0.3)')
    else:
        if view == "Correlation":
            if matrix.is_correlation:
                script.add("shown = values")
            else:
                script.helper(standard_deviation)
                script.helper(correlation)
                script.add("shown = correlation(values)")
            script.require("from matplotlib.colors import Normalize")
            norm, label = "Normalize(-1.0, 1.0)", "correlation"
        else:
            script.add("shown = values")
            script.require("from matplotlib.colors import CenteredNorm")
            norm, label = "CenteredNorm()", matrix.quantity
        if log:
            _shift_zero_edge(script, "row_edges")
            _shift_zero_edge(script, "column_edges")
        script.add('figure, axes = plt.subplots(layout="constrained")')
        if edges:
            script.add(f'image = axes.pcolormesh(column_edges, row_edges, shown, cmap="RdBu_r", '
                       f'norm={norm}, shading="flat")',
                       f'axes.set_xscale("{scale}")', f'axes.set_yscale("{scale}")')
        else:
            script.add(f'image = axes.imshow(shown, cmap="RdBu_r", norm={norm}, origin="lower", '
                       'interpolation="nearest", aspect="auto")')
        script.add(f"axes.set_xlabel({matrix.axis_label!r})",
                   f"axes.set_ylabel({matrix.axis_label!r})",
                   f"figure.colorbar(image, ax=axes, label={label!r})")
    script.add(f'axes.set_title({title!r}, fontsize="medium")', "plt.show()")
    return script.text()
