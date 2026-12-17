"""Optional robust, integer-valued calibration of the 17-level RGB darkness curve."""
import numpy as np


def _features(raster, x, y, anchors):
    # One observation per cell. Held-out cells never enter the fit, even if two
    # user-provided anchor rectangles overlap.
    cells = {}
    hold = set()
    conflict = set()
    for a in anchors:
        text = a["text"]
        x0, base = float(a["x"]), float(a["base"])
        if not text or "\n" in text or "\r" in text or not base.is_integer():
            raise ValueError("Each anchor needs nonempty single-line text and an integer baseline.")
        quarter = round(x0 * 4)
        if abs(x0 * 4 - quarter) > 1e-6:
            raise ValueError("Anchor x must be on the quarter-pixel grid.")
        font = raster.line(text, phase=quarter % 4)
        right = x0 + float(np.sum(raster.advance(text)))
        # Keep both interpolation taps strictly inside this run. Render the run
        # together, so interpolation ACROSS its internal glyphs is retained.
        cols = np.flatnonzero((np.floor(x) >= np.ceil(x0) + 1) &
                              (np.ceil(x) < np.floor(right) - 1))
        rows = np.flatnonzero((y >= base - 0.94 * raster.size) &
                              (y < base + 0.24 * raster.size))
        u = np.rint((x[cols] - quarter // 4 + raster.left) * 16).astype(np.int64)
        v = np.rint((y[rows] - base + raster.base) * 16).astype(np.int64)
        for row, yy in zip(rows, v):
            for col, xx in zip(cols, u):
                key = (row, col)
                if a.get("holdout", False):
                    hold.add(key)
                i, dy = divmod(yy, 16)
                j, dx = divmod(xx, 16)
                if not (0 <= i < font.shape[0] - 1 and 0 <= j < font.shape[1] - 1):
                    continue
                w = np.outer([16-dy, dy], [16-dx, dx])
                phi = np.zeros(17, dtype=np.int64)
                np.add.at(phi, font[i:i+2, j:j+2].ravel(), w.ravel())
                if key in cells and not np.array_equal(cells[key], phi):
                    conflict.add(key)
                cells[key] = phi
    keys = [p for p in cells if p not in conflict]
    return (np.asarray([cells[p] for p in keys], dtype=np.int64).reshape(-1, 17),
            np.asarray(keys, dtype=np.int64).reshape(-1, 2),
            np.array([p in hold for p in keys], dtype=bool), len(conflict))


def _polish(A, b, z, seed):
    """Integer fit near the robust estimate, then compare to the supplied seed."""
    from scipy.optimize import Bounds, LinearConstraint, milp

    z = np.maximum.accumulate(np.clip(z, 0, 255))
    rounded = np.rint(z).astype(np.int64)
    fit_rows = np.abs(A @ z / 256 - (b - 0.5)) <= 1.5
    # ceil(A @ u / 256) == b iff 256*b-255 <= A @ u <= 256*b.
    eye = np.eye(16)
    M = A[fit_rows]
    Y = b[fit_rows] * 256
    mono = np.diff(eye, axis=0)
    constraints = [
        LinearConstraint(np.c_[M, np.zeros_like(M)], Y-255, Y),
        LinearConstraint(np.c_[mono, np.zeros_like(mono)], 0, np.inf),
        LinearConstraint(np.c_[eye, -eye], -np.inf, z),
        LinearConstraint(np.c_[-eye, -eye], -np.inf, -z),
    ]
    lb = np.r_[np.maximum(0, rounded-2), np.zeros(16)]
    ub = np.r_[np.minimum(255, rounded+2), np.full(16, 3)]
    res = milp(np.r_[np.zeros(16), np.ones(16)], integrality=np.r_[np.ones(16), np.zeros(16)],
               bounds=Bounds(lb, ub), constraints=constraints, options={"time_limit": 2.0})

    def score(u):
        err = np.abs((A @ u + 255) // 256 - b)
        return int(np.minimum(err, 3).sum()), int(np.count_nonzero(err)), float(np.abs(u-seed).sum())

    choices = [seed, rounded]
    if res.success:
        choices.append(np.rint(res.x[:16]).astype(np.int64))
    # With noise or bad anchors, an exact solution may not exist. Make only
    # local improvements in robust, quantized error without breaking monotonicity.
    u = min(choices, key=score).copy()
    for _ in range(4):
        prev = u.copy()
        for j in range(len(u)):
            best, value = score(u), u[j]
            for test in (value-1, value+1):
                if (u[j-1] if j else 0) <= test <= (u[j+1] if j < 15 else 255):
                    u[j] = test
                    if score(u) < best:
                        best, value = score(u), test
            u[j] = value
        if np.array_equal(u, prev):
            break
    return u, bool(res.success)


def fit(raster, lut, x, y, target, anchors):
    """Fit RGB darkness on known runs. x,y are absolute 1/16-pixel sample centers.

    Each anchor has x, base, text and optional holdout=true. Insufficient data
    returns the supplied LUT unchanged. Inspect stats before accepting a new fit.
    """
    from scipy.optimize import least_squares

    prior = np.asarray(lut, dtype=np.int64)
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    target = np.asarray(target, dtype=np.int64)
    if prior.shape != (17, 3) or prior[0].any() or (np.diff(prior, axis=0) < 0).any() or prior.max() > 255:
        raise ValueError("Expected a monotone 17x3 darkness LUT starting at zero.")
    if x.ndim != 1 or y.ndim != 1 or target.shape != (len(y), len(x), 3):
        raise ValueError("Expected one-dimensional x,y and target[ny,nx,3].")
    P, loc, hold, conflicts = _features(raster, x, y, anchors)
    obs = target[loc[:, 0], loc[:, 1]]
    informative = (~hold) & (P[:, 0] != 256)
    A, B = P[informative, 1:], obs[informative]
    rank = int(np.linalg.matrix_rank(A)) if len(A) else 0
    stats = {"rank": rank, "informative": len(A), "conflicting_cells": conflicts}

    def finish(result, status):
        stats["status"] = status
        for label, group in (("train", ~hold), ("holdout", hold)):
            summary = {"samples": int(group.sum())}
            for stage, curve in (("before", prior), ("after", result)):
                err = np.abs((P[group] @ curve + 255) // 256 - obs[group])
                summary[stage] = {"exact": int(np.all(err == 0, axis=1).sum()),
                                  "l1": int(err.sum()), "max": int(err.max(initial=0))}
            stats[label] = summary
        return result.copy(), stats

    if rank < 16 or len(A) < 48:
        return finish(prior, "insufficient_coverage")
    if np.array_equal((P[~hold] @ prior + 255) // 256, obs[~hold]):
        return finish(prior, "already_exact")

    F = A / 256.0
    result = prior.copy()
    stats["milp_feasible"] = []
    for c in range(3):
        b = B[:, c]
        z = prior[1:, c].astype(float)
        for loss, scale in (("soft_l1", 3.0), ("cauchy", 0.6)):
            z = least_squares(lambda u: F @ u - (b - 0.5), z, jac=lambda u: F.copy(),
                              loss=loss, f_scale=scale, bounds=(0, 255), max_nfev=80).x
        result[1:, c], feasible = _polish(A, b, z, prior[1:, c])
        stats["milp_feasible"].append(feasible)
    # Reject calibrations driven by a minority of cells or unsupported levels.
    close = np.all(np.abs((A @ result[1:] + 255) // 256 - B) <= 1, axis=1)
    stats["within_one"] = int(close.sum())
    if close.mean() < 0.7 or np.linalg.matrix_rank(A[close]) < 16:
        return finish(prior, "inconsistent_anchors")
    return finish(result, "unchanged" if np.array_equal(result, prior) else "fitted")
