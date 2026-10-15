"""Slide readers. Coordinates are level-0 pixels; regions outside the slide come back white.

* `OpenSlideReader` - whole-slide images through openslide-python (optional dependency).
* `ImageReader`     - ordinary images (PNG/JPEG/TIFF) or in-memory PIL images; handy for tests, demos and
                      exported regions. Large images need `Image.MAX_IMAGE_PIXELS` raised by the caller.
* `SlideSet`        - a catalogue of slides (id -> path, mpp) that opens the right reader per file.

Catalogue format (JSON):
    {"slides": [{"id": "S-01", "patient": "P-01", "split": "dev", "path": "S-01.ndpi", "mpp": 0.2304}]}
`path` is resolved against `slides_dir` (or the catalogue's folder); `mpp` may be omitted for OpenSlide
files that carry it.
"""
from __future__ import annotations

import json
import os
from typing import Protocol

from PIL import Image

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
WSI_EXT = {".ndpi", ".svs", ".tif", ".tiff", ".scn", ".mrxs", ".vms", ".vmu", ".bif", ".svslide"}


class Reader(Protocol):
    def dimensions(self) -> tuple[int, int]: ...
    def mpp(self) -> float | None: ...
    def read(self, x0: int, y0: int, w: int, h: int) -> Image.Image: ...
    def read_scaled(self, x0: int, y0: int, w: int, h: int, out_w: int, out_h: int) -> Image.Image: ...
    def thumbnail(self, max_px: int) -> Image.Image: ...


class ImageReader:
    def __init__(self, image, mpp: float | None = None):
        self.im = image if isinstance(image, Image.Image) else Image.open(image)
        self.im = self.im.convert("RGB")
        self._mpp = mpp

    def dimensions(self):
        return self.im.size

    def mpp(self):
        return self._mpp

    def read(self, x0, y0, w, h):
        out = Image.new("RGB", (int(w), int(h)), (255, 255, 255))
        W, H = self.im.size
        bx0, by0, bx1, by1 = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
        if bx1 > bx0 and by1 > by0:
            out.paste(self.im.crop((bx0, by0, bx1, by1)), (bx0 - x0, by0 - y0))
        return out

    def read_scaled(self, x0, y0, w, h, out_w, out_h):
        im = self.read(x0, y0, w, h)
        return im if (out_w, out_h) == (w, h) else im.resize((int(out_w), int(out_h)), Image.LANCZOS)

    def thumbnail(self, max_px):
        t = self.im.copy()
        t.thumbnail((max_px, max_px), Image.LANCZOS)
        return t


class OpenSlideReader:
    def __init__(self, path: str, mpp: float | None = None):
        try:
            import openslide  # type: ignore
        except ImportError as e:  # pragma: no cover - depends on the environment
            raise RuntimeError("openslide-python is needed for %s (pip install 'pathrounds[openslide]')" % path) from e
        self.osr = openslide.OpenSlide(path)
        self._mpp = mpp
        if self._mpp is None:
            v = self.osr.properties.get(openslide.PROPERTY_NAME_MPP_X)
            self._mpp = float(v) if v else None

    def dimensions(self):
        return self.osr.dimensions

    def mpp(self):
        return self._mpp

    def _rgb(self, im):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, im).convert("RGB")

    def read(self, x0, y0, w, h):
        return self._rgb(self.osr.read_region((int(x0), int(y0)), 0, (int(w), int(h))))

    def read_scaled(self, x0, y0, w, h, out_w, out_h):
        ds = max(w / out_w, h / out_h)
        lvl = self.osr.get_best_level_for_downsample(ds + 0.01)
        f = self.osr.level_downsamples[lvl]
        im = self._rgb(self.osr.read_region((int(x0), int(y0)), lvl, (int(round(w / f)), int(round(h / f)))))
        return im.resize((int(out_w), int(out_h)), Image.LANCZOS)

    def thumbnail(self, max_px):
        return self._rgb(self.osr.get_thumbnail((max_px, max_px)))


def open_reader(path: str, mpp: float | None = None):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXT:
        return ImageReader(path, mpp)
    try:
        return OpenSlideReader(path, mpp)
    except RuntimeError:
        if ext in (".tif", ".tiff"):
            return ImageReader(path, mpp)
        raise


class SlideSet:
    """Catalogue of slides; readers are opened lazily and cached."""

    def __init__(self, slides: list[dict], slides_dir: str | None = None, pattern: str = "{id}.ndpi", readers: dict | None = None):
        self.slides = {s["id"]: dict(s) for s in slides}
        self.slides_dir = slides_dir
        self.pattern = pattern
        self._readers: dict = dict(readers or {})

    @classmethod
    def from_catalog(cls, path: str, slides_dir: str | None = None, pattern: str = "{id}.ndpi"):
        with open(path, encoding="utf-8") as f:
            cat = json.load(f)
        return cls(cat["slides"], slides_dir or os.path.dirname(os.path.abspath(path)), pattern)

    def ids(self, splits=None) -> list[str]:
        want = set(splits) if splits else None
        return [k for k, s in self.slides.items() if want is None or s.get("split", "dev") in want]

    def path(self, sid: str) -> str:
        s = self.slides[sid]
        p = s.get("path") or self.pattern.format(id=sid)
        return p if os.path.isabs(p) else os.path.join(self.slides_dir or ".", p)

    def reader(self, sid: str):
        if sid not in self._readers:
            self._readers[sid] = open_reader(self.path(sid), self.slides[sid].get("mpp"))
        return self._readers[sid]

    def mpp(self, sid: str) -> float:
        m = self.slides.get(sid, {}).get("mpp") or self.reader(sid).mpp()
        if not m:
            raise ValueError("no micrometres-per-pixel for slide %s: add \"mpp\" to the catalogue" % sid)
        return float(m)

    def info(self, sid: str) -> dict:
        return self.slides[sid]
