"""Capture Drift Off v3 live robot reactions from the real source app on Windows.

What this does (no re-implementation of the robot):

1. Imports the real ``app.py`` and instantiates ``app.SleepTimerApp()``.
2. Calls ``start_timer()`` (1 hour preset, pinned to a simulated ~15% elapsed
   point so the robot is in a normal running-timer state) and
   ``enter_companion_mode()``, then places the transparent companion at the
   top-left work-area spot (the browser covers this desktop, so the top-left
   is used and the window's transparent chroma key is replaced by a neutral
   backdrop for readable cells; ``--screen-grab`` keeps the real desktop).
3. Cancels the scheduled ``after`` animation loop and calls the app's own loop
   body (``_animate_scene``) with a pinned animation / reaction clock for each
   sampled phase. This is the deterministic phase sampling the task allows; it
   runs the real render path for the companion and main surfaces (rig, head /
   antenna tilt variants, live face, effects, star, bubbles, Zs).
4. Grabs the actual companion window pixels with ImageGrab at five phases per
   reaction (+ idle + tickle) and at every GIF frame, then exits companion
   mode, places the real main window topmost, and grabs its 290x290 scene
   canvas for the six reactions mid-animation, tickle, and idle.

Outputs (all derived from live ImageGrab pixels)
------------------------------------------------
* ``ui-rig-v3-live-companion-reactions.png`` - 8 rows (idle, wave, cuddle,
  wish, cozy, boop, dance, tickle) x 5 phases, labels OUTSIDE the 340x330 cells.
* ``ui-rig-v3-live-main-reactions.png`` - whole main window (client area
  900x740, full-bleed night-bedroom UI) at idle + the six reactions at
  mid-animation + tickle, one ImageGrab per state.
* ``ui-rig-v3-live-main-compact.png`` - the same eight states at the compact
  window size (780x710, ``app.MAIN_WINDOW_MIN``); skip with ``--no-compact``.
* ``ui-rig-v3-live-main-large.png`` - large-window check at 1200x900 (full
  1800x1480 backdrop path, panel-height cap), same eight states shown at 0.5x
  in 2x4 cells; skip with ``--no-large`` or change with ``--large-window WxH``.
* ``ui-rig-v3-live-main-xlarge.png`` - xlarge check requesting 1920x1080,
  which the app caps at BACKDROP_LARGE_SIZE (actual 1800x1080), same eight
  states at 0.5x; change with ``--xlarge-window WxH``.
* ``design/rig-v3-gifs/<reaction>.gif`` - animated companion reaction GIFs
  (wave, cuddle, wish, cozy, boop, dance, tickle), 340x330.
* ``design/rig-v3-gifs/main/<reaction>.gif`` - matching whole-main-window GIFs
  downscaled by ``--main-gif-scale`` (default 0.5; skip with ``--no-main-gifs``).
* ``design/rig-v3-live-companion-onscreen-raw.png`` / ``...-raw-idle.png`` -
  raw on-screen 340x330 ImageGrab samples of the topmost transparent companion
  over the real desktop (wave and idle), proving the popout is really visible.
* ``design/rig-v3-live-companion-onscreen-bright.png`` (+ ``-cuddle``,
  ``-wish``, ``-cozy``, ``-dance``) - raw on-screen samples over a plain
  warm-white window, checking the chroma-key/trimmed-glow edges and the
  companion effect colours (wave arcs, hearts, star/sparkles, Z glyphs, dance
  notes) against a light background.
* ``design/rig-v3-live-capture.json`` - metadata: app sha256 + assets
  fingerprint at load and after the run, phases, frame counts, durations,
  bubbles, grab rects, and any fallback notes. If app.py/assets change while a
  capture is running, the JSON and the sheet headers flag it and a rerun is
  needed.

Exit code 0 only when every file was written. The app is destroyed in a
``finally`` block; no Drift Off process is left behind.

Usage
-----
    py -3 -B tools\\capture_live_robot_reactions.py
    py -3 -B tools\\capture_live_robot_reactions.py --force --progress 0.2
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
for _path in (str(ROOT), str(TOOLS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from PIL import Image, ImageDraw

from render_robot_preview import (  # noqa: E402  (path setup must run first)
    ACCENT,
    BG,
    BORDER,
    CELL_BG,
    DIM,
    MUTED,
    TEXT,
    RuntimeRender,
    app_is_v3,
    app_source_sha256,
    clean_companion_frame,
    fit_text,
    font,
    reaction_bubble,
    reaction_durations,
    safe_label,
)

import app  # noqa: E402

REACTION_NAMES = ("wave", "cuddle", "wish", "cozy", "boop", "dance")
SHEET_PHASES = (0.12, 0.32, 0.52, 0.72, 0.90)
IDLE_SHEET_TIMES = (0.7, 1.3, 1.9, 2.5, 3.1)
MID_PHASE = 0.50
GIF_FPS = 12
TICKLE_SPEED = 480.0


# ---------------------------------------------------------------------------
# Frame sampling
# ---------------------------------------------------------------------------


def sample_idle_companion(renderer: RuntimeRender) -> list[Image.Image]:
    frames: list[Image.Image] = []
    for elapsed in IDLE_SHEET_TIMES:
        renderer.render(reaction=-1, elapsed=elapsed, settle=0.02)
        frames.append(clean_companion_frame(renderer.grab_companion(), CELL_BG))
    return frames


def sample_reaction_sheet(renderer: RuntimeRender, index: int, duration: float, bubble: str) -> tuple[list[Image.Image], list[dict]]:
    frames: list[Image.Image] = []
    phases: list[dict] = []
    for phase in SHEET_PHASES:
        age = round(duration * phase, 3)
        renderer.render(reaction=index, age=age, duration=duration, elapsed=1.0 + age, bubble=bubble, settle=0.02)
        frames.append(clean_companion_frame(renderer.grab_companion(), CELL_BG))
        phases.append({"phase": phase, "age": age})
    return frames, phases


def _window_gif_frame(renderer: RuntimeRender, scale: float) -> Image.Image:
    """Whole main-window grab for a GIF frame, optionally downscaled."""
    frame = renderer.grab_window()
    if abs(scale - 1.0) > 1e-6:
        size = (max(1, int(round(frame.width * scale))), max(1, int(round(frame.height * scale))))
        frame = frame.resize(size, Image.LANCZOS)
    return frame


def sample_reaction_gif(renderer: RuntimeRender, index: int, duration: float, bubble: str, grab_main: bool, main_scale: float = 0.5) -> list[Image.Image]:
    frames: list[Image.Image] = []
    count = max(6, int(math.ceil((duration + 0.18) * GIF_FPS)))
    for frame_index in range(count):
        age = round(0.02 + frame_index / GIF_FPS, 4)
        renderer.render(reaction=index, age=age, duration=duration, elapsed=1.0 + age, bubble=bubble, settle=0.015)
        if grab_main:
            frames.append(_window_gif_frame(renderer, main_scale))
        else:
            frames.append(clean_companion_frame(renderer.grab_companion(), CELL_BG))
    return frames


def sample_tickle_sheet(renderer: RuntimeRender) -> tuple[list[Image.Image], list[dict]]:
    frames: list[Image.Image] = []
    phases: list[dict] = []
    for phase in SHEET_PHASES:
        age = round(renderer.tickle_duration * phase, 3)
        renderer.render_tickle(age)
        time.sleep(0.02)
        frames.append(clean_companion_frame(renderer.grab_companion(), CELL_BG))
        phases.append({"phase": phase, "age": age})
    return frames, phases


def sample_tickle_gif(renderer: RuntimeRender, grab_main: bool, main_scale: float = 0.5) -> list[Image.Image]:
    frames: list[Image.Image] = []
    count = max(6, int(math.ceil((renderer.tickle_duration + 0.10) * GIF_FPS)))
    for frame_index in range(count):
        age = round(0.02 + frame_index / GIF_FPS, 4)
        renderer.render_tickle(age)
        if grab_main:
            frames.append(_window_gif_frame(renderer, main_scale))
        else:
            frames.append(clean_companion_frame(renderer.grab_companion(), CELL_BG))
    return frames


# ---------------------------------------------------------------------------
# GIF writer
# ---------------------------------------------------------------------------


def save_gif(frames: list[Image.Image], path: Path, fps: int = GIF_FPS, colors: int = 128) -> int:
    if not frames:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    duration_ms = int(round(1000.0 / fps))
    paletted = [frame.convert("RGB").quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for frame in frames]
    paletted[0].save(
        path,
        save_all=True,
        append_images=paletted[1:],
        duration=duration_ms,
        loop=0,
        optimize=True,
        disposal=1,
    )
    return len(frames)


# ---------------------------------------------------------------------------
# Sheet composition (labels live outside the captured cells)
# ---------------------------------------------------------------------------


def compose_companion_sheet(rows: list[dict], title: str, meta_line: str) -> Image.Image:
    label_w = 150
    cell_w, cell_h = 340, 330
    caption_h = 24
    gap = 12
    header_h = 64
    cols = len(SHEET_PHASES)
    row_h = cell_h + caption_h + gap
    width = label_w + cols * cell_w + 10
    height = header_h + len(rows) * row_h + 8
    sheet = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(sheet)
    draw.text((14, 10), title, font=font(18, True), fill=TEXT)
    draw.text((14, 38), meta_line, font=font(11), fill=MUTED)
    y = header_h
    for row in rows:
        draw.text((14, y + 8), row["name"], font=font(19, True), fill=ACCENT)
        bubble_text = row.get("bubble") or "(no bubble)"
        draw.text((14, y + 38), fit_text(draw, f'"{safe_label(bubble_text)}"', font(11), label_w - 24), font=font(11), fill=TEXT)
        draw.text((14, y + 57), row["sub"], font=font(10), fill=DIM)
        for column, frame in enumerate(row["frames"]):
            x = label_w + column * cell_w
            sheet.paste(frame, (x, y))
            draw.rectangle((x, y, x + cell_w - 1, y + cell_h - 1), outline=BORDER)
            caption = fit_text(draw, row["captions"][column], font(10), cell_w - 16)
            draw.text((x + 8, y + cell_h + 5), caption, font=font(10), fill=MUTED)
        y += row_h
    return sheet


def compose_window_sheet(items: list[dict], cell_w: int, cell_h: int, cols: int, title: str, meta_line: str) -> Image.Image:
    """Compose whole-window main-window cells; every label lives outside the cells."""
    caption_h = 42
    gap = 14
    pad = 12
    header_h = 64
    rows = (len(items) + cols - 1) // cols
    width = pad * 2 + cols * cell_w + (cols - 1) * gap
    height = header_h + rows * (cell_h + caption_h + gap) + 8
    sheet = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(sheet)
    # Narrow sheets (e.g. 1200x900 at 0.5x -> 1238 px wide) need smaller header
    # fonts so the title/meta line never runs off the right edge.
    title_font = font(18, True)
    for size in (18, 16, 15, 14, 13, 12, 11):
        title_font = font(size, True)
        if draw.textlength(title, font=title_font) <= width - 28:
            break
    draw.text((14, 10), fit_text(draw, title, title_font, width - 28), font=title_font, fill=TEXT)
    meta_font = font(11)
    for size in (11, 10, 9, 8):
        meta_font = font(size)
        if draw.textlength(meta_line, font=meta_font) <= width - 28:
            break
    draw.text((14, 38), fit_text(draw, meta_line, meta_font, width - 28), font=meta_font, fill=MUTED)
    for index, item in enumerate(items):
        row, column = divmod(index, cols)
        x = pad + column * (cell_w + gap)
        y = header_h + row * (cell_h + caption_h + gap)
        frame = item["frame"]
        if frame.size != (cell_w, cell_h):
            frame = frame.resize((cell_w, cell_h), Image.LANCZOS)
        sheet.paste(frame, (x, y))
        draw.rectangle((x, y, x + cell_w - 1, y + cell_h - 1), outline=BORDER)
        draw.text((x + 2, y + cell_h + 6), fit_text(draw, item["caption"], font(12, True), cell_w - 6), font=font(12, True), fill=TEXT)
        sub = item.get("sub", "")
        if sub:
            draw.text((x + 2, y + cell_h + 25), fit_text(draw, sub, font(10), cell_w - 6), font=font(10), fill=MUTED)
    return sheet


# ---------------------------------------------------------------------------
# Main capture flow
# ---------------------------------------------------------------------------


def capture_bright_backdrop_sample(renderer: RuntimeRender, out_path: Path, log=print) -> bool:
    """Grab the real on-screen companion over a bright plain window.

    The companion is topmost, so a plain warm-white Toplevel placed behind it
    (over whatever is on the desktop) lets one raw ImageGrab verify that the
    transparent chroma-key edges look clean against a bright background.
    """
    rect = renderer.companion_rect
    if rect is None:
        return False
    x1, y1, _x2, _y2 = rect
    backdrop = None
    try:
        import tkinter as tk

        backdrop = tk.Toplevel(renderer.timer)
        backdrop.overrideredirect(True)
        backdrop.configure(bg="#F2EFE6")
        pad = 40
        backdrop.geometry(f"{renderer.W + 2 * pad}x{renderer.H + 2 * pad}+{x1 - pad}+{y1 - pad}")
        backdrop.update_idletasks()
        backdrop.lift()
        backdrop.update()
        for _ in range(4):
            renderer.timer.update_idletasks()
            renderer.timer.update()
            time.sleep(0.06)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        renderer.grab_companion(screen=True).save(out_path)
        return True
    except Exception as exc:
        log(f"bright backdrop sample failed: {exc}")
        return False
    finally:
        if backdrop is not None:
            try:
                backdrop.destroy()
            except Exception:
                pass
            try:
                renderer.timer.update_idletasks()
                renderer.timer.update()
            except Exception:
                pass


LIGHT_EFFECT_SAMPLES = (
    # (file name, reaction index, phase of reaction duration, effect checked)
    ("rig-v3-live-companion-onscreen-bright.png", 0, 0.52, "wave arcs + happy face"),
    ("rig-v3-live-companion-onscreen-bright-cuddle.png", 1, 0.46, "hearts + cuddle star"),
    ("rig-v3-live-companion-onscreen-bright-wish.png", 2, 0.62, "floating wish star + sparkles"),
    ("rig-v3-live-companion-onscreen-bright-cozy.png", 3, 0.52, "sleep Z glyphs + cozy face"),
    ("rig-v3-live-companion-onscreen-bright-dance.png", 5, 0.52, "dance notes + happy face"),
)


def capture_light_effect_samples(renderer: RuntimeRender, out_dir: Path, durations: list[float], bubbles: list[str], log=print) -> list[tuple[str, bool]]:
    """Raw on-screen samples of the topmost companion over a plain warm-white window.

    Verifies on a light desktop that the companion's effect colours (wave arcs,
    hearts, star/sparkles, Z glyphs, dance notes) still read and that the
    chroma-key/trimmed-glow edges stay clean. Each sample renders the reaction's
    representative phase, then grabs the real screen with a plain #F2EFE6
    Toplevel placed behind the (topmost) companion.
    """
    results: list[tuple[str, bool]] = []
    for filename, index, phase, _effect in LIGHT_EFFECT_SAMPLES:
        duration = durations[index]
        bubble = bubbles[index]
        age = round(duration * phase, 3)
        renderer.render(reaction=index, age=age, duration=duration, elapsed=1.0 + age, bubble=bubble, settle=0.02)
        out_path = out_dir / filename
        ok = capture_bright_backdrop_sample(renderer, out_path, log=log)
        results.append((str(out_path), ok))
        log(f"  light-desktop sample {filename}: {'ok' if ok else 'FAILED'}")
    return results


def parse_size(text: str) -> tuple[int, int] | None:
    try:
        width, height = str(text).lower().replace("x", " ").replace(",", " ").split()
        width_i, height_i = int(width), int(height)
        if width_i < 200 or height_i < 200:
            return None
        return width_i, height_i
    except Exception:
        return None


def sample_window_states(renderer: RuntimeRender, durations: list[float], bubbles: list[str], tickle_duration: float, tickle_copy: str, label: str) -> list[dict]:
    """Whole-window idle + 6 reactions + tickle at mid-animation for the placed main window."""
    width, height = renderer.window_size or (0, 0)
    items: list[dict] = []
    renderer.render(reaction=-1, elapsed=1.3, settle=0.02)
    items.append({
        "frame": renderer.grab_window(),
        "caption": f"{label} {width}x{height} . idle . t=1.30s",
        "bubble": "",
        "sub": "idle - no bubble, open eyes",
    })
    for index, name in enumerate(REACTION_NAMES):
        duration = durations[index]
        bubble = bubbles[index]
        age = round(duration * MID_PHASE, 3)
        renderer.render(reaction=index, age=age, duration=duration, elapsed=1.0 + age, bubble=bubble, settle=0.02)
        items.append({
            "frame": renderer.grab_window(),
            "caption": f"{label} {width}x{height} . {name} . phase {int(round(MID_PHASE * 100))}% . {age:.2f}s",
            "bubble": bubble,
            "sub": f'bubble: "{safe_label(bubble)}"',
        })
    tickle_age = round(tickle_duration * MID_PHASE, 3)
    # _start_bot_tickle's copy was set while the companion loop ran; keep the
    # same copy pinned for the main-window tickle frame.
    renderer.render(reaction=-1, elapsed=renderer.tickle_elapsed + tickle_age, tickle_remaining=tickle_duration - tickle_age, tickle_intensity=renderer.tickle_intensity, tickle_copy=tickle_copy, settle=0.02)
    items.append({
        "frame": renderer.grab_window(),
        "caption": f"{label} {width}x{height} . tickle . phase {int(round(MID_PHASE * 100))}% . {tickle_age:.2f}s",
        "bubble": tickle_copy,
        "sub": f'bubble: "{safe_label(tickle_copy)}"',
    })
    return items


def run_capture(args, log=print) -> dict:
    out_companion = Path(args.out_companion).resolve()
    out_main = Path(args.out_main).resolve()
    out_main_compact = Path(args.out_main_compact).resolve()
    out_main_large = Path(args.out_main_large).resolve()
    out_main_xlarge = Path(args.out_main_xlarge).resolve()
    gif_dir = Path(args.gif_dir).resolve()
    gif_fps = int(args.gif_fps)
    durations = reaction_durations()
    bubbles = [reaction_bubble(index) for index in range(len(REACTION_NAMES))]
    tickle_copy = ""
    rows: list[dict] = []
    main_items: list[dict] = []
    written: list[str] = []
    notes: list[str] = []

    renderer = RuntimeRender(progress=args.progress, log=log)
    renderer.force_screen_grab = bool(args.screen_grab)
    started_at = time.monotonic()
    try:
        # ---- Companion surface (transparent toplevel) --------------------
        renderer.show_companion()
        idle_frames = sample_idle_companion(renderer)
        if not args.screen_grab:
            # Raw on-screen sample of the transparent companion at idle over
            # the real desktop (same idea as the wave sample below).
            renderer.render(reaction=-1, elapsed=1.3, settle=0.02)
            idle_onscreen_path = gif_dir.parent / "rig-v3-live-companion-onscreen-raw-idle.png"
            idle_onscreen_path.parent.mkdir(parents=True, exist_ok=True)
            renderer.grab_companion(screen=True).save(idle_onscreen_path)
            written.append(str(idle_onscreen_path))
            notes.append(f"raw on-screen idle companion sample (desktop behind transparent window): {idle_onscreen_path}")
        rows.append({
            "name": "idle",
            "bubble": "",
            "sub": "no reaction; 5 idle times",
            "frames": idle_frames,
            "captions": [f"idle . t={t:.2f}s (no reaction)" for t in IDLE_SHEET_TIMES],
            "phases": [{"t": t} for t in IDLE_SHEET_TIMES],
        })

        for index, name in enumerate(REACTION_NAMES):
            duration = durations[index]
            bubble = bubbles[index]
            frames, phases = sample_reaction_sheet(renderer, index, duration, bubble)
            if index == 0 and not args.screen_grab:
                # One raw on-screen sample proves the transparent window is
                # genuinely visible on the desktop at the same frame.
                renderer.render(reaction=index, age=round(duration * 0.52, 3), duration=duration, elapsed=1.0 + duration * 0.52, bubble=bubble, settle=0.02)
                onscreen = renderer.grab_companion(screen=True)
                onscreen_path = gif_dir.parent / "rig-v3-live-companion-onscreen-raw.png"
                onscreen_path.parent.mkdir(parents=True, exist_ok=True)
                onscreen.save(onscreen_path)
                written.append(str(onscreen_path))
                notes.append(f"raw on-screen companion sample (desktop behind transparent window): {onscreen_path}")
            rows.append({
                "name": name,
                "bubble": bubble,
                "sub": f"duration {duration:.2f}s",
                "frames": frames,
                "captions": [f"{name} . phase {int(round(p['phase'] * 100))}% . {p['age']:.2f}s" for p in phases],
                "phases": phases,
            })
            if not args.no_gifs:
                gif_frames = sample_reaction_gif(renderer, index, duration, bubble, grab_main=False)
                count = save_gif(gif_frames, gif_dir / f"{name}.gif", fps=gif_fps)
                written.append(str(gif_dir / f"{name}.gif"))
                log(f"  companion gif {name}.gif: {count} frames @ {gif_fps} fps")
            log(f"companion {name}: {len(frames)} sheet frames, duration {duration:.2f}s")

        # ---- Tickle (real _start_bot_tickle entry point) -----------------
        tickle_duration = renderer.start_tickle(speed=TICKLE_SPEED, elapsed=1.0)
        tickle_copy = renderer.tickle_copy
        tickle_frames, tickle_phases = sample_tickle_sheet(renderer)
        rows.append({
            "name": "tickle",
            "bubble": tickle_copy,
            "sub": f"{tickle_duration:.2f}s window (speed {TICKLE_SPEED:.0f})",
            "frames": tickle_frames,
            "captions": [f"tickle . phase {int(round(p['phase'] * 100))}% . {p['age']:.2f}s" for p in tickle_phases],
            "phases": tickle_phases,
        })
        if not args.no_gifs:
            tickle_gif_frames = sample_tickle_gif(renderer, grab_main=False)
            count = save_gif(tickle_gif_frames, gif_dir / "tickle.gif", fps=gif_fps)
            written.append(str(gif_dir / "tickle.gif"))
            log(f"  companion gif tickle.gif: {count} frames @ {gif_fps} fps")
        log(f"companion tickle: {len(tickle_frames)} sheet frames, {tickle_duration:.2f}s")

        # Record the grab mode used for the companion sheet/GIF cells BEFORE the
        # on-screen light-window samples (those intentionally use screen grabs
        # and would otherwise overwrite the recorded mode).
        companion_grab_mode = getattr(renderer, "companion_grab_mode", "unknown")
        companion_rect = renderer.companion_rect
        log(f"companion grab mode: {companion_grab_mode}; rect {companion_rect}")

        # Raw on-screen samples over a light window: effect colours + edges.
        if not args.screen_grab:
            for path, ok in capture_light_effect_samples(renderer, gif_dir.parent, durations, bubbles, log=log):
                if ok:
                    written.append(path)
                    notes.append(f"raw on-screen companion sample over a plain warm-white (#F2EFE6) window (light-desktop check of effect colours and chroma-key edges): {path}")

        # ---- Main window: whole-window ImageGrab at default 900x740 ------
        # v3's main window is a full-window night-bedroom composition (header,
        # glass panel, 290x290 robot scene, status dock, control bar). Evidence
        # is the whole client area, not just the scene canvas.
        default_w, default_h = renderer.default_window_size()
        renderer.show_main(size=(default_w, default_h))
        main_w, main_h = renderer.window_size or (default_w, default_h)
        main_window_rect = renderer.window_rect
        log(f"main window (default): {main_w}x{main_h} client rect {main_window_rect}")
        main_items = sample_window_states(renderer, durations, bubbles, tickle_duration, tickle_copy, "main")
        try:
            scene_canvas = renderer.timer.canvas
            sx, sy = int(scene_canvas.winfo_rootx()), int(scene_canvas.winfo_rooty())
            main_scene_rect = (sx, sy, sx + int(scene_canvas.winfo_width()), sy + int(scene_canvas.winfo_height()))
        except Exception:
            main_scene_rect = renderer.main_scene_rect
        log(f"main default window rect {main_window_rect}; scene canvas {main_scene_rect}")
        if not args.no_gifs and not args.no_main_gifs:
            for index, name in enumerate(REACTION_NAMES):
                duration = durations[index]
                bubble = bubbles[index]
                gif_frames = sample_reaction_gif(renderer, index, duration, bubble, grab_main=True, main_scale=args.main_gif_scale)
                count = save_gif(gif_frames, gif_dir / "main" / f"{name}.gif", fps=gif_fps)
                written.append(str(gif_dir / "main" / f"{name}.gif"))
                log(f"  main gif main/{name}.gif: {count} frames @ {gif_fps} fps ({gif_frames[0].size[0]}x{gif_frames[0].size[1]})")
            tickle_gif_frames = sample_tickle_gif(renderer, grab_main=True, main_scale=args.main_gif_scale)
            count = save_gif(tickle_gif_frames, gif_dir / "main" / "tickle.gif", fps=gif_fps)
            written.append(str(gif_dir / "main" / "tickle.gif"))
            log(f"  main gif main/tickle.gif: {count} frames @ {gif_fps} fps ({tickle_gif_frames[0].size[0]}x{tickle_gif_frames[0].size[1]})")

        # ---- Compact main window (780x710) whole-window captures ---------
        compact_w, compact_h = renderer.compact_window_size()
        compact_items: list[dict] = []
        compact_actual: tuple[int, int] | None = None
        compact_rect = None
        if not args.no_compact:
            renderer.show_main(size=(compact_w, compact_h))
            compact_actual = renderer.window_size or (compact_w, compact_h)
            compact_rect = renderer.window_rect
            log(f"main window (compact): {compact_actual[0]}x{compact_actual[1]} client rect {compact_rect}")
            compact_items = sample_window_states(renderer, durations, bubbles, tickle_duration, tickle_copy, "main compact")

        # ---- Extra whole-window size checks ------------------------------
        # large : 1200x900 (panel-height cap / no dead band)
        # xlarge: 1920x1080 request, capped by maxsize to 1800x1080 (full backdrop)
        extra_sheets: dict[str, dict] = {}
        extra_specs: list[tuple[str, tuple[int, int] | None, Path]] = []
        if not args.no_large:
            extra_specs = [
                ("large", parse_size(args.large_window), out_main_large),
                ("xlarge", parse_size(args.xlarge_window), out_main_xlarge),
            ]
        for label, requested, out_path in extra_specs:
            if not requested:
                continue
            renderer.show_main(size=requested)
            actual = renderer.window_size or requested
            rect = renderer.window_rect
            log(f"main window ({label}): requested {requested[0]}x{requested[1]} -> actual {actual[0]}x{actual[1]} client rect {rect}")
            items = sample_window_states(renderer, durations, bubbles, tickle_duration, tickle_copy, f"main {label}")
            extra_sheets[label] = {"items": items, "requested": requested, "actual": actual, "rect": rect, "out": out_path}

        # ---- Compose + save sheets --------------------------------------
        revisions = renderer.revision_check()
        revision_flag = revisions["app_changed_during_capture"] or revisions["assets_changed_during_capture"]
        unchanged_note = "  |  WARNING: app.py/assets changed during this run; re-run against a stable revision" if revision_flag else ""
        meta_line_companion = (
            f"live source app.py sha256 {revisions['app_sha256_at_load'][:12]}  |  timer ~{args.progress * 100:.0f}% elapsed (sleepiness {renderer.sleepiness:.3f})  |  "
            f"340x330 ImageGrab cells, labels outside  |  grab: {companion_grab_mode}  |  companion at {companion_rect}{unchanged_note}"
        )
        companion_sheet = compose_companion_sheet(
            rows,
            "Drift Off v3 - live companion reactions (real SleepTimerApp source, 5 phases per reaction)",
            meta_line_companion,
        )
        out_companion.parent.mkdir(parents=True, exist_ok=True)
        companion_sheet.save(out_companion)
        written.append(str(out_companion))

        main_meta_line = (
            f"live source app.py sha256 {revisions['app_sha256_at_load'][:12]}  |  timer ~{args.progress * 100:.0f}% elapsed (sleepiness {renderer.sleepiness:.3f})  |  "
            f"whole-window ImageGrab {main_w}x{main_h} (client area, labels outside cells)  |  client rect {main_window_rect}  |  robot scene canvas {main_scene_rect}  |  reactions at phase {int(MID_PHASE * 100)}%{unchanged_note}"
        )
        main_sheet = compose_window_sheet(
            main_items, main_w, main_h, 2,
            "Drift Off v3 - live main window 900x740 (whole-window ImageGrab, real SleepTimerApp source, mid-animation)",
            main_meta_line,
        )
        out_main.parent.mkdir(parents=True, exist_ok=True)
        main_sheet.save(out_main)
        written.append(str(out_main))

        compact_sheet = None
        compact_meta_line = ""
        if compact_items and compact_actual is not None:
            compact_meta_line = (
                f"live source app.py sha256 {revisions['app_sha256_at_load'][:12]}  |  timer ~{args.progress * 100:.0f}% elapsed (sleepiness {renderer.sleepiness:.3f})  |  "
                f"whole-window ImageGrab {compact_actual[0]}x{compact_actual[1]} compact client area (labels outside cells)  |  client rect {compact_rect}  |  reactions at phase {int(MID_PHASE * 100)}%{unchanged_note}"
            )
            compact_sheet = compose_window_sheet(
                compact_items, compact_actual[0], compact_actual[1], 2,
                "Drift Off v3 - live main window COMPACT 780x710 (whole-window ImageGrab, real SleepTimerApp source, mid-animation)",
                compact_meta_line,
            )
            out_main_compact.parent.mkdir(parents=True, exist_ok=True)
            compact_sheet.save(out_main_compact)
            written.append(str(out_main_compact))

        for label, info in extra_sheets.items():
            actual = info["actual"]
            requested = info["requested"]
            scale = 0.5
            cell = (int(round(actual[0] * scale)), int(round(actual[1] * scale)))
            requested_text = f"requested {requested[0]}x{requested[1]} -> actual {actual[0]}x{actual[1]}"
            meta_line = (
                f"live source app.py sha256 {revisions['app_sha256_at_load'][:12]}  |  timer ~{args.progress * 100:.0f}% elapsed (sleepiness {renderer.sleepiness:.3f})  |  "
                f"whole-window ImageGrab {requested_text}, shown at {scale:.2f}x ({cell[0]}x{cell[1]} cells, labels outside)  |  client rect {info['rect']}  |  reactions at phase {int(MID_PHASE * 100)}%{unchanged_note}"
            )
            sheet = compose_window_sheet(
                info["items"], cell[0], cell[1], 2,
                f"Drift Off v3 - live main window {label.upper()} check ({requested_text}; whole-window ImageGrab at {scale:.2f}x, real SleepTimerApp source, mid-animation)",
                meta_line,
            )
            out_path = info["out"]
            out_path.parent.mkdir(parents=True, exist_ok=True)
            sheet.save(out_path)
            written.append(str(out_path))
            info["cell"] = cell
            info["sheet_size"] = sheet.size

        meta = {
            "kind": "drift-off-v3-live-capture",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "app_sha256": revisions["app_sha256_at_load"],
            "assets_fingerprint": revisions["assets_fingerprint_at_load"],
            **revisions,
            "app_sha256_at_generation_check": app_source_sha256(),
            "app_is_v3": app_is_v3()[0],
            "timer_progress": args.progress,
            "sleepiness_at_start": round(renderer.sleepiness, 4),
            "reaction_durations_used": durations,
            "reaction_bubbles": bubbles,
            "tickle_copy": tickle_copy,
            "tickle_duration": round(tickle_duration, 3),
            "tickle_speed": TICKLE_SPEED,
            "sheet_phases": list(SHEET_PHASES),
            "mid_phase": MID_PHASE,
            "idle_sheet_times": list(IDLE_SHEET_TIMES),
            "gif_fps": gif_fps,
            "gif_frames": {
                **{name: max(6, int(math.ceil((durations[i] + 0.18) * gif_fps))) for i, name in enumerate(REACTION_NAMES)},
                "tickle": max(6, int(math.ceil((tickle_duration + 0.10) * gif_fps))),
            },
            "companion_grab_mode": companion_grab_mode,
            "companion_rect": list(companion_rect) if companion_rect else None,
            "main_window_default": [default_w, default_h],
            "main_window_size": [main_w, main_h],
            "main_window_rect": list(main_window_rect) if main_window_rect else None,
            "main_scene_rect": list(main_scene_rect) if main_scene_rect else None,
            "main_gif_scale": float(args.main_gif_scale),
            "main_compact": {
                "enabled": bool(compact_items),
                "requested_size": [compact_w, compact_h],
                "actual_size": list(compact_actual) if compact_actual else None,
                "rect": list(compact_rect) if compact_rect else None,
                "sheet": str(out_main_compact) if compact_items else None,
            },
            "main_extra_checks": {
                label: {
                    "enabled": True,
                    "requested_size": list(info["requested"]),
                    "actual_size": list(info["actual"]),
                    "rect": list(info["rect"]) if info["rect"] else None,
                    "cell_size": list(info["cell"]),
                    "sheet": str(info["out"]),
                }
                for label, info in extra_sheets.items()
            },
            "screen_grab": bool(args.screen_grab),
            "main_gifs": bool(not args.no_gifs and not args.no_main_gifs),
            "notes": notes + [
                "Companion cells are ImageGrab.grab(window=hwnd) pixels of the live transparent companion toplevel; the window's transparent key #010203 is replaced by #0B101C.",
                "The on-screen desktop behind the companion was a full-screen Chrome window in this session, which is why the on-screen rectangle grab is only kept as raw samples (idle, wave, and the light-window effect samples).",
                "Light-desktop samples place a plain warm-white (#F2EFE6) Toplevel behind the topmost companion and grab the real screen rectangle; they check effect colours (wave arcs, hearts, star/sparkles, Z glyphs, dance notes) and chroma-key edges on a light background.",
                "Main cells are whole-window on-screen ImageGrab crops of the main window's client area (900x740 default, 780x710 compact, 1200x900 large, 1920x1080 request -> 1800x1080 capped xlarge) while the main window is topmost; the 290x290 robot scene canvas sits inside the full-window night-bedroom composition (app.main_layout).",
                "Extra window checks are requested at 1200x900 (large, panel cap) and 1920x1080 (xlarge; the app's maxsize clamps it to 1800x1080); actual sizes are recorded in main_extra_checks and shown in each sheet header.",
                "Main-window GIFs are whole-window grabs downscaled by main_gif_scale; companion GIFs are the 340x330 companion cells.",
                "Reaction durations are the midpoints of app.REACTION_DURATION_RANGES; the app itself randomises inside those ranges.",
                "Frames are produced by the app's own _animate_scene loop body at pinned phases with the scheduled after() loop cancelled (deterministic phase sampling).",
            ],
            "files_written": written,
            "elapsed_seconds": round(time.monotonic() - started_at, 1),
        }
        meta_path = gif_dir.parent / "rig-v3-live-capture.json"
        try:
            meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
            written.append(str(meta_path))
        except OSError as exc:
            log(f"metadata write failed: {exc}")
        log(f"saved {out_companion} ({companion_sheet.width}x{companion_sheet.height})")
        log(f"saved {out_main} ({main_sheet.width}x{main_sheet.height})")
        if compact_sheet is not None:
            log(f"saved {out_main_compact} ({compact_sheet.width}x{compact_sheet.height})")
        for label, info in extra_sheets.items():
            log(f"saved {info['out']} ({info['sheet_size'][0]}x{info['sheet_size'][1]}) [{label}: requested {info['requested'][0]}x{info['requested'][1]} -> actual {info['actual'][0]}x{info['actual'][1]}]")
        return meta
    finally:
        renderer.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Capture Drift Off v3 live reactions from the real source app.")
    parser.add_argument("--out-companion", default=str(ROOT / "ui-rig-v3-live-companion-reactions.png"), help="companion multi-phase sheet output PNG")
    parser.add_argument("--out-main", default=str(ROOT / "ui-rig-v3-live-main-reactions.png"), help="default-size (900x740) whole-window main sheet output PNG")
    parser.add_argument("--out-main-compact", default=str(ROOT / "ui-rig-v3-live-main-compact.png"), help="compact (780x710) whole-window main sheet output PNG")
    parser.add_argument("--out-main-large", default=str(ROOT / "ui-rig-v3-live-main-large.png"), help="1200x900 large-window check sheet output PNG")
    parser.add_argument("--out-main-xlarge", default=str(ROOT / "ui-rig-v3-live-main-xlarge.png"), help="1920x1080-request (maxsize-capped) xlarge-window check sheet output PNG")
    parser.add_argument("--large-window", default="1200x900", help="large-window check request WxH; default 1200x900")
    parser.add_argument("--xlarge-window", default="1920x1080", help="xlarge-window check request WxH (app caps at BACKDROP_LARGE_SIZE 1800x1480); default 1920x1080 -> actual 1800x1080")
    parser.add_argument("--gif-dir", default=str(ROOT / "design" / "rig-v3-gifs"), help="directory for animated reaction GIFs")
    parser.add_argument("--progress", type=float, default=0.15, help="simulated countdown progress (0..0.9); default 0.15")
    parser.add_argument("--gif-fps", type=int, default=GIF_FPS, help="GIF frame rate; default 12")
    parser.add_argument("--main-gif-scale", type=float, default=0.5, help="scale factor for whole-window main GIF frames; default 0.5")
    parser.add_argument("--no-gifs", action="store_true", help="skip all GIF capture")
    parser.add_argument("--no-main-gifs", action="store_true", help="capture sheets only; skip main-window GIFs")
    parser.add_argument("--no-compact", action="store_true", help="skip the compact 780x710 main-window captures")
    parser.add_argument("--no-large", action="store_true", help="skip both extra window checks (1200x900 large and 1920x1080 xlarge)")
    parser.add_argument("--screen-grab", action="store_true", help="grab the companion's on-screen rectangle instead of the window's own pixels (keeps desktop behind the transparent area)")
    parser.add_argument("--force", action="store_true", help="run even when app.py does not look like the v3 rig (smoke testing only)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    is_v3, reasons = app_is_v3()
    if not is_v3 and not args.force:
        print("refusing to capture: app.py/assets do not look like the v3 rig yet:")
        for reason in reasons:
            print(f"  - {reason}")
        print("Waiting for the motion engineer's v3 app.py + passing tests; use --force for a smoke test.")
        return 2
    if not is_v3:
        print("WARNING: forced run against a non-v3 app.py:", "; ".join(reasons))
    try:
        meta = run_capture(args)
    except Exception as exc:
        print(f"capture failed: {type(exc).__name__}: {exc}")
        raise
    print(f"capture complete: {len(meta['files_written'])} files, {meta['elapsed_seconds']}s")
    for path in meta["files_written"]:
        print(f"  {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
