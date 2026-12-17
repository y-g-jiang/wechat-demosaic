"""Estimate a full-frame pixelation grid and Windows WeChat green message layout.

Coordinates are in the uncropped raster, except box=[col0,row0,col1,row1]
which uses half-open mosaic-cell indices. The estimates are starting points,
not evidence that a given text or font is correct.
"""
import numpy as np
from scipy import ndimage as ndi


def _axis_votes(edges):
    """Reward periodic boundaries; charge for chance matches on finer grids."""
    span = len(edges) + 1
    x = np.flatnonzero(edges)
    if len(x) < 2:
        return []
    weights = edges[x].astype(float)
    weights /= weights.sum()
    choices = np.arange(2, span // 3 + 1)
    scores = []
    for start in range(0, len(choices), 96):
        count = choices[start:start+96]
        spacing = span / count
        phase = (x[None, :] + 1) / spacing[:, None]
        distance = (phase - np.rint(phase)) * spacing[:, None]
        mass = np.exp(-.5 * (distance / 1.1)**2) @ weights
        scores.extend(zip(count, mass - 1.75/spacing))
    return [[int(n), round(float(v), 4)] for n, v in
            sorted(scores, key=lambda p: p[1], reverse=True)[:5]]


def _regions(mask, size):
    # Close dark holes at the scale of one typical mosaic cell.
    kernel = 2 * round(size / 4.4) + 1
    inside = ndi.maximum_filter(mask, size=kernel)
    labels, _ = ndi.label(ndi.minimum_filter(inside, size=kernel))
    boxes = []
    for i, (ys, xs) in enumerate(ndi.find_objects(labels), 1):
        if ys.stop - ys.start < size or xs.stop - xs.start < size:
            continue
        region = labels[ys, xs] == i
        if region.mean() < .55 or mask[ys, xs].mean() < .25:
            continue
        # Suppress speech tails, small protrusions and rounded corners.
        cols, rows = region.sum(0), region.sum(1)
        x = np.flatnonzero(cols > .86 * cols.max()) + xs.start
        y = np.flatnonzero(rows > .60 * rows.max()) + ys.start
        if x[-1] - x[0] >= size and y[-1] - y[0] >= size:
            boxes.append((int(x[0]), int(y[0]), int(x[-1]+1), int(y[-1]+1)))
    return sorted(boxes, key=lambda a: (a[1], a[0])), inside


def detect(im, size=22, grid=None):
    """Return grid, bubbles and diagnostics. Optional grid is (nx, ny)."""
    arr = np.asarray(im)
    if arr.ndim != 3 or arr.shape[2] < 3 or size < 4:
        raise ValueError("Need an RGB image and a positive pixel font size >=4")
    size = int(size)
    h, w = arr.shape[:2]
    r, g, b = arr[:, :, :3].astype(np.int16).transpose(2, 0, 1)
    mask = (g - r > 20) & (np.abs(r-b) < 18)
    rects, inside = _regions(mask, size)
    if not rects:
        inside = np.ones_like(mask)
    xe = ((np.abs(np.diff(g, axis=1)) > 10) & inside[:, 1:]).sum(0)
    ye = ((np.abs(np.diff(g, axis=0)) > 10) & inside[1:]).sum(1)
    votes = [_axis_votes(a) for a in (xe, ye)]
    warnings = []
    if grid is None:
        if any(not v for v in votes):
            raise ValueError("Insufficient block edges to estimate the grid. Supply grid and layout manually.")
        nx, ny = (v[0][0] for v in votes)
        if any(v[0][1] < .25 or (len(v) > 1 and v[0][1] - v[1][1] < .035) for v in votes):
            warnings.append("Weak or ambiguous grid; inspect axis votes and test nearby shapes.")
    else:
        nx, ny = map(int, grid)
    if not (1 <= nx <= w and 1 <= ny <= h):
        raise ValueError("Grid counts must be positive and fit inside the image.")
    if not rects:
        warnings.append("No green chat bubble detected. Provide a manual layout.")
    X = (np.arange(nx)+.5) * w/nx - .5
    Y = (np.arange(ny)+.5) * h/ny - .5
    sampled = g[np.ix_(np.rint(Y).astype(int), np.rint(X).astype(int))]
    # Empirical desktop layout ratios in em. They are deliberately kept
    # separate from the edge votes, so a manual grid can use the same logic.
    pitch = round(size * 1.36)
    hpad, vpad = round(.55 * size), round(.36 * size)
    bubbles = []
    for left, top, right, bottom in rects:
        nlines = max(1, round((bottom-top-2*vpad) / pitch))
        x = left + hpad
        body = right - left - 2*hpad
        if body < .5*size:
            continue
        base = int((top + bottom - (nlines-1)*pitch)/2 + .32*size + .5)
        lo, hi = map(int, np.searchsorted(X, [x-1, x+body]))
        if lo >= hi:
            continue
        cap = max(1, round(body / size))
        lengths = []
        y0, y1 = None, None
        for j in range(nlines):
            baseline = base + j*pitch
            start, end = map(int, np.searchsorted(Y, [baseline-.91*size, baseline+.23*size]))
            if y0 is None:
                y0 = start
            y1 = end
            patch = sampled[start:end, lo:hi]
            if not patch.size:
                lengths.append(cap)
                continue
            # The final row can be much shorter. A punctuation mark or
            # blank character may contribute no ink at the sampling sites.
            active = np.nonzero(patch.min(0) < sampled[start:end, lo:hi].max()-3)[0]
            if not active.size:
                lengths.append(cap)
                warnings.append(f"Unresolved row near baseline {baseline}; verify length.")
                continue
            last = X[lo+active[-1]]
            n = max(1, int(np.floor((last-x)/size))+1)
            if last >= x+body-size or n >= cap:
                n = cap
            lengths.append(n)
        if y1 > y0:
            bubbles.append(dict(x=x, base=base, pitch=pitch, lengths=lengths,
                                box=[lo, y0, hi, y1]))
    return dict(grid=[nx,ny], bubbles=bubbles,
                diagnostics=dict(votes_x=votes[0], votes_y=votes[1],
                                 rectangles=rects, warnings=warnings,
                                 units="lengths are full-width estimates; refine mixed Latin and trailing punctuation"))

