# Developer guide

ENDFview is a small PySide6 application on top of the ENDFtk and ACEtk Python
bindings. It does not change them; everything it knows about the ENDF and ACE
formats comes from the bindings at run time, apart from the MF/MT descriptions,
the covariance formats, the ACE table classes and the ranges of ACEtk index
arguments.

## Modules

| Module | Role | Uses |
|---|---|---|
| `endfview.py` | main window, menus, command line | all modules below |
| `tree_model.py` | Qt models for the tree and the Values table | `introspection` |
| `detail_panel.py` | Details tab | `codegen`, `introspection` |
| `plot_panel.py` | Plot tab | `codegen`, `introspection` |
| `covariance_panel.py` | Covariance tab | `codegen`, `covariance` |
| `code_dialog.py` | window showing generated code | |
| `introspection.py` | node tree, field and method discovery, error capture (no Qt) | ENDFtk, `ace_indices`, `endf_mf_mt` |
| `ace.py` | ACE files: table classes, root node, ACE text (no Qt) | ACEtk (optional), `introspection` |
| `ace_indices.py` | valid index arguments of ACEtk methods | |
| `codegen.py` | generated Python code (no Qt) | `introspection`, `ace`, `covariance_math` |
| `covariance.py` | covariance matrices and their code (no Qt) | `covariance_math` |
| `covariance_math.py` | numerical covariance functions (numpy only) | numpy |
| `endf_mf_mt.py` | MF and MT descriptions from the ENDF-6 manual | |

`introspection.py`, `ace.py`, `covariance.py`, `covariance_math.py` and
`codegen.py` do not import Qt and can be used and tested from plain Python. The
{doc}`API reference <api>` documents their classes and functions.

## The node tree (`introspection.py`)

Every row of the tree is a `Node`. Children are created only when a node is
expanded (`load_children`); the Qt model (`tree_model.EndfTreeModel`) calls
this from `fetchMore`.

| Node | Holds | Children |
|---|---|---|
| `TapeNode` (a `RootNode`) | `ENDFtk.tree.Tape` or `GTape` | materials |
| `AceFileNode` (a `RootNode`, in `ace.py`) | the ACEtk table(s) of an ACE file | the table's fields, or one `AceTableNode` per table |
| `MaterialNode` | tree material | files |
| `FileNode` | tree file | sections |
| `SectionNode` | tree section; the parsed section once expanded | the parsed section's fields |
| `ObjectNode` | a parsed ENDFtk or ACEtk object | its fields |
| `SequenceNode` | a sequence of objects or arrays | its elements |
| `ArrayNode` | a numpy array of a numeric sequence | none |
| `MatrixNode` | a 2-D numpy array (numeric rows of equal length) | its rows |
| `ScalarNode` | a number, string or flag | none |
| `MethodNode` | a method with arguments | results of calls |
| `ErrorNode` | an ENDFtk or ACEtk error message | none |

Fields are found with `dir()` on the pybind11 class: every `property` is a
field and every instance method other than the serialisation, file-writing and
navigation methods (`EXCLUDED_METHODS`) is a `MethodNode`. Values are converted
by `normalize`: numeric sequences become numpy arrays, sequences of at least two
numeric sequences of equal length become 2-D arrays, other sequences become
`Sequence`. Aliases are merged by `_merge_aliases` (one ENDF symbol and one
descriptive name with the same docstring and the same value) and, for methods,
by `_merge_method_aliases` (same docstring and signature).

Each node knows its `access` (the Python fragment that reaches it from its
parent), so `expression()` gives a full Python expression from the root
variable (`tape`, `table` or `tables`). `origin` names the section or ACE table
a node belongs to and `relative_path()` is its expression within it; the plot
uses both for labels. Nodes hold references to their ENDFtk objects and to
their parents, which keeps every parsed section alive while any of its nodes
exists. This matters because ENDFtk child objects do not keep their parent
alive.

ENDFtk and ACEtk report errors by logging to standard output and raising
`RuntimeError('std::exception')`. `call_endftk` wraps every call into either
library: it redirects the process's file descriptors 1 and 2 to a temporary
file during the call and raises `EndftkError` with the logged text on failure.

### Methods

`MethodNode.argument_values(position, previous)` gives the valid values of an
argument, given the arguments before it, or None when they are unknown:

1. for ACEtk classes, the ranges in `ace_indices.ACE_INDEX_RANGES` (keyed by
   class, then `"method:parameter"` or `"parameter"`);
2. a list from `PARAMETER_CHOICES` (`mt` → `secondary_reactions`, `zap` → the
   `ZAP` of `reaction_products`, …);
3. for ENDFtk only, `range(number_<name>s)` for a 0-based index.

When every argument has known values and there are at most
`AUTOMATIC_CALL_LIMIT` combinations, `MethodNode.combinations` lists them and
the node is expandable: `load_children` calls the method for each. ACEtk does
not check index arguments in release builds (an index out of range reads past
the data or crashes), so `call_problem` refuses an ACEtk method unless every
argument range is known, and `call` checks the arguments against their values
before calling. To make another ACEtk method callable, add its class to
`ace_indices.py` with the bound from the ACEtk source (`verifyIndex` and
similar functions; they are compiled out in release builds).

### ACE files (`ace.py`)

`AceFileNode` reads a file with the ACEtk class chosen by the last letter of
the ZAID on its first line (`TABLE_CLASSES`), using `from_concatenated_file`
(or `from_file` when that fails, or for the generic `ACEtk.Table`). With one
table the root's expression is `table` and its children are the table's
fields; with several it is `tables` and each table is an `AceTableNode`
(`tables[0]`). `RootNode.item_names` lets the root name the elements of a
sequence: `AceFileNode` labels the per-reaction `data` of the SIG, AND, DLW
(and photon production) blocks with the MT numbers of the matching reaction
number block. `text_owner` and `ace_text` give the ACE text tab its content;
`ace_header_text` and `xss_text` are copied into generated code like the
`covariance_math` functions, so keep them self-contained.

## Generated code (`codegen.py`)

`Script` collects imports, helper function sources, setup lines and body
lines. `Script.reach(node)` turns a node's expression into code that goes
through variables: the file is bound once (`Script.root`), each parsed section
is bound to a variable such as `mf3_mt18`, and each method result that
something is taken from is bound too (`product = mf6_mt16.reaction_product(1)`).
Never generate an expression that takes something from a temporary `parse()`
result or method result: ENDFtk objects do not keep their parent alive.

Each tab has a function producing its code: `access_code`, `values_code`,
`text_code`, `plot_code` and `covariance_code`.

Covariance matrices carry their own code: `covariance.CovarianceMatrix.code`
holds the lines defining `values`, `row_edges` and `column_edges`, and
`helpers` the `covariance_math` functions they call. `covariance_code` copies
the sources of those functions into the script with `inspect.getsource`. Since
ENDFview builds its matrices with the same functions, the code shown is the
code that ran. Keep `covariance_math.py` free of imports other than numpy and
of calls outside the module, or the generated scripts stop being
self-contained.

## Covariances (`covariance.py`)

`covariance_entries(value, title, expression, ...)` searches an ENDFtk object
for covariance data and returns `CovarianceEntry` objects with a title and a
`build` function. Matrices are built only when an entry is selected.
`expression` is the code that reaches `value`; the search extends it for every
child, so each entry knows the code reaching its components. Entries keep the
parsed object they read from (`keepalive`).

To support another kind of covariance data, add a branch to
`covariance_entries` that recognises the ENDFtk class, builds a
`CovarianceMatrix` and sets its `code` and `helpers`; put any numerical work in
`covariance_math.py`.

## Testing

There is no automated test suite. Changes were checked with throwaway scripts
that:

- walk the nodes of the example files, the NJOY course GROUPR/ERRORR tapes and
  ACE tables (the course ACER output and every table in ACEtk's
  `test/resources`), evaluate every method with known arguments, and check that
  every field and method result can be read;
- run every kind of generated code in a fresh namespace, after parsing other
  sections and running the garbage collector, and compare the results with the
  GUI's data;
- build every covariance matrix in ENDF/B-VIII.1 (9748 matrices);
- drive the GUI offscreen (`QT_QPA_PLATFORM=offscreen`) and inspect
  screenshots.

The screenshots in this folder were made the same way: open the files in a
`MainWindow`, select items through the model, and save `window.grab()`.

## Adding MF or MT descriptions

`endf_mf_mt.py` holds the MF descriptions and, for every MT, the reaction
type, description and comments from appendix B of the ENDF-6 manual. Tree
labels use the reaction type, or the description when the reaction type is a
placeholder such as `(z,...)`.
