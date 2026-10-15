import numpy as np
from PIL import Image

from pathrounds.slides import ImageReader, SlideSet
from pathrounds.sprites import centred_crop, tile, write_sprite_sheets


def gradient_slide(w=4000, h=3000):
    x = np.linspace(0, 255, w, dtype=np.float32)[None, :].repeat(h, 0)
    y = np.linspace(0, 255, h, dtype=np.float32)[:, None].repeat(w, 1)
    a = np.stack([x, y, np.full_like(x, 128)], 2).astype(np.uint8)
    return Image.fromarray(a)


def test_sheets_layout_and_crop_content(tmp_path):
    im = gradient_slide()
    slides = SlideSet([{"id": "S-01", "mpp": 0.25}], readers={"S-01": ImageReader(im, 0.25)})
    rng = np.random.default_rng(0)
    rows = [dict(id="i%d" % k, s="S-01", x=int(x), y=int(y)) for k, (x, y) in
            enumerate(zip(rng.integers(700, 3300, 70), rng.integers(700, 2300, 70)))]
    rows[3]["sc"] = 2
    n = write_sprite_sheets(rows, str(tmp_path / "r1"), slides=slides)
    assert n == 2
    s0 = Image.open(tmp_path / "r1" / "s00.jpg")
    c0 = Image.open(tmp_path / "r1" / "c00.jpg")
    assert s0.size == (288 * 8, 288 * 8) and c0.size == s0.size
    assert [r["k"] for r in rows[:64]] == [0] * 64 and rows[64]["k"] == 1 and rows[64]["i"] == 0
    assert [r["i"] for r in rows[:64]] == list(range(64))
    for r in (rows[0], rows[3], rows[37]):
        sc = r.get("sc", 1)
        want = centred_crop(ImageReader(im), r["x"], r["y"], 288 * sc, 288)
        got = tile(Image.open(tmp_path / "r1" / ("s%02d.jpg" % r["k"])), r["i"])
        assert np.abs(np.asarray(got, float) - np.asarray(want, float)).mean() < 4
        # the context tile covers twice the field: its centre pixel equals the crop's centre pixel
        ctx = tile(Image.open(tmp_path / "r1" / ("c%02d.jpg" % r["k"])), r["i"])
        assert np.abs(np.asarray(ctx, float)[140:148, 140:148].mean(axis=(0, 1)) - np.asarray(got, float)[140:148, 140:148].mean(axis=(0, 1))).max() < 6
        # and spans twice the horizontal stretch of the gradient (red channel grows with x)
        span = lambda a: a[40:248, 250:270, 0].mean() - a[40:248, 18:38, 0].mean()
        assert span(np.asarray(ctx, float)) > 1.7 * span(np.asarray(got, float)) > 0


def test_out_of_slide_is_white():
    rd = ImageReader(Image.new("RGB", (100, 100), (0, 0, 0)))
    c = rd.read(-50, -50, 100, 100)
    a = np.asarray(c)
    assert (a[:40, :40] == 255).all() and (a[60:, 60:] == 0).all()
