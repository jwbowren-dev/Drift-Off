"""Compose Drift Off's full-window night bedroom backdrop.

Source authoring art: design\\night-bedroom-open-sky-source.png (1536x1024).
The original design\\moonlit-bedroom-source.png is retained unchanged as source history.
Output: assets\\night-bedroom.png (1800x1480, i.e. 2x the 900x740 window design)
        design\\night-bedroom-preview-900x740.png (review copy at window size)
        assets\\night-bedroom-wide.png (1800x1200 for wider windows)
        design\\night-bedroom-wide-preview-1200x800.png (review copy)

The composition crops the open moonlit sky + bed from the source, keeps the night
sky on the left for the header/glass panel, and bakes a gentle vignette so the
white UI text and panels read cleanly over the artwork. The wide output uses
the full source width so the bed and bedside objects remain available for a
cover crop on wider windows.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "design"
ASSETS = ROOT / "assets"

TARGET = (1800, 1480)
WINDOW = (900, 740)
WIDE_TARGET = (1800, 1200)
WIDE_PREVIEW = (1200, 800)
SOURCE = DESIGN / "night-bedroom-open-sky-source.png"


def _gradient_mask(size, direction: str, start: float, end: float) -> Image.Image:
    """Return an L mask ramping 0..255 along the given direction between fractions."""
    width, height = size
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    if direction == "vertical":
        span = max(1.0, height * (end - start))
        for y in range(height):
            t = max(0.0, min(1.0, (y / height - start) / max(1e-6, end - start)))
            draw.line([(0, y), (width, y)], fill=round(255 * t))
    elif direction == "diagonal":
        # dark top-left corner fading toward the lower-right
        pixels = mask.load()
        for y in range(height):
            for x in range(width):
                t = (x / width) * 0.62 + (y / height) * 0.62
                value = max(0.0, min(1.0, (t - 0.10) / max(1e-6, 0.55 - 0.10)))
                pixels[x, y] = round(255 * value)
    return mask


def build_background(target: tuple[int, int] = TARGET) -> Image.Image:
    source = Image.open(SOURCE).convert("RGB")
    sw, sh = source.size
    # Crop to the output aspect and right-align so the moon, plant, lamp and bed stay.
    crop_w = round(sh * target[0] / target[1])
    crop_w = min(sw, crop_w)
    left = sw - crop_w
    composition = source.crop((left, 0, sw, sh)).resize(target, Image.Resampling.LANCZOS)

    # Overall slight cool darkening so the artwork supports foreground UI.
    dark = Image.new("RGB", target, (10, 12, 34))
    composition = Image.blend(composition, dark, 0.10)

    # Vignette: darken the top-left header zone and the bottom control strip.
    from PIL import ImageChops

    diag = _gradient_mask(target, "diagonal", 0.0, 1.0)  # 0 top-left -> 255 lower-right
    top_left_dark = Image.eval(diag, lambda v: round((255 - v) * 0.52))
    bottom_dark = Image.new("L", target, 0)
    bdraw = ImageDraw.Draw(bottom_dark)
    band_start = int(target[1] * 0.80)
    for y in range(band_start, target[1]):
        t = (y - band_start) / max(1, target[1] - band_start)
        bdraw.line([(0, y), (target[0], y)], fill=round(130 * t))
    bottom_dark = bottom_dark.filter(ImageFilter.GaussianBlur(18))
    combined = ImageChops.lighter(top_left_dark, bottom_dark)
    overlay = Image.new("RGB", target, (6, 8, 24))
    composition = Image.composite(overlay, composition, combined)
    return composition


def main() -> None:
    background = build_background()
    background.save(ASSETS / "night-bedroom.png")
    preview = background.resize(WINDOW, Image.Resampling.LANCZOS)
    preview.save(DESIGN / "night-bedroom-preview-900x740.png", quality=95)
    print("wrote", ASSETS / "night-bedroom.png", background.size)
    print("wrote", DESIGN / "night-bedroom-preview-900x740.png", preview.size)
    wide = build_background(WIDE_TARGET)
    wide.save(ASSETS / "night-bedroom-wide.png")
    wide_preview = wide.resize(WIDE_PREVIEW, Image.Resampling.LANCZOS)
    wide_preview.save(DESIGN / "night-bedroom-wide-preview-1200x800.png")
    print("wrote", ASSETS / "night-bedroom-wide.png", wide.size)
    print("wrote", DESIGN / "night-bedroom-wide-preview-1200x800.png", wide_preview.size)


if __name__ == "__main__":
    main()
