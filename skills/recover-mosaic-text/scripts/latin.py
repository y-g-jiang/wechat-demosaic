"""Bounded proportional-text search over a known gap between full-width runs."""

import string
from math import floor

import numpy as np


def search(raster, lut, x, y, target, start, end, alphabet="letters",
           limit=30000, tolerance=0):
    """Find zero/low residual strings without a language model.

    x is absolute and y is relative to the baseline, both quantized to 1/16 px.
    target[ny,nx,3] and lut[17,3] are RGB *darkness*, not color. Pass the true
    start and next glyph's origin rounded to 1/4 px. Only interior cells count.
    Re-render each completed line to check edges and width ties. The limit is a
    budget of surviving prefixes (including completed words), not word length.
    For a non-quarter start, overlapping/tied taps remain provisional.
    """
    letters = {"letters": string.ascii_letters, "ascii": string.printable[:94] + " ",
               "digits": string.digits, "alnum": string.ascii_letters + string.digits}
    alphabet = "".join(dict.fromkeys(letters.get(alphabet, alphabet)))
    if not alphabet or any(c not in letters["ascii"] for c in alphabet):
        raise ValueError("Use letters, digits, alnum, ascii, or literal printable ASCII")
    if not (start < end and limit > 0 and tolerance >= 0):
        raise ValueError("Expected start < end, limit > 0 and tolerance >= 0")
    lut = np.asarray(lut, dtype=np.int32)
    if lut.shape != (17, 3) or np.any(np.diff(lut, axis=0) < 0):
        raise ValueError("Need a non-decreasing 17 by 3 darkness table")
    x = np.rint(np.asarray(x) * 16).astype(np.int32)
    y = np.rint(np.asarray(y) * 16).astype(np.int32)
    target = np.asarray(target, dtype=np.int32)
    if target.shape != (len(y), len(x), 3):
        raise ValueError("Need target[ny,nx,3]")
    # Avoid contributions from the full-width neighbors, even across a cell.
    end = round(end * 4) / 4
    safe_x = (x // 16 >= floor(start) + 1) & ((x + 15) // 16 < floor(end))
    safe_y = (y // 16 >= -raster.base) & (y // 16 + 1 < raster.side - raster.base)
    ref = target[np.ix_(safe_y, safe_x)].reshape(-1, 3)
    result = {"matches": [], "truncated": False, "visited": 0, "cells": len(ref)}
    if not len(ref):
        result.update(truncated=True, reason="No interior samples")
        return result

    # Cache only the four taps at each observed position, never full canvases.
    X, Y = np.meshgrid(x[safe_x], y[safe_y])
    X, Y = X.reshape(-1, 1), Y.reshape(-1, 1)
    u = np.array([0, 1, 0, 1], dtype=np.int32)
    v = np.array([0, 0, 1, 1], dtype=np.int32)
    weight = (16 - abs(X % 16 - u * 16)) * (16 - abs(Y % 16 - v * 16))
    px = X // 16 + u + raster.left
    py = Y // 16 + v + raster.base
    xmax = ((X + 15) // 16).ravel()

    def predict(levels):
        return ((lut[levels] * weight[..., None]).sum(axis=-2, dtype=np.int32) + 255) // 256

    def taps(bitmap, origin):
        j = px - origin
        return bitmap[..., py, j.clip(0, bitmap.shape[-1] - 1)] * (
            (j >= 0) & (j < bitmap.shape[-1]))

    advances = np.asarray(raster.advance(alphabet), dtype=np.float64)
    if not np.all(advances > 0):
        raise ValueError("All advance widths must be positive")
    glyphs = np.asarray([raster.glyphs(alphabet, k) for k in range(4)])
    ink = np.flatnonzero(np.any(glyphs, axis=(0, 1, 2)))
    overhang = (int(ink.min()) - raster.left) if ink.size else 0
    eps = 1e-7
    lo, hi = end - 0.125 - eps, end + 0.125 + eps
    first = round(start * 4)
    empty = np.zeros_like(px, dtype=np.uint8)
    stack = [("", start, empty, np.zeros(len(ref), dtype=bool))]
    while stack and result["visited"] < limit:
        word, pos, prev, uncertain = stack.pop()
        result["visited"] += 1
        if pos >= lo:
            if word and pos <= hi:
                # The earlier run may shift the next character by a residual
                # fraction of 1/4 px. Do not round that residual away.
                if abs(first / 4 - start) > eps:
                    result["matches"].append(word)
                    result["needs_whole_line"] = True
                    continue
                # Whole-run rasterization resolves overlap and phase rounding.
                whole = raster.line(word, phase=first % 4)
                err = predict(taps(whole, first // 4)) - ref
                if np.all(np.abs(err) <= tolerance):
                    result["matches"].append(word)
            continue

        nxt = pos + advances
        viable = np.flatnonzero((nxt <= hi) & ((nxt >= lo) | (nxt + advances.min() <= hi)))
        if not viable.size:
            continue
        q = round(pos * 4)
        layer = taps(glyphs[q % 4, viable], q // 4)
        combined = np.maximum(prev, layer)
        # Overlapping strokes can blend differently in a run than as isolated
        # glyphs. Defer those samples to the final full-run rasterization.
        defer = uncertain | np.any((prev != 0) & (layer != 0) & (weight != 0), axis=-1)
        if abs(abs(q - pos * 4) - 0.5) < eps:
            alt = 2 * floor(pos * 4) + 1 - q
            other = taps(glyphs[alt % 4, viable], alt // 4)
            defer |= np.any((layer != other) & (weight != 0), axis=-1)
        err = predict(combined) - ref
        # Future letters cannot lighten existing strokes. Once the rightmost
        # tap is left of any possible future ink, it cannot darken either.
        first_future = np.floor(nxt[viable] - 0.125 - eps).astype(int) + overhang
        sealed = (xmax < first_future[:, None]) | (nxt[viable, None] >= lo)
        bad = (err.max(axis=-1) > tolerance) | (sealed & (err.min(axis=-1) < -tolerance))
        for j in np.flatnonzero(~np.any(bad & ~defer, axis=-1))[::-1]:
            k = viable[j]
            stack.append((word + alphabet[k], nxt[k], combined[j].copy(), defer[j].copy()))
    result["truncated"] = bool(stack)
    return result

