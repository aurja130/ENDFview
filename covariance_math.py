"""Covariance helpers that need only numpy and ENDFtk objects.

ENDFview builds its covariance matrices with these functions, and the Python
code it generates contains their source, so the generated code is the code
that produced the picture. Each function is self-contained apart from calls to
the other functions in this module.
"""

import numpy as np

RELATIVE_LB = (1, 2, 3, 4, 5, 6)


def to_array(view):
    """A numpy array from an ENDFtk sequence (or a list)."""
    return np.array(view.to_list() if hasattr(view, "to_list") else list(view), dtype=float)


def symmetric_from_upper(values, order):
    """Full symmetric matrix from an upper triangle stored by rows from the diagonal."""
    values = np.asarray(values, dtype=float)
    if values.size != order * (order + 1) // 2:
        raise ValueError(f"expected {order * (order + 1) // 2} upper-triangle values for "
                         f"order {order}, found {values.size}")
    matrix = np.zeros((order, order))
    rows, columns = np.triu_indices(order)
    matrix[rows, columns] = values
    matrix[columns, rows] = values
    return matrix


def bin_index(edges, points):
    """Index of the interval of ``edges`` containing each point; -1 outside."""
    index = np.searchsorted(edges, points, side="right") - 1
    index[(points < edges[0]) | (points >= edges[-1])] = -1
    return index


def ni_block(component):
    """One NI-type covariance component as a matrix on its own energy grid(s).

    Returns (values, row_edges, column_edges, lb). The meaning of LB follows the
    ENDF-6 manual, section 33.2.2.2 (LB=0-6 and 8) and section 35.2 (LB=7).
    """
    name = type(component).__name__
    lb = int(component.LB)
    if name == "SquareMatrix":  # LB=5 (MF31/33/34/40) and LB=7 (MF35)
        edges = to_array(component.energies)
        order = edges.size - 1
        values = to_array(component.values)
        if getattr(component, "is_symmetric", True):  # MF35 LB=7 is always symmetric
            matrix = symmetric_from_upper(values, order)
        else:
            matrix = values.reshape(order, order)
        return matrix, edges, edges, lb
    if name == "RectangularMatrix":  # LB=6
        rows = to_array(component.row_energies)
        columns = to_array(component.column_energies)
        matrix = to_array(component.values).reshape(rows.size - 1, columns.size - 1)
        return matrix, rows, columns, lb
    if name == "CovariancePairs":  # LB=0-4 and 8; the last F of a table is zero
        ek, fk = to_array(component.EK), to_array(component.FK)[:-1]
        if lb in (0, 1, 8):
            return np.diag(fk), ek, ek, lb
        if lb == 2:
            return np.outer(fk, fk), ek, ek, lb
        el, fl = to_array(component.EL), to_array(component.FL)[:-1]
        if lb == 3:
            return np.outer(fk, fl), ek, el, lb
        if lb == 4:
            union = np.union1d(ek, el)
            points = 0.5 * (union[:-1] + union[1:])
            k, l = bin_index(ek, points), bin_index(el, points)
            valid = (k >= 0) & (l >= 0)
            factor = np.where(valid, fk[np.maximum(k, 0)] * fl[np.maximum(l, 0)], 0.0)
            fl_column = np.where(valid, fl[np.maximum(l, 0)], 0.0)
            same_k = (k[:, None] == k[None, :]) & np.outer(valid, valid)
            return np.where(same_k, np.outer(factor, fl_column), 0.0), union, union, lb
        if lb == 9:
            raise ValueError("LB=9 short-range variances scale with the width of the user's "
                             "groups and have no matrix on their own grid")
    raise ValueError(f"{name} with LB={lb} is not an NI-type format handled here")


def union_sum(blocks):
    """Sum blocks from ni_block on the union of their energy grids.

    Every component is constant over its own intervals, so each union interval
    takes the value of the component interval that contains it.
    """
    rows = np.unique(np.concatenate([block[1] for block in blocks]))
    columns = np.unique(np.concatenate([block[2] for block in blocks]))
    row_points = 0.5 * (rows[:-1] + rows[1:])
    column_points = 0.5 * (columns[:-1] + columns[1:])
    total = np.zeros((rows.size - 1, columns.size - 1))
    for values, row_edges, column_edges, _ in blocks:
        row_index = bin_index(row_edges, row_points)
        column_index = bin_index(column_edges, column_points)
        expanded = values[np.ix_(np.maximum(row_index, 0), np.maximum(column_index, 0))]
        total += np.where(np.outer(row_index >= 0, column_index >= 0), expanded, 0.0)
    return total, rows, columns


def parameter_covariance(component):
    """MF32 covariance of resonance parameters stored as an upper triangle."""
    order = component.NPARB if hasattr(type(component), "NPARB") else component.NPAR
    return symmetric_from_upper(to_array(component.covariance_matrix), int(order))


def compact_correlation(component):
    """MF32 LCOMP=2 correlation matrix from its 1-based (I, J, correlation) triplets."""
    order = int(component.NNN)
    matrix = np.eye(order)
    rows = np.array(component.I.to_list(), dtype=int) - 1
    columns = np.array(component.J.to_list(), dtype=int) - 1
    values = to_array(component.correlations)
    matrix[rows, columns] = values
    matrix[columns, rows] = values
    return matrix


def standard_deviation(values):
    """Square root of the diagonal of a covariance matrix."""
    return np.sqrt(np.clip(np.diag(values), 0.0, None))


def correlation(values):
    """Correlation matrix; NaN where a variance is zero."""
    deviation = standard_deviation(values)
    scale = np.outer(deviation, deviation)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(scale > 0.0, values / scale, np.nan)
