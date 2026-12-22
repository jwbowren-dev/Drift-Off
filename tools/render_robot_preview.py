"""Render the real Drift Off v3 runtime into a static main+companion QA contact sheet.

This is deliberately *not* a second PIL drawing of the rig:

* The robot art, layer order, anchors, companion transform, head/antenna tilt
  variants, live face (eyes / mouth / blush), effects, star plush, bubble and
  text are all produced by the real ``SleepTimerApp`` render path in ``app.py``.
* This tool starts the source app, pins the reaction clock to a chosen phase,
  calls the app's own animation-loop body (``_animate_scene``) and grabs the
  main-scene canvas and the transparent companion window with ``ImageGrab``.
  No geometry, face coordinates, pose mapping, or draw order are duplicated
  here, so the sheet cannot drift from the runtime.
* It is "static" because the scheduled ``after`` animation loop is cancelled
  and every pose is rendered at one fixed phase instead of playing in time.
* Companion cells are the companion window's own pixels grabbed with
  ``ImageGrab.grab(window=hwnd)``; the window's transparent chroma key
  (``#010203``) is replaced by the sheet's neutral backdrop so transparent
  desktop content cannot hide a defect. Every pixel the app drew is kept
  exactly as captured. ``--screen-grab`` uses the on-screen rectangle grab
  instead (useful on a clean desktop, noisy under other windows).

Outputs
-------
``design/rig-v3-runtime-contact-sheet.png`` (+ ``.json`` metadata, alongside).
Never touches the ``ui-rig-v2-*`` evidence or the generator's
``design/rig-v3-art-preview.png``.

Usage
-----
    py -3 -B tools\\render_robot_preview.py
    py -3 -B tools\\render_robot_preview.py --progress 0.15 --out design\\other.png

The module also exposes ``RuntimeRender`` (the deterministic runtime driver),
which ``capture_live_robot_reactions.py`` reuses so both tools exercise the
app the same way.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageGrab

import app
from tools.capture_safety import cancel_countdown_tick, disarm_shutdown_for_capture, refresh_timer_for_capture


# ---------------------------------------------------------------------------
# v3 readiness guard
# ---------------------------------------------------------------------------

V3_POSES = (
    "right-wave-up", "right-wave-out", "left-wave-up", "left-dance", "right-dance",
    "right-boop", "left-cuddle", "right-cuddle", "left-wish", "right-wish",
)
V3_ASSETS = (
    "assets/robot-rig-head-0-main.png",
    "assets/robot-rig-head-0-companion.png",
    "assets/robot-rig-antenna-0-main.png",
    "assets/robot-rig-antenna-0-companion.png",
    "assets/robot-prop-star-main.png",
    "assets/robot-prop-star-companion.png",
    "assets/robot-pose-left-wish-main.png",
    "assets/robot-pose-left-wave-up-main.png",
)
V3_FUNCTIONS = ("robot_motion_frame", "photo_rig_point", "photo_rig_anchor", "arm_pose_offset")


def app_is_v3() -> tuple[bool, list[str]]:
    """Return (is_v3, reasons) by inspecting the imported app + its source/assets."""
    reasons: list[str] = []
    for name in ("HEAD_TILTS", "ANTENNA_TILTS", "RIG_POSES", "RIG_Z_ORDER", "MAIN_RIG_ANCHORS", "PHOTO_HEAD_BOUNDS", "COMPANION_RIG_SCALE", "COMPANION_RIG_ORIGIN"):
        if not hasattr(app, name):
            reasons.append(f"app.{name} missing")
    for name in V3_FUNCTIONS:
        if not callable(getattr(app, name, None)):
            reasons.append(f"app.{name}() missing")
    if hasattr(app, "RIG_POSES"):
        for pose in V3_POSES:
            if pose not in app.RIG_POSES:
                reasons.append(f"RIG_POSES missing {pose}")
    if hasattr(app, "HEAD_TILTS") and len(app.HEAD_TILTS) != 7:
        reasons.append("HEAD_TILTS is not 7 entries")
    for rel in V3_ASSETS:
        if not (ROOT / rel).exists():
            reasons.append(f"missing {rel}")
    try:
        source = (ROOT / "app.py").read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        reasons.append(f"cannot read app.py: {exc}")
        source = ""
    if "HEAD_TILTS" not in source:
        reasons.append("app.py source has no HEAD_TILTS")
    if "robot-rig-head" not in source:
        reasons.append("app.py source has no robot-rig-head lookup")
    if "robot-prop-star" not in source:
        reasons.append("app.py source has no robot-prop-star lookup")
    return (not reasons), reasons


def app_source_sha256() -> str:
    try:
        return hashlib.sha256((ROOT / "app.py").read_bytes()).hexdigest()
    except OSError:
        return ""


def assets_fingerprint() -> str:
    """SHA-256 over the runtime asset set (names/sizes/mtimes/content) at call time."""
    digest = hashlib.sha256()
    try:
        names = sorted(app.runtime_asset_names()) if hasattr(app, "runtime_asset_names") else []
    except Exception:
        names = []
    assets = ROOT / "assets"
    for name in names:
        path = assets / name
        try:
            stat = path.stat()
            digest.update(f"{name}:{stat.st_size}:{int(stat.st_mtime)}:".encode())
            digest.update(path.read_bytes())
        except OSError:
            digest.update(f"{name}:missing:".encode())
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Small UI helpers shared with the capture tool
# ---------------------------------------------------------------------------

BG = (7, 11, 20)          # #070B14
CELL_BG = (11, 16, 28)    # #0B101C
TEXT = (232, 236, 246)
MUTED = (148, 160, 186)
DIM = (96, 108, 136)
ACCENT = (157, 255, 224)
BORDER = (30, 42, 64)

_LABEL_REPLACEMENTS = {"♥": "<3", "✦": "*", "✦": "*", "♪": "note", "♫": "notes", "—": "-", "–": "-", "…": "...", "→": "->", "★": "*", "♡": "<3"}
_FONT_CACHE: dict[tuple[int, bool], object] = {}


def safe_label(text: str) -> str:
    """ASCII-safe text for PIL captions (Tk still renders the real bubble glyphs)."""
    out: list[str] = []
    for ch in str(text):
        if ord(ch) < 128:
            out.append(ch)
        elif ch in _LABEL_REPLACEMENTS:
            out.append(_LABEL_REPLACEMENTS[ch])
        else:
            normal = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode("ascii")
            out.append(normal or "?")
    return "".join(out)


def _font_file(bold: bool) -> str | None:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    names = ("segoeuib.ttf", "seguisb.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "segoeuii.ttf", "arial.ttf")
    for name in names:
        candidate = windir / "Fonts" / name
        if candidate.exists():
            return str(candidate)
    return None


def font(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _FONT_CACHE:
        path = _font_file(bold)
        try:
            _FONT_CACHE[key] = ImageFont.truetype(path, size) if path else ImageFont.load_default()
        except OSError:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def fit_text(draw: ImageDraw.ImageDraw, text: str, fnt, max_width: int) -> str:
    """Trim a caption to the cell width so labels never bleed into the next cell."""
    if draw.textlength(text, font=fnt) <= max_width:
        return text
    trimmed = text
    while trimmed and draw.textlength(trimmed + "...", font=fnt) > max_width:
        trimmed = trimmed[:-1]
    return trimmed.rstrip() + "..."


def _desktop_window_class(x: int, y: int) -> str:
    """Class name of the topmost window at a screen point (Windows only)."""
    if sys.platform != "win32":
        return ""
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        if not hwnd:
            return ""
        buffer = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, buffer, 128)
        return buffer.value
    except Exception:
        return ""


_DESKTOP_PREFIXES = ("Progman", "WorkerW", "SysListView32", "SHELLDLL_DefView", "Static")


def choose_clear_spot(left: int, top: int, width: int, height: int, win_w: int, win_h: int, margin: int = 24) -> tuple[int, int, list[str]]:
    """Pick a work-area spot whose sampled points sit over the desktop/icon layer.

    The companion is topmost so it is always visible, but preferring a spot with
    the bare desktop behind keeps raw ImageGrab frames readable. If every
    candidate has other windows behind it, fall back to the top-left corner.
    """
    candidates = [
        (left + margin, top + margin),
        (left + max(0, width - win_w - margin), top + margin),
        (left + margin, top + max(0, height - win_h - margin)),
        (left + max(0, width - win_w - margin), top + max(0, height - win_h - margin)),
        (left + max(0, (width - win_w) // 2), top + margin),
    ]
    best: tuple[int, int, int, list[str]] | None = None
    for x, y in candidates:
        points = [(x + win_w // 2, y + win_h // 2), (x + win_w - 24, y + 24), (x + 24, y + win_h - 24)]
        classes = [_desktop_window_class(px, py) for px, py in points]
        hits = sum(1 for cls in classes if any(cls.startswith(prefix) for prefix in _DESKTOP_PREFIXES))
        if best is None or hits > best[0]:
            best = (hits, x, y, classes)
        if hits == len(points):
            break
    assert best is not None
    return best[1], best[2], best[3]


def reaction_durations() -> list[float]:
    """Deterministic mid-range duration per reaction (the app itself randomises inside the range)."""
    out: list[float] = []
    for index in range(len(app.BOT_REACTIONS)):
        try:
            low, high = app.REACTION_DURATION_RANGES[index]
            out.append(round((float(low) + float(high)) / 2.0, 3))
        except Exception:
            out.append(1.6)
    return out


def reaction_bubble(index: int) -> str:
    """Deterministic first-variant bubble copy for a reaction."""
    try:
        return str(app.BOT_REACTION_VARIANTS[index][0][1])
    except Exception:
        try:
            return str(app.BOT_REACTIONS[index][1])
        except Exception:
            return ""


# ---------------------------------------------------------------------------
# Deterministic runtime driver
# ---------------------------------------------------------------------------


class RuntimeRender:
    """Drive the real SleepTimerApp render path at fixed reaction phases.

    The app's normal ``_animate_scene`` loop schedules itself with ``after``.
    Here that scheduled job is cancelled and the same loop body is called
    directly with a pinned ``animation_started`` / ``bot_reaction_started``
    clock, so each call renders exactly one deterministic frame of the real
    runtime (main or companion, depending on companion mode) with no code
    path replaced or simulated by the tool.
    """

    def __init__(self, progress: float = 0.15, log=print):
        self.log = log
        self.app = app
        self.progress = max(0.0, min(0.9, float(progress)))
        self.W = int(getattr(app, "COMPANION_WIDTH", 340))
        self.H = int(getattr(app, "COMPANION_HEIGHT", 330))
        # Fingerprint app.py + assets immediately before and after construction:
        # the Tk app loads its images during __init__, so a mid-run edit would
        # mean the evidence mixes revisions. Recorded in the output metadata.
        app_before, assets_before = app_source_sha256(), assets_fingerprint()
        self.timer = app.SleepTimerApp()
        self.timer.update_idletasks()
        self.timer.update()
        self.app_sha_at_load = app_source_sha256()
        self.assets_sha_at_load = assets_fingerprint()
        self.app_sha_before = app_before
        self.assets_sha_before = assets_before
        if self.app_sha_at_load != app_before or self.assets_sha_at_load != assets_before:
            self.log("WARNING: app.py/assets changed while SleepTimerApp() was constructing; captures may mix revisions")
        disarm_shutdown_for_capture(self.timer)
        self._cancel_animation()
        self.companion_rect: tuple[int, int, int, int] | None = None
        self.main_scene_rect: tuple[int, int, int, int] | None = None
        self.window_rect: tuple[int, int, int, int] | None = None
        self.window_size: tuple[int, int] | None = None
        self.tickle_duration = 0.0
        self.tickle_elapsed = 1.0
        self.tickle_intensity = 0.0
        self.tickle_copy = ""
        self._start_timer()

    # -- setup ------------------------------------------------------------

    def _start_timer(self) -> None:
        timer = self.timer
        timer.selected_preset.set("1 hour")
        timer.start_timer()
        timer.update_idletasks()
        timer.update()
        self._cancel_animation()
        total = int(getattr(timer.state, "total_seconds", 0))
        if total <= 0 or not timer.state.running:
            raise RuntimeError("start_timer() did not start a running countdown")
        # Simulate a stable, mildly sleepy point in the countdown so captures
        # show the normal running-timer look rather than the t=0 wake state.
        now = time.monotonic()
        timer.state.start(total, now=now - self.progress * total)
        tick_job = getattr(timer, "tick_job", None)
        if tick_job:
            try:
                timer.after_cancel(tick_job)
            except Exception:
                pass
            timer.tick_job = None
        refresh_timer_for_capture(timer)
        timer.update_idletasks()
        timer.update()
        self._cancel_animation()
        self.total_seconds = total
        sleepiness = app.countdown_sleepiness(timer.state.remaining(), total)
        self.sleepiness = sleepiness
        self.log(f"timer running: {app.format_duration(timer.state.remaining())} left (~{self.progress * 100:.0f}% elapsed, sleepiness {sleepiness:.3f})")

    def _cancel_animation(self) -> None:
        timer = self.timer
        job = getattr(timer, "animation_job", None)
        if job:
            try:
                timer.after_cancel(job)
            except Exception:
                pass
            try:
                timer.animation_job = None
            except Exception:
                pass

    def _work_area(self) -> tuple[int, int, int, int]:
        timer = self.timer
        try:
            return app.primary_work_area(timer.winfo_screenwidth(), timer.winfo_screenheight())
        except Exception:
            return 0, 0, timer.winfo_screenwidth(), timer.winfo_screenheight()

    @staticmethod
    def _window_rect(window, width: int, height: int) -> tuple[int, int, int, int]:
        x, y = window.winfo_rootx(), window.winfo_rooty()
        return int(x), int(y), int(x) + int(width), int(y) + int(height)

    # -- surfaces ---------------------------------------------------------

    def show_companion(self, spot: tuple[int, int] | None = None) -> None:
        timer = self.timer
        window = getattr(timer, "companion_window", None)
        if window is None:
            raise RuntimeError("app has no companion_window; cannot capture the transparent companion")
        timer.enter_companion_mode()
        timer.update_idletasks()
        timer.update()
        self._cancel_animation()
        if not getattr(timer, "companion_active", False) or not window.winfo_viewable():
            raise RuntimeError("enter_companion_mode() did not show the companion window")
        work_left, work_top, work_w, work_h = self._work_area()
        if spot is None:
            x, y, behind = choose_clear_spot(work_left, work_top, work_w, work_h, self.W, self.H)
        else:
            x, y, behind = int(spot[0]), int(spot[1]), []
        window.geometry(f"{self.W}x{self.H}+{x}+{y}")
        window.lift()
        timer.update_idletasks()
        timer.update()
        time.sleep(0.15)
        timer.update()
        self._cancel_animation()
        self.companion_rect = self._window_rect(window, self.W, self.H)
        self.log(f"companion placed at ({x}, {y}); grabbed rect {self.companion_rect}; windows behind: {behind}")

    def companion_hwnd(self) -> int:
        window = self.timer.companion_window
        try:
            frame = window.wm_frame()
            if frame and int(frame, 16):
                return int(frame, 16)
        except Exception:
            pass
        return int(window.winfo_id())

    def grab_companion(self, screen: bool = False) -> Image.Image:
        """Grab the live companion window at its current frame.

        Default: ``ImageGrab.grab(window=hwnd)`` returns the window's own
        340x330 pixels (transparent chroma-key pixels included). Set
        ``screen=True`` to grab the on-screen rectangle instead, or pass
        ``self.force_screen_grab = True`` to skip the window grab.
        """
        window = self.timer.companion_window
        self.companion_rect = self._window_rect(window, self.W, self.H)
        if not screen and not getattr(self, "force_screen_grab", False):
            try:
                image = ImageGrab.grab(window=self.companion_hwnd())
                if image.size == (self.W, self.H):
                    self.companion_grab_mode = "window"
                    return image.convert("RGB")
                self.last_grab_note = f"window grab returned {image.size}, using screen grab"
            except Exception as exc:
                self.last_grab_note = f"window grab failed ({exc}); using screen grab"
        self.companion_grab_mode = "screen"
        return ImageGrab.grab(self.companion_rect).convert("RGB")

    def default_window_size(self) -> tuple[int, int]:
        try:
            w, h = app.MAIN_WINDOW_DEFAULT
            return int(w), int(h)
        except Exception:
            return 900, 740

    def compact_window_size(self) -> tuple[int, int]:
        try:
            w, h = app.MAIN_WINDOW_MIN
            return int(w), int(h)
        except Exception:
            return 780, 710

    def _settle_layout(self, width: int, height: int, timeout: float = 1.2) -> None:
        """Wait for Tk Configure -> _apply_responsive_layout to settle after a move/resize."""
        timer = self.timer
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            timer.update_idletasks()
            timer.update()
            self._cancel_animation()
            settled = (
                int(timer.winfo_width()) == int(width)
                and int(timer.winfo_height()) == int(height)
                and not getattr(timer, "resize_job", None)
                and not getattr(timer, "resize_dirty", False)
            )
            if settled:
                break
            time.sleep(0.02)
        # One extra idle pass so the scene hero backdrop crop / clamped labels repaint.
        time.sleep(0.10)
        timer.update_idletasks()
        timer.update()
        self._cancel_animation()

    def show_main(self, spot: tuple[int, int] | None = None, size: tuple[int, int] | None = None) -> None:
        """Show and position the real main window at ``size`` (default: current size).

        The main window in v3 is a full-window night-bedroom composition: the root
        client area is the screenshot surface (900x740 default, 780x710 compact),
        and the 290x290 robot scene canvas is placed inside it by ``app.main_layout``.
        """
        timer = self.timer
        if getattr(timer, "companion_active", False):
            timer.exit_companion_mode()
            timer.update_idletasks()
            timer.update()
        self._cancel_animation()
        timer.update_idletasks()
        timer.update()
        if size is None:
            win_w, win_h = max(int(timer.winfo_width()), 1), max(int(timer.winfo_height()), 1)
        else:
            win_w, win_h = int(size[0]), int(size[1])
        work_left, work_top, work_w, work_h = self._work_area()
        if spot is None:
            x, y, behind = choose_clear_spot(work_left, work_top, work_w, work_h, win_w, win_h)
        else:
            x, y, behind = int(spot[0]), int(spot[1]), []
        try:
            timer.attributes("-topmost", True)
        except Exception:
            pass
        timer.deiconify()
        timer.lift()
        try:
            timer.focus_force()
        except Exception:
            pass
        timer.update_idletasks()
        timer.update()
        time.sleep(0.05)
        timer.update()
        # Size/position after the window is mapped and stable: Tk on Windows
        # can drop a geometry request made across deiconify (observed: the
        # first +x+y after companion mode reverted to the cascade position).
        # Apply, settle the responsive layout, verify, and retry if needed.
        # The app caps its window at wm_maxsize() (BACKDROP_LARGE_SIZE 1800x1480),
        # so a large request such as 1920x1080 legitimately lands at 1800x1080.
        try:
            max_w, max_h = (int(v) for v in timer.wm_maxsize())
        except Exception:
            max_w, max_h = win_w, win_h
        expect_w = min(win_w, max_w) if max_w > 1 else win_w
        expect_h = min(win_h, max_h) if max_h > 1 else win_h
        outer_ok = False
        for _attempt in range(5):
            timer.geometry(f"{win_w}x{win_h}+{x}+{y}")
            timer.update_idletasks()
            timer.update()
            time.sleep(0.08)
            timer.update()
            self._settle_layout(expect_w, expect_h)
            wx, wy = int(timer.winfo_rootx()), int(timer.winfo_rooty())
            if abs(wx - x) <= 48 and abs(wy - y) <= 72 and int(timer.winfo_width()) == expect_w and int(timer.winfo_height()) == expect_h:
                outer_ok = True
                break
        if not outer_ok:
            self.log(f"WARNING: main window did not take requested position/size ({x},{y}) {win_w}x{win_h} (expected {expect_w}x{expect_h} after maxsize); actual client origin ({timer.winfo_rootx()}, {timer.winfo_rooty()}) {timer.winfo_width()}x{timer.winfo_height()}")
        elif (expect_w, expect_h) != (win_w, win_h):
            self.log(f"note: window capped by maxsize {max_w}x{max_h}: requested {win_w}x{win_h} -> actual {expect_w}x{expect_h}")
        self.window_size = (int(timer.winfo_width()), int(timer.winfo_height()))
        rx, ry = int(timer.winfo_rootx()), int(timer.winfo_rooty())
        self.window_rect = (rx, ry, rx + self.window_size[0], ry + self.window_size[1])
        compact = "n/a"
        if hasattr(app, "main_layout"):
            try:
                compact = bool(app.main_layout(*self.window_size)["compact"])
            except Exception:
                pass
        self.log(f"main window placed at ({x}, {y}) {self.window_size[0]}x{self.window_size[1]} (compact={compact}); client rect {self.window_rect}; windows behind: {behind}")

    def grab_window(self) -> Image.Image:
        """Grab the whole main-window client area (900x740 default / 780x710 compact)."""
        timer = self.timer
        x, y = int(timer.winfo_rootx()), int(timer.winfo_rooty())
        w, h = int(timer.winfo_width()), int(timer.winfo_height())
        self.window_size = (w, h)
        self.window_rect = (x, y, x + w, y + h)
        return ImageGrab.grab(self.window_rect).convert("RGB")

    def grab_main_scene(self) -> Image.Image:
        """Grab the opaque 290x290 robot scene canvas inside the main window."""
        timer = self.timer
        canvas = timer.canvas
        x, y = int(canvas.winfo_rootx()), int(canvas.winfo_rooty())
        w, h = int(canvas.winfo_width()), int(canvas.winfo_height())
        self.main_scene_rect = (x, y, x + w, y + h)
        return ImageGrab.grab(self.main_scene_rect).convert("RGB")

    # -- frame driving ----------------------------------------------------

    def _neutralize_gaze(self) -> None:
        """Pin gaze inputs so idle eyes do not depend on where the real mouse sits."""
        timer = self.timer
        for name in ("main_gaze_x", "main_gaze_y", "companion_gaze_x", "companion_gaze_y"):
            if hasattr(timer, name):
                try:
                    setattr(timer, name, 0.0)
                except Exception:
                    pass
        center = getattr(app, "PHOTO_FACE_CENTER", (145.0, 145.0))
        if hasattr(timer, "cursor_canvas_x"):
            timer.cursor_canvas_x = float(center[0])
        if hasattr(timer, "cursor_canvas_y"):
            timer.cursor_canvas_y = float(center[1])

    def _set_main_reaction_text(self, text: str) -> None:
        timer = self.timer
        item = getattr(timer, "bot_reaction_text", None)
        if item is not None:
            try:
                timer.canvas.itemconfigure(item, text=text)
            except Exception:
                pass

    def render(
        self,
        *,
        reaction: int = -1,
        age: float = 0.0,
        duration: float = 0.0,
        elapsed: float = 2.0,
        tickle_remaining: float = 0.0,
        tickle_intensity: float = 0.0,
        bubble: str | None = None,
        tickle_copy: str | None = None,
        settle: float = 0.0,
    ) -> None:
        """Render one deterministic frame of the real runtime loop body.

        ``settle`` delays the Tk flush slightly after the draw so the grabbed
        pixels are guaranteed to be the frame just rendered.
        """
        timer = self.timer
        self._cancel_animation()
        now = time.monotonic()
        timer.animation_started = now - float(elapsed)
        if reaction is not None and reaction >= 0:
            timer.bot_reaction = int(reaction)
            timer.bot_reaction_started = float(elapsed) - float(age)
            timer.bot_reaction_duration = float(duration)
            if bubble is not None:
                timer.active_bot_bubble = bubble
                self._set_main_reaction_text(bubble)
        else:
            timer.bot_reaction = -1
            timer.bot_reaction_started = -100.0
        if tickle_remaining > 0.0:
            timer.bot_tickle_until = float(elapsed) + float(tickle_remaining)
            timer.bot_tickle_intensity = float(tickle_intensity)
        else:
            timer.bot_tickle_until = -100.0
            timer.bot_tickle_intensity = 0.0
        if tickle_copy:
            timer.bot_tickle_copy = tickle_copy
            self._set_main_reaction_text(tickle_copy)
        self._neutralize_gaze()
        timer._animate_scene()
        self._cancel_animation()
        timer.update_idletasks()
        timer.update()
        self._cancel_animation()
        if settle > 0.0:
            time.sleep(settle)
            timer.update_idletasks()

    def start_tickle(self, speed: float = 480.0, elapsed: float = 1.0) -> float:
        """Exercise the app's real tickle entry point and pin its window for sampling."""
        timer = self.timer
        self._cancel_animation()
        timer.animation_started = time.monotonic() - float(elapsed)
        timer.bot_reaction = -1
        timer.bot_reaction_started = -100.0
        timer.bot_tickle_until = -100.0
        timer.bot_tickle_intensity = 0.0
        timer._start_bot_tickle(float(speed))
        self.tickle_elapsed = float(elapsed)
        self.tickle_duration = max(0.2, float(timer.bot_tickle_until) - float(elapsed))
        self.tickle_intensity = float(timer.bot_tickle_intensity)
        self.tickle_copy = str(timer.bot_tickle_copy)
        return self.tickle_duration

    def render_tickle(self, age: float) -> None:
        self.render(
            reaction=-1,
            elapsed=self.tickle_elapsed + float(age),
            tickle_remaining=max(0.0, self.tickle_duration - float(age)),
            tickle_intensity=self.tickle_intensity,
            tickle_copy=self.tickle_copy,
            settle=0.0,
        )

    def revision_check(self) -> dict:
        """Compare the revision loaded at construction with the files on disk now."""
        app_now, assets_now = app_source_sha256(), assets_fingerprint()
        loaded = {
            "app_sha256_at_load": self.app_sha_at_load,
            "assets_fingerprint_at_load": self.assets_sha_at_load,
            "app_sha256_now": app_now,
            "assets_fingerprint_now": assets_now,
            "app_changed_during_capture": app_now != self.app_sha_at_load,
            "assets_changed_during_capture": assets_now != self.assets_sha_at_load,
        }
        if loaded["app_changed_during_capture"] or loaded["assets_changed_during_capture"]:
            self.log(
                "WARNING: app.py/assets changed while this capture was running "
                f"(app {self.app_sha_at_load[:12]} -> {app_now[:12]}, "
                f"assets {self.assets_sha_at_load[:12]} -> {assets_now[:12]}); "
                "re-run once the revision is stable."
            )
        return loaded

    # -- teardown ---------------------------------------------------------

    def close(self) -> None:
        timer = self.timer
        try:
            self._cancel_animation()
            cancel_countdown_tick(timer)
            if timer.state.running:
                timer.cancel_timer()
        except Exception as exc:  # pragma: no cover - cleanup best effort
            self.log(f"cleanup warning: {exc}")
        try:
            timer.destroy()
        except Exception as exc:  # pragma: no cover
            self.log(f"destroy warning: {exc}")


# ---------------------------------------------------------------------------
# Static contact-sheet poses
# ---------------------------------------------------------------------------

PREVIEW_ORDER = ("neutral", "wave", "wish", "cuddle", "boop", "dance A", "dance B", "cozy")


def preview_poses() -> list[dict]:
    """Pose specs for the static sheet, anchored to the app's own choreography.

    Ages are chosen from the runtime choreography (anticipation, beat length,
    star arrival) so each panel lands on the readable action of the reaction.
    """
    durations = reaction_durations()
    wave, cuddle, wish, cozy, boop, dance = durations[:6]
    try:
        beat_len = float(app.dance_beat_length(dance))
    except Exception:
        beat_len = 0.32
    wave_segment = max(0.05, (0.76 * wave - 0.30) / 4.0)
    specs = [
        dict(name="neutral", caption="idle - normal eyes, soft smile", reaction=-1, age=0.0, elapsed=1.2),
        dict(name="wave", caption="happy - right wave raised + motion arcs", reaction=0, age=0.30 + 0.45 * wave_segment, elapsed=1.7),
        dict(name="wish", caption="wish - star floated to corner + sparkles", reaction=2, age=min(wish * 0.62, 0.76 * wish + 0.06), elapsed=2.2),
        dict(name="cuddle", caption="cozy - star hug at chest, both paws", reaction=1, age=cuddle * 0.46, elapsed=2.7),
        dict(name="boop", caption="wide - right boop, hop + antenna ping", reaction=4, age=min(0.34, 0.30 * boop), elapsed=3.2),
        dict(name="dance A", caption="happy - beat A, lean left, arms wide", reaction=5, age=0.14 + 0.55 * beat_len, elapsed=3.7),
        dict(name="dance B", caption="happy - beat B, lean right + wink", reaction=5, age=0.14 + 1.55 * beat_len, elapsed=4.2),
        dict(name="cozy", caption="cozy - blanket lifted, relaxed eyes", reaction=3, age=cozy * 0.46, elapsed=4.7),
    ]
    for spec in specs:
        reaction = spec["reaction"]
        if reaction >= 0:
            duration = durations[reaction]
            spec["duration"] = duration
            spec["age"] = round(min(float(spec["age"]), duration * 0.93), 3)
            spec["bubble"] = reaction_bubble(reaction)
            spec["phase"] = round(spec["age"] / duration, 3)
        else:
            spec["duration"] = 0.0
            spec["bubble"] = ""
            spec["phase"] = 0.0
    return specs


# ---------------------------------------------------------------------------
# Image composition
# ---------------------------------------------------------------------------


COMPANION_KEY = (1, 2, 3)  # app.py companion window's -transparentcolor key (#010203)


def clean_companion_frame(frame: Image.Image, backdrop: tuple[int, int, int] = CELL_BG) -> Image.Image:
    """Replace the companion window's transparent chroma key with ``backdrop``.

    Works for both grab modes: a window grab has key-colored holes where the
    window is transparent; an on-screen grab has no key pixels (the desktop is
    already composited there), so it passes through unchanged. Only exact key
    pixels are replaced — every pixel the app drew is preserved.
    """
    if frame.mode != "RGB":
        frame = frame.convert("RGB")
    key = Image.new("RGB", frame.size, COMPANION_KEY)
    red, green, blue = ImageChops.difference(frame, key).split()
    diff = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    mask = diff.point(lambda value: 0 if value == 0 else 255)
    out = Image.new("RGB", frame.size, backdrop)
    out.paste(frame, (0, 0), mask)
    return out


def main_cell(crop: Image.Image, cell_w: int, cell_h: int) -> Image.Image:
    """Center the opaque 290x290 main-scene crop inside a 340x330 cell."""
    cell = Image.new("RGB", (cell_w, cell_h), CELL_BG)
    cell.paste(crop, ((cell_w - crop.width) // 2, (cell_h - crop.height) // 2))
    return cell


def compose_preview(poses: list[dict], main_cells: list[Image.Image], companion_cells: list[Image.Image], meta_line: str, title: str) -> Image.Image:
    cols = 4
    cell_w, cell_h = 340, 330
    caption_h = 30
    header_h = 64
    groups = (len(poses) + cols - 1) // cols
    width = cols * cell_w
    height = header_h + groups * (2 * (cell_h + caption_h) + 14) + 8
    sheet = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(sheet)
    draw.text((14, 10), title, font=font(18, True), fill=TEXT)
    draw.text((14, 38), meta_line, font=font(11), fill=MUTED)
    y = header_h
    for group in range(groups):
        for surface, cells in (("main", main_cells), ("companion", companion_cells)):
            for column in range(cols):
                index = group * cols + column
                if index >= len(poses):
                    continue
                x = column * cell_w
                sheet.paste(cells[index], (x, y))
                draw.rectangle((x, y, x + cell_w - 1, y + cell_h - 1), outline=BORDER)
                label = f"{surface} . {poses[index]['name']} - {poses[index]['caption']}"
                label = fit_text(draw, label, font(11, True), cell_w - 16)
                draw.text((x + 8, y + cell_h + 7), label, font=font(11, True), fill=TEXT)
            y += cell_h + caption_h
        y += 14
    return sheet


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def render_contact_sheet(out_path: Path, progress: float = 0.15, log=print, screen_grab: bool = False) -> dict:
    poses = preview_poses()
    renderer = RuntimeRender(progress=progress, log=log)
    renderer.force_screen_grab = bool(screen_grab)
    main_cells: list[Image.Image] = []
    companion_cells: list[Image.Image] = []
    try:
        # Companion first: the live transparent window's own pixels.
        renderer.show_companion()
        for spec in poses:
            if spec["reaction"] >= 0:
                renderer.render(
                    reaction=spec["reaction"], age=spec["age"], duration=spec["duration"],
                    elapsed=spec["elapsed"], bubble=spec["bubble"],
                    settle=0.03,
                )
            else:
                renderer.render(reaction=-1, elapsed=spec["elapsed"], settle=0.03)
            raw = renderer.grab_companion()
            companion_cells.append(clean_companion_frame(raw, CELL_BG))

        # Main window: opaque 290x290 scene crop (placed inside the full-window
        # night-bedroom composition by app.main_layout).
        renderer.show_main(size=renderer.default_window_size())
        for spec in poses:
            if spec["reaction"] >= 0:
                renderer.render(
                    reaction=spec["reaction"], age=spec["age"], duration=spec["duration"],
                    elapsed=spec["elapsed"], bubble=spec["bubble"],
                )
            else:
                renderer.render(reaction=-1, elapsed=spec["elapsed"])
            crop = renderer.grab_main_scene()
            main_cells.append(main_cell(crop, 340, 330))

        revisions = renderer.revision_check()
        meta = {
            "kind": "drift-off-v3-runtime-contact-sheet",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "app_sha256": revisions["app_sha256_at_load"],
            "assets_fingerprint": revisions["assets_fingerprint_at_load"],
            **revisions,
            "timer_progress": progress,
            "sleepiness_at_start": round(renderer.sleepiness, 4),
            "durations_used": reaction_durations(),
            "poses": poses,
            "companion_grab_rect": list(renderer.companion_rect) if renderer.companion_rect else None,
            "main_scene_grab_rect": list(renderer.main_scene_rect) if renderer.main_scene_rect else None,
            "main_window_rect": list(renderer.window_rect) if renderer.window_rect else None,
            "main_window_size": list(renderer.window_size) if renderer.window_size else None,
            "companion_grab_mode": getattr(renderer, "companion_grab_mode", "unknown"),
            "companion_cells": "ImageGrab companion-window pixels; transparent chroma key #010203 replaced by #0B101C",
            "main_cells": "opaque 290x290 main-scene canvas crop centered on #0B101C",
        }
        title = "Drift Off v3 - runtime contact sheet (static phases; live app.py render + ImageGrab)"
        meta_line = (
            f"app.py sha256 {meta['app_sha256'][:12]}  |  timer ~{progress * 100:.0f}% elapsed, sleepiness {renderer.sleepiness:.3f}  |  "
            f"cells: main 290x290 in 340x330, companion 340x330  |  reaction durations {', '.join(f'{name} {dur:.2f}s' for name, dur in zip(('wave', 'cuddle', 'wish', 'cozy', 'boop', 'dance'), reaction_durations()))}"
        )
        if revisions["app_changed_during_capture"] or revisions["assets_changed_during_capture"]:
            meta_line += "  |  WARNING: app.py/assets changed during this run; re-run against a stable revision"
        sheet = compose_preview(poses, main_cells, companion_cells, meta_line, title)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_path)
        meta_path = out_path.with_suffix(".json")
        try:
            meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        except OSError as exc:
            log(f"metadata write failed: {exc}")
        log(f"saved {out_path} ({sheet.width}x{sheet.height})")
        log(f"pose phases: " + ", ".join(f"{p['name']}@{p['phase']:.2f} ({p['age']:.2f}s)" for p in poses))
        return meta
    finally:
        renderer.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Render the real Drift Off v3 runtime into a static main+companion contact sheet.")
    parser.add_argument("--out", default=str(ROOT / "design" / "rig-v3-runtime-contact-sheet.png"), help="output PNG path (default: design/rig-v3-runtime-contact-sheet.png)")
    parser.add_argument("--progress", type=float, default=0.15, help="simulated countdown progress (0..0.9); default 0.15")
    parser.add_argument("--force", action="store_true", help="run even when app.py does not look like the v3 rig (smoke testing only)")
    parser.add_argument("--screen-grab", action="store_true", help="grab the companion's on-screen rectangle instead of the window's own pixels (keeps desktop content behind the transparent area)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    is_v3, reasons = app_is_v3()
    out_path = Path(args.out).resolve()
    if not is_v3 and not args.force:
        print("refusing to render: app.py/assets do not look like the v3 rig yet:")
        for reason in reasons:
            print(f"  - {reason}")
        print("Waiting for the motion engineer's v3 app.py + tests; use --force --out <temp.png> for a smoke test.")
        return 2
    if not is_v3:
        print("WARNING: forced run against a non-v3 app.py:", "; ".join(reasons))
    try:
        render_contact_sheet(out_path, progress=args.progress, screen_grab=args.screen_grab)
    except Exception as exc:
        print(f"render failed: {type(exc).__name__}: {exc}")
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
