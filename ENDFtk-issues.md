# ENDFtk issues found while building ENDFview

These are observations about the ENDFtk Python bindings made while writing
ENDFview. ENDFtk itself was not changed. Each item gives the evidence and,
where useful, the source location. File paths such as `src/ENDFtk/...`,
`python/src/...` and `examples/resources/...` are relative to the
[ENDFtk repository](https://github.com/njoy/ENDFtk).

Versions and data used:

- ENDFtk `develop` at commit `0204f1f7`, Python bindings built with Python 3.14
- the example files in ENDFtk's `examples/resources` and `python/test/resources`
- the complete ENDF/B-VIII.1 library (all 15 sublibraries, 5371 files, 116,986
  sections): every section was indexed and parsed with ENDFtk, and every
  covariance section (MF31-35, MF40) was read by ENDFview
- GROUPR and ERRORR output for U-235 produced with NJOY2016 (NEA NJOY course,
  module 7)

## Wrong values and crashes

### Objects do not keep their parent alive

Objects obtained from a parsed section, and from a tree object, refer to
memory owned by their parent but do not keep the parent alive. When the parent
is a temporary, the child silently reads freed memory or crashes the
interpreter.

```python
import ENDFtk
tape = ENDFtk.tree.Tape.from_file("examples/resources/n-Pu239.endf")

block = tape.MAT(9437).MF(33).MT(18).parse().reactions[0].explicit_covariances[0]
print(block.NE, len(block.values))     # 71480 0 (garbage; correct is 100 4950)

section = tape.MAT(9437).MF(33).MT(18).parse()
block = section.reactions[0].explicit_covariances[0]
print(block.NE, len(block.values))     # 100 4950
```

The same happens with the tree classes: taking a material from
`ENDFtk.tree.GTape.from_file(...).materials` without keeping the tape in a
variable and then parsing a section ended in a segmentation fault (exit code
139).

The chained form is natural to write (and is the form ENDFview first generated),
so this is easy to hit and hard to diagnose. pybind11's `keep_alive` /
`return_value_policy::reference_internal` on the properties and range types
returning references into the parent would prevent it.

Method results behave the same way. With the Pu-239 file above,

```python
section = tape.MAT(9437).MF(6).MT(16).parse()
coefficients = section.reaction_product(1).distribution.distributions[0].coefficients
print(coefficients[1])                 # [3.06e-315] (garbage; correct is [2.0])
```

while `product = section.reaction_product(1)` followed by
`product.distribution.distributions[0].coefficients` is correct. ENDFview
binds method results to a variable before taking anything from them.

### GENDF MF33 `NGN` is not initialised when a section has no matrices

ERRORR writes MF33 sections without any covariance matrix (for example MT805
and MT830 of the NJOY course U-235 tape, `NSMT` = 0). For these sections
`NGN`/`number_groups` returns an arbitrary value: 0 in a fresh process,
-2052142256 after other sections had been parsed. In
`src/ENDFtk/gsection/33g.hpp`, `readRecords` declares `int ngn;` and only
assigns it inside the loop over the matrices.

### GENDF MF6 `matrix()` contains values read past the records

For the GROUPR MF6 sections of the NJOY course U-235 tape (module 7, exercise
2c), `matrix(moment, dilution)` returned different values for the same
arguments in 258 of 279 matrices, depending on what had been parsed before;
the differing elements are denormal numbers or values such as 8477.378 (row
456, columns from 418 on for MT80). In `src/ENDFtk/gsection/6g.hpp`
(standard MF6 matrix), the loop over the outgoing groups runs from `IG2LO` up
to the incident group, while a record only holds `NG2 - 1` outgoing groups,
so `record.list()` is read past its end. The loop should stop after `NG2 - 1`
groups.

### `fission_width_degrees_freedom` returns the gamma width degrees of freedom

`python/src/section/2/151/UnresolvedEnergyIndependentLValue.python.cpp`,
lines 154-157:

```cpp
"fission_width_degrees_freedom",
[] ( const Component& self ) -> DoubleRange
   { return self.gammaWidthDegreesFreedom(); },
"The degrees of freedom for the gamma width"
```

The lambda calls `gammaWidthDegreesFreedom()` instead of
`fissionWidthDegreesFreedom()`, and the docstring is copied from the gamma
property.

### ACEtk: index arguments are not checked in release builds

Not ENDFtk, but the same family: ACEtk documents for its index arguments that
an out-of-range index raises an exception "(debug mode only)". In the usual
release build the check is compiled out (`#ifndef NDEBUG`), so
`table.cross_section_block.cross_section_data(0)` raised `std::bad_alloc` and
`cross_section_data(10**6)` crashed Python with a segmentation fault for the
NJOY course U-235 table. ENDFview only calls ACEtk methods with indices from
the ranges in `ace_indices.py`.

## Error reporting

- Every parse failure reaches Python as `RuntimeError` with the message
  `std::exception`. The explanation (for example "Encountered illegal LTHR
  value" and the line number) is only printed by the logger.
- The logger writes `[info]` and `[error]` lines to standard output, not
  standard error. Running a failing parse with `2>/dev/null` still prints them,
  and nothing is written to standard error.
- The output comes from C++, so `contextlib.redirect_stdout` does not capture
  it, and there is no way to set the log level from Python. ENDFview has to
  duplicate the process file descriptors to show users why a section failed.

Raising the logged message as the exception text (or a Python exception type
per error) would make the bindings much easier to use interactively.

## Data that cannot be read

### MF8 radionuclide production sections

Only MF8 MT454, MT457 and MT459 can be parsed. Every other MF8 section fails
with:

```
RuntimeError: Section 102 from file 8 is not an official ENDF section
```

The ENDF-6 manual defines these sections (chapter 8.2, "Radioactive Nuclide
Production", p. 172: MF8 sections for the MT of each reaction producing
radioactive nuclides). In ENDF/B-VIII.1 these are the only sections ENDFtk
cannot parse: 754 sections (618 in the neutron sublibrary, 135 photonuclear,
1 standards). `src/ENDFtk/file/8.hpp` (`readSection`, `default: throw`) and the
MF8 section variant only know MT454/457/459.

Parsing the whole file or material does not fail: the sections are dropped
without an error. For F-19 (`n-009_F_019.endf`) the tree lists MF8 MT16, 102,
103 and 107, `tape.MAT(925).MF(8).parse()` succeeds, and the parsed material's
MF8 contains no sections:

```python
tree = next(iter(tape.materials))
list(tree.MF(8).section_numbers)        # [16, 102, 103, 107]
parsed = tree.parse()
list(parsed.MF(8).MTs.to_list())        # []
```

Writing such a material back out loses its MF8 data.

### MF30 is skipped and dropped on output

`file::Type<30>` derives from `NotImplementedYet`: reading skips the records,
and `print()` "does nothing" (`src/ENDFtk/file/NotImplementedYet.hpp`). A
material that contains MF30 therefore loses it when it is parsed and written
again, without a warning. (No ENDF/B-VIII.1 file contains MF30.)

### Resonance formats

`src/ENDFtk/section/2/151/ResonanceRange.hpp` has no Adler-Adler (LRF=4) or
Hybrid R-Function (LRF=6) representation. Neither occurs in ENDF/B-VIII.1.

### NJOY ERRORR output for MF35

Running ERRORR for MF35 (NJOY course module 7, exercise 3c:
`errorr ... / 9228 34 2 1 1 / 0 293.6 / 0 35 1 1 -1 1e+6 /`) gives a tape
with MF1, MF5 and MF35. Opened with `ENDFtk.tree.GTape`:

- MF35: `RuntimeError: GENDF section from file 35 cannot be parsed yet`
- MF5 MT18: fails with `Encountered error when reading Base of Record`

The GROUPR tapes and the ERRORR tapes for MF33 and MF34 from the same
exercises parse without problems.

### GENDF MF33 has no IRELCO

`ENDFtk.MF34.GSection` exposes `IRELCO` (absolute or relative covariances),
`ENDFtk.MF33.GSection` does not, so a reader of ERRORR MF33 output cannot tell
whether the matrices are absolute or relative.

## API inconsistencies

- `ENDFtk.tree.Tape.materials` is a bidirectional view, so
  `tape.materials[0]` raises `TypeError: ... object is not subscriptable`,
  while the ranges of parsed objects are random access and can be indexed.
  `tape.materials.to_list()[0]` works.
- GENDF files must be opened with `ENDFtk.tree.GTape`; `ENDFtk.tree.Tape`
  indexes them (with "FEND record appears to be missing" messages) but their
  sections then fail to parse. There is no way to tell the two apart from the
  API.
- Properties have both an ENDF symbol and a descriptive name (`AWR` and
  `atomic_weight_ratio`), but nothing in the bindings says which names are
  aliases. Tools have to guess from equal docstrings and values, which the
  docstring errors below make unreliable.
- Some GENDF data is only reachable through methods with index arguments
  (`cross_section(moment, dilution)`, `covariance(mt)`), while the
  corresponding counts and the valid MTs are separate properties
  (`number_moments`, `secondary_reactions`).
- The generated stubs (`build/python/*.pyi`) give `-> ...` as the return type
  of 1062 of the 3380 properties, including those returning ranges (for
  example `MF3.File.MTs`), so the stubs cannot tell users or tools what these
  return.

## Documentation errors

Property docstrings that describe a different quantity than the property
returns:

| Class | Property | Docstring | Returns |
|---|---|---|---|
| `CovariancePairs` | `first_array_energies` | The F values from the first array | the energies (same as `EK`) |
| `CovariancePairs` | `second_array_energies` | The F values from the second array | the energies (same as `EL`) |
| `MF3.Section`, `MF9.ReactionProduct`, `MF10.ReactionProduct` | `reaction_qvalue` | The mass difference Q value | QI (Fe-56 MF3 MT51: QM = 0, `reaction_qvalue` = -846778) |
| MF32 `Compact*`, `General*` (except Reich-Moore), `Limited*` | `spin` | The scattering radius | the target spin |
| `MF32.MT151.UnresolvedRelativeCovariances` | `AP`, `scattering_radius` | The target spin | the scattering radius |
| `MF32.MT151.UnresolvedRelativeCovariances` | `spin` | The scattering radius | the target spin |
| `MF32.MT151.ShortRangeReichMooreBlock` | `GFB` | The first fission widths | the second fission widths |
| `MF32.MT151.LCOMP2.ParticlePairs` | `charge_particle_A` | The mass of the first particle | the charge |
| `MF2.MT151.UnresolvedEnergyIndependentLValue` | `fission_width_degrees_freedom` | The degrees of freedom for the gamma width | see the bug above |
| `MF6.LAW5.NuclearAmplitudeExpansion` | `A`, `AI`, `AR`, `interference_coefficients`, `real_interference_coefficients`, `imaginary_interference_coefficients` | The interference coefficients (all six) | three different arrays that the docstrings do not distinguish |
| `MF7.MT2.Section` | `scattering_law` | The LTHR flag (coherent or incoherent elastic scattering) | the scattering law object |

Class docstrings that name the wrong file or representation:

| Class | Docstring |
|---|---|
| `MF35.File` | MF35 file - covariances for angular distributions (MF35 holds energy distribution covariances) |
| `MF32.MT151.LimitedMultiLevelBreitWigner` | MF32 MT151 section - Single level Breit-Wigner ... |
| `MF14.TabulatedDistributions` | MF4 section - ... |
| `MF26.DiscreteTwoBodyScattering`, `MF26.EnergyTransfer` | MF6 section - ... |
| `MF32.MT151.LCOMP2.SpinGroup` | MF2 MT151 section - ... |

Spelling: "covaraince" in `MF33.GSection.covariance` and in the constructor
docstrings of `MF32.MT151.LCOMP1.CovarianceMatrix`,
`ShortRangeBreitWignerBlock`, `ShortRangeReichMooreBlock` and
`UnresolvedCovarianceMatrix`.

## Behaviour that was surprising but correct

- ERRORR output contains one-line MF33 sections (a header with no covariance
  blocks) for MT52, MT53 and higher in exercise 3a; ENDFtk parses these as
  sections with no secondary reactions.
- In ENDF/B-VIII.1 every MF31-35 and MF40 section parsed, and all 9748
  covariance matrices ENDFview builds from them (including 1974 LB=6
  cross-reaction blocks and sums of up to four blocks) were built without
  error.
