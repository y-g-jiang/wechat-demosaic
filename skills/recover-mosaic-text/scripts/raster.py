"""Windows DirectWrite glyph coverage for known-font, single-line LTR text.

No layout engine is invoked. One Unicode scalar maps to one native glyph.
Advance widths come from design metrics, without kerning or font fallback.
"""
import ctypes as C
import math
import os
from pathlib import Path
import uuid

import numpy as np

P, I, U, F = C.c_void_p, C.c_int32, C.c_uint32, C.c_float
_IID_FACTORY2 = uuid.UUID("0439fc60-ca44-4994-8dee-3a9af7b732ec").bytes_le
_COVERAGE = np.rint(np.arange(256) * (16 / 255)).astype(np.uint8)


def charset(full=True):
    """Common first, then the remainder of U+4E00..9FFF. Exclude narrow ellipsis."""
    common = bytes(x for a in range(176, 216) for b in range(161, 255)
                   for x in (a, b)).decode("gb2312", errors="ignore")
    common += "嗯呗噢诶艹，。？！、～（）“”‘’：；　"
    if full:
        common += "".join(map(chr, range(0x4e00, 0xa000)))
    return "".join(dict.fromkeys(common))


class _Run(C.Structure):
    _fields_ = [("face", P), ("size", F), ("count", U), ("indices", P),
                ("advances", P), ("offsets", P), ("sideways", I), ("bidi", U)]


def _check(result, where):
    if result < 0:
        raise RuntimeError(f"{where} failed, HRESULT 0x{result & 0xffffffff:08x}")


def _call(obj, slot, types, *args, ret=I):
    # COM vtable slots include the three IUnknown methods at the start.
    if not obj:
        raise RuntimeError("DirectWrite object is closed")
    address = C.cast(obj, C.POINTER(C.POINTER(P)))[0][slot]
    return C.WINFUNCTYPE(ret, P, *types)(address)(obj, *args)


def _release(obj):
    if obj:
        _call(obj, 2, (), ret=U)
        obj.value = None


def _phase(phase):
    if phase not in (0, 1, 2, 3):
        raise ValueError("phase must be in 0..3 quarter-pixel units")
    return float(phase) * 0.25


class Raster:
    """One DirectWrite face. Use with Raster(...) as r, or call close()."""

    def __init__(self, size=22, font=None, index=0, mode=5, grid=0):
        if os.name != "nt":
            raise OSError("DirectWrite requires Windows")
        if size != int(size) or not 4 <= size <= 256:
            raise ValueError("size must be an integer in 4..256 pixels")
        if mode not in (1, 2, 3, 4, 5) or grid not in (0, 1, 2):
            raise ValueError("Invalid DirectWrite rendering mode or grid-fit mode")
        self.size, self.index, self.mode, self.grid = int(size), int(index), int(mode), int(grid)
        self.left = max(3, math.ceil(self.size / 4))
        self.base = self.size + math.ceil(self.size / 3)
        self.side = self.base + math.ceil(self.size * 0.45)
        path = Path(font or "msyh.ttc")
        if path.parent == Path(".") and (font is None or not path.is_file()):
            path = Path(os.environ["WINDIR"]) / "Fonts" / path
        self.font = str(path.resolve(strict=True))
        self._factory, self._file, self._face = P(), P(), P()
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def _open(self):
        create = C.WinDLL("dwrite.dll", winmode=0x800).DWriteCreateFactory
        create.argtypes, create.restype = (I, P, P), I
        _check(create(0, _IID_FACTORY2, C.byref(self._factory)), "DWriteCreateFactory2")
        _check(_call(self._factory, 7, (C.c_wchar_p, P, P), self.font,
                     None, C.byref(self._file)), "CreateFontFileReference")
        supported, filetype, facetype, count = I(), I(), I(), U()
        _check(_call(self._file, 5, (P, P, P, P), C.byref(supported), C.byref(filetype),
                     C.byref(facetype), C.byref(count)), "Analyze font")
        if not supported.value or not 0 <= self.index < count.value:
            raise ValueError(f"Unsupported face {self.index} in {self.font} ({count.value} faces)")
        _check(_call(self._factory, 9, (I, U, P, U, I, P), facetype.value, 1,
                     C.byref(self._file), self.index, 0, C.byref(self._face)), "CreateFontFace")
        metrics = (C.c_uint16 * 10)()
        _call(self._face, 8, (P,), C.byref(metrics), ret=None)
        self.units = int(metrics[0])

    def close(self):
        for name in ("_face", "_file", "_factory"):
            _release(getattr(self, name, None))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def __del__(self):
        self.close()

    def _indices(self, text):
        if not isinstance(text, str):
            raise TypeError("Expected a Unicode string")
        ids = np.fromiter(map(ord, text), dtype=np.uint32, count=len(text))
        indices = np.empty(len(text), dtype=np.uint16)
        if len(ids):
            _check(_call(self._face, 11, (P, U, P), ids.ctypes.data,
                         len(ids), indices.ctypes.data), "GetGlyphIndices")
        return indices

    def supports(self, text):
        """Filter absent glyphs before counting candidates for non-default faces."""
        return self._indices(text) != 0

    def _advances(self, indices):
        m = np.empty((len(indices), 7), dtype=np.int32)
        if len(indices):
            _check(_call(self._face, 10, (P, U, P, I), indices.ctypes.data,
                         len(indices), m.ctypes.data, 0), "GetDesignGlyphMetrics")
        return m[:, 1].astype(np.float64) * (self.size / self.units)

    def advance(self, text):
        return self._advances(self._indices(text))

    def _draw(self, indices, steps, dx, width):
        if width * self.side > 2**31 - 1:
            raise ValueError("Text line is too wide for an alpha texture")
        if not len(indices):
            return np.zeros((self.side, width), dtype=np.uint8)
        run = _Run(self._face, self.size, len(indices), indices.ctypes.data,
                   steps.ctypes.data, None, 0, 0)
        texture = P()
        try:
            # Factory2, natural measuring, grayscale AA. The coverage LUT is
            # applied separately by the image model, before interpolation.
            _check(_call(self._factory, 30, (P, P, I, I, I, I, F, F, P),
                         C.byref(run), None, self.mode, 0, self.grid, 1,
                         self.left + dx, self.base, C.byref(texture)),
                   "CreateGlyphRunAnalysis")
            rect = (I * 4)(0, 0, width, self.side)
            data = np.empty((self.side, width), dtype=np.uint8)
            _check(_call(texture, 4, (I, P, P, U), 0, C.byref(rect),
                         data.ctypes.data, data.nbytes), "CreateAlphaTexture")
            return _COVERAGE[data]
        finally:
            _release(texture)

    def glyphs(self, text, phase=0):
        """Independent, padded glyph tiles in input order. Values are 0..16."""
        dx = _phase(phase)
        ids = self._indices(text)
        tiles = np.empty((len(ids), self.side, self.side), dtype=np.uint8)
        batch = min(64, 4096 // self.side)
        steps = np.full(batch, self.side, dtype=np.float32)
        for start in range(0, len(ids), batch):
            part = ids[start:start + batch]
            alpha = self._draw(part, steps, dx, self.side * len(part))
            tiles[start:start + len(part)] = alpha.reshape(self.side, len(part), self.side).transpose(1, 0, 2)
        return tiles

    def line(self, text, phase=0):
        """Render actual advances in one pass to preserve boundary effects."""
        dx = _phase(phase)
        if "\n" in text or "\r" in text:
            raise ValueError("Render one line at a time")
        ids = self._indices(text)
        steps = self._advances(ids)
        width = math.ceil(steps.sum() + dx) + 2 * self.left
        return self._draw(ids, steps.astype(np.float32), dx, width)

