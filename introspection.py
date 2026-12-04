"""Qt-free reflection over ENDFtk and ACEtk objects.

ENDF files do not describe their own layout: the schema lives in the ENDF-6
manual and ENDFtk encodes it as C++ classes exposed through pybind11. Every
parsed component exposes its data as read-only properties with docstrings, so
the full structure of a tape can be discovered at run time without any
per-MF/MT code. ACEtk exposes ACE tables the same way. This module turns that
into a lazily expanded node tree.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

import ENDFtk
from ace_indices import ACE_INDEX_RANGES, IndexRange
from endf_mf_mt import MF_NUMBERS, MT_NUMBERS

PRIMITIVE_TYPES = (bool, int, float, str)

# methods that serialise, copy, write files or navigate rather than expose data; xss(index)
# reads the raw ACE array that xss_array already shows
EXCLUDED_METHODS = frozenset({"to_string", "to_tree", "to_list", "to_file", "copy", "front",
                              "xss"})

# scalar properties that identify an element of a sequence, in display order
IDENTIFYING_PROPERTIES = (
    "MT", "MT1", "ZAP", "LAW", "LB", "LRU", "LRF", "L", "AJ", "LANG", "LF", "E",
)

CALLABLE_PARAMETER_TYPES = {"int": int, "float": float, "bool": bool, "str": str}

# arguments whose valid values are listed by a property of the same object: the property,
# and the attribute of each listed item holding the value (None: the items themselves)
PARAMETER_CHOICES: dict[str, tuple[str, str | None]] = {
    "mt": ("secondary_reactions", None),     # GENDF/ERRORR MF33 covariance(mt)
    "zap": ("reaction_products", "ZAP"),     # MF6 and MF26 reaction_product(zap)
    "reaction": ("reaction_numbers", None),  # ACE reaction number blocks: index(reaction)
    "type": ("particle_types", None),        # ACE secondary particle types: index(type)
}

# modules whose methods do not check their index arguments (see ace_indices)
UNCHECKED_MODULES = ("ACEtk",)

# a method is evaluated for all its arguments when its node is expanded if there are at
# most this many argument combinations
AUTOMATIC_CALL_LIMIT = 100

_SIGNATURE = re.compile(r"^(?:\d+\.\s+)?(\w+)\((.*)\)\s*->\s*(.+)$")

try:
    _LIBC: ctypes.CDLL | None = ctypes.CDLL(None)
except OSError:
    _LIBC = None


def _flush_all() -> None:
    sys.stdout.flush()
    sys.stderr.flush()
    if _LIBC is not None:
        _LIBC.fflush(None)


class NativeOutput:
    """Text written to stdout/stderr by native code during a capture."""

    text = ""


@contextlib.contextmanager
def capture_native_output() -> Iterator[NativeOutput]:
    """Capture what ENDFtk's C++ logger writes to the process stdout/stderr.

    ENDFtk explains parse problems through its logger; the Python exception
    only carries ``std::exception``.
    """
    output = NativeOutput()
    _flush_all()
    saved = (os.dup(1), os.dup(2))
    with tempfile.TemporaryFile() as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
        try:
            yield output
        finally:
            _flush_all()
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            for descriptor in saved:
                os.close(descriptor)
            sink.seek(0)
            output.text = sink.read().decode(errors="replace").strip()


class EndftkError(Exception):
    """An ENDFtk or ACEtk call failed; the message is what the library logged."""


def call_endftk(function: Callable[..., Any], *args: Any) -> tuple[Any, str]:
    """Call into ENDFtk or ACEtk, returning the result and the log output it produced."""
    failure: Exception | None = None
    result = None
    with capture_native_output() as output:
        try:
            result = function(*args)
        except Exception as error:  # ENDFtk raises bare RuntimeError
            failure = error
    if failure is not None:
        raise EndftkError(output.text or f"{type(failure).__name__}: {failure}") from failure
    return result, output.text


@dataclass
class Sequence:
    """A sequence of non-numeric items (objects or nested arrays)."""

    view: Any
    items: list[Any]

    @property
    def subscriptable(self) -> bool:
        return hasattr(type(self.view), "__getitem__")


def _numeric(items: list[Any]) -> bool:
    return all(isinstance(item, (int, float)) for item in items)


def normalize(value: Any) -> Any:
    """Convert ENDFtk/ACEtk range types to numpy arrays or a Sequence.

    A sequence of at least two numeric sequences of equal length becomes a 2-D
    array (e.g. a GENDF covariance matrix).
    """
    if value is None or isinstance(value, (*PRIMITIVE_TYPES, np.ndarray)):
        return value
    if isinstance(value, (list, tuple)) or hasattr(value, "to_list"):
        items = value.to_list() if hasattr(value, "to_list") else list(value)
        if _numeric(items):
            return np.asarray(items, dtype=float if not items else None)
        if len(items) > 1 and all(isinstance(item, (list, tuple)) or hasattr(item, "to_list")
                                  for item in items):
            rows = [item.to_list() if hasattr(item, "to_list") else list(item) for item in items]
            if len(rows[0]) and len({len(row) for row in rows}) == 1 \
                    and all(_numeric(row) for row in rows):
                return np.asarray(rows, dtype=float)
        return Sequence(value, items)
    return value


def _same(left: Any, right: Any) -> bool:
    if isinstance(left, np.ndarray) or isinstance(right, np.ndarray):
        return (isinstance(left, np.ndarray) and isinstance(right, np.ndarray)
                and left.shape == right.shape and bool(np.array_equal(left, right)))
    if isinstance(left, Sequence) or isinstance(right, Sequence):
        return (isinstance(left, Sequence) and isinstance(right, Sequence)
                and len(left.items) == len(right.items)
                and all(_same(normalize(a), normalize(b))
                        for a, b in zip(left.items, right.items)))
    if left is None or isinstance(left, PRIMITIVE_TYPES):
        return type(left) is type(right) and left == right
    return left is right


def _is_symbol(name: str) -> bool:
    """ENDF symbols (AWR, LAW, MT1) carry no lowercase letters."""
    return not any(character.islower() for character in name)


def _first_paragraph(doc: str | None) -> str:
    return (doc or "").strip().split("\n\n")[0].strip()


def _short_type_name(value: Any) -> str:
    cls = type(value)
    module = cls.__module__.removeprefix("ENDFtk").lstrip(".")
    return f"{module}.{cls.__name__}" if module else cls.__name__


@dataclass
class _Field:
    names: list[str]
    doc: str
    value: Any = None
    error: str | None = None


def _merge_aliases(fields: list[_Field]) -> list[_Field]:
    """Merge an ENDF symbol with its descriptive alias (AWR, atomic_weight_ratio).

    Two names are merged only when they share a docstring, return equal values
    and exactly one of them is an ENDF symbol. Some docstrings are copy-pasted
    between different quantities (e.g. QM and reaction_qvalue), so larger
    groups are left unmerged rather than presented as one quantity.
    """
    by_doc: dict[str, list[_Field]] = {}
    for field in fields:
        by_doc.setdefault(field.doc, []).append(field)
    merged: list[_Field] = []
    for group in by_doc.values():
        clusters: list[list[_Field]] = []
        for field in group:
            for cluster in clusters:
                if field.error is None and cluster[0].error is None \
                        and _same(cluster[0].value, field.value):
                    cluster.append(field)
                    break
            else:
                clusters.append([field])
        for cluster in clusters:
            names = [field.names[0] for field in cluster]
            if len(cluster) == 2 and sum(_is_symbol(name) for name in names) == 1:
                symbol = next(name for name in names if _is_symbol(name))
                alias = next(name for name in names if not _is_symbol(name))
                merged.append(_Field([symbol, alias], cluster[0].doc, cluster[0].value))
            else:
                merged.extend(cluster)
    return merged


class Node:
    """A node in the ENDFview tree; children are loaded on demand."""

    expandable = False

    def __init__(self, parent: Node | None, label: str, access: str) -> None:
        self.parent = parent
        self.label = label
        self.access = access
        self.row = 0
        self.children: list[Node] | None = None if self.expandable else []
        self.names: tuple[str, ...] = ()
        self.field_doc = ""
        self.type_doc = ""
        self.messages = ""

    # display ---------------------------------------------------------------

    @property
    def summary(self) -> str:
        return ""

    @property
    def type_name(self) -> str:
        return ""

    @property
    def tooltip(self) -> str:
        return "\n\n".join(text for text in (self.field_doc, self.type_doc) if text)

    # navigation ------------------------------------------------------------

    def expression(self) -> str:
        """Python expression that reaches this node from the root (``tape``, ``table``)."""
        assert self.parent is not None
        return self.parent.expression() + self.access

    def root_node(self) -> RootNode:
        node: Node = self
        while node.parent is not None:
            node = node.parent
        assert isinstance(node, RootNode)
        return node

    def section_node(self) -> SectionNode | None:
        node: Node | None = self
        while node is not None and not isinstance(node, SectionNode):
            node = node.parent
        return node

    def own_origin(self) -> str:
        """Short description when this node is a section or an ACE table, else ''."""
        return ""

    @property
    def origin(self) -> str:
        """Where the node comes from, e.g. ``MAT9437 MF3 MT18`` or an ACE ZAID."""
        node: Node | None = self
        while node is not None:
            text = node.own_origin()
            if text:
                return text
            node = node.parent
        return ""

    def relative_path(self) -> str:
        """Expression relative to the parsed section or the ACE table holding the node,
        e.g. ``reaction_products[0].LAW``."""
        anchor: Node | None = self.parent
        while anchor is not None and not anchor.own_origin():
            anchor = anchor.parent
        if anchor is None:
            return self.expression()
        prefix = anchor.expression() + (".parse()" if isinstance(anchor, SectionNode) else "")
        return self.expression().removeprefix(prefix).lstrip(".")

    # children ----------------------------------------------------------------

    @property
    def has_children(self) -> bool:
        return self.children is None or len(self.children) > 0

    def load_children(self) -> list[Node]:
        return []

    def set_children(self, children: list[Node]) -> None:
        for row, child in enumerate(children):
            child.row = row
        self.children = children

    def ensure_children(self) -> list[Node]:
        if self.children is None:
            self.set_children(self.load_children())
        assert self.children is not None
        return self.children


class ErrorNode(Node):
    def __init__(self, parent: Node, label: str, access: str, message: str) -> None:
        super().__init__(parent, label, access)
        self.messages = message

    @property
    def summary(self) -> str:
        lines = self.messages.splitlines()
        errors = [line for line in lines if line.startswith("[error]")]
        first = (errors or lines or ["error"])[0]
        return "⚠ " + first.removeprefix("[error]").removeprefix("[info]").strip()

    @property
    def type_name(self) -> str:
        return "error"


class RootNode(Node):
    """A file opened in ENDFview; ``variable`` is its name in generated code."""

    expandable = True
    variable = "tape"

    def __init__(self, path: Path) -> None:
        super().__init__(None, path.name, "")
        self.path = path
        self.opener = ""  # Python expression that opens the file

    def expression(self) -> str:
        return self.variable

    @property
    def tooltip(self) -> str:
        return str(self.path)

    def item_names(self, sequence: SequenceNode) -> list[str] | None:
        """Names for the elements of ``sequence`` (e.g. their MT numbers), if known."""
        return None

    def extra_children(self, node: ObjectNode) -> list[Node]:
        """Nodes the library does not provide but that belong below ``node``."""
        return []


class TapeNode(RootNode):
    def __init__(self, path: Path, gendf: bool) -> None:
        super().__init__(path)
        self.gendf = gendf
        reader = ENDFtk.tree.GTape if gendf else ENDFtk.tree.Tape
        self.tape, self.messages = call_endftk(reader.from_file, str(path))
        self.opener = f"ENDFtk.tree.{reader.__name__}.from_file({str(path.resolve())!r})"

    @property
    def summary(self) -> str:
        return f"{len(self.tape.material_numbers)} material(s)"

    @property
    def type_name(self) -> str:
        return "GENDF tape" if self.gendf else "ENDF tape"

    def load_children(self) -> list[Node]:
        materials = list(self.tape.materials)
        counts = Counter(material.MAT for material in materials)
        children: list[Node] = []
        for index, material in enumerate(materials):
            access = (f".MAT({material.MAT})" if counts[material.MAT] == 1
                      else f".materials.to_list()[{index}]")
            children.append(MaterialNode(self, material, access))
        return children


def _material_name(material: Any) -> str:
    """Material symbol (ZSYMAM) from MF1 MT451, or its ZA for GENDF."""
    if not material.has_MF_MT(1, 451):
        return ""
    try:
        section, _ = call_endftk(material.MF(1).MT(451).parse)
    except EndftkError:
        return ""
    description = getattr(section, "description", "")
    if description:
        return description.splitlines()[0][:11].strip()
    za = getattr(section, "ZA", None)
    return f"ZA {za:g}" if za is not None else ""


class MaterialNode(Node):
    expandable = True

    def __init__(self, parent: Node, material: Any, access: str) -> None:
        name = _material_name(material)
        super().__init__(parent, f"MAT {material.MAT}" + (f"  {name}" if name else ""), access)
        self.material = material

    @property
    def summary(self) -> str:
        return f"{len(self.material.file_numbers)} file(s)"

    @property
    def type_name(self) -> str:
        return "material"

    def load_children(self) -> list[Node]:
        return [FileNode(self, file) for file in self.material.files]


class FileNode(Node):
    expandable = True

    def __init__(self, parent: Node, file: Any) -> None:
        description = MF_NUMBERS.get(file.MF, "")
        super().__init__(parent, f"MF{file.MF}" + (f"  {description}" if description else ""),
                         f".MF({file.MF})")
        self.file = file
        self.field_doc = description

    @property
    def summary(self) -> str:
        return f"{len(self.file.section_numbers)} section(s)"

    @property
    def type_name(self) -> str:
        return "file"

    def load_children(self) -> list[Node]:
        return [SectionNode(self, section) for section in self.file.sections]


def mt_description(mt: int) -> tuple[str, str]:
    """Short reaction label and long tooltip text for an MT number."""
    entry = MT_NUMBERS.get(mt)
    if entry is None:
        return "", ""
    reaction = entry.get("reaction_type")
    if reaction and ("..." in reaction or "…" in reaction):
        reaction = None  # placeholder such as "(z,...)": the description says more
    description = entry.get("description") or ""
    comments = (entry.get("comments") or "").strip()
    short = reaction or (description if len(description) <= 60 else description[:57] + "…")
    long = "\n".join(text for text in (reaction, description, comments) if text)
    return str(short), long


class SectionNode(Node):
    """An indexed section; it is parsed when first expanded."""

    expandable = True

    def __init__(self, parent: Node, section: Any) -> None:
        short, long = mt_description(section.MT)
        super().__init__(parent, f"MT{section.MT}" + (f"  {short}" if short else ""),
                         f".MT({section.MT})")
        self.section = section
        self.parsed: Any = None
        self.field_doc = long

    @property
    def summary(self) -> str:
        return f"{self.section.NC} lines"

    @property
    def type_name(self) -> str:
        return _short_type_name(self.parsed) if self.parsed is not None else "section"

    @property
    def context(self) -> str:
        return f"MAT{self.section.MAT} MF{self.section.MF} MT{self.section.MT}"

    def own_origin(self) -> str:
        return self.context

    def load_children(self) -> list[Node]:
        try:
            self.parsed, self.messages = call_endftk(self.section.parse)
        except EndftkError as error:
            self.messages = str(error)
            return [ErrorNode(self, "parse() failed", ".parse()", str(error))]
        self.type_doc = _first_paragraph(type(self.parsed).__doc__)
        return object_children(self, self.parsed, ".parse()")


class ScalarNode(Node):
    def __init__(self, parent: Node, label: str, access: str, value: Any) -> None:
        super().__init__(parent, label, access)
        self.value = value

    @property
    def summary(self) -> str:
        if isinstance(self.value, str):
            lines = self.value.splitlines()
            first = lines[0] if lines else ""
            return first + (" …" if len(lines) > 1 else "")
        return repr(self.value)

    @property
    def type_name(self) -> str:
        return type(self.value).__name__


class ArrayNode(Node):
    def __init__(self, parent: Node, label: str, access: str, values: np.ndarray) -> None:
        super().__init__(parent, label, access)
        self.values = values

    @property
    def short_name(self) -> str:
        return self.names[-1] if self.names else self.label

    @property
    def summary(self) -> str:
        if self.values.size == 0:
            return "empty"
        return f"{self.values.size} values  [{self.values.min():.6g} … {self.values.max():.6g}]"

    @property
    def type_name(self) -> str:
        return f"{self.values.dtype}[{self.values.size}]"

    def siblings(self) -> list[ArrayNode]:
        """Other arrays of the same length directly under the same parent."""
        if self.parent is None or self.parent.children is None:
            return []
        return [node for node in self.parent.children
                if isinstance(node, ArrayNode) and node is not self
                and node.values.size == self.values.size]


class MatrixNode(Node):
    """A 2-D array (e.g. a GENDF covariance or transfer matrix); its rows are children."""

    expandable = True

    def __init__(self, parent: Node, label: str, access: str, values: np.ndarray) -> None:
        super().__init__(parent, label, access)
        self.values = values

    @property
    def summary(self) -> str:
        rows, columns = self.values.shape
        return f"{rows} × {columns}  [{self.values.min():.6g} … {self.values.max():.6g}]"

    @property
    def type_name(self) -> str:
        rows, columns = self.values.shape
        return f"{self.values.dtype}[{rows}×{columns}]"

    def load_children(self) -> list[Node]:
        return [ArrayNode(self, f"[{index}]", f"[{index}]", row)
                for index, row in enumerate(self.values)]


def _identifying_summary(value: Any) -> str:
    cls = type(value)
    parts: list[str] = []
    for name in IDENTIFYING_PROPERTIES:
        if isinstance(getattr(cls, name, None), property):
            try:
                field = getattr(value, name)
            except Exception:
                continue
            if isinstance(field, (int, float)):
                parts.append(f"{name}={field:g}")
        if len(parts) == 3:
            break
    return "  ".join(parts)


class ObjectNode(Node):
    expandable = True

    def __init__(self, parent: Node, label: str, access: str, value: Any) -> None:
        super().__init__(parent, label, access)
        self.value = value
        self.type_doc = _first_paragraph(type(value).__doc__)

    @property
    def summary(self) -> str:
        return _identifying_summary(self.value)

    @property
    def type_name(self) -> str:
        return _short_type_name(self.value)

    def load_children(self) -> list[Node]:
        children = object_children(self, self.value, "")
        extra = self.root_node().extra_children(self)
        if extra:  # after the fields, before the methods
            position = next((row for row, child in enumerate(children)
                             if isinstance(child, MethodNode)), len(children))
            children[position:position] = extra
        return children


class SequenceNode(Node):
    expandable = True

    def __init__(self, parent: Node, label: str, access: str, sequence: Sequence) -> None:
        super().__init__(parent, label, access)
        self.sequence = sequence

    @property
    def summary(self) -> str:
        items = self.sequence.items
        if not items:
            return "empty"
        element = items[0]
        kind = ("array" if isinstance(normalize(element), np.ndarray)
                else _short_type_name(element).rsplit(".", 1)[-1])
        return f"{len(items)} × {kind}"

    @property
    def type_name(self) -> str:
        return "sequence"

    def load_children(self) -> list[Node]:
        names = self.root_node().item_names(self) or []
        children: list[Node] = []
        for index, item in enumerate(self.sequence.items):
            access = f"[{index}]" if self.sequence.subscriptable else f".to_list()[{index}]"
            label = f"[{index}]" + (f"  {names[index]}" if index < len(names) else "")
            children.append(make_node(self, label, access, normalize(item)))
        return children


@dataclass
class Parameter:
    name: str
    type: str

    @property
    def python_type(self) -> type | None:
        return CALLABLE_PARAMETER_TYPES.get(self.type)


def _split_parameters(text: str) -> list[str]:
    """Split a signature parameter list on top-level commas."""
    parts, depth, current = [], 0, ""
    for character in text:
        if character in "[(":
            depth += 1
        elif character in "])":
            depth -= 1
        if character == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += character
    if current.strip():
        parts.append(current.strip())
    return parts


def parse_signature(doc: str, name: str) -> tuple[list[Parameter], str] | None:
    """Parameters (without self) and return type of a pybind11 method."""
    for line in (doc or "").splitlines():
        match = _SIGNATURE.match(line.strip())
        if match and match.group(1) == name:
            parameters = []
            for part in _split_parameters(match.group(2)):
                parameter_name, _, parameter_type = part.partition(":")
                parameter_type = parameter_type.split("=")[0].strip()
                if parameter_name.strip() != "self":
                    parameters.append(Parameter(parameter_name.strip(), parameter_type))
            return parameters, match.group(3).strip()
    return None


def _method_doc(doc: str) -> str:
    """A pybind11 method docstring without its signature line."""
    return "\n".join(doc.strip().splitlines()[1:]).strip()


def _qualified_name(cls: type) -> str:
    return f"{cls.__module__}.{cls.__name__}"


class MethodNode(Node):
    """A data accessor that needs arguments (e.g. GENDF ``cross_section``).

    When the valid values of every argument are known and there are at most
    ``AUTOMATIC_CALL_LIMIT`` combinations, expanding the node calls the method
    for all of them. Results of calls are added as children.
    """

    def __init__(self, parent: Node, owner: Any, names: tuple[str, ...], prefix: str) -> None:
        name = names[-1]
        doc = getattr(type(owner), name).__doc__ or ""
        signature = parse_signature(doc, name)
        self.parameters, self.returns = signature if signature else ([], "?")
        arguments = ", ".join(parameter.name for parameter in self.parameters)
        super().__init__(parent, f"{' · '.join(names)}({arguments})", prefix)
        self.owner = owner
        self.name = name
        self.names = names
        self.field_doc = _method_doc(doc)
        self.unchecked = type(owner).__module__.startswith(UNCHECKED_MODULES)
        self._ranges = ACE_INDEX_RANGES.get(_qualified_name(type(owner)), {})
        self.call_problem = self._call_problem()
        self.combinations = (self._enumerate(AUTOMATIC_CALL_LIMIT)
                             if self.call_problem is None else None)
        self.children = None if self.combinations else []

    @property
    def is_callable(self) -> bool:
        return self.call_problem is None

    @property
    def summary(self) -> str:
        if self.combinations:
            count = len(self.combinations)
            return f"method → {self.returns}, {count} call{'s' if count > 1 else ''}"
        return f"method → {self.returns}"

    @property
    def type_name(self) -> str:
        return "method"

    # arguments ---------------------------------------------------------------

    def _range_function(self, parameter: str) -> tuple[bool, IndexRange | None]:
        """(listed, function) for an index argument listed in ace_indices."""
        for key in (*(f"{name}:{parameter}" for name in self.names), parameter):
            if key in self._ranges:
                return True, self._ranges[key]
        return False, None

    def _choices(self, parameter: str) -> list[Any] | None:
        """Valid values of an argument when the object lists them (e.g. secondary MTs)."""
        source = PARAMETER_CHOICES.get(parameter)
        if source is None or not isinstance(getattr(type(self.owner), source[0], None), property):
            return None
        listed = getattr(self.owner, source[0])
        items = listed.to_list() if hasattr(listed, "to_list") else list(listed)
        return [getattr(item, source[1]) if source[1] else item for item in items]

    def _limit(self, parameter: str) -> int | None:
        """Exclusive upper bound for a 0-based index argument, from ``number_<name>s``."""
        for candidate in (f"number_{parameter}s", f"number_{parameter}es", f"number_{parameter}"):
            if isinstance(getattr(type(self.owner), candidate, None), property):
                value = getattr(self.owner, candidate)
                if isinstance(value, int):
                    return value
        return None

    def argument_values(self, position: int, previous: tuple[Any, ...]) -> range | list[Any] | None:
        """Valid values of argument ``position`` after the arguments ``previous``; None: unknown."""
        parameter = self.parameters[position].name
        listed, function = self._range_function(parameter)
        if listed:
            if function is None:
                return None
            try:
                return function(self.owner, previous)
            except AttributeError:  # the count property is missing in this ACEtk version
                return None
        choices = self._choices(parameter)
        if choices is not None:
            return choices
        if not self.unchecked:
            limit = self._limit(parameter)
            if limit is not None:
                return range(limit)
        return None

    def _call_problem(self) -> str | None:
        if any(parameter.python_type is None for parameter in self.parameters):
            return "Arguments of this type cannot be entered here."
        previous: tuple[Any, ...] = ()
        for position in range(len(self.parameters)):
            values = self.argument_values(position, previous)
            if values is None:
                if not self.unchecked:
                    return None  # ENDFtk reports invalid arguments itself
                return ("ACEtk does not check this index and its valid range is not known, so "
                        "calling the method could crash ENDFview. The same data is usually "
                        "available as a property of this item.")
            if len(values) == 0:
                return "There are no valid arguments for this method in this item."
            previous += (values[0],)
        return None

    def _enumerate(self, limit: int) -> list[tuple[Any, ...]] | None:
        """Every valid argument combination; None if unknown or more than ``limit``."""
        combinations: list[tuple[Any, ...]] = [()]
        for position in range(len(self.parameters)):
            extended: list[tuple[Any, ...]] = []
            for previous in combinations:
                values = self.argument_values(position, previous)
                if values is None:
                    return None
                extended.extend(previous + (value,) for value in values)
                if len(extended) > limit:
                    return None
            combinations = extended
        return combinations

    def argument_problem(self, arguments: tuple[Any, ...]) -> str | None:
        """Why ``arguments`` cannot be passed, or None."""
        if self.call_problem is not None:
            return self.call_problem
        for position, argument in enumerate(arguments):
            values = self.argument_values(position, arguments[:position])
            if values is None:
                if self.unchecked:
                    return f"The valid range of {self.parameters[position].name} is not known."
                continue
            if argument not in values:
                return (f"{self.parameters[position].name}={argument!r} is not valid here; "
                        f"valid values: {describe_values(values)}")
        return None

    # calls -------------------------------------------------------------------

    def call_label(self, arguments: tuple[Any, ...]) -> str:
        return f"{self.name}({', '.join(repr(argument) for argument in arguments)})"

    def call(self, arguments: tuple[Any, ...]) -> Node:
        """Call the method; the returned node is not yet attached as a child."""
        label = self.call_label(arguments)
        access = f".{label}"
        problem = self.argument_problem(arguments)
        if problem is not None:
            return ErrorNode(self, label, access, problem)
        try:
            value, messages = call_endftk(getattr(self.owner, self.name), *arguments)
        except EndftkError as error:
            return ErrorNode(self, label, access, str(error))
        node = make_node(self, label, access, normalize(value))
        node.messages = messages
        return node

    def load_children(self) -> list[Node]:
        return [self.call(arguments) for arguments in self.combinations or []]


def describe_values(values: range | list[Any]) -> str:
    """Short text for a set of argument values: ``1 … 44`` or ``1, 2, 18``."""
    if isinstance(values, range):
        return f"{values.start} … {values.stop - 1}" if len(values) else "none"
    shown = ", ".join(repr(value) for value in values[:12])
    return shown + (", …" if len(values) > 12 else "") if values else "none"


def make_node(parent: Node, label: str, access: str, value: Any) -> Node:
    """Create the node matching a normalised value."""
    if isinstance(value, np.ndarray):
        if value.ndim == 2:
            return MatrixNode(parent, label, access, value)
        return ArrayNode(parent, label, access, value)
    if isinstance(value, Sequence):
        return SequenceNode(parent, label, access, value)
    if value is None or isinstance(value, PRIMITIVE_TYPES):
        return ScalarNode(parent, label, access, value)
    return ObjectNode(parent, label, access, value)


def _rank(node: Node) -> int:
    if isinstance(node, (ScalarNode, ErrorNode)):
        return 0
    if isinstance(node, (ArrayNode, MatrixNode)):
        return 1
    return 2


def _merge_method_aliases(cls: type, names: list[str]) -> list[tuple[str, ...]]:
    """Merge methods that are one accessor under two names (ANDH and
    secondary_particle_angular_distribution_block), as for properties."""
    groups: dict[tuple[str, str], list[str]] = {}
    for name in names:
        doc = getattr(cls, name).__doc__ or ""
        signature = parse_signature(doc, name)
        groups.setdefault((_method_doc(doc), repr(signature)), []).append(name)
    merged: list[tuple[str, ...]] = []
    for group in groups.values():
        if len(group) == 2 and sum(_is_symbol(name) for name in group) == 1:
            merged.append(tuple(sorted(group, key=lambda name: not _is_symbol(name))))
        else:
            merged.extend((name,) for name in group)
    return sorted(merged, key=lambda names: names[-1].lower())


def object_children(parent: Node, value: Any, prefix: str) -> list[Node]:
    """One node per property (aliases merged), followed by data methods."""
    cls = type(value)
    fields: list[_Field] = []
    methods: list[str] = []
    for name in dir(cls):
        if name.startswith("_"):
            continue
        attribute = getattr(cls, name, None)
        if isinstance(attribute, property):
            doc = _first_paragraph(attribute.__doc__)
            try:
                field_value, _ = call_endftk(getattr, value, name)
            except EndftkError as error:
                fields.append(_Field([name], doc, error=str(error)))
                continue
            fields.append(_Field([name], doc, normalize(field_value)))
        elif (type(attribute).__name__ == "instancemethod"
              and name not in EXCLUDED_METHODS and not name.startswith("has_")):
            methods.append(name)

    nodes: list[Node] = []
    for field in _merge_aliases(fields):
        label = " · ".join(field.names)
        access = f"{prefix}.{field.names[-1]}"
        node = (ErrorNode(parent, label, access, field.error) if field.error is not None
                else make_node(parent, label, access, field.value))
        node.names = tuple(field.names)
        node.field_doc = field.doc
        nodes.append(node)
    nodes.sort(key=lambda node: (_rank(node), node.label.lower()))
    nodes.extend(MethodNode(parent, value, names, prefix)
                 for names in _merge_method_aliases(cls, methods))
    return nodes
