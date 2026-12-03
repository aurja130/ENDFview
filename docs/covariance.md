# Covariances

ENDFview builds covariance matrices only from data that ENDFtk already reads;
it does not extend ENDFtk. This page describes how each matrix is built and
what is left out. Section numbers refer to the ENDF-6 formats manual
(ENDF-102, 2023 edition).

## MF31, MF33, MF34 and MF40

Each section holds subsections for pairs of reactions (MT, MT1); MF34 holds
them per pair of Legendre orders (L, L1). A subsection consists of NI-type
sub-subsections, each with an LB flag that defines how its numbers become a
covariance contribution (manual 33.2.2.2). Every NI-type component is constant
over the energy intervals of its own table(s), so it can be written as a matrix
on its own grid:

| LB | ENDFtk class | Matrix on its own grid | Type |
|---|---|---|---|
| 0 | `CovariancePairs` | diag(F_k) | absolute |
| 1 | `CovariancePairs` | diag(F_k) | relative |
| 2 | `CovariancePairs` | F_k F_k′ | relative |
| 3 | `CovariancePairs` | F_k F_l, rows on the E_k table, columns on the E_l table | relative |
| 4 | `CovariancePairs` | F_k F_l F_l′ on the union of both tables, where both energies are in the same E_k interval | relative |
| 5 | `SquareMatrix` | F_k,k′ (upper triangle by rows if LS=1, full by rows if LS=0) | relative |
| 6 | `RectangularMatrix` | F_k,l with separate row and column grids | relative |
| 8 | `CovariancePairs` | diag(F_k) | absolute short-range variance |

The last F of an E-table belongs to no interval (it is zero) and is not used.

The covariance of a subsection is the sum of its components. ENDFview forms the
union of the components' energy boundaries and gives each union interval the
value of the component interval that contains it. This is exact: the manual's
P and S operators make each component constant within its intervals.

Rules for the sum:

- Relative components (LB=1-6) are summed.
- If a subsection has only LB=0 components, they are summed instead (absolute).
  LB=0 components next to relative ones are left out, because adding absolute
  and relative covariances needs the cross sections from MF3.
- LB=8 and LB=9 components are left out of sums. Their contribution to a
  group variance depends on the width of the user's groups (manual 33.2.2.2),
  so they have no fixed matrix.
- NC-type (derived) sub-subsections, which define a covariance through other
  reactions (e.g. MT2 = MT1 - other reactions), are not reconstructed. A
  subsection with only NC-type data is listed with that explanation.

When a subsection has more than one component, each component is also offered
on its own grid, so their contributions can be compared.

The line above the plot lists what was summed and what was left out.

## MF35

Each subsection gives an absolute covariance matrix (LB=7) of the bin
probabilities of the outgoing energy distribution for one incident energy
range E1-E2 (manual 35.2), stored as an upper triangle. ENDFview offers one
matrix per range.

## MF32

Resonance parameter covariances are shown against the parameter index, as
given in the file:

| Data | Matrix |
|---|---|
| LCOMP=1 short-range blocks (Breit-Wigner, Reich-Moore) | absolute covariance of the resonance parameters; hovering names the parameter (ER, GN, GG, GF/GFA, GFB) and resonance energy |
| LCOMP=1 R-matrix limited covariance matrix | absolute covariance |
| unresolved resonance region | relative covariance of the average parameters |
| LCOMP=2 compact correlation matrices | correlation (the uncertainties are listed with the parameters) |

Parameters with zero variance have no correlation; they are blank in the
correlation plot.

## GENDF and ERRORR

ERRORR output contains group covariance matrices that ENDFtk returns directly:
`covariance(mt)` for MF33 and `angular_covariance` for MF34. ENDFview plots
them on the group boundaries from MF1 MT451 of the same material. ENDFtk does
not say whether ERRORR MF33 matrices are relative or absolute (MF34 has
`IRELCO`), so they are labelled "covariance (relative or absolute per ERRORR)";
ERRORR writes relative covariances unless asked otherwise.

ENDFtk cannot parse ERRORR MF35 output, so those matrices cannot be shown.

## Views

| View | Shown |
|---|---|
| Covariance | the matrix, with a colour scale centred on zero |
| Correlation | C_ij / (σ_i σ_j), on a fixed −1 to 1 scale; blank where a variance is zero |
| Standard deviation | σ_i = √C_ii per interval, in % for relative covariances |

Correlations and standard deviations need a covariance of one quantity with
itself on one grid. For a cross-reaction block (MT ≠ MT1) the variances of the
second reaction are in another section, so only the covariance is shown.

## Checks

Every covariance section in the ENDF/B-VIII.1 library (all sublibraries) was
processed: 9748 matrices were built without error, covering LB=0, 1, 2, 5, 6,
7 and 8 and sums of up to four components. 114 MF33 and 66 MF31 subsections
contain only NC-type data. LB=3 and LB=4 do not occur in ENDF/B-VIII.1; their
implementation was checked against the ENDFtk test data (LB=3) and against a
direct evaluation of the manual's formula (LB=4).
