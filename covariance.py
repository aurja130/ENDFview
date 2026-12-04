"""Covariance matrices built from what ENDFtk already exposes.

Covered:

- NI-type sub-subsections (ENDF-6 manual 33.2.2.2) in MF31, MF33, MF34 and
  MF40: LB=0-6 and 8 as single blocks; LB=1-6 summed into one relative matrix
  on the union of their energy grids (the manual's P/S operators make every
  component piecewise constant over its own energy intervals).
- MF35 LB=7 blocks (absolute covariances of outgoing-energy bin probabilities).
- GENDF/ERRORR MF33 and MF34 group matrices.
- MF32 matrices given explicitly: upper-triangular parameter covariances and
  LCOMP=2 compact correlation matrices.

Not covered, because it needs more than ENDFtk provides: NC-type (derived)
sub-subsections, combining absolute (LB=0) with relative components (needs MF3
cross sections), LB=8/9 short-range variances in a summed matrix (they depend
on the user's group structure), and resonance parameter covariances propagated
to cross sections.

Every matrix records the Python code that rebuilds it from ENDFtk objects with
the functions of covariance_math, for ENDFview's code export.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from covariance_math import (
    RELATIVE_LB, bin_index, compact_correlation, correlation, ni_block, parameter_covariance,
    standard_deviation, symmetric_from_upper, to_array, union_sum,
)

LB_MEANING = {
    0: "absolute, uncorrelated between intervals",
    1: "relative, uncorrelated between intervals",
    2: "relative, fully correlated over all intervals",
    3: "relative, correlated between the Ek and El tables",
    4: "relative, correlated over El within each Ek interval",
    5: "relative matrix",
    6: "relative rectangular matrix",
    7: "absolute matrix of bin probabilities",
    8: "absolute short-range variance",
    9: "absolute short-range variance",
}

# what an MF32 upper-triangular covariance_matrix describes, by owning class
PARAMETER_MATRIX_TITLES = {
    "ShortRangeReichMooreBlock": "short-range resonance parameter covariance",
    "ShortRangeBreitWignerBlock": "short-range resonance parameter covariance",
    "CovarianceMatrix": "resonance parameter covariance",
    "UnresolvedCovarianceMatrix": "unresolved average parameter covariance",
}

# resonance parameters per resonance in MF32 LCOMP=1 short-range blocks
SHORT_RANGE_PARAMETERS = {
    "ShortRangeReichMooreBlock": ("ER", "GN", "GG", "GFA", "GFB"),
    "ShortRangeBreitWignerBlock": ("ER", "GN", "GG", "GF"),
}

# covariance_math functions needed by each kind of generated code
NI_HELPERS = (to_array, symmetric_from_upper, bin_index, ni_block)
SUM_HELPERS = (*NI_HELPERS, union_sum)
PARAMETER_HELPERS = (to_array, symmetric_from_upper, parameter_covariance)
COMPACT_HELPERS = (to_array, compact_correlation)

MAXIMUM_SEARCH_DEPTH = 8


class CovarianceUnavailable(Exception):
    """The selected data cannot be shown as a matrix (reason in the message)."""


@dataclass
class CovarianceMatrix:
    values: np.ndarray                    # (rows, columns)
    row_edges: np.ndarray | None          # energy bin boundaries; None: index axes
    column_edges: np.ndarray | None
    quantity: str                         # e.g. "relative covariance"
    axis_label: str = "energy (eV)"
    notes: tuple[str, ...] = ()
    is_correlation: bool = False
    index_label: Callable[[int], str] | None = None
    # code defining values, row_edges and column_edges, and the helpers it calls
    code: tuple[str, ...] = ()
    helpers: tuple[Callable[..., Any], ...] = ()

    @property
    def relative(self) -> bool:
        return self.quantity.startswith("relative")

    @property
    def square_on_one_grid(self) -> bool:
        """Rows and columns describe the same quantity on the same grid."""
        rows, columns = self.values.shape
        if rows != columns:
            return False
        if self.row_edges is None or self.column_edges is None:
            return self.row_edges is None and self.column_edges is None
        return bool(np.array_equal(self.row_edges, self.column_edges))

    def standard_deviation(self) -> np.ndarray:
        if self.is_correlation or not self.square_on_one_grid:
            raise CovarianceUnavailable(
                "A standard deviation needs a covariance of one quantity with itself.")
        return standard_deviation(self.values)

    def correlation(self) -> np.ndarray:
        if self.is_correlation:
            return self.values
        if not self.square_on_one_grid:
            raise CovarianceUnavailable(
                "A correlation needs a covariance of one quantity with itself.")
        return correlation(self.values)


@dataclass
class CovarianceEntry:
    """A matrix that can be shown; built only when selected."""

    title: str
    build: Callable[[], CovarianceMatrix]
    # ENDFtk child objects do not keep their parent alive, so the entry holds
    # the parsed object that owns the components it reads
    keepalive: Any = field(default=None, repr=False)


def _quantity_for(lb: int) -> str:
    return "relative covariance" if lb in RELATIVE_LB else "absolute covariance"


def block_matrix(component: Any, expression: str,
                 axis_label: str = "energy (eV)") -> CovarianceMatrix:
    """A single NI-type (or MF35 LB=7) component on its own energy grid."""
    try:
        values, row_edges, column_edges, lb = ni_block(component)
    except ValueError as reason:
        raise CovarianceUnavailable(str(reason)) from reason
    notes = [f"LB={lb}: {LB_MEANING.get(lb, 'unknown procedure')}"]
    if lb == 8:
        notes.append("LB=8 variances are shown on their own grid; processed group variances "
                     "depend on the group widths (manual 33.2.2.2).")
    code = (f"values, row_edges, column_edges, lb = ni_block({expression})",)
    return CovarianceMatrix(values, row_edges, column_edges, _quantity_for(lb), axis_label,
                            tuple(notes), code=code, helpers=NI_HELPERS)


def assemble(components: list[Any], list_expression: str, axis_label: str = "energy (eV)",
             derived_count: int = 0) -> CovarianceMatrix:
    """Sum NI-type components on the union of their grids.

    Relative components (LB=1-6) are summed. LB=0 components are summed only
    when no relative component is present, since mixing the two needs the
    cross sections. LB=8/9 components are left out.
    """
    relative: list[tuple[int, tuple]] = []
    absolute: list[tuple[int, tuple]] = []
    notes: list[str] = []
    for index, component in enumerate(components):
        lb = int(component.LB)
        if lb in (8, 9):
            notes.append(f"Block {index} (LB={lb}, short-range variance) not included: it "
                         "depends on the group structure.")
            continue
        try:
            block = ni_block(component)
        except ValueError as reason:
            notes.append(f"Block {index} not included: {reason}")
            continue
        (relative if lb in RELATIVE_LB else absolute).append((index, block))
    if relative and absolute:
        notes.append(f"{len(absolute)} absolute (LB=0) block(s) not included: adding them to "
                     "relative components needs the MF3 cross sections.")
    if derived_count:
        notes.append(f"{derived_count} NC-type (derived) sub-subsection(s) not included.")
    chosen = relative or absolute
    if not chosen:
        raise CovarianceUnavailable(" ".join(notes) or "No explicit covariance components.")
    values, rows, columns = union_sum([block for _, block in chosen])
    lbs = ", ".join(str(block[3]) for _, block in chosen)
    notes.insert(0, f"Sum of {len(chosen)} block(s) with LB={lbs} on their union grid.")

    accepted = RELATIVE_LB if relative else (0,)
    indices = tuple(index for index, _ in chosen)
    if indices == tuple(index for index, component in enumerate(components)
                        if int(component.LB) in accepted):
        selection = (f"blocks = [ni_block(component) for component in components\n"
                     f"          if component.LB in {accepted}]")
    else:
        selection = f"blocks = [ni_block(components[index]) for index in {indices}]"
    code = (f"components = {list_expression}", selection,
            "values, row_edges, column_edges = union_sum(blocks)")
    return CovarianceMatrix(values, rows, columns, "relative covariance" if relative
                            else "absolute covariance", axis_label, tuple(notes),
                            code=code, helpers=SUM_HELPERS)


def group_quantity(section: Any) -> str:
    """What the group matrices of a GENDF/ERRORR MF33 or MF34 section hold."""
    if type(section).__module__ == "ENDFtk.MF34":
        return "relative covariance" if section.IRELCO == 1 else "absolute covariance"
    return "covariance (relative or absolute per ERRORR)"


def group_matrix(values: Any, group_edges: np.ndarray | None, quantity: str, expression: str,
                 edges_code: str | None) -> CovarianceMatrix:
    """A GENDF/ERRORR group matrix; energies come from the material's group structure."""
    matrix = np.asarray(values, dtype=float)
    rows, columns = matrix.shape
    use_edges = (group_edges is not None and edges_code is not None
                 and group_edges.size == rows + 1)
    edges = group_edges if use_edges else None
    notes = () if use_edges else (
        "Group boundaries not found in MF1 MT451; axes show group indices.",)
    code = [f"values = np.array({expression}, dtype=float)"]
    if use_edges:
        code.append(f"row_edges = column_edges = {edges_code}")
    else:
        code.append("row_edges = column_edges = None")
    return CovarianceMatrix(matrix, edges, edges if rows == columns else None, quantity,
                            "energy (eV)" if use_edges else "group index", notes,
                            code=tuple(code))


def parameter_matrix(owner: Any, expression: str) -> CovarianceMatrix:
    """MF32 upper-triangular covariance of resonance parameters."""
    try:
        matrix = parameter_covariance(owner)
    except ValueError as reason:
        raise CovarianceUnavailable(str(reason)) from reason
    name = type(owner).__name__
    index_label = None
    parameters = SHORT_RANGE_PARAMETERS.get(name)
    if parameters is not None:
        energies = to_array(owner.ER)
        count = int(owner.MPAR)

        def index_label(index: int) -> str:
            resonance, parameter = divmod(index, count)
            if resonance >= energies.size:
                return f"parameter {index}"
            return f"{parameters[parameter]} of resonance at {energies[resonance]:.6g} eV"

    relative = name == "UnresolvedCovarianceMatrix"
    code = (f"values = parameter_covariance({expression})", "row_edges = column_edges = None")
    return CovarianceMatrix(matrix, None, None,
                            "relative covariance" if relative else "absolute covariance",
                            "parameter index", index_label=index_label, code=code,
                            helpers=PARAMETER_HELPERS)


def compact_matrix(owner: Any, expression: str) -> CovarianceMatrix:
    """MF32 LCOMP=2 correlation matrix."""
    code = (f"values = compact_correlation({expression})", "row_edges = column_edges = None")
    return CovarianceMatrix(compact_correlation(owner), None, None, "correlation",
                            "parameter index",
                            ("Uncertainties are given separately with the parameters.",),
                            is_correlation=True, code=code, helpers=COMPACT_HELPERS)


def _unavailable(reason: str) -> Callable[[], CovarianceMatrix]:
    def build() -> CovarianceMatrix:
        raise CovarianceUnavailable(reason)
    return build


def _partner(block: Any) -> str:
    text = f"MT{block.MT1}"
    if getattr(block, "MAT1", 0):
        text += f" of MAT{block.MAT1}"
    if getattr(block, "XMF1", 0) not in (0, 3, 0.0, 3.0):
        text += f" in MF{block.XMF1:g}"
    return text


def _properties(value: Any) -> list[str]:
    cls = type(value)
    return [name for name in dir(cls)
            if not name.startswith("_") and isinstance(getattr(cls, name, None), property)]


def _is_endftk_object(value: Any) -> bool:
    return type(value).__module__.startswith("ENDFtk") and not inspect.isroutine(value)


def _element(sequence: Any, expression: str, index: int) -> str:
    if hasattr(type(sequence), "__getitem__"):
        return f"{expression}[{index}]"
    return f"{expression}.to_list()[{index}]"


def covariance_entries(value: Any, title: str, expression: str, keepalive: Any = None,
                       group_edges: np.ndarray | None = None, group_edges_code: str | None = None,
                       depth: int = 0) -> list[CovarianceEntry]:
    """All matrices found in ``value`` and below it.

    ``expression`` is Python code that evaluates to ``value``; ``group_edges_code``
    evaluates to ``group_edges``. Both are used in the generated code.
    """
    keepalive = value if keepalive is None else keepalive
    cls = type(value)
    name, module = cls.__name__, cls.__module__
    entries: list[CovarianceEntry] = []

    def add(entry_title: str, build: Callable[[], CovarianceMatrix]) -> None:
        entries.append(CovarianceEntry(entry_title, build, keepalive))

    def add_components(entry_title: str, list_name: str, axis: str, derived: int = 0) -> None:
        components = getattr(value, list_name).to_list()
        list_expression = f"{expression}.{list_name}.to_list()"
        add(entry_title, lambda: assemble(components, list_expression, axis, derived))
        if len(components) > 1:
            for index, component in enumerate(components):
                add(f"{entry_title} · block {index} (LB={component.LB})",
                    lambda component=component, index=index: block_matrix(
                        component, f"{expression}.{list_name}[{index}]", axis))

    def search(child_value: Any, child_title: str, child_expression: str) -> None:
        nonlocal entries
        entries += covariance_entries(child_value, child_title, child_expression, keepalive,
                                      group_edges, group_edges_code, depth + 1)

    if name in ("SquareMatrix", "RectangularMatrix", "CovariancePairs"):
        if module == "ENDFtk.MF35":
            add(f"{title} E={value.E1:g}…{value.E2:g} eV",
                lambda: block_matrix(value, expression, "outgoing energy (eV)"))
        else:
            add(f"{title} (LB={value.LB})", lambda: block_matrix(value, expression))
    elif name == "ReactionBlock" and hasattr(cls, "explicit_covariances"):  # MF31/33/40
        entry_title = f"{title} × {_partner(value)}"
        if value.NI:
            add_components(entry_title, "explicit_covariances", "energy (eV)", int(value.NK))
        else:
            add(entry_title, _unavailable(
                "Only NC-type (derived) sub-subsections: this covariance is defined from "
                "other reactions and is not reconstructed here."))
    elif name == "ReactionBlock" and module == "ENDFtk.MF34":
        blocks = value.legendre_blocks
        for index, block in enumerate(blocks.to_list()):
            search(block, f"{title} × MT{value.MT1}",
                   _element(blocks, f"{expression}.legendre_blocks", index))
    elif name == "LegendreBlock":
        add_components(f"{title} L={value.L} × L1={value.L1}", "data", "incident energy (eV)")
    elif name == "GSection" and module == "ENDFtk.MF33":
        quantity = group_quantity(value)
        for mt1 in value.secondary_reactions.to_list():
            add(f"MT{value.MT} × MT{mt1}",
                lambda mt1=mt1: group_matrix(value.covariance(mt1), group_edges, quantity,
                                             f"{expression}.covariance({mt1})", group_edges_code))
    elif name == "GSection" and module == "ENDFtk.MF34":
        quantity = group_quantity(value)
        add(f"MT{value.MT} L={value.L} × L1={value.L1}",
            lambda: group_matrix(value.angular_covariance, group_edges, quantity,
                                 f"{expression}.angular_covariance", group_edges_code))
    elif name == "CompactCorrelationMatrix":
        add(f"{title} correlation matrix", lambda: compact_matrix(value, expression))
    elif "covariance_matrix" in _properties(value) and hasattr(value.covariance_matrix, "to_list"):
        add(f"{title} {PARAMETER_MATRIX_TITLES.get(name, name)}",
            lambda: parameter_matrix(value, expression))
    elif depth < MAXIMUM_SEARCH_DEPTH:
        for property_name in _properties(value):
            if property_name == "derived_covariances":
                continue
            try:
                child = getattr(value, property_name)
            except Exception:
                continue
            child_expression = f"{expression}.{property_name}"
            if hasattr(child, "to_list"):
                items = child.to_list()
                if not items or not _is_endftk_object(items[0]):
                    continue
                for index, item in enumerate(items):
                    suffix = f" #{index}" if len(items) > 1 else ""
                    search(item, _child_title(title, item, suffix),
                           _element(child, child_expression, index))
            elif _is_endftk_object(child):
                search(child, _child_title(title, child, ""), child_expression)
    return entries


def _child_title(title: str, child: Any, suffix: str) -> str:
    name = type(child).__name__
    if name == "SquareMatrix" and type(child).__module__ == "ENDFtk.MF35":
        return title  # its own title carries the incident energy range
    if name == "LevelBlock":
        return f"{title} → ZAP {child.IZAP} LFS {child.LFS}"
    if name == "ResonanceRange":
        return f"{title} {child.EL:g}–{child.EH:g} eV"
    if name == "Isotope":
        return f"{title} ZAI {child.ZAI:g}" if suffix else title
    return title + suffix
