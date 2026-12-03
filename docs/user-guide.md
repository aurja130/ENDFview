# User guide

## Starting ENDFview

ENDFview needs the ENDFtk Python bindings, PySide6, matplotlib and numpy (see
the [installation page](installation.md)). Start it with any number of files:

```
python endfview.py [--gendf] [FILE ...]
```

Files can also be opened with File → Open ENDF… (Ctrl+O) and File → Open
GENDF…. ENDF and PENDF files are read with `ENDFtk.tree.Tape`, GENDF files
(GROUPR and ERRORR output) with `ENDFtk.tree.GTape`. Files ending in `.gendf`
or `.gend` are opened as GENDF automatically; NJOY output tapes such as
`tape50` need `--gendf` or File → Open GENDF….

Opening a file only indexes it, which is fast even for large files. Sections
are parsed when you expand them.

## The window

The tree on the left shows each open file as tape → material → file (MF) →
section (MT), labelled with the MF and MT descriptions from the ENDF-6 manual
(for example `MF3 Reaction cross sections`, `MT18 (z,fission)`). Materials are
labelled with their symbol from MF1 MT451, e.g. `MAT 9437 94-Pu-239`.

Expanding a section parses it and lists every field ENDFtk exposes for it.
Fields are sorted with single values first, then arrays, then nested
components and sequences, which can be expanded in turn. The three columns give
the name, the value (or a summary such as `174 values [0 … 4.99643]`) and the
type.

ENDFtk usually offers a field under two names, an ENDF symbol and a
descriptive name. ENDFview shows these together, e.g.
`AWR · atomic_weight_ratio`. Names are only merged when they return the same
value and share a docstring; a few ENDFtk docstrings are copied between
different quantities (see [ENDFtk issues](endftk-issues.md)), so such
properties are shown separately rather than wrongly merged.

Sections ENDFtk cannot parse show a red error item with the message ENDFtk
logged. Their records are still shown in the ENDF text tab.

Hovering over an item shows its documentation. Right-clicking it offers
plotting, covariance plots and its Python code.

## Details tab

The Details tab describes the selected item: its type, Python name(s), value
and the ENDFtk documentation, plus the Python code that reaches it.

![Details tab](images/details.png)

Long text values, such as the MF1 MT451 description, are shown in full:

![A text value](images/text-value.png)

### Data behind methods

Some data is only available through methods that take arguments, notably the
group data in GENDF files: `cross_section(moment, dilution)`, `flux(...)`,
`matrix(...)`, `chi(...)`, and `covariance(mt)` in ERRORR output. These
appear in the tree as method items. Select one, enter the arguments and press
Call; the result is added to the tree below the method and can be plotted like
any other array.

![Calling a GENDF method](images/method.png)

Index arguments are limited to their valid range when ENDFtk gives the count
(e.g. `moment` from `number_moments`). For `covariance(mt)` the valid MT
numbers are offered in a list. If a call fails, the error from ENDFtk is shown,
for example "Requested ratio when ratios are not present!".

## Values tab

The Values tab shows the selected array as a table, together with the other
arrays of the same length next to it, so `cross_sections` is shown with its
`energies`. For a sequence of arrays (for example Legendre coefficients per
incident energy) each array is a column.

![Values tab](images/values.png)

## ENDF text tab

The ENDF text tab shows the original 80-column records of the selected section
(or of the whole file when a file is selected).

![ENDF text tab](images/endf-text.png)

## Plotting arrays

Double-click an array, or use Plot as X / Plot as Y in the Details tab or the
right-click menu. When you choose y, an array of the same length next to it is
used as x if there is one, preferring energy grids; otherwise the array index is
used, marked "(auto)". The x and y arrays can come from different sections as
long as they have the same length.

| Button | Effect |
|---|---|
| Clear X | removes the x array; y is plotted against its index |
| Clear Y | removes the y array, and the x array too if it was chosen automatically |
| Swap x ↔ y | exchanges the two arrays |
| Clear plot | removes both arrays |

Each axis can be linear, log or symlog. The data can be drawn as lines,
markers, lines and markers, or steps (for histogram data such as group cross
sections). Points that cannot be shown on a log axis are counted in the status
bar.

![Plot tab](images/plot.png)

The toolbar above the plot zooms, pans, shows the cursor position and saves the
figure.

## Plotting covariances

For anything in MF31-35 and MF40, or in GENDF/ERRORR MF33 and MF34, choose
Plot covariance in the Details tab or the right-click menu. While the
Covariance tab is open it follows the selection in the tree, so you can click
through the sections of a covariance file.

The Matrix list holds every matrix found in the selected item, e.g.
`MT18 × MT18` and `MT18 × MT102` for a cross-reaction covariance, or one
matrix per incident energy range in MF35. Show selects the covariance, the
correlation or the standard deviation (in % for relative data), and energy
axes can be log or linear. The line above the plot states what the matrix is
(relative or absolute covariance, its size) and anything left out.

![Correlation matrix of the Pu-239 fission cross section](images/covariance-correlation.png)

![Relative standard deviation](images/covariance-deviation.png)

Hovering over a matrix shows the row and column energy intervals and the
value; for resonance parameter covariances it names the parameter and the
resonance energy instead (e.g. `GG of resonance at 7.8158 eV`).

MF35 matrices are given on outgoing energy grids starting at 0 eV. On log axes
the first interval is drawn from a tenth of the second boundary, and the status
bar says so.

![MF35 correlation](images/covariance-mf35.png)

ERRORR output is plotted on the group structure from MF1 MT451:

![ERRORR MF33 covariance between fission and capture](images/covariance-errorr.png)

When a matrix cannot be shown, the plot area says why, for example for
covariances defined only through other reactions (NC-type sub-subsections).
The [covariance document](covariance.md) lists what is covered.

## Python code

Every tab can show the Python code that reproduces what it displays, using only
ENDFtk, numpy and matplotlib:

| Where | Code |
|---|---|
| Details tab | reaches the selected item (shown in the tab, with a Copy button) |
| Values tab, Python code button | extracts the arrays and writes them to `values.txt` |
| ENDF text tab, Python code button | prints the records |
| Plot tab, Python code button | extracts both arrays and makes the same plot |
| Covariance tab, Python code button | builds the matrix and makes the same plot |
| File → Python code for this tab… (Ctrl+Shift+P) | the code for the current tab |
| right-click → Copy / Show Python access | reaches the item |

The code opens in a window with Copy and Save as…:

![Generated plot code](images/plot-code.png)

See [Python code](python-code.md) for what the code looks like and why it is
written the way it is.

## Exporting plots

File → Export plot… (Ctrl+E) saves the figure of the Plot or Covariance tab as
PNG, PDF or SVG at 200 dpi. The save button in the plot toolbar does the same
with more formats.

## Keyboard shortcuts

| Keys | Action |
|---|---|
| Ctrl+O | open ENDF files |
| Ctrl+E | export the current plot |
| Ctrl+Shift+P | Python code for the current tab |
| Ctrl+Q | quit |
