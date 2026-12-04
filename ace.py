"""ACE files read with ACEtk (Qt-free).

An ACE file holds one or more ACE tables. The class of a table follows from
the last letter of its ZAID (``92235.10c``, ``h-h2o.40t``); ENDFview reads it
with the matching ACEtk class and shows it with the same node tree as ENDF
files: the properties of the table and its blocks are discovered at run time.

ACEtk is optional: without it ACE files cannot be opened, everything else works.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np

from introspection import (
    ArrayNode, EndftkError, Node, ObjectNode, RootNode, SequenceNode, call_endftk,
    object_children,
)

try:
    import ACEtk
except ImportError:  # ACE files cannot be opened, ENDF files still can
    ACEtk = None

# ACEtk class for the last letter of a ZAID (ACE format manual, section 1.2; ACEtk's
# verifyType checks); other classes (multigroup m and g, discrete d) are read as a
# generic ACEtk.Table with only the header and the NXS, JXS and XSS arrays
TABLE_CLASSES = {
    "c": "ContinuousEnergyTable",  # neutrons
    "h": "ContinuousEnergyTable",  # protons
    "o": "ContinuousEnergyTable",  # deuterons
    "r": "ContinuousEnergyTable",  # tritons
    "s": "ContinuousEnergyTable",  # helions
    "a": "ContinuousEnergyTable",  # alphas
    "t": "ThermalScatteringTable",
    "y": "DosimetryTable",
    "p": "PhotoatomicTable",
    "u": "PhotonuclearTable",
    "e": "ElectronTable",
}
GENERIC_TABLE = "Table"

# first line of a table: the legacy header starts with the ZAID and the atomic weight
# ratio; the 2.0.x header starts with the version, then the ZAID
_LEGACY_HEADER = re.compile(r"^\s*([\w+\-]+\.\d+[a-z]{1,2})\s+[\d.]+\s+[\d.Ee+\-]+")
_VERSION_HEADER = re.compile(r"^\s*2\.0\.\d+\s+([\w+\-]+\.\d+[a-z]{1,2})\s")

# sequences of ACE blocks that run over the reactions of a reaction number block, by
# their path in the table: (reaction number block, whether elastic scattering comes first)
REACTION_SEQUENCES = {
    "cross_section_block.data": ("reaction_number_block", False),
    "angular_distribution_block.data": ("reaction_number_block", True),
    "energy_distribution_block.data": ("reaction_number_block", False),
    "photon_production_cross_section_block.data": ("photon_production_reaction_number_block",
                                                   False),
    "photon_production_angular_distribution_block.data": (
        "photon_production_reaction_number_block", False),
    "photon_production_energy_distribution_block.data": (
        "photon_production_reaction_number_block", False),
}

# the text tab shows at most this many XSS values
TEXT_VALUE_LIMIT = 200_000

# ACE energies are in MeV, ENDF energies in eV
EV_PER_MEV = 1e6
_ENERGY_NAME = re.compile(r"energ", re.IGNORECASE)
# blocks that store ln(E) instead of E (the photoatomic ESZG block)
LOGARITHMIC_ENERGIES = frozenset({"ACEtk.photoatomic.PrincipalCrossSectionBlock"})


def ace_identifier(path: Path) -> str | None:
    """The ZAID on the first line of ``path`` if it looks like an ACE file."""
    try:
        with path.open(errors="replace") as file:
            first = file.readline(200)
    except OSError:
        return None
    match = _VERSION_HEADER.match(first) or _LEGACY_HEADER.match(first)
    return match.group(1) if match else None


def table_class_name(zaid: str) -> str:
    return TABLE_CLASSES.get(zaid[-1], GENERIC_TABLE)


def ace_header_text(table):
    """The header and the IZAW, NXS and JXS arrays of an ACE table, laid out as in the file."""
    data = table.data
    lines = table.header.to_string().rstrip("\n").splitlines()
    pairs = list(zip(data.iz_array, data.aw_array))
    for start in range(0, len(pairs), 4):
        lines.append("".join(f"{iz:7d}{aw:11.7f}" for iz, aw in pairs[start:start + 4]))
    for array in (data.nxs_array, data.jxs_array):
        values = list(array)
        for start in range(0, len(values), 8):
            lines.append("".join(f"{value:9d}" for value in values[start:start + 8]))
    return "\n".join(lines)


def xss_text(values, limit=None):
    """XSS values in the ACE layout, four per line; at most ``limit`` values."""
    values = list(values[:limit] if limit is not None else values)
    return "\n".join("".join(f"{value:20.11E}" for value in values[start:start + 4])
                     for start in range(0, len(values), 4))


def _table_summary(table: Any) -> str:
    header = table.header
    title = getattr(header, "title", "") or ""
    return f"{table.header.zaid}  {title.strip()}".strip()


class AceTableNode(ObjectNode):
    """One table of an ACE file holding several."""

    def __init__(self, parent: Node, index: int, table: Any) -> None:
        super().__init__(parent, f"[{index}]  {table.header.zaid}", f"[{index}]", table)
        self.table = table

    @property
    def summary(self) -> str:
        return _table_summary(self.table)

    def own_origin(self) -> str:
        return str(self.table.header.zaid)


class AceFileNode(RootNode):
    """An ACE file. With one table its children are the fields of the table."""

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        if ACEtk is None:
            raise EndftkError("ACEtk is not installed: ACE files cannot be opened. Build it "
                              "from https://github.com/njoy/ACEtk and put it on the Python path.")
        zaid = ace_identifier(path)
        if zaid is None:
            raise EndftkError("The first line is not an ACE table header.")
        self.class_name = table_class_name(zaid)
        cls = getattr(ACEtk, self.class_name)
        location = repr(str(path.resolve()))
        if self.class_name == GENERIC_TABLE:  # ACEtk.Table cannot read concatenated files
            table, self.messages = call_endftk(cls.from_file, str(path))
            self.tables = [table]
        else:
            try:
                self.tables, self.messages = call_endftk(cls.from_concatenated_file, str(path))
            except EndftkError:  # e.g. blank lines after the table, which from_file accepts
                table, self.messages = call_endftk(cls.from_file, str(path))
                self.tables = [table]
        if len(self.tables) == 1:
            self.table: Any = self.tables[0]
            self.variable = "table"
            self.opener = f"ACEtk.{self.class_name}.from_file({location})"
        else:
            self.table = None
            self.variable = "tables"
            self.opener = f"ACEtk.{self.class_name}.from_concatenated_file({location})"

    @property
    def summary(self) -> str:
        if self.table is not None:
            return _table_summary(self.table)
        return f"{len(self.tables)} tables"

    @property
    def type_name(self) -> str:
        return f"ACE {self.class_name}" if self.class_name != GENERIC_TABLE else "ACE table"

    def own_origin(self) -> str:
        return str(self.table.header.zaid) if self.table is not None else ""

    def load_children(self) -> list[Node]:
        if self.table is not None:
            return object_children(self, self.table, "")
        return [AceTableNode(self, index, table) for index, table in enumerate(self.tables)]

    def item_names(self, sequence: SequenceNode) -> list[str] | None:
        """MT numbers for the per-reaction sequences of a table (e.g. ``SIG.data``)."""
        entry = REACTION_SEQUENCES.get(sequence.relative_path())
        table = _table_node(sequence)
        if entry is None or table is None:
            return None
        block = getattr(table.table, entry[0], None)
        if block is None:
            return None
        numbers = [f"MT{mt}" for mt in block.MTs.to_list()]
        return (["MT2"] + numbers) if entry[1] else numbers

    def extra_children(self, node: ObjectNode) -> list[Node]:
        """The energies of a reaction cross section given on part of the ESZ grid."""
        cls = type(node.value)
        table = _table_node(node)
        if (table is None or not cls.__module__.startswith("ACEtk")
                or not isinstance(getattr(cls, "energy_index", None), property)
                or not isinstance(getattr(cls, "number_values", None), property)
                or not hasattr(type(table.table), "principal_cross_section_block")):
            return []
        start = int(node.value.energy_index) - 1
        stop = start + int(node.value.number_values)
        energies = np.asarray(table.table.principal_cross_section_block.energies[start:stop],
                              dtype=float)
        return [EnergyGridNode(node, table, start, stop, energies)]


def _table_node(node: Node | None) -> AceFileNode | AceTableNode | None:
    """The table a node belongs to (the root for a file with one table)."""
    while node is not None and not node.own_origin():
        node = node.parent
    return node if isinstance(node, (AceFileNode, AceTableNode)) else None


class EnergyGridNode(ArrayNode):
    """The ESZ energies on which a reaction cross section is given.

    ACE cross sections of a reaction start at ``energy_index`` of the main
    energy grid; ACEtk does not offer these energies, ENDFview adds them next to
    the cross sections so that they are plotted against energy.
    """

    def __init__(self, parent: Node, table: AceFileNode | AceTableNode, start: int, stop: int,
                 energies: np.ndarray) -> None:
        super().__init__(parent, "energies (ESZ grid)", "", energies)
        self.table_node = table
        self.start, self.stop = start, stop
        self.names = ("energies",)
        self.field_doc = (f"principal_cross_section_block.energies[{start}:{stop}]: the ESZ "
                          "energies from energy_index on (added by ENDFview, not an ACEtk "
                          "property)")

    def expression(self) -> str:
        return (f"{self.table_node.expression()}.principal_cross_section_block"
                f".energies[{self.start}:{self.stop}]")


def text_owner(node: Node | None) -> Node | None:
    """The ACE table or block whose text the text tab shows for ``node``, or None."""
    while node is not None:
        if isinstance(node, (AceFileNode, AceTableNode)):
            return node if getattr(node, "table", None) is not None else None
        if isinstance(node, ObjectNode) and isinstance(
                getattr(type(node.value), "xss_array", None), property):
            return node
        node = node.parent
    return None


def ace_text(owner: Node) -> str:
    """Text for the text tab: the table header, or the XSS values of a block."""
    table = getattr(owner, "table", None)
    if isinstance(owner, (AceFileNode, AceTableNode)) and table is not None:
        return (ace_header_text(table) + f"\n\nThe XSS array holds {table.data.nxs_array[0]} "
                "values; select a block to see its part of it.")
    assert isinstance(owner, ObjectNode)
    values = owner.value.xss_array
    text = xss_text(values, TEXT_VALUE_LIMIT)
    if len(values) > TEXT_VALUE_LIMIT:
        text += f"\n… {len(values) - TEXT_VALUE_LIMIT} more values not shown"
    return text


def ace_energy_unit(node: Node) -> str | None:
    """The unit ("MeV" or "ln MeV") of an array of ACE energies; None for anything else."""
    if not isinstance(node, ArrayNode) or not isinstance(node.root_node(), AceFileNode):
        return None
    if not any(_ENERGY_NAME.search(name) for name in node.names or (node.label,)):
        return None
    owner = type(getattr(node.parent, "value", None))
    return "ln MeV" if f"{owner.__module__}.{owner.__name__}" in LOGARITHMIC_ENERGIES else "MeV"


def to_ev(unit: str) -> tuple[float, float]:
    """(factor, offset) turning values in ``unit`` (MeV or ln MeV) into eV (or ln eV)."""
    return (1.0, math.log(EV_PER_MEV)) if unit == "ln MeV" else (EV_PER_MEV, 0.0)
