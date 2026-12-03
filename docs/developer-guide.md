# Developer guide

ENDFview is a small PySide6 application on top of the ENDFtk Python bindings.
It does not change ENDFtk; everything it knows about the ENDF format comes from
the bindings at run time, apart from the MF/MT descriptions and the covariance
formats.

## Modules

| Module | Role | Uses |
|---|---|---|
| `endfview.py` | main window, menus, command line | all modules below |
| `tree_model.py` | Qt models for the tree and the Values table | `introspection` |
| `detail_panel.py` | Details tab | `codegen`, `introspection` |
| `plot_panel.py` | Plot tab | `codegen`, `introspection` |
| `covariance_panel.py` | Covariance tab | `codegen`, `covariance` |
| `code_dialog.py` | window showing generated code | |
| `introspection.py` | node tree, field discovery, ENDFtk error capture (no Qt) | ENDFtk, `endf_mf_mt` |
| `codegen.py` | generated Python code (no Qt) | `introspection`, `covariance_math` |
| `covariance.py` | covariance matrices and their code (no Qt) | `covariance_math` |
| `covariance_math.py` | numerical covariance functions (numpy only) | numpy |
| `endf_mf_mt.py` | MF and MT descriptions from the ENDF-6 manual | |

`introspection.py`, `covariance.py`, `covariance_math.py` and `codegen.py` do
not import Qt and can be used and tested from plain Python. The
{doc}`API reference <api>` documents their classes and functions.

## The node tree (`introspection.py`)

Every row of the tree is a `Node`. Children are created only when a node is
expanded (`load_children`); the Qt model (`tree_model.EndfTreeModel`) calls
this from `fetchMore`.

| Node | Holds | Children |
|---|---|---|
| `TapeNode` | `ENDFtk.tree.Tape` or `GTape` | materials |
| `MaterialNode` | tree material | files |
| `FileNode` | tree file | sections |
| `SectionNode` | tree section; the parsed section once expanded | the parsed section's fields |
| `ObjectNode` | a parsed ENDFtk object | its fields |
| `SequenceNode` | a sequence of objects or arrays | its elements |
| `ArrayNode` | a numpy array of a numeric sequence | none |
| `ScalarNode` | a number, string or flag | none |
| `MethodNode` | a method with arguments | results of calls |
| `ErrorNode` | an ENDFtk error message | none |

Fields are found with `dir()` on the pybind11 class: every `property` is a
field and every instance method other than the serialisation and navigation
methods is a `MethodNode`. Values are converted by `normalize`: numeric
sequences become numpy arrays, other sequences become `Sequence`. Aliases are
merged by `_merge_aliases` (one ENDF symbol and one descriptive name with the
same docstring and the same value).

Each node knows its `access` (the Python fragment that reaches it from its
parent), so `expression()` gives a full Python expression from `tape`. Nodes
hold references to their ENDFtk objects and to their parents, which keeps every
parsed section alive while any of its nodes exists. This matters because ENDFtk
child objects do not keep their parent alive.

ENDFtk reports errors by logging to standard output and raising
`RuntimeError('std::exception')`. `call_endftk` wraps every call into ENDFtk:
it redirects the process's file descriptors 1 and 2 to a temporary file during
the call and raises `EndftkError` with the logged text on failure.

## Generated code (`codegen.py`)

`Script` collects imports, helper function sources, setup lines and body
lines. `Script.reach(node)` turns a node's expression into code that goes
through variables: the tape is bound once, and each parsed section is bound to
a variable such as `mf3_mt18` before anything is taken from it. Never generate
an expression that takes something from a temporary `parse()` result.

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

- walk the nodes of the example files and the NJOY course GROUPR/ERRORR tapes
  and check that every field and method result can be read;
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
