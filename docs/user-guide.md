# User guide

## Starting ENDFview

ENDFview needs the ENDFtk Python bindings, PySide6, matplotlib and numpy, and
ACEtk for ACE files (see the [installation page](installation.md)). Start it
with any number of files:

```
python endfview.py [--gendf | --ace] [FILE ...]
```

Files can also be opened with File → Open ENDF… (Ctrl+O), File → Open GENDF…
and File → Open ACE…. ENDF and PENDF files are read with `ENDFtk.tree.Tape`,
GENDF files (GROUPR and ERRORR output) with `ENDFtk.tree.GTape`, ACE files with
ACEtk. A file whose first line is an ACE header, such as an NJOY ACER `tape80`,
is opened as ACE. Files ending in `.gendf` or `.gend` are opened as GENDF
automatically; NJOY output tapes such as `tape50` need `--gendf` or File → Open
GENDF….

Opening an ENDF file only indexes it, which is fast even for large files.
Sections are parsed when you expand them. ACE tables are read completely when
the file is opened (a fraction of a second for a 140 MB U-235 table).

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
appear in the tree as method items.

When ENDFview knows the valid values of every argument and there are at most
100 combinations, the method item can be expanded like a sequence: expanding it
calls the method for every combination, and each result is a child item, e.g.
`covariance(1)`, `covariance(2)`, … `covariance(852)` below an ERRORR MF33
section. The Value column says how many calls that is (`method → list[list[float]],
11 calls`). Valid values come from

- a count given by the same object for 0-based ENDFtk indices (`moment` from
  `number_moments`, `dilution` from `number_dilutions`);
- a list given by the same object (`mt` from `secondary_reactions`, `zap` from
  the `ZAP` of the `reaction_products`, ACE `reaction` from
  `reaction_numbers`);
- for ACEtk, the index ranges in `ace_indices.py` (see below).

Any method can also be called with arguments of your choice: select it, enter
the arguments in the Details tab and press Call; the result is added to the
tree below the method and can be plotted like any other array. Arguments with
known values are limited to them (a list for MT numbers, a range for indices;
a range that depends on an earlier argument follows it). If a call fails, the
error from ENDFtk is shown, for example "Requested ratio when ratios are not
present!".

![Calling a GENDF method](images/method.png)

ACEtk does not check its index arguments in a release build: an index out of
range reads past the data or crashes the program. ENDFview therefore only calls
an ACEtk method when the range of every index is known; otherwise the Details
tab explains this instead of offering Call. Almost all such methods return
data that the item also has as a property (for example
`cross_section_data(index)` and `data`).

A list of lists of numbers with rows of equal length, such as the result of
`covariance(mt)` or `matrix(moment, dilution)`, is shown as a matrix item
(`618 × 618 [-0.0012 … 0.53]`); its rows are its children.

## Values tab

The Values tab shows the selected array as a table, together with the other
arrays of the same length next to it, so `cross_sections` is shown with its
`energies`. A matrix is shown with its rows and columns. For a sequence of
arrays of different lengths (for example Legendre coefficients per incident
energy) each array is a column.

![Values tab](images/values.png)

## ENDF text tab

The ENDF text tab shows the original 80-column records of the selected section
(or of the whole file when a file is selected).

![ENDF text tab](images/endf-text.png)

For ACE files the tab is called ACE text. For the table it shows the header
and the IZAW, NXS and JXS arrays as they appear in the file; for a block (or a
part of one, such as the cross section of one reaction) the XSS values of that
block, four per line as in the file (at most 200,000 values).

## ACE files

An ACE file is read with the ACEtk class matching the last letter of the ZAID
of its first table:

| Letter | ACEtk class |
|---|---|
| `c` (neutrons), `h`, `o`, `r`, `s`, `a` (charged particles) | `ContinuousEnergyTable` |
| `t` | `ThermalScatteringTable` |
| `y` | `DosimetryTable` |
| `p` | `PhotoatomicTable` |
| `u` | `PhotonuclearTable` |
| `e` | `ElectronTable` |
| others (e.g. multigroup `m`, `g`) | `Table`: header and the NXS, JXS and XSS arrays only |

A file with one table shows the fields of the table directly below the file
item; a file with several tables (`from_concatenated_file`) shows one item per
table. The blocks of a table appear under both of their ACEtk names, e.g.
`ESZ · principal_cross_section_block`, `SIG · cross_section_block`.

The `data` of the per-reaction blocks (SIG, AND, DLW and their photon
production counterparts SIGP, ANDP, DLWP) are labelled with the MT number of
each reaction from the MTR (or MTRP) block, for example `[3]  MT18`; the first
entry of AND is elastic scattering (`MT2`).

The cross section of a reaction (SIG, and likewise photon and particle
production cross sections) is given on the main energy grid from its
`energy_index` on. ACEtk does not offer these energies, so ENDFview adds them
next to `cross_sections` as `energies (ESZ grid)`, i.e.
`principal_cross_section_block.energies[energy_index - 1:]`; Plot as Y then
uses them as x.

![The SIG block of an ACE table](images/ace.png)

ACE energies are in MeV, ENDF energies in eV. When ACE and ENDF data are
plotted together, check "ACE energies in eV" in the Plot tab (see below).

## Plotting arrays

Double-click an array, or use Plot as X, Plot as Y or Add to plot in the
Details tab or the right-click menu. Plot as Y (and double-click) puts the
array into the series selected in the series list, or starts a plot; Add to
plot overlays it as a new series. Series can come from different sections,
materials and files, ENDF and ACE alike, and are told apart by a legend.

When you choose y, an array of the same length next to it is used as x if
there is one, preferring energy grids; otherwise the array index is used. An x
chosen automatically is marked "(auto)". Plot as X sets x of the selected
series (or of the next series, before any y is chosen); it can come from a
different section as long as it has the same length as y. A series whose x and
y differ in length is marked ⚠ in the list and not drawn.

ACE tables give energies in MeV, ENDF files in eV. Energy arrays of ACE series
are labelled with their unit (`[MeV]`); checking "ACE energies in eV" converts
them to eV (× 10⁶) for the plot and its generated code, so ACE and ENDF cross
sections line up. The photoatomic main energy grid, which ACE stores as
ln(E), becomes ln(E in eV). While the box is unchecked and ACE and ENDF
energies are plotted together, the status bar points this out.

| Button | Effect |
|---|---|
| Clear X | plots the selected series against the index of y |
| Swap x ↔ y | exchanges x and y of the selected series |
| Remove series | removes the selected series |
| Clear plot | removes all series |

Each axis can be linear, log or symlog. The data can be drawn as lines,
markers, lines and markers, or steps (for histogram data such as group cross
sections). With more than one series the plot has a legend, and the colour of
each series is shown in the list. Points that cannot be shown on a log axis are
counted in the status bar.

![Plot tab](images/plot.png)

The toolbar above the plot zooms, pans, shows the cursor position and saves the
figure.

## Plotting covariances

For anything in MF31-35 and MF40, or in GENDF/ERRORR MF33 and MF34 (including
a single matrix such as `covariance(18)` below an ERRORR MF33 section), choose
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
ENDFtk (ACEtk for ACE files), numpy and matplotlib:

| Where | Code |
|---|---|
| Details tab | reaches the selected item (shown in the tab, with a Copy button) |
| Values tab, Python code button | extracts the arrays (or the matrix) and writes them to `values.txt` |
| ENDF/ACE text tab, Python code button | prints the records, or the ACE header or block values |
| Plot tab, Python code button | extracts the arrays of every series and makes the same plot |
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
