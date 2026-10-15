"""Sprite sheets: the page shows crops as tiles of a sheet image (one HTTP request per 64 crops).

Per round folder:  sNN.jpg  GRID x GRID crops of CROP px, centred on each item (native resolution x sc)
                   cNN.jpg  the same items with CONTEXT x the field of view, resized to CROP px
Item k (sheet) and i (tile, row-major) are written back into each row. With the defaults a 288 px crop at
0.23 um/px covers 66 um and the context view 132 um.
"""
from __future__ import annotations

import math
import os
from typing import Callable

from PIL import Image

CROP, GRID, CONTEXT = 288, 8, 2


def centred_crop(reader, x: int, y: int, size_px: int, out_px: int) -> Image.Image:
    """A size_px x size_px level-0 region centred on (x, y), resized to out_px."""
    size_px = int(size_px)
    x0, y0 = int(x) - size_px // 2, int(y) - size_px // 2
    if size_px == out_px:
        return reader.read(x0, y0, size_px, size_px)
    if size_px > 2 * out_px and hasattr(reader, "read_scaled"):
        return reader.read_scaled(x0, y0, size_px, size_px, out_px, out_px)
    return reader.read(x0, y0, size_px, size_px).resize((out_px, out_px), Image.LANCZOS)


def write_sprite_sheets(rows: list[dict], out_dir: str, crop_fn: Callable[[dict, float], Image.Image] | None = None,
                        slides=None, crop: int = CROP, grid: int = GRID, context: int = CONTEXT,
                        quality: int = 88, context_quality: int = 82) -> int:
    """Write sNN.jpg / cNN.jpg for `rows` (in order) and set row['k'], row['i']. Returns the sheet count.

    Either pass `slides` (a `pathrounds.slides.SlideSet`) or `crop_fn(row, factor)` returning a crop x crop
    image covering crop * factor level-0 pixels around the row's (x, y).
    """
    if crop_fn is None:
        if slides is None:
            raise ValueError("pass slides= or crop_fn=")

        def crop_fn(r, factor):
            return centred_crop(slides.reader(r["s"]), r["x"], r["y"], int(round(crop * factor)), crop)

    os.makedirs(out_dir, exist_ok=True)
    per = grid * grid
    n = int(math.ceil(len(rows) / per))
    for k in range(n):
        sheet = Image.new("RGB", (crop * grid, crop * grid), (255, 255, 255))
        ctx = Image.new("RGB", (crop * grid, crop * grid), (255, 255, 255))
        for i, r in enumerate(rows[k * per:(k + 1) * per]):
            sc = float(r.get("sc", 1) or 1)
            a = crop_fn(r, sc)
            b = crop_fn(r, sc * context)
            px, py = (i % grid) * crop, (i // grid) * crop
            sheet.paste(_fit(a, crop), (px, py))
            ctx.paste(_fit(b, crop), (px, py))
            r["k"], r["i"] = k, i
        sheet.save(os.path.join(out_dir, "s%02d.jpg" % k), quality=quality, optimize=True)
        ctx.save(os.path.join(out_dir, "c%02d.jpg" % k), quality=context_quality, optimize=True)
    return n


def _fit(im: Image.Image, crop: int) -> Image.Image:
    im = im.convert("RGB")
    return im if im.size == (crop, crop) else im.resize((crop, crop), Image.LANCZOS)


def tile(sheet: Image.Image, i: int, crop: int = CROP, grid: int = GRID) -> Image.Image:
    """Tile i of a sheet (inverse of the writer; used by tests and to rebuild small demos)."""
    px, py = (i % grid) * crop, (i // grid) * crop
    return sheet.crop((px, py, px + crop, py + crop))
