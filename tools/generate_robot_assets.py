"""Generate Drift Off's v3 plush-robot cutout rig.

One deterministic generator owns every rig layer: plush bed, pillow, quilt,
bean torso with a mint moon emblem, a big marshmallow head shell with glowing
ear pods and a blank glossy screen, a curling antenna orb, a sleepy star prop,
and every arm pose. All poses share one 160x160 canvas, one shoulder pivot,
one palette, and one top-left lighting direction. Head and antenna are exported
at seven tilt steps so the app can tilt the whole face smoothly without runtime
resampling. Companion images are scaled exports of the main images so the two
surfaces cannot drift apart.

Run:  py -3 tools\\generate_robot_assets.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
DESIGN = ROOT / "design"

SS = 4
COMPANION_SCALE = 220 / 210

HEAD_CANVAS = (160, 128)
HEAD_CENTER_LOCAL = (80.0, 64.0)
HEAD_TILTS = (-9, -6, -3, 0, 3, 6, 9)
# The whole head assembly (shell, ear pods, screen, highlights) is drawn at the
# original design size, then shrunk by this factor about the head centre
# (local (80, 64) / canonical (207, 158)). Canvas stays 160x128 and the head
# anchor stays (207, 158); the live face uses the same factor about (207, 157).
HEAD_SCALE = 0.86
FACE_SCALE_ORIGIN = (207.0, 157.0)

ANTENNA_CANVAS = (64, 54)
ANTENNA_FOOT = (32.0, 54.0)
ANTENNA_TILTS = (-18, -12, -6, 0, 6, 12, 18)

# Arms are behind the head/antenna now, so the bigger 160x160 canvas lets
# raised hands sit above/beside the smaller ear pods. Pivot is image centre.
ARM_CANVAS = (160, 160)
ARM_PIVOT = (80.0, 80.0)
STAR_CANVAS = (64, 64)
TORSO_CANVAS = (86, 66)
BLANKET_CANVAS = (180, 64)
BED_CANVAS = (184, 120)

# Canonical image-centre anchors in the 290x290 main scene (must match app.py).
ANCHORS = {
    "bed": (207.0, 218.0),
    "torso": (207.0, 206.0),
    "blanket": (207.0, 250.0),
    "head": (207.0, 158.0),
    "arm-left": (172.0, 194.0),
    "arm-right": (242.0, 194.0),
    "antenna": (222.0, 122.0),
    "star": (207.0, 215.0),
}

# Arm specs: side, hand centre (canonical), hand style, finger angle, bow.
# Angle is in screen degrees (0 = right, -90 = up). Bow pushes the limb
# outward from the shoulder-to-hand line for a soft curved plush arm.
ARM_SPECS = {
    "arm-left": {"side": "left", "hand": (152.0, 222.0), "style": "paw", "angle": -70.0, "bow": 5.0},
    "arm-right": {"side": "right", "hand": (262.0, 222.0), "style": "paw", "angle": -110.0, "bow": -5.0},
    "left-wave-up": {"side": "left", "hand": (140.0, 139.0), "style": "open", "angle": -110.0, "bow": -8.0},
    "left-dance": {"side": "left", "hand": (130.0, 198.0), "style": "open", "angle": 180.0, "bow": -7.0},
    "left-cuddle": {"side": "left", "hand": (180.0, 224.0), "style": "paw", "angle": 22.0, "bow": 8.0},
    "left-wish": {"side": "left", "hand": (183.0, 216.0), "style": "paw", "angle": 30.0, "bow": 8.0},
    "right-wave-up": {"side": "right", "hand": (268.0, 139.0), "style": "open", "angle": -70.0, "bow": 8.0},
    "right-wave-out": {"side": "right", "hand": (266.0, 150.0), "style": "open", "angle": -50.0, "bow": 8.0},
    "right-dance": {"side": "right", "hand": (265.0, 203.0), "style": "open", "angle": -40.0, "bow": 7.0},
    "right-boop": {"side": "right", "hand": (266.0, 140.0), "style": "point", "angle": -115.0, "bow": 6.0},
    "right-cuddle": {"side": "right", "hand": (234.0, 224.0), "style": "paw", "angle": 14.0, "bow": -8.0},
    "right-wish": {"side": "right", "hand": (231.0, 216.0), "style": "paw", "angle": 6.0, "bow": -8.0},
}

# Draw order for the preview (matches app RIG_Z_ORDER): the arms are BEHIND
# the head and antenna, so raised hands tuck behind the ear pods.
Z_ORDER = ("bed", "torso", "blanket", "star", "arm-left", "arm-right", "head", "antenna")

# Canonical centres used by the preview for the two plush-star staging spots.
# Cuddle: the (scaled) head shell bottom is canonical y~196.7, so the star
# sits at y~214 for its side points to show under the chin and its bottom to
# rest on the quilt (top y=224). At y=209 the side points hide behind the head.
CUDDLE_STAR_CENTER = (207.0, 214.0)
WISH_STAR_CENTER = (146.0, 100.0)

SHELL_EDGE = (106, 84, 178, 255)
ARM_EDGE = (86, 66, 152, 255)


# --------------------------------------------------------------------------
# Low-level drawing helpers (all coordinates are design units, drawn at SSx)
# --------------------------------------------------------------------------

def _sc(value: float) -> float:
    return value * SS


def _sbox(box: tuple[float, ...]) -> tuple[int, ...]:
    return tuple(round(value * SS) for value in box)


def _canvas(size: tuple[int, int]) -> Image.Image:
    return Image.new("RGBA", (size[0] * SS, size[1] * SS), (0, 0, 0, 0))


def _vgrad(size: tuple[int, int], stops: list[tuple[float, tuple[int, int, int, int]]]) -> Image.Image:
    width, height = size
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    stops = sorted(stops)
    for y in range(height):
        t = y / max(1, height - 1)
        color = stops[-1][1]
        for index in range(len(stops) - 1):
            p0, c0 = stops[index]
            p1, c1 = stops[index + 1]
            if p0 <= t <= p1 or (index == 0 and t < p0) or (index == len(stops) - 2 and t > p1):
                span = max(1e-9, p1 - p0)
                amount = max(0.0, min(1.0, (t - p0) / span))
                color = tuple(round(c0[k] + (c1[k] - c0[k]) * amount) for k in range(4))
                break
        draw.line([(0, y), (width, y)], fill=color)
    return image


def _rrect_mask(size: tuple[int, int], box: tuple[float, ...], radius: float) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(_sbox(box), radius=round(radius * SS), fill=255)
    return mask


def _ellipse_mask(size: tuple[int, int], box: tuple[float, ...]) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse(_sbox(box), fill=255)
    return mask


def _fill(image: Image.Image, mask: Image.Image, stops: list[tuple[float, tuple[int, int, int, int]]]) -> None:
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    layer.paste(_vgrad(image.size, stops), (0, 0), mask)
    image.alpha_composite(layer)


def _overlay(
    image: Image.Image,
    box: tuple[float, ...],
    color: tuple[int, int, int, int],
    *,
    mask: Image.Image | None = None,
    blur: float = 0.0,
    rounded: float | None = None,
    ellipse: bool = True,
) -> None:
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    if rounded is not None:
        draw.rounded_rectangle(_sbox(box), radius=round(rounded * SS), fill=color)
    elif ellipse:
        draw.ellipse(_sbox(box), fill=color)
    else:
        draw.rectangle(_sbox(box), fill=color)
    if blur:
        layer = layer.filter(ImageFilter.GaussianBlur(blur * SS))
    if mask is not None:
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    image.alpha_composite(layer)


def _stroke(
    image: Image.Image,
    box: tuple[float, ...],
    radius: float,
    color: tuple[int, int, int, int],
    width: float,
    *,
    shape: str = "round",
    mask: Image.Image | None = None,
) -> None:
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    stroke_width = max(1, round(width * SS))
    if shape == "ellipse":
        draw.ellipse(_sbox(box), outline=color, width=stroke_width)
    else:
        draw.rounded_rectangle(_sbox(box), radius=round(radius * SS), outline=color, width=stroke_width)
    if mask is not None:
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    image.alpha_composite(layer)


def _plus_points(cx: float, cy: float, outer: float, inner: float, points: int = 4, rotation: float = -90.0) -> list[tuple[float, float]]:
    result = []
    for index in range(points * 2):
        radius = outer if index % 2 == 0 else inner
        angle = math.radians(rotation + index * 180.0 / points)
        result.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return result


def _poly_mask(size: tuple[int, int], points: list[tuple[float, float]]) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).polygon([(round(x * SS), round(y * SS)) for x, y in points], fill=255)
    return mask


def _circle_mask(size: tuple[int, int], cx: float, cy: float, radius: float) -> Image.Image:
    return _ellipse_mask(size, (cx - radius, cy - radius, cx + radius, cy + radius))


def _bezier(p0, p1, p2, p3, steps: int = 28) -> list[tuple[float, float]]:
    result = []
    for index in range(steps + 1):
        t = index / steps
        u = 1.0 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        result.append((x, y))
    return result


def _quad(p0, p1, p2, steps: int = 10) -> list[tuple[float, float]]:
    result = []
    for index in range(steps + 1):
        t = index / steps
        u = 1.0 - t
        result.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return result


def _stroke_points(image: Image.Image, points: list[tuple[float, float]], width: float, color: tuple[int, int, int, int]) -> None:
    draw = ImageDraw.Draw(image)
    draw.line([(round(x * SS), round(y * SS)) for x, y in points], fill=color, width=max(1, round(width * SS)), joint="curve")
    radius = width * SS / 2.0
    for x, y in (points[0], points[-1]):
        draw.ellipse((x * SS - radius, y * SS - radius, x * SS + radius, y * SS + radius), fill=color)


def _soft_stroke(
    image: Image.Image,
    points: list[tuple[float, float]],
    width: float,
    color: tuple[int, int, int, int],
    *,
    blur: float = 1.0,
    mask: Image.Image | None = None,
) -> None:
    """Blurred round-capped stroke for soft fabric creases."""
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    _stroke_points(layer, points, width, color)
    if blur:
        layer = layer.filter(ImageFilter.GaussianBlur(blur * SS))
    if mask is not None:
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    image.alpha_composite(layer)


def _capsule(image: Image.Image, start: tuple[float, float], end: tuple[float, float], width: float, color: tuple[int, int, int, int]) -> None:
    _stroke_points(image, [start, end], width, color)


# --------------------------------------------------------------------------
# Character parts
# --------------------------------------------------------------------------

def make_head(tilt: float) -> Image.Image:
    image = _canvas(HEAD_CANVAS)
    size = image.size

    # Soft lavender halo so the head floats above the night scene.
    _overlay(image, (19, 16, 141, 112), (168, 138, 255, 64), blur=5.5, rounded=42)

    # Glowing ear pods (drawn first so the shell overlaps their inner edge).
    # The mint element is a round glowing dome inside a soft ring, not a bar.
    for ex1, ex2 in ((3.0, 25.0), (135.0, 157.0)):
        cx = (ex1 + ex2) / 2.0
        ear_box = (ex1, 46.0, ex2, 82.0)
        _overlay(image, (ex1 - 3.0, 42.0, ex2 + 3.0, 86.0), (110, 255, 222, 60), blur=4.0, rounded=14.0)
        ear_mask = _rrect_mask(size, ear_box, 10.0)
        _fill(image, ear_mask, [(0.0, (248, 240, 255, 255)), (0.5, (212, 192, 252, 255)), (1.0, (150, 122, 216, 255))])
        _stroke(image, ear_box, 10.0, SHELL_EDGE, 1.6, mask=ear_mask)
        _overlay(image, (cx - 8.2, 50.0, cx + 8.2, 78.0), (120, 255, 224, 105), blur=2.8, mask=ear_mask)
        _stroke(image, (cx - 7.0, 52.0, cx + 7.0, 76.0), 7.0, (214, 255, 243, 235), 1.6, shape="ellipse", mask=ear_mask)
        dome_mask = _ellipse_mask(size, (cx - 5.2, 53.6, cx + 5.2, 74.4))
        _fill(image, dome_mask, [(0.0, (228, 255, 247, 255)), (0.5, (140, 250, 222, 255)), (1.0, (76, 208, 178, 255))])
        _overlay(image, (cx - 3.4, 55.2, cx + 0.8, 62.2), (255, 255, 255, 190), blur=1.2, ellipse=True, mask=dome_mask)

    # Marshmallow shell.
    shell_box = (22.0, 19.0, 138.0, 109.0)
    shell_mask = _rrect_mask(size, shell_box, 40.0)
    _fill(image, shell_mask, [(0.0, (251, 245, 255, 255)), (0.46, (226, 208, 252, 255)), (1.0, (158, 128, 222, 255))])
    _overlay(image, (34.0, 86.0, 130.0, 112.0), (94, 70, 168, 120), blur=4.0, rounded=30.0, mask=shell_mask)
    _overlay(image, (38.0, 25.0, 90.0, 42.0), (255, 255, 255, 150), blur=2.6, rounded=9.0, mask=shell_mask)
    _overlay(image, (44.0, 28.0, 64.0, 36.0), (255, 255, 255, 215), blur=0.9, rounded=4.0, mask=shell_mask)
    _stroke(image, shell_box, 40.0, SHELL_EDGE, 1.8, mask=shell_mask)

    # Glossy blank screen (live eyes, mouth and blush are drawn by the app).
    screen_box = (32.0, 28.0, 128.0, 99.0)
    screen_mask = _rrect_mask(size, screen_box, 26.0)
    _fill(image, screen_mask, [(0.0, (58, 54, 122, 255)), (0.5, (31, 31, 74, 255)), (1.0, (11, 13, 38, 255))])
    _stroke(image, screen_box, 26.0, (96, 80, 166, 255), 2.4, mask=screen_mask)
    _stroke(image, (34.0, 30.0, 126.0, 97.0), 24.0, (136, 124, 224, 120), 1.2, mask=screen_mask)
    _overlay(image, (39.0, 33.0, 88.0, 54.0), (196, 204, 255, 48), blur=2.6, rounded=10.0, mask=screen_mask)
    _overlay(image, (43.0, 35.0, 53.0, 41.5), (255, 255, 255, 150), blur=0.7, rounded=4.0, mask=screen_mask)
    _overlay(image, (80.0, 84.0, 121.0, 97.0), (124, 104, 214, 46), blur=2.6, rounded=8.0, mask=screen_mask)

    if tilt:
        image = image.rotate(-tilt, resample=Image.Resampling.BICUBIC, center=(HEAD_CENTER_LOCAL[0] * SS, HEAD_CENTER_LOCAL[1] * SS), expand=False)
    if HEAD_SCALE != 1.0:
        # Shrink about the head centre; the canvas size and image centre are
        # unchanged, so the head anchor (207, 158) and tilt rotation stay simple.
        inv = 1.0 / HEAD_SCALE
        cx, cy = HEAD_CENTER_LOCAL[0] * SS, HEAD_CENTER_LOCAL[1] * SS
        image = image.transform(
            image.size,
            Image.Transform.AFFINE,
            (inv, 0.0, cx * (1.0 - inv), 0.0, inv, cy * (1.0 - inv)),
            resample=Image.Resampling.BICUBIC,
        )
    return image


def make_antenna(tilt: float) -> Image.Image:
    image = _canvas(ANTENNA_CANVAS)
    size = image.size
    orb_x, orb_y = 32.0, 16.0

    # Mint halo + orb.
    _overlay(image, (orb_x - 16.0, orb_y - 16.0, orb_x + 16.0, orb_y + 16.0), (116, 255, 222, 88), blur=4.2)
    orb_mask = _ellipse_mask(size, (orb_x - 10.0, orb_y - 10.0, orb_x + 10.0, orb_y + 10.0))
    _fill(image, orb_mask, [(0.0, (228, 255, 247, 255)), (0.5, (152, 255, 226, 255)), (1.0, (78, 212, 180, 255))])
    _stroke(image, (orb_x - 10.0, orb_y - 10.0, orb_x + 10.0, orb_y + 10.0), 10.0, (50, 148, 130, 255), 1.3, shape="ellipse", mask=orb_mask)
    _overlay(image, (orb_x - 6.0, orb_y - 7.0, orb_x - 1.0, orb_y - 2.0), (255, 255, 255, 225), blur=0.6, mask=orb_mask)

    # Curling stem + base cap.
    stem = [(32.0, 51.0), (31.0, 43.0), (33.0, 32.0), (32.0, 21.0)]
    _stroke_points(image, stem, 8.0, (90, 72, 156, 255))
    _stroke_points(image, stem, 5.4, (206, 190, 250, 255))
    _stroke_points(image, [(x - 1.0, y) for x, y in stem], 1.7, (238, 230, 255, 255))
    cap_box = (22.0, 44.0, 42.0, 54.0)
    cap_mask = _rrect_mask(size, cap_box, 5.0)
    _fill(image, cap_mask, [(0.0, (240, 232, 255, 255)), (1.0, (150, 122, 214, 255))])
    _stroke(image, cap_box, 5.0, ARM_EDGE, 1.4, mask=cap_mask)

    if tilt:
        image = image.rotate(-tilt, resample=Image.Resampling.BICUBIC, center=(ANTENNA_FOOT[0] * SS, ANTENNA_FOOT[1] * SS), expand=False)
    return image


def make_torso() -> Image.Image:
    image = _canvas(TORSO_CANVAS)
    size = image.size
    box = (5.0, 5.0, 81.0, 61.0)
    mask = _rrect_mask(size, box, 27.0)
    _fill(image, mask, [(0.0, (250, 244, 255, 255)), (0.47, (222, 203, 252, 255)), (1.0, (156, 126, 222, 255))])
    _overlay(image, (18.0, 48.0, 68.0, 64.0), (90, 66, 162, 105), blur=3.0, rounded=20.0, mask=mask)
    _overlay(image, (15.0, 8.0, 43.0, 22.0), (255, 255, 255, 160), blur=2.0, rounded=8.0, mask=mask)
    _overlay(image, (58.0, 14.0, 74.0, 30.0), (255, 255, 255, 60), blur=2.5, ellipse=True, mask=mask)
    _stroke(image, box, 27.0, SHELL_EDGE, 1.7, mask=mask)

    # Bigger mint crescent moon + sparkles on the chest. The scaled head shell
    # ends at canonical y~196.7 (torso local y~24) and the quilt starts at
    # canonical y=224 (local y=51), so local centre (43, 40) = canonical
    # (207, 213) sits in the visible chest strip with its top just clear.
    moon_big = _circle_mask(size, 43.0, 40.0, 11.5)
    moon_cut = _circle_mask(size, 48.6, 35.2, 9.8)
    moon_mask = ImageChops.multiply(ImageChops.subtract(moon_big, moon_cut), mask)
    _overlay(image, (31.0, 29.0, 55.0, 52.0), (120, 255, 224, 62), blur=2.6, mask=mask)
    _fill(image, moon_mask, [(0.0, (226, 255, 246, 255)), (1.0, (112, 238, 208, 255))])
    for cx, cy, outer in ((57.0, 34.0, 3.8), (29.5, 43.5, 2.8), (56.5, 46.0, 2.2)):
        _fill(image, _poly_mask(size, _plus_points(cx, cy, outer, outer * 0.34)), [(0.0, (236, 255, 249, 255)), (1.0, (150, 246, 220, 255))])
    return image


def make_blanket() -> Image.Image:
    image = _canvas(BLANKET_CANVAS)
    size = image.size
    # Plush rounded quilt. The blanket anchor is (207, 250) and the canvas is
    # 180 wide (canonical x 117..297), so the whole shape is kept in local
    # x 5..167 = canonical 122..284: opaque alpha ends ~283 and the LANCZOS
    # fringe at ~284-285, well clear of the 290px main-scene edge.
    shape = _rrect_mask(size, (5.0, 6.0, 167.0, 60.0), 22.0)
    _fill(image, shape, [(0.0, (212, 192, 254, 255)), (0.42, (184, 158, 248, 255)), (1.0, (118, 92, 192, 255))])
    _overlay(image, (14.0, 46.0, 158.0, 66.0), (72, 52, 142, 105), blur=4.0, rounded=20.0, mask=shape)
    _overlay(image, (18.0, 7.0, 154.0, 20.0), (255, 255, 255, 82), blur=3.2, rounded=9.0, mask=shape)
    _stroke(image, (5.0, 6.0, 167.0, 60.0), 22.0, (88, 66, 154, 255), 1.5, mask=shape)
    # Soft folded hem just under the top roll (blurred, not a hard seam).
    _soft_stroke(image, _quad((18.0, 20.0), (86.0, 25.0), (154.0, 20.0)), 2.2, (104, 82, 176, 105), blur=1.1, mask=shape)

    # Two soft diagonal quilt creases + stars (no vertical seams: reads as a quilt, not a couch).
    for points in (
        [(40.0, 31.0), (62.0, 40.0), (86.0, 56.0)],
        [(102.0, 30.0), (124.0, 40.0), (148.0, 56.0)],
    ):
        _soft_stroke(image, _quad(points[0], points[1], points[2]), 1.8, (104, 82, 176, 120), blur=0.9, mask=shape)
    for cx, cy, outer, tone in (
        (34.0, 40.0, 4.2, (206, 255, 240, 230)),
        (96.0, 44.0, 3.4, (232, 222, 255, 220)),
        (148.0, 36.0, 4.0, (206, 255, 240, 220)),
        (68.0, 50.0, 2.4, (232, 222, 255, 200)),
        (156.0, 52.0, 2.4, (232, 222, 255, 190)),
    ):
        _fill(image, _poly_mask(size, _plus_points(cx, cy, outer, outer * 0.34)), [(0.0, tone), (1.0, tone)])
    return image


def make_bed() -> Image.Image:
    # Bed anchor is (207, 218) and the canvas is 184x120, so canonical x spans
    # 115..299. Every element is kept within local x 7..169 = canonical
    # 122..284 so opaque alpha ends ~283 and the LANCZOS fringe ~284-285:
    # the bed never reaches the 290px main-scene edge (no flat cut).
    image = _canvas(BED_CANVAS)
    size = image.size
    _overlay(image, (9.0, 94.0, 166.0, 118.0), (10, 8, 30, 150), blur=3.0)

    # Upholstered headboard (soft, rounded, no hard tufting lines).
    head_box = (7.0, 2.0, 169.0, 76.0)
    head_mask = _rrect_mask(size, head_box, 24.0)
    _fill(image, head_mask, [(0.0, (148, 120, 226, 255)), (0.45, (116, 90, 196, 255)), (1.0, (74, 55, 136, 255))])
    _overlay(image, (19.0, 8.0, 157.0, 28.0), (255, 255, 255, 64), blur=3.6, rounded=12.0, mask=head_mask)
    for x in (52.0, 88.0, 124.0):
        _soft_stroke(image, [(x, 28.0), (x + 1.5, 42.0), (x, 62.0)], 2.4, (64, 46, 122, 70), blur=1.6, mask=head_mask)
    _stroke(image, head_box, 24.0, (58, 42, 112, 255), 1.8, mask=head_mask)

    # Soft mattress.
    mattress_box = (7.0, 64.0, 169.0, 102.0)
    mattress_mask = _rrect_mask(size, mattress_box, 16.0)
    _fill(image, mattress_mask, [(0.0, (220, 206, 250, 255)), (0.5, (192, 174, 238, 255)), (1.0, (150, 130, 212, 255))])
    _stroke(image, mattress_box, 16.0, (98, 78, 162, 255), 1.6, mask=mattress_mask)

    # Two plush pillows tucked behind the robot: left one visible beside the
    # head, right one peeking out at the right (canonical 232..284, y 192..244).
    for pillow_box in ((13.0, 34.0, 69.0, 86.0), (117.0, 34.0, 169.0, 86.0)):
        pillow_mask = _rrect_mask(size, pillow_box, 16.0)
        pcx = (pillow_box[0] + pillow_box[2]) / 2.0
        _fill(image, pillow_mask, [(0.0, (250, 244, 255, 255)), (0.55, (224, 212, 250, 255)), (1.0, (182, 162, 236, 255))])
        _overlay(image, (pillow_box[0] + 6.0, pillow_box[1] + 4.0, pillow_box[2] - 8.0, pillow_box[1] + 22.0), (255, 255, 255, 150), blur=2.4, rounded=10.0, mask=pillow_mask)
        _overlay(image, (pillow_box[0] + 10.0, pillow_box[1] + 28.0, pillow_box[2] - 8.0, pillow_box[1] + 46.0), (120, 98, 190, 66), blur=3.0, rounded=12.0, mask=pillow_mask)
        # Soft blurred dimple instead of a sharp V crease.
        _overlay(image, (pcx - 9.0, pillow_box[1] + 22.0, pcx + 9.0, pillow_box[1] + 29.0), (146, 124, 208, 80), blur=2.6, rounded=4.0, mask=pillow_mask)
        _stroke(image, pillow_box, 16.0, (104, 84, 168, 255), 1.6, mask=pillow_mask)

    # Padded footboard / front rail.
    base_box = (7.0, 82.0, 169.0, 116.0)
    base_mask = _rrect_mask(size, base_box, 16.0)
    _fill(image, base_mask, [(0.0, (128, 102, 208, 255)), (0.5, (98, 76, 174, 255)), (1.0, (62, 46, 122, 255))])
    _overlay(image, (17.0, 84.0, 159.0, 94.0), (255, 255, 255, 70), blur=2.4, rounded=8.0, mask=base_mask)
    _stroke(image, base_box, 16.0, (52, 38, 104, 255), 1.8, mask=base_mask)
    return image


def _draw_hand(image: Image.Image, center: tuple[float, float], style: str, angle: float) -> None:
    size = image.size
    cx, cy = center
    palm_r = 11.0 if style == "paw" else 10.4

    if style == "open":
        for fan, length, width in ((-30.0, 8.6, 5.8), (0.0, 10.2, 6.2), (30.0, 8.6, 5.8)):
            direction = math.radians(angle + fan)
            base = (cx + math.cos(direction) * palm_r * 0.45, cy + math.sin(direction) * palm_r * 0.45)
            tip = (cx + math.cos(direction) * (palm_r + length), cy + math.sin(direction) * (palm_r + length))
            _capsule(image, base, tip, width + 3.0, ARM_EDGE)
            _capsule(image, base, tip, width, (232, 220, 253, 255))
        thumb_dir = math.radians(angle + 78.0)
        thumb_base = (cx + math.cos(thumb_dir) * palm_r * 0.55, cy + math.sin(thumb_dir) * palm_r * 0.55)
        thumb_tip = (cx + math.cos(thumb_dir) * (palm_r + 5.4), cy + math.sin(thumb_dir) * (palm_r + 5.4))
        _capsule(image, thumb_base, thumb_tip, 8.0, ARM_EDGE)
        _capsule(image, thumb_base, thumb_tip, 5.2, (232, 220, 253, 255))
    elif style == "point":
        direction = math.radians(angle)
        tensor = (cx + math.cos(direction) * (palm_r + 11.0), cy + math.sin(direction) * (palm_r + 11.0))
        _capsule(image, (cx, cy), tensor, 9.4, ARM_EDGE)
        _capsule(image, (cx, cy), tensor, 6.6, (236, 226, 254, 255))
        thumb_dir = math.radians(angle + 74.0)
        thumb_base = (cx + math.cos(thumb_dir) * palm_r * 0.55, cy + math.sin(thumb_dir) * palm_r * 0.55)
        thumb_tip = (cx + math.cos(thumb_dir) * (palm_r + 5.0), cy + math.sin(thumb_dir) * (palm_r + 5.0))
        _capsule(image, thumb_base, thumb_tip, 8.0, ARM_EDGE)
        _capsule(image, thumb_base, thumb_tip, 5.2, (232, 220, 253, 255))
    else:
        thumb_dir = math.radians(angle + 72.0)
        thumb_base = (cx + math.cos(thumb_dir) * palm_r * 0.55, cy + math.sin(thumb_dir) * palm_r * 0.55)
        thumb_tip = (cx + math.cos(thumb_dir) * (palm_r + 4.6), cy + math.sin(thumb_dir) * (palm_r + 4.6))
        _capsule(image, thumb_base, thumb_tip, 8.4, ARM_EDGE)
        _capsule(image, thumb_base, thumb_tip, 5.6, (228, 214, 252, 255))

    # Plush palm.
    palm_box = (cx - palm_r, cy - palm_r, cx + palm_r, cy + palm_r)
    palm_mask = _ellipse_mask(size, palm_box)
    _fill(image, palm_mask, [(0.0, (251, 245, 255, 255)), (0.5, (226, 208, 254, 255)), (1.0, (164, 136, 226, 255))])
    _stroke(image, palm_box, palm_r, ARM_EDGE, 1.5, shape="ellipse", mask=palm_mask)
    _overlay(image, (cx - palm_r * 0.62, cy - palm_r * 0.8, cx - palm_r * 0.05, cy - palm_r * 0.28), (255, 255, 255, 205), blur=0.8, ellipse=True, mask=palm_mask)
    if style == "paw":
        for dx in (-2.4, 2.4):
            crease = [(cx + dx - 1.6, cy + 1.2), (cx + dx, cy + 4.6), (cx + dx + 1.6, cy + 1.2)]
            _stroke_points(image, _quad(crease[0], crease[1], crease[2], 6), 1.05, (128, 106, 190, 150))


def make_arm(name: str) -> Image.Image:
    spec = ARM_SPECS[name]
    side = spec["side"]
    shoulder = ANCHORS["arm-left" if side == "left" else "arm-right"]
    image = _canvas(ARM_CANVAS)
    size = image.size

    def local(point: tuple[float, float]) -> tuple[float, float]:
        return point[0] - shoulder[0] + ARM_PIVOT[0], point[1] - shoulder[1] + ARM_PIVOT[1]

    start = ARM_PIVOT
    hand = local(spec["hand"])
    vx, vy = start[0] - hand[0], start[1] - hand[1]
    length = max(1.0, math.hypot(vx, vy))
    ux, uy = vx / length, vy / length
    wrist = (hand[0] + ux * 5.5, hand[1] + uy * 5.5)
    dx, dy = wrist[0] - start[0], wrist[1] - start[1]
    normal_x, normal_y = -dy, dx
    norm = max(1.0, math.hypot(normal_x, normal_y))
    normal_x, normal_y = normal_x / norm, normal_y / norm
    bow = spec["bow"]
    control1 = (start[0] + dx * 0.33 + normal_x * bow, start[1] + dy * 0.33 + normal_y * bow)
    control2 = (start[0] + dx * 0.68 + normal_x * bow * 0.9, start[1] + dy * 0.68 + normal_y * bow * 0.9)
    limb = _bezier(start, control1, control2, wrist, 26)

    # Soft drop shadow, then the plush shaded limb.
    shadow = [(x + 1.6, y + 2.4) for x, y in limb]
    _stroke_points(image, shadow, 20.0, (40, 28, 78, 70))
    _stroke_points(image, limb, 19.0, ARM_EDGE)
    _stroke_points(image, limb, 16.0, (176, 152, 236, 255))
    _stroke_points(image, [(x - 1.2, y - 1.3) for x, y in limb], 10.6, (214, 196, 250, 255))
    _stroke_points(image, [(x - 1.9, y - 2.3) for x, y in limb], 4.2, (238, 230, 255, 255))

    _draw_hand(image, hand, spec["style"], spec["angle"])
    return image


def make_star() -> Image.Image:
    image = _canvas(STAR_CANVAS)
    size = image.size
    center = (32.0, 32.0)
    # Outer 19.5 + 2.7 tip caps keeps the plush ~42px wide in the 290px scene
    # (canonical 1:1 export), ~1.15x the old 37px star, without swallowing the bot.
    tips = []
    for index in range(10):
        radius = 19.5 if index % 2 == 0 else 9.8
        angle = math.radians(-90.0 + index * 36.0)
        tips.append((center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)))
    shape = _poly_mask(size, tips)
    for x, y in tips[::2]:
        shape = ImageChops.lighter(shape, _circle_mask(size, x, y, 2.7))
    shape = ImageChops.lighter(shape, _ellipse_mask(size, (center[0] - 9.2, center[1] - 9.2, center[0] + 9.2, center[1] + 9.2)))
    _overlay(image, (6.0, 6.0, 58.0, 58.0), (255, 226, 158, 78), blur=3.6)
    _fill(image, shape, [(0.0, (255, 246, 204, 255)), (0.5, (255, 222, 138, 255)), (1.0, (240, 172, 88, 255))])
    _overlay(image, (27.0, 13.0, 37.0, 22.0), (255, 255, 255, 175), blur=1.6, ellipse=True, mask=shape)
    _overlay(image, (36.0, 40.0, 52.0, 54.0), (200, 128, 56, 70), blur=2.8, ellipse=True, mask=shape)
    # Plush edge just inside the silhouette so the shape reads at 290px.
    edge = ImageChops.subtract(shape, shape.filter(ImageFilter.MinFilter(13)))
    edge_layer = Image.new("RGBA", image.size, (196, 132, 62, 255))
    edge_layer.putalpha(edge)
    image.alpha_composite(edge_layer)

    # Sleepy plush face: closed "u u" eyes at +-6.5, small "w" mouth, soft blush.
    face = (146, 92, 50, 255)
    eye_y = 31.0
    for cx in (25.5, 38.5):
        _stroke_points(image, _quad((cx - 2.8, eye_y - 0.6), (cx, eye_y + 3.4), (cx + 2.8, eye_y - 0.6), 12), 1.8, face)
    _stroke_points(image, _quad((28.8, 37.2), (30.3, 40.6), (32.0, 37.8), 8), 1.8, face)
    _stroke_points(image, _quad((32.0, 37.8), (33.7, 40.6), (35.2, 37.2), 8), 1.8, face)
    for cx in (25.2, 38.8):
        _overlay(image, (cx - 2.6, 34.3, cx + 2.6, 37.3), (255, 150, 170, 125), blur=1.0, mask=shape)
    return image


# --------------------------------------------------------------------------
# Export + design preview
# --------------------------------------------------------------------------

def _clean_companion_alpha(image: Image.Image) -> Image.Image:
    """Trim soft outer glows/shadows for the chroma-key popout.

    Tk's Windows companion makes one exact key colour transparent; semi-transparent
    pixels composite against that near-black key and would show as dark haze boxes
    on the desktop. Keep each opaque silhouette plus a 2px antialias fringe and
    clear everything beyond it. The main-window art keeps its full glow.
    """
    alpha = image.getchannel("A")
    strong = alpha.point(lambda value: 255 if value >= 128 else 0)
    near = strong.filter(ImageFilter.MaxFilter(5))
    present = alpha.point(lambda value: 255 if value > 0 else 0)
    keep = ImageChops.lighter(strong, ImageChops.multiply(near, present))
    cleaned = image.copy()
    cleaned.putalpha(ImageChops.multiply(alpha, keep))
    return cleaned


def _write(image: Image.Image, name: str) -> list[str]:
    main = image.resize((image.width // SS, image.height // SS), Image.Resampling.LANCZOS)
    main.save(ASSETS / f"{name}-main.png")
    companion_size = (round(main.width * COMPANION_SCALE), round(main.height * COMPANION_SCALE))
    companion = main.resize(companion_size, Image.Resampling.LANCZOS)
    _clean_companion_alpha(companion).save(ASSETS / f"{name}-companion.png")
    return [f"{name}-main.png", f"{name}-companion.png"]


def asset_names() -> list[str]:
    names: list[str] = []
    for index in range(len(HEAD_TILTS)):
        names.append(f"robot-rig-head-{index}")
    for index in range(len(ANTENNA_TILTS)):
        names.append(f"robot-rig-antenna-{index}")
    names += ["robot-rig-arm-left", "robot-rig-arm-right"]
    names += [f"robot-pose-{pose}" for pose in ARM_SPECS if not pose.startswith("arm-")]
    names += ["robot-rig-bed", "robot-rig-torso", "robot-rig-blanket", "robot-prop-star"]
    return names


def _clean_stale_assets() -> list[str]:
    active = {f"{name}-{variant}.png" for name in asset_names() for variant in ("main", "companion")}
    removed = []
    for path in sorted(ASSETS.glob("robot-*.png")):
        if path.name in active:
            continue
        path.unlink()
        removed.append(path.name)
    return removed


def generate() -> list[str]:
    DESIGN.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for index, tilt in enumerate(HEAD_TILTS):
        written += _write(make_head(tilt), f"robot-rig-head-{index}")
    for index, tilt in enumerate(ANTENNA_TILTS):
        written += _write(make_antenna(tilt), f"robot-rig-antenna-{index}")
    for pose in ARM_SPECS:
        prefix = "robot-rig" if pose.startswith("arm-") else "robot-pose"
        written += _write(make_arm(pose), f"{prefix}-{pose}")
    written += _write(make_bed(), "robot-rig-bed")
    written += _write(make_torso(), "robot-rig-torso")
    written += _write(make_blanket(), "robot-rig-blanket")
    written += _write(make_star(), "robot-prop-star")
    removed = _clean_stale_assets()
    if removed:
        print("removed stale assets:", ", ".join(removed))
    print(f"wrote {len(written)} rig asset files")
    return written


def _paste_center(panel: Image.Image, sprite: Image.Image, center: tuple[float, float]) -> None:
    panel.alpha_composite(sprite, (round(center[0] - sprite.width / 2), round(center[1] - sprite.height / 2)))


def _preview_panel(surface: str, right_pose: str, left_pose: str, tilt_index: int, label: str, expression: str = "neutral", star_at: tuple[float, float] | None = None) -> Image.Image:
    width, height = (340, 330) if surface == "companion" else (290, 290)
    scale = COMPANION_SCALE if surface == "companion" else 1.0
    origin_x = 170.0 - 207.0 * scale if surface == "companion" else 0.0
    origin_y = 108.0 - 68.0 * scale if surface == "companion" else 0.0

    def point(x: float, y: float) -> tuple[float, float]:
        return x * scale + origin_x, y * scale + origin_y

    panel = Image.new("RGBA", (width, height), (11, 15, 30, 255))

    def load(name: str) -> Image.Image:
        return Image.open(ASSETS / f"{name}-{surface}.png").convert("RGBA")

    anchor = {key: point(*value) for key, value in ANCHORS.items()}
    _paste_center(panel, load("robot-rig-bed"), anchor["bed"])
    _paste_center(panel, load("robot-rig-torso"), anchor["torso"])
    _paste_center(panel, load("robot-rig-blanket"), anchor["blanket"])
    # Z-order: bed, torso, blanket, star, arm-left, arm-right, head, antenna
    # (arms behind the head and antenna; head/antenna drawn last, on top).
    if star_at is not None:
        _paste_center(panel, load("robot-prop-star"), point(*star_at))
    left_stem = "robot-rig-arm-left" if left_pose == "base" else f"robot-pose-{left_pose}"
    right_stem = "robot-rig-arm-right" if right_pose == "base" else f"robot-pose-{right_pose}"
    _paste_center(panel, load(left_stem), anchor["arm-left"])
    _paste_center(panel, load(right_stem), anchor["arm-right"])
    _paste_center(panel, load(f"robot-rig-head-{tilt_index}"), anchor["head"])
    antenna = load(f"robot-rig-antenna-{tilt_index}")
    ax, ay = anchor["antenna"]
    panel.alpha_composite(antenna, (round(ax - antenna.width / 2), round(ay - antenna.height)))
    _preview_face(panel, surface, expression, HEAD_TILTS[tilt_index], point, width, height)
    ImageDraw.Draw(panel).text((8, height - 16), label, fill=(206, 214, 236, 255))
    return panel


# --------------------------------------------------------------------------
# Live-face geometry. The numbers below are DESIGN units at full head size;
# the preview shrinks them by HEAD_SCALE (0.86) about FACE_SCALE_ORIGIN
# (207, 157), then rotates about (207, 158), so the final canonical numbers
# are:  x' = 207 + 0.86 * (x - 207),  y' = 157 + 0.86 * (y - 157),
# and every radius / stroke width is multiplied by 0.86. app.py should draw
# the already-scaled numbers (see FACE_SCALED summary in the report).
# --------------------------------------------------------------------------
FACE_EYE_CX = (186.0, 228.0)
FACE_EYE_Y = 154.0
FACE_EYE_OPEN = (7.0, 8.0)          # rx, ry; outer glow adds 1.4
FACE_WIDE_SCALE = 1.15
# Happy eyes: half-ellipse arc, endpoints (cx +- 7, 157.5), apex (cx, 148.0).
FACE_HAPPY_ARC = {"half_width": 7.0, "end_y": 157.5, "peak_y": 148.0, "width": 3.2, "samples": 12}
# Cozy eyes: gentle half-ellipse cup, endpoints (cx +- 7, 150.5), bottom (cx, 156.0) = dip 5.5.
FACE_COZY_ARC = {"half_width": 7.0, "end_y": 150.5, "dip_y": 156.0, "width": 3.2, "samples": 12, "lash": 2.4,
                 "lash_from": (6.4, 151.4), "lash_to": (9.4, 149.2)}
# Squint eyes: smooth 3-point quad, outer corners (cx -/+ 6, 148 / 160), apex (cx, 154) toward the centre.
FACE_SQUINT = {"dx": 6.0, "dy": 6.0, "apex_dx": 6.0, "width": 3.0, "samples": 10}
# Blush: #FF9CC6 at 0.60 (core) / 0.28 (halo) over the screen; neutral uses 0.35 / 0.16.
FACE_BLUSH_CX = (173.5, 240.5)
FACE_BLUSH_Y = 170.5
FACE_BLUSH_CORE = (8.2, 4.8)        # rx, ry
FACE_BLUSH_HALO = (10.5, 5.8)       # rx, ry
FACE_BLUSH_HEX = "#A46891"          # core 0.60 pre-blended solid for Tk (over screen px 27,28,67)
FACE_BLUSH_HALO_HEX = "#5B3F67"     # halo 0.28 pre-blended solid for Tk
FACE_BLUSH_SOFT_HEX = "#6B4870"     # neutral core 0.35
FACE_BLUSH_SOFT_HALO_HEX = "#3F3057"  # neutral halo 0.16
# Open happy mouth: rounded "D" grin, x 199..215, top 173.4, baseline 175.6, bowl 7.2 -> y 182.8 (16 x 9.4 @ 207,178.1).
FACE_GRIN = {"cx": 207.0, "top": 173.4, "baseline": 175.6, "half_width": 8.0, "bowl": 7.2}
# Tickle laugh: bigger rounded "D", x 198..216, top 174.2, baseline 176.4, bowl 8.2 -> y 184.6.
FACE_LAUGH = {"cx": 207.0, "top": 174.2, "baseline": 176.4, "half_width": 9.0, "bowl": 8.2}
# Soft smile: endpoints (200, 176) / (214, 176), apex (207, 181.4).
FACE_SMILE = {"cx": 207.0, "half_width": 7.0, "end_y": 176.0, "dip_y": 181.4, "width": 2.9}
# Cozy cat "w": two arcs, x 199.5..214.5, ends y 176.4, dips y 180.0, middle cusp (207, 176.4).
FACE_W = {"cx": 207.0, "half_width": 7.5, "end_y": 176.4, "dip_y": 180.0, "width": 2.6}
FACE_O_WIDE = (3.2, 4.8, 178.0)     # rx, ry, cy (boop "o")
FACE_O_WISH = (2.6, 3.4, 178.0)     # rx, ry, cy (wish "o")
FACE_BROW = {"outer": (6.5, 141.6), "ctrl": (1.0, 134.8), "inner": (-4.5, 140.6), "width": 2.6}  # apex y ~138
FACE_WISH_HIGHLIGHTS = ((3.3, 4.1, 2.6, 3.0), (1.9, 1.5, 1.3, 1.5), (4.7, 2.2, 1.0, 1.2))  # <-x, <-y, rx, ry (up-left gaze)


def _preview_face(panel, surface, expression, tilt, point, width, height):
    """Draw the app's live face (same canonical geometry) on a preview panel."""
    factor = 4
    layer = Image.new("RGBA", (width * factor, height * factor), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    center = (207.0, 158.0)
    angle = math.radians(tilt)
    surface_scale = 220 / 210 if surface == "companion" else 1.0

    def fp(x, y):
        # Face-design units -> shrunk face (HEAD_SCALE about (207, 157)) ->
        # rotated about the head centre (207, 158) -> panel pixels.
        sx = FACE_SCALE_ORIGIN[0] + (x - FACE_SCALE_ORIGIN[0]) * HEAD_SCALE
        sy = FACE_SCALE_ORIGIN[1] + (y - FACE_SCALE_ORIGIN[1]) * HEAD_SCALE
        dx, dy = sx - center[0], sy - center[1]
        rx = center[0] + dx * math.cos(angle) - dy * math.sin(angle)
        ry = center[1] + dx * math.sin(angle) + dy * math.cos(angle)
        px, py = point(rx, ry)
        return px * factor, py * factor

    def oval(cx, cy, rx, ry, color):
        x0, y0 = fp(cx - rx, cy - ry)
        x1, y1 = fp(cx + rx, cy + ry)
        draw.ellipse((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)), fill=color)

    def curve(points, color, stroke):
        px = [fp(x, y) for x, y in points]
        w = max(1, round(stroke * HEAD_SCALE * factor * surface_scale))
        draw.line(px, fill=color, width=w, joint="curve")
        radius = w / 2.0
        for x, y in (px[0], px[-1]):
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)

    def fill(points, color):
        draw.polygon([fp(x, y) for x, y in points], fill=color)

    def grin(spec, color):
        cx, top, base = spec["cx"], spec["top"], spec["baseline"]
        hw, bowl = spec["half_width"], spec["bowl"]
        pts = _quad((cx - hw, base), (cx, 2.0 * top - base), (cx + hw, base), 10)
        for index in range(1, 14):
            theta = math.pi * index / 13.0
            pts.append((cx + hw * math.cos(theta), base + bowl * math.sin(theta)))
        fill(pts, color)

    def arc_points(cx, half_w, end_y, rise, samples):
        return [
            (cx + half_w * math.cos(math.pi * index / samples), end_y - rise * math.sin(math.pi * index / samples))
            for index in range(samples + 1)
        ]

    mint = (178, 255, 236, 255)
    white = (255, 255, 255, 235)
    pink = (255, 156, 198)  # #FF9CC6
    eye_y = FACE_EYE_Y

    for side, cx in zip(("left", "right"), FACE_EYE_CX):
        if expression in ("happy", "cheer"):
            arc = FACE_HAPPY_ARC
            curve(arc_points(cx, arc["half_width"], arc["end_y"], arc["end_y"] - arc["peak_y"], arc["samples"]), mint, arc["width"])
        elif expression == "cozy":
            arc = FACE_COZY_ARC
            curve(arc_points(cx, arc["half_width"], arc["end_y"], arc["dip_y"] - arc["end_y"], arc["samples"]), mint, arc["width"])
            outer = -1.0 if side == "left" else 1.0
            (fx, fy), (tx, ty) = arc["lash_from"], arc["lash_to"]
            curve([(cx + outer * fx, fy), (cx + outer * tx, ty)], mint, arc["lash"])
        elif expression == "squint":
            inward = 1.0 if side == "left" else -1.0
            pts = _quad((cx - inward * FACE_SQUINT["dx"], eye_y - FACE_SQUINT["dy"]),
                        (cx + inward * FACE_SQUINT["apex_dx"], eye_y),
                        (cx - inward * FACE_SQUINT["dx"], eye_y + FACE_SQUINT["dy"]), FACE_SQUINT["samples"])
            curve(pts, mint, FACE_SQUINT["width"])
        else:
            wide = FACE_WIDE_SCALE if expression == "wide" else 1.0
            oval(cx, eye_y, FACE_EYE_OPEN[0] * wide + 1.4, FACE_EYE_OPEN[1] * wide + 1.4, (64, 170, 158, 255))
            oval(cx, eye_y, FACE_EYE_OPEN[0] * wide, FACE_EYE_OPEN[1] * wide, mint)
            if expression == "wish":
                # Gaze up-left toward the floating star: highlights + extra sparkle shift.
                for ox, oy, rx, ry in FACE_WISH_HIGHLIGHTS:
                    oval(cx - ox, eye_y - oy, rx, ry, white)
            else:
                oval(cx - 2.7, eye_y - 3.4, 2.5, 2.9, white)
                oval(cx + 2.6, eye_y + 2.7, 1.3, 1.5, white)
            if expression == "wide":
                outer = -1.0 if side == "left" else 1.0
                (ox, oy), (kx, ky), (ix, iy) = FACE_BROW["outer"], FACE_BROW["ctrl"], FACE_BROW["inner"]
                brow = _quad((cx + outer * ox, oy), (cx + outer * kx, ky), (cx + outer * ix, iy), 8)
                curve(brow, mint, FACE_BROW["width"])

    if expression in ("happy", "cheer", "cozy", "wish", "wide", "squint"):
        core_alpha, halo_alpha = 153, 71     # #FF9CC6 at 0.60 / 0.28
    else:
        core_alpha, halo_alpha = 89, 41      # neutral: 0.35 / 0.16
    for bx in FACE_BLUSH_CX:
        oval(bx, FACE_BLUSH_Y, FACE_BLUSH_HALO[0], FACE_BLUSH_HALO[1], pink + (halo_alpha,))
        oval(bx, FACE_BLUSH_Y, FACE_BLUSH_CORE[0], FACE_BLUSH_CORE[1], pink + (core_alpha,))

    if expression in ("happy", "cheer"):
        grin(FACE_GRIN, mint)
    elif expression == "squint":
        grin(FACE_LAUGH, mint)
    elif expression == "wish":
        oval(207.0, FACE_O_WISH[2], FACE_O_WISH[0], FACE_O_WISH[1], mint)
    elif expression == "wide":
        oval(207.0, FACE_O_WIDE[2], FACE_O_WIDE[0], FACE_O_WIDE[1], mint)
    elif expression == "cozy":
        base_y, hw, dip = FACE_W["end_y"], FACE_W["half_width"], FACE_W["dip_y"]
        ctrl = 2.0 * dip - base_y
        curve(_quad((207.0 - hw, base_y), (207.0 - hw * 0.52, ctrl), (207.0, base_y), 10), mint, FACE_W["width"])
        curve(_quad((207.0, base_y), (207.0 + hw * 0.52, ctrl), (207.0 + hw, base_y), 10), mint, FACE_W["width"])
    else:
        smile = FACE_SMILE
        curve(_quad((smile["cx"] - smile["half_width"], smile["end_y"]),
                    (smile["cx"], 2.0 * smile["dip_y"] - smile["end_y"]),
                    (smile["cx"] + smile["half_width"], smile["end_y"]), 12), mint, smile["width"])

    layer = layer.resize((width, height), Image.Resampling.LANCZOS)
    panel.alpha_composite(layer)


def render_preview() -> None:
    poses = (
        ("neutral", "base", "base", 3, "neutral", None),
        ("wave", "base", "right-wave-up", 3, "happy", None),
        ("wave-out", "base", "right-wave-out", 4, "happy", None),
        ("wish", "left-wish", "right-wish", 2, "wish", WISH_STAR_CENTER),
        ("cuddle", "left-cuddle", "right-cuddle", 3, "cozy", CUDDLE_STAR_CENTER),
        ("boop", "base", "right-boop", 2, "wide", None),
        ("dance-a", "left-wave-up", "right-dance", 1, "cheer", None),
        ("dance-b", "left-dance", "right-wave-up", 5, "cheer", None),
        ("tickle", "base", "base", 3, "squint", None),
        ("cozy", "base", "base", 2, "cozy", None),
    )
    cell_w = 340
    sheet = Image.new("RGB", (cell_w * len(poses), 660), (7, 10, 20))
    for column, (label, left_pose, right_pose, tilt_index, expression, star_at) in enumerate(poses):
        main_panel = _preview_panel("main", right_pose, left_pose, tilt_index, f"main - {label}", expression, star_at)
        comp_panel = _preview_panel("companion", right_pose, left_pose, tilt_index, f"companion - {label}", expression, star_at)
        sheet.paste(main_panel.convert("RGB"), (column * cell_w + 25, 10))
        sheet.paste(comp_panel.convert("RGB"), (column * cell_w, 330))
    target = DESIGN / "rig-v3-art-preview.png"
    sheet.save(target)
    print("preview:", target)


def main() -> None:
    generate()
    render_preview()


if __name__ == "__main__":
    main()
