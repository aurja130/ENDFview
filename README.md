# ENDFview

A graphical browser for ENDF-6 files built on the ENDFtk Python bindings. It answers the
question "what data is in this file, and what is it called in ENDFtk?" without having to
work through `help(...)` and the API reference, plots any array or covariance matrix it
finds, and writes the Python code that reproduces whatever it shows.

ENDFview is a standalone application built on [ENDFtk](https://github.com/njoy/ENDFtk),
the NJOY toolkit for reading ENDF-6 files; it does not modify ENDFtk.

Full documentation, with screenshots and an API reference, is a Sphinx project in
[docs](docs/index.md). To build the HTML pages:

```
python -m pip install -r docs/requirements.txt
python -m sphinx -b html docs docs/_build/html
```

then open `docs/_build/html/index.html`. Problems found in ENDFtk while writing ENDFview
are listed in [ENDFtk-issues.md](ENDFtk-issues.md).

## Requirements

- The ENDFtk Python bindings on the Python path. ENDFtk is not on PyPI: build it from
  <https://github.com/njoy/ENDFtk> as described in its README.
- Python 3.10 or newer
- PySide6, matplotlib and numpy

```
python -m pip install -r requirements.txt
```

If `import ENDFtk` fails, add the ENDFtk build directory to `PYTHONPATH` (see the ENDFtk
README). The `tools` module built alongside ENDFtk must be importable as well.

## Starting it

```
python endfview.py [--gendf] [FILE ...]
```

Files can also be opened from the File menu. ENDF, PENDF and GENDF/ERRORR files are
supported; files ending in `.gendf` or `.gend` are opened as GENDF automatically, other
GENDF files need `--gendf` or File → Open GENDF…. Several files can be open at once.

For example, with the example files of an ENDFtk checkout:

```
python endfview.py path/to/ENDFtk/examples/resources/n-Pu239.endf
python endfview.py path/to/ENDFtk/python/test/resources/n-092_U_235.gendf
```

To start it as `endfview` from anywhere, put a small launcher on your `PATH` that runs
`endfview.py` with the Python that has ENDFtk, for example `~/.local/bin/endfview`:

```sh
#!/bin/sh
exec /path/to/python-with-endftk /path/to/ENDFview/endfview.py "$@"
```

## Browsing

The tree on the left shows tape → material → file (MF) → section (MT), with the MF and
MT descriptions from the ENDF-6 manual. Expanding a section parses it and shows every
field ENDFtk exposes, nested as deep as the data goes. Nothing is parsed before it is
expanded, so large files open quickly.

Each row shows the field name, its value (or a summary such as the length and range of
an array) and its type. Fields that ENDFtk offers under two names are shown together,
e.g. `AWR · atomic_weight_ratio`.

The tabs on the right describe the selected item:

- **Details**: type, Python names, value and documentation, and the Python code that
  reaches the item (with a Copy button).
  Data that ENDFtk only provides through methods with arguments, such as the GENDF
  `cross_section(moment, dilution)`, appears as a method node; enter the arguments and
  press Call, and the result is added to the tree.
- **Values**: the selected array as a table, next to the other arrays of the same length
  (e.g. `energies` next to `cross_sections`).
- **ENDF text**: the original 80-column records of the selected section or file.
- **Plot** and **Covariance**: see below.

Sections that ENDFtk cannot parse are shown with the error ENDFtk reported; their raw
text is still available in the ENDF text tab.

## Plotting arrays

Double-click an array, or use Plot as X / Plot as Y in the Details tab or the right-click
menu. When a y array is chosen, an array of the same length next to it is used as x,
preferring energy grids; otherwise the index is used. Clear X, Clear Y and Clear plot
remove the chosen arrays, and Swap x ↔ y exchanges them. Each axis can be linear, log or
symlog, and the data can be drawn as lines, markers or steps (for histogram data). The
toolbar provides zoom, pan and a cursor readout.

## Plotting covariances

For anything in MF31-35 and MF40, or the GENDF/ERRORR MF33 and MF34 sections, use Plot
covariance in the Details tab or the right-click menu. While the Covariance tab is open,
it follows the selection in the tree.

The Matrix list contains every matrix found in the selected item. Each can be shown as
the covariance, the correlation or the standard deviation (in % for relative data), with
log or linear energy axes. Hovering over a matrix shows the row and column energy ranges
(or, for resonance parameters, the parameter and resonance energy) and the value.

What is shown:

| Data | Matrix |
|---|---|
| MF31, MF33, MF40 reaction blocks | NI-type sub-subsections with LB=1-6 summed on the union of their energy grids; each block on its own when there are several |
| MF34 Legendre blocks | as above, per pair of Legendre orders |
| Single NI-type sub-subsections | LB=0-6 and LB=8 on their own energy grid |
| MF35 | one matrix per incident energy range (LB=7) |
| GENDF/ERRORR MF33 and MF34 | group matrices, on the group structure from MF1 MT451 |
| MF32 | covariance matrices given explicitly (LCOMP=1 short-range blocks, unresolved region, R-matrix limited) and LCOMP=2 compact correlation matrices |

What is not shown, with the reason given in the tab when it applies:

- NC-type (derived) sub-subsections, e.g. a covariance defined as a sum of other reactions
- LB=0 (absolute) blocks together with relative blocks: combining them needs the MF3
  cross sections
- LB=8 and LB=9 short-range variances in a summed matrix: they depend on the user's group
  structure
- correlations between two different reactions: the variances of the second reaction are
  in another section
- resonance parameter covariances propagated to cross sections
- ERRORR MF35 output, which ENDFtk cannot parse

## Python code

Every tab can show the Python code that reproduces what it displays, using only ENDFtk,
numpy and matplotlib: the Details tab shows the code reaching the selected item, and the
Values, ENDF text, Plot and Covariance tabs have a Python code button (also File → Python
code for this tab…, Ctrl+Shift+P). The code opens in a window with Copy and Save as….
For example, the code for the Pu-239 fission cross section is

```python
import ENDFtk

tape = ENDFtk.tree.Tape.from_file('/path/to/n-Pu239.endf')
mf3_mt18 = tape.MAT(9437).MF(3).MT(18).parse()

value = mf3_mt18.cross_sections
```

The parsed section is kept in a variable on purpose: objects taken from a parsed ENDFtk
section do not keep it alive, so `tape.MAT(9437).MF(3).MT(18).parse().cross_sections` on
one line can read freed memory. See [docs/python-code.md](docs/python-code.md).

## Exporting plots

File → Export plot… (Ctrl+E) saves the figure of the Plot or Covariance tab as PNG, PDF
or SVG. The save button in the plot toolbar does the same and offers more formats.

## Files

| File | Contents |
|---|---|
| `endfview.py` | main window and command line |
| `introspection.py` | discovery of the fields of ENDFtk objects (no Qt) |
| `tree_model.py` | Qt models for the tree and the Values table |
| `detail_panel.py` | Details tab |
| `plot_panel.py` | Plot tab |
| `covariance.py` | covariance matrices from ENDFtk covariance data (no Qt) |
| `covariance_math.py` | numpy-only covariance functions, also copied into generated code |
| `covariance_panel.py` | Covariance tab |
| `codegen.py` | generated Python code (no Qt) |
| `code_dialog.py` | window showing generated code |
| `endf_mf_mt.py` | MF and MT descriptions from the ENDF-6 manual |
| `docs/` | documentation and screenshots |
| `ENDFtk-issues.md` | problems found in ENDFtk |
| `requirements.txt` | Python packages needed besides ENDFtk |
| `LICENSE` | BSD 3-clause license |

## License

ENDFview is released under the [BSD 3-clause license](LICENSE), the same kind of license
as ENDFtk. It uses, but does not include, ENDFtk, which has its own license.
