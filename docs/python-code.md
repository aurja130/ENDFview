# Python code

Everything ENDFview shows can be turned into a Python script that does the
same thing without ENDFview. The scripts use ENDFtk, numpy and matplotlib only,
so they can be copied into notebooks or analysis scripts. File paths in the
scripts are absolute; the examples below were generated for files in
`/tmp/endfview-docs/data`.

## Reaching a value

Selecting the fission cross section of Pu-239 gives:

```python
import ENDFtk

tape = ENDFtk.tree.Tape.from_file('/tmp/endfview-docs/data/n-Pu239.endf')
mf3_mt18 = tape.MAT(9437).MF(3).MT(18).parse()

value = mf3_mt18.cross_sections
```

The parsed section is always stored in a variable (`mf3_mt18`) before anything
is taken from it. This is required: objects taken from a parsed ENDFtk section
do not keep the section alive. Writing it on one line,

```python
value = tape.MAT(9437).MF(33).MT(18).parse().reactions[0].explicit_covariances[0]
```

lets Python free the parsed section at the end of the statement, and `value`
then reads freed memory (in this example it reported 71480 energies instead of
100). The same applies to taking materials from a tape that is not stored in a
variable. Keep the parsed section, and the tape, in variables for as long as
you use anything taken from them.

For a method such as the GENDF `cross_section`, the arguments are written as
variables so they are easy to change; the comment gives the valid values:

```python
mf3_mt18 = tape.MAT(9228).MF(3).MT(18).parse()

moment = 0  # int: 0 … 1
dilution = 0  # int: 0 … 2
value = mf3_mt18.cross_section(moment, dilution)
```

A method result that something is taken from is stored in a variable too,
because, like a parsed section, it does not keep alive what is taken from it:

```python
mf6_mt16 = tape.MAT(9437).MF(6).MT(16).parse()
reaction_product = mf6_mt16.reaction_product(1)

value = reaction_product.distribution.distributions[0].coefficients
```

Written as `mf6_mt16.reaction_product(1).distribution.distributions[0].coefficients`,
the coefficients read freed memory.

ACE data is reached from the table in the same way, with ACEtk:

```python
import ACEtk

table = ACEtk.ContinuousEnergyTable.from_file('/path/to/tape80')

value = table.cross_section_block.data[17].cross_sections
```

## Extracting arrays

The Values tab code turns ENDFtk sequences into numpy arrays (`[:]` gives a
Python list) and writes them as columns:

```python
cross_sections = np.array(mf3_mt18.cross_sections[:])
energies = np.array(mf3_mt18.energies[:])
table = np.column_stack([cross_sections, energies])
np.savetxt("values.txt", table, header="cross_sections energies")
```

## Plots

The Plot tab code reproduces the plot with the current scales and style:

```python
import ENDFtk
import matplotlib.pyplot as plt
import numpy as np

tape = ENDFtk.tree.Tape.from_file('/tmp/endfview-docs/data/n-Pu239.endf')
mf3_mt18 = tape.MAT(9437).MF(3).MT(18).parse()

y = np.array(mf3_mt18.cross_sections[:], dtype=float)
x = np.array(mf3_mt18.energies[:], dtype=float)

figure, axes = plt.subplots(layout="constrained")
axes.plot(x, y, "-", markersize=3)
axes.set_xscale("log")
axes.set_yscale("log")
axes.set_xlabel('energies\n(MAT9437 MF3 MT18)')
axes.set_ylabel('cross_sections\n(MAT9437 MF3 MT18)')
axes.grid(True, which="both", alpha=0.3)
plt.show()
```

With several series, each gets its own `x` and `y` arrays and a legend entry.
For example ENDF/B-VIII.1 U-235 fission next to the total cross section of an
ACE table:

```python
tape = ENDFtk.tree.Tape.from_file('/path/to/n-092_U_235.endf')
mf3_mt18 = tape.MAT(9228).MF(3).MT(18).parse()
table = ACEtk.ContinuousEnergyTable.from_file('/path/to/tape80')

y = np.array(mf3_mt18.cross_sections[:], dtype=float)
x = np.array(mf3_mt18.energies[:], dtype=float)
y_2 = np.array(table.principal_cross_section_block.total[:], dtype=float)
x_2 = np.array(table.principal_cross_section_block.energies[:], dtype=float)

figure, axes = plt.subplots(layout="constrained")
axes.plot(x, y, "-", markersize=3, label='cross_sections (MAT9228 MF3 MT18)')
axes.plot(x_2, y_2, "-", markersize=3, label='principal_cross_section_block.total (92235.10c)')
...
axes.legend()
```

ACE energies are in MeV. With "ACE energies in eV" checked in the Plot tab the
generated code converts them:

```python
x_2 = 1e+06 * np.array(table.principal_cross_section_block.energies[:], dtype=float)  # ACE energies: MeV → eV
```

## Covariance matrices

The Covariance tab code contains the functions it needs from
`covariance_math.py`, copied as source. ENDFview builds its own matrices with
the same functions, so the generated code is the code that produced the plot.
For the Pu-239 fission cross section correlation the script starts with the
functions `to_array`, `symmetric_from_upper`, `bin_index`, `ni_block`,
`union_sum`, `standard_deviation` and `correlation`, followed by:

```python
tape = ENDFtk.tree.Tape.from_file('/tmp/endfview-docs/data/n-Pu239.endf')
mf33_mt18 = tape.MAT(9437).MF(33).MT(18).parse()

components = mf33_mt18.reactions[0].explicit_covariances.to_list()
blocks = [ni_block(component) for component in components
          if component.LB in (1, 2, 3, 4, 5, 6)]
values, row_edges, column_edges = union_sum(blocks)

shown = correlation(values)
...
image = axes.pcolormesh(column_edges, row_edges, shown, cmap="RdBu_r",
                        norm=Normalize(-1.0, 1.0), shading="flat")
```

`values`, `row_edges` and `column_edges` are the matrix and its energy
boundaries as numpy arrays, ready for other uses (for example sampling or
uncertainty propagation).

For ERRORR output the matrix comes straight from ENDFtk and the energies from
the group structure in MF1 MT451:

```python
tape = ENDFtk.tree.GTape.from_file('/tmp/endfview-docs/data/u235-errorr-mf33.gendf')
mf1_mt451 = tape.MAT(9228).MF(1).MT(451).parse()
mf33_mt18 = tape.MAT(9228).MF(33).MT(18).parse()

values = np.array(mf33_mt18.covariance(102), dtype=float)
row_edges = column_edges = np.array(mf1_mt451.neutron_structure.to_list())
```

![Generated covariance code](images/covariance-code.png)

## How the code was checked

The generated code was run outside ENDFview and its results compared with what
ENDFview shows, after other sections had been parsed and garbage collected (to
expose any reference to freed memory):

| Code | Cases | Compared |
|---|---|---|
| reaching items | 563 items of every kind in ENDF, PENDF, fission yield, GROUPR and ERRORR files | values identical |
| method calls | GENDF `cross_section`, `matrix`, ERRORR `covariance` | results identical |
| Values tab | 12 | tables identical |
| ENDF text tab | 77 | text identical |
| Plot tab | 33 (line and step styles, linear and log axes, index x) | plotted data, scales and labels identical |
| Covariance tab | 432 (all matrices of Pu-239 MF31-35 and the ERRORR MF33/MF34 tapes, every view, both scales) | matrices, correlations and standard deviations identical |
