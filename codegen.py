"""Python code that reproduces what ENDFview shows.

The generated scripts use only ENDFtk, numpy and matplotlib (plus the source of
the covariance_math functions they need), so they run outside ENDFview.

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
from typing import Any

import numpy as np

from introspection import (
    ArrayNode, FileNode, MethodNode, Node, SectionNode, SequenceNode, TapeNode, normalize,
)

DEFAULT_ARGUMENTS = {"int": "0", "float": "0.0", "bool": "False", "str": "''"}


class Script:
    """A script under construction: imports, helper functions, setup and body."""

    def __init__(self) -> None:
        self._imports: list[str] = ["import ENDFtk"]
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

    def tape(self, tape: TapeNode) -> str:
        return self.bind(tape.opener, "tape")

    def section(self, section: SectionNode) -> str:
        """Variable holding the parsed section."""
        expression = self.tape(section.tape_node()) + section.expression()[len("tape"):]
        return self.bind(expression + ".parse()",
                         f"mf{section.section.MF}_mt{section.section.MT}")

    def reach(self, node: Node) -> str:
        """Expression for ``node``, through a variable for its parsed section."""
        expression = node.expression()
        section = node.section_node()
        if section is not None and node is not section:
            prefix = section.expression() + ".parse()"
            if expression.startswith(prefix):
                return self.section(section) + expression[len(prefix):]
        return self.tape(node.tape_node()) + expression[len("tape"):]

    def helper(self, function: Callable[..., Any]) -> None:
        source = inspect.getsource(function).rstrip()
        if source not in self._helpers:
            self._helpers.append(source)

    def add(self, *lines: str) -> None:
        self._body.extend(lines)

    def text(self) -> str:
        blocks = ["\n".join(self._imports), *self._helpers]
        code = "\n\n\n".join(blocks)
        tail = [part for part in ("\n".join(self._setup), "\n".join(self._body)) if part]
        separator = "\n\n\n" if self._helpers else "\n\n"
        return code + separator + "\n\n".join(tail) + "\n" if tail else code + "\n"


# --- Details: reaching one item -----------------------------------------------------


def access_code(node: Node) -> str:
    """Code that reaches ``node``; parsed sections are bound to a variable."""
    script = Script()
    if isinstance(node, TapeNode):
        script.tape(node)
    elif isinstance(node, SectionNode):
        script.section(node)
    elif isinstance(node, MethodNode):
        owner = script.reach(node)
        for parameter in node.parameters:
            choices = node.parameter_choices(parameter.name)
            default = repr(choices[0]) if choices else DEFAULT_ARGUMENTS.get(parameter.type, "None")
            script.add(f"{parameter.name} = {default}  # {parameter.type}")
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
    if isinstance(node, SequenceNode) and node.sequence.items and all(
            isinstance(normalize(item), np.ndarray) for item in node.sequence.items):
        variable = script.name(node.names[-1] if node.names else "arrays")
        script.add(f"{variable} = [np.array(item[:]) for item in {script.reach(node)}]",
                   f"for index, values in enumerate({variable}):",
                   "    print(index, values)")
        return script.text()
    return None


# --- ENDF text tab ----------------------------------------------------------------


def text_code(owner: Node) -> str:
    """Code printing the ENDF records of a file or section."""
    assert isinstance(owner, (FileNode, SectionNode))
    script = Script()
    script.add(f"print({script.reach(owner)}.content)")
    return script.text()


# --- Plot tab -------------------------------------------------------------------------


PLOT_FORMATS = {"Lines": "-", "Markers": "o", "Lines + markers": "-o"}


def plot_code(x: ArrayNode | None, y: ArrayNode, x_scale: str, y_scale: str, style: str,
              x_label: str, y_label: str) -> str:
    script = Script()
    script.require("import matplotlib.pyplot as plt")
    script.require("import numpy as np")
    script.add(f"y = np.array({script.reach(y)}[:], dtype=float)")
    if x is None:
        script.add("x = np.arange(y.size, dtype=float)")
    else:
        script.add(f"x = np.array({script.reach(x)}[:], dtype=float)")
    script.add("")
    script.add('figure, axes = plt.subplots(layout="constrained")')
    if style == "Steps (histogram)":
        script.add('axes.step(x, y, where="post")')
    else:
        script.add(f'axes.plot(x, y, "{PLOT_FORMATS[style]}", markersize=3)')
    script.add(f'axes.set_xscale("{x_scale}")',
               f'axes.set_yscale("{y_scale}")',
               f"axes.set_xlabel({x_label!r})",
               f"axes.set_ylabel({y_label!r})",
               'axes.grid(True, which="both", alpha=0.3)',
               "plt.show()")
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
