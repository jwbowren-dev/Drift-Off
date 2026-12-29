from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import queue
import random
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import wave
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import messagebox, ttk
from ctypes import wintypes

try:
    import winsound
except ImportError:  # Allows the non-Windows unit tests to import this module.
    winsound = None


APP_NAME = "Drift Off"
FINAL_WARNING_SECONDS = 60
MAX_PRESET_NAME_LENGTH = 60
COMPANION_WIDTH = 340
COMPANION_HEIGHT = 330
# Windows-native families keep the packaged app crisp without bundling font files.
# Tk falls back through the system font map on older Windows releases.
SOFT_FONT = "Segoe UI"
DISPLAY_FONT = "Bahnschrift"
# Interactive canvases use fixed pixel geometry, so their text uses pixel fonts.
CANVAS_BUTTON_FONT = (SOFT_FONT, -15, "bold")
CANVAS_MENU_NAME_FONT = (SOFT_FONT, -13, "bold")
CANVAS_MENU_DETAIL_FONT = (SOFT_FONT, -12)
CANVAS_SELECTOR_NAME_FONT = (SOFT_FONT, -16, "bold")
CANVAS_SELECTOR_DETAIL_FONT = (SOFT_FONT, -11)
CANVAS_SELECTOR_ARROW_FONT = (SOFT_FONT, -21, "bold")


def fit_canvas_text(text: str, font: tkfont.Font, max_width: float) -> str:
    """Keep a preset label inside its fixed canvas without changing its stored name."""
    if max_width <= 0:
        return ""
    if font.measure(text) <= max_width:
        return text
    suffix = "…"
    if font.measure(suffix) > max_width:
        return ""
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if font.measure(text[:middle] + suffix) <= max_width:
            low = middle
        else:
            high = middle - 1
    return text[:low] + suffix
DEFAULT_PRESETS = {
    "30 minutes": 30,
    "45 minutes": 45,
    "1 hour": 60,
    "1 hour 15 minutes": 75,
    "1 hour 30 minutes": 90,
    "2 hours": 120,
    "3 hours": 180,
}
BOT_REACTIONS = (
    ("A tiny wave for you.", "hi there!"),
    ("The robot hugs its pillow.", "squish ♥"),
    ("A wish for a quiet night.", "wish ✦"),
    ("Blanket tucked. Cozy mode on.", "cozy!"),
    ("A gentle antenna boop.", "boop!"),
    ("A tiny bedtime dance.", "tiny dance ♪"),
)
REACTION_DURATION_RANGES = (
    (1.45, 1.75),  # wave: anticipation, raise, two waves, settle
    (1.90, 2.30),  # cuddle: gather, two star squeezes, release
    (1.80, 2.20),  # wish: gaze lead, star arc behind the head, return
    (1.60, 2.00),  # cozy: blanket lift, sink in, sway, settle
    (1.15, 1.45),  # boop: lean away, hop, antenna ping, happy settle
    (2.00, 2.40),  # dance: four alternating beats plus settle
)
BOT_REACTION_VARIANTS = (
    (("A tiny wave for you.", "hi there!"), ("The robot waves from its blanket.", "still awake?"), ("A sleepy hello from the robot.", "night-night!")),
    (("The robot hugs its pillow.", "squish ♥"), ("Pillow cuddle protocol engaged.", "so soft!"), ("The robot settles into something cozy.", "comfy mode")),
    (("A wish for a quiet night.", "wish ✦"), ("A small star carries a bedtime wish.", "sweet dreams ✦"), ("The robot wishes on the moon.", "moon wish!")),
    (("Blanket tucked. Cozy mode on.", "cozy!"), ("The blanket is now extra snug.", "tucked in"), ("Maximum blanket comfort reached.", "snug mode!")),
    (("A gentle antenna boop.", "boop!"), ("The antenna glows a little brighter.", "tiny boop"), ("A moonbeam taps the antenna.", "ping!")),
    (("A tiny bedtime dance.", "tiny dance ♪"), ("The robot finds a sleepy rhythm.", "shuffle ♪"), ("One last wiggle before bed.", "bedtime bop!")),
)
TICKLE_LAUGHS = (
    ("hehe!", "tiny tickles!", "oh! hehe"),
    ("hehe—okay!", "that tickles!", "wiggle wiggle!"),
    ("ahaha! too tickly!", "mercy! hehe!", "maximum giggles!"),
)
RIG_PARTS = ("bed", "torso", "blanket")
# The user's final staging: star under the arms, arms above torso/blanket, and
# the head + antenna drawn last so the smaller head sits in front of the arms.
RIG_Z_ORDER = ("bed", "torso", "blanket", "star", "arm-left", "arm-right", "head", "antenna")
RIG_POSES = (
    "right-wave-up", "right-wave-out",
    "left-wave-up", "left-dance", "right-dance",
    "right-boop",
    "left-cuddle", "right-cuddle",
    "left-wish", "right-wish",
)
HEAD_TILTS = (-9, -6, -3, 0, 3, 6, 9)
ANTENNA_TILTS = (-18, -12, -6, 0, 6, 12, 18)
MAIN_RIG_ANCHORS = {
    "bed": (207, 218), "torso": (207, 206), "blanket": (207, 250),
    "head": (207, 158), "arm-left": (172, 194), "arm-right": (242, 194),
    "antenna": (222, 122), "star": (207, 215),
}
# Head assembly shrink: art is generated at 0.86x about the head centre and the
# live face is scaled by the same factor about (207, 157).
HEAD_SCALE = 0.86
FACE_SCALE = 0.86
FACE_SCALE_ORIGIN = (207.0, 157.0)
PHOTO_HEAD_BOUNDS = (156, 119, 258, 198)
PHOTO_FACE_CENTER = (207, 157)
# Timer-panel local coordinates, independent of the robot scene.
MAIN_TIMER_LABEL_Y = 10
MAIN_TIMER_TEXT_Y = 66
MAIN_TIMER_DETAIL_Y = 118
# Tk point sizes grow with Windows DPI while this canvas has fixed pixel bounds.
# Negative Tk font sizes are pixels, keeping the countdown and labels inside it.
MAIN_TIMER_LABEL_FONT = (SOFT_FONT, -12, "bold")
MAIN_TIMER_TEXT_FONT = (DISPLAY_FONT, -31, "bold")
MAIN_TIMER_DETAIL_FONT = (SOFT_FONT, -12)
# Approximate 8-digit countdown bounds at the fixed pixel size.
MAIN_TIMER_TEXT_BOX = (34.0, 48.0, 146.0, 84.0)
MAIN_TIMER_DISPLAY_SIZE = (180.0, 148.0)
MAIN_TIMER_DISPLAY_GAP = 8.0
MAIN_TIMER_ROBOT_OVERLAP = 24.0
COMPANION_RIG_SCALE = 220 / 210
# The companion keeps the same canonical rig, centered under its compact
# thought/status cloud instead of sharing the cloud's horizontal band.
COMPANION_RIG_ORIGIN = (-46.857142857142854, 36.76190476190476)
ARM_JOINT_PIVOTS = {
    "arm-left": (80.0, 80.0),
    "arm-right": (80.0, 80.0),
    **{pose: (80.0, 80.0) for pose in RIG_POSES},
}
ARM_CANVAS_SIZE = (160, 160)
# Canonical hand centres relative to each shoulder anchor (mirrors the generator's ARM_SPECS
# for the 160x160, pivot (80, 80) arm sprites).
ARM_HAND_OFFSETS = {
    "arm-left": (-20.0, 28.0), "arm-right": (20.0, 28.0),
    "left-wave-up": (-32.0, -55.0), "left-dance": (-42.0, 4.0),
    "left-cuddle": (8.0, 30.0), "left-wish": (11.0, 22.0),
    "right-wave-up": (26.0, -55.0), "right-wave-out": (24.0, -44.0),
    "right-dance": (23.0, 9.0), "right-boop": (24.0, -54.0),
    "right-cuddle": (-8.0, 30.0), "right-wish": (-11.0, 22.0),
}
# Live face geometry in canonical main-scene coordinates.
FACE_CENTER = (207.0, 158.0)
FACE_EYE_CENTERS = (186.0, 228.0)
FACE_EYE_Y = 154.0
FACE_EYE_RADII = (7.0, 8.0)
FACE_EYE_GLOW = 1.4
FACE_EYE_HIGHLIGHTS = ((-2.7, -3.4, 2.5, 2.9), (2.6, 2.7, 1.3, 1.5))
FACE_WISH_HIGHLIGHTS = ((-3.3, -4.1, 2.6, 3.0), (1.9, 1.5, 1.3, 1.5), (-4.6, -1.2, 1.0, 1.2))
FACE_BLUSH_CENTERS = ((173.5, 170.5), (240.5, 170.5))
FACE_BLUSH_RADII = (8.2, 4.8)
FACE_BLUSH_HALO_RADII = (10.5, 5.8)
FACE_MOUTH_CENTER = (207.0, 176.0)
FACE_MINT = "#B2FFEC"
FACE_EYE_GLOW_COLOR = "#3FA99C"
FACE_HIGHLIGHT = "#FFFFFF"
# Two solid layers replace alpha on Tk's canvas: a soft halo plus a brighter core.
FACE_BLUSH_CORE_COLOR = "#DB84AE"
FACE_BLUSH_HALO_COLOR = "#8A537F"
FACE_BLUSH_CORE_NEUTRAL = "#AC749D"
FACE_BLUSH_HALO_NEUTRAL = "#634673"
EFFECT_FADE_COLOR = "#0B1224"
WAVE_MINT = "#9DFFE0"
HEART_PINK = "#FF9CC6"
NOTE_GOLD = "#FFE29C"
SPARKLE_GOLD = "#FFE9A8"
PING_MINT = "#8CFFE4"
ANTENNA_HALO_MINT = "#7BFFE2"
ANTENNA_ORB_RADIUS = 10.0
ANTENNA_GLOW_RADIUS = 16.0
# Canonical star choreography: cuddle at the chest, wish floating upper-left.
STAR_CUDDLE_POSITION = (207.0, 214.0)
# The shared frame carries the companion wish path; the main surface floats the
# star to the upper-right so it clears the countdown and "until shutdown" text.
STAR_WISH_POSITION = (146.0, 100.0)
STAR_WISH_CONTROL = (172.0, 148.0)
WISH_STAR_TARGETS = {"main": (258.0, 98.0), "companion": (146.0, 100.0)}
WISH_STAR_CONTROLS = {"main": (218.0, 140.0), "companion": (172.0, 148.0)}
# Right-arm opaque content right edge at rest (canonical x) from the 160x160
# sprites; the renderer caps horizontal offsets so opaque art stays inside x<=289.
RIGHT_ARM_EDGE_X = 289.0
RIGHT_ARM_CONTENT_MAX_X = {
    "base": 278.0, "right-wave-up": 287.0, "right-wave-out": 288.0,
    "right-dance": 287.0, "right-boop": 281.0,
    "right-cuddle": 254.0, "right-wish": 253.0,
}
# (canonical x, y, font size, spawn delay) / (x, y, drift, spawn offset) for the pooled effects.
# The top cuddle heart floats right of the head at (240, 124) so it clears the "until shutdown" label.
HEART_SPECS = ((134.0, 146.0, 15, 0.30), (262.0, 134.0, 13, 0.58), (240.0, 124.0, 17, 0.86))
# Companion effects use deeper tones: the popout sits over the transparent desktop (often light),
# so pale pastels wash out there. The main scene keeps the pastel palette.
COMPANION_WAVE_COLOR = "#4FD9B8"
COMPANION_WAVE_UNDERSTROKE = "#2A5A52"
COMPANION_HEART_COLOR = "#FF7FA8"
COMPANION_NOTE_COLOR = "#FFC96B"
COMPANION_SPARKLE_COLORS = ("#FFD27A", "#7FE8D0", "#FFD27A")
COMPANION_PING_COLOR = "#4FD9B8"
COMPANION_Z_COLOR = "#E9E4FF"
COMPANION_Z_FLOOR = 0.85
COMPANION_SHEEP_COUNT = 3
CONTROL_ROW_MAX_WIDTH = 900.0
CONTROL_ROW_MIN_PAD = 24.0
# Interaction sounds: CC0 Kenney WAVs bundled next to the other runtime assets.
INTERACTION_SOUND_FILES = {
    0: "wave.wav", 1: "cuddle.wav", 2: "wish.wav",
    3: "cozy.wav", 4: "boop.wav", 5: "dance.wav",
}
TICKLE_SOUND_FILE = "tickle.wav"
INTERACTION_SOUND_NAMES = ("wave.wav", "cuddle.wav", "wish.wav", "cozy.wav", "boop.wav", "dance.wav", "tickle.wav")
SOUND_ASSETS = tuple(f"sfx/{name}" for name in INTERACTION_SOUND_NAMES)
TICKLE_SOUND_MIN_INTERVAL = 0.45
NOTE_SPECS = ((136.0, 190.0, -5.0, 0.0), (272.0, 186.0, 5.0, 0.0), (136.0, 150.0, -4.0, 0.0))
WAVE_ARC_RADII = (25.5, 29.5, 33.0)
WAVE_ARC_CENTER_DEG = -70.0
BLANKET_LIFT_PX = 12.5
# Reaction bubbles: [wave, cuddle, wish, cozy, boop, dance].
REACTION_BUBBLE_SIDES = ("left", "right", "right", "right", "left", "left")
MAIN_BUBBLE_BOX = (10.0, 116.0, 124.0, 148.0)
MAIN_BUBBLE_TEXT = (67.0, 132.0)
MAIN_BUBBLE_TAIL = (106.0, 138.0, 120.0, 152.0)
COMPANION_BUBBLE_BOXES = {"left": (8.0, 104.0, 116.0, 148.0), "right": (224.0, 104.0, 332.0, 148.0)}
COMPANION_BUBBLE_TEXT = {"left": (62.0, 126.0), "right": (278.0, 126.0)}
COMPANION_BUBBLE_TAILS = {"left": (100.0, 138.0, 114.0, 150.0), "right": (226.0, 138.0, 240.0, 150.0)}
COMPANION_CLOUD_BOTTOM = 96.0
COMPANION_CLOUD_TAIL_BUBBLES = ((150.0, 89.0, 166.0, 105.0), (162.0, 105.0, 173.0, 116.0))
REACTION_ACTION_FRACTION = 0.76
REACTION_SETTLE_WINDOW = 0.14
COMPANION_STAR_POINTS = (
    (57, 137, 7), (88, 120, 5), (254, 121, 6), (284, 148, 5),
    (43, 190, 5), (298, 202, 7), (49, 249, 6), (291, 266, 5),
    (75, 294, 4), (275, 309, 6),
)
BLINK_INTERVALS = (4.2, 5.4, 4.7, 6.1, 3.9)
UNCHANGED_ASSETS = ("drift-off-v2.ico", "drift-off-icon.png", "moonlit-bedroom-square.png", "night-bedroom.png", "night-bedroom-wide.png", "dream-sheep.png")


def runtime_asset_names() -> tuple[str, ...]:
    """Every asset file the packaged app loads, main and companion variants included."""
    stems = [
        *(f"robot-rig-{part}" for part in RIG_PARTS),
        *(f"robot-rig-head-{index}" for index in range(len(HEAD_TILTS))),
        *(f"robot-rig-antenna-{index}" for index in range(len(ANTENNA_TILTS))),
        "robot-rig-arm-left", "robot-rig-arm-right",
        *(f"robot-pose-{pose}" for pose in RIG_POSES),
        "robot-prop-star",
    ]
    names = [f"{stem}-{variant}.png" for stem in stems for variant in ("main", "companion")]
    names.extend(UNCHANGED_ASSETS)
    names.extend(SOUND_ASSETS)
    return tuple(names)


@dataclass(frozen=True)
class RobotMotionFrame:
    """One canonical pose sampled by the main and companion renderers."""

    tuck: float
    reacting: bool
    reaction: int
    reaction_age: float
    reaction_duration: float
    reaction_wave: float
    bounce: float
    hop: float
    tickling: bool
    tickle_wiggle: float
    breathe: float
    head_x: float
    head_y: float
    head_tilt: float
    torso_dx: float
    torso_dy: float
    body_squish: float
    left_pose: str
    right_pose: str
    left_dx: float
    left_dy: float
    right_dx: float
    right_dy: float
    antenna_sway: float
    antenna_glow: float
    blanket_dy: float
    blanket_lift: float
    bed_sink: float
    bed_rock: float
    star_x: float
    star_y: float
    star_visible: bool
    star_twinkle: float
    eye_state: str
    eye_openness: float
    eye_scale: float
    wink: float
    wink_eye: int
    gaze_x: float
    gaze_y: float
    mouth_state: str
    mouth_open: float
    blush: float
    wave: float
    hearts: float
    notes: float
    sparkles: float
    ping: float
    effect_phase: float
    bubble_dy: float
    motion: bool


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def smoothstep(value: float) -> float:
    value = max(0.0, min(1.0, value))
    return value * value * (3.0 - 2.0 * value)


def gaze_ease(delay_ms: float, response_ms: float = 120.0) -> float:
    """Return frame-rate-independent gaze smoothing for a wall-clock step."""
    return 1.0 - math.exp(-max(0.0, delay_ms) / max(1.0, response_ms))


def spring_settle(seconds: float, stiffness: float = 8.5, frequency: float = 11.5) -> float:
    """0 -> 1 release with a small damped overshoot; 0 before the release begins."""
    if seconds <= 0.0:
        return 0.0
    decay = math.exp(-stiffness * seconds)
    return 1.0 - decay * (math.cos(frequency * seconds) + (stiffness / frequency) * math.sin(frequency * seconds))


def anticipation(age: float) -> float:
    """Short 0 -> 1 -> 0 lean before an action begins."""
    return smoothstep(age / 0.12) * (1.0 - smoothstep((age - 0.12) / 0.14))


def reaction_envelope(age: float, duration: float) -> tuple[float, float, float]:
    """Return (action, settle, release) for a reaction at ``age`` seconds.

    ``action`` rises after a ~0.10 s anticipation, holds through the body of the
    reaction and eases back to exactly 0 with a small spring overshoot well
    before ``duration``; ``settle`` is the same release without the rise (1 while
    the action holds, 0 at the end); ``release`` is the raw 0 -> 1+ spring.
    """
    duration = max(0.001, duration)
    action_end = duration * REACTION_ACTION_FRACTION
    rise = smoothstep((age - 0.10) / 0.22)
    release = spring_settle(age - action_end)
    tail = 1.0 - smoothstep((age - (duration - REACTION_SETTLE_WINDOW)) / REACTION_SETTLE_WINDOW)
    settle = (1.0 - release) * tail
    return rise * settle, settle, release


def robot_blink_openness(elapsed: float, sleepiness: float, forced_closed: bool = False) -> float:
    """Return 0..1 eye openness with varied, eased, naturalistic blinks."""
    if forced_closed:
        return 0.0
    phase = max(0.0, elapsed) % sum(BLINK_INTERVALS)
    interval = BLINK_INTERVALS[-1]
    for candidate in BLINK_INTERVALS:
        interval = candidate
        if phase < candidate:
            break
        phase -= candidate
    blink_start = interval - 0.24
    if phase < blink_start:
        blink_open = 1.0
    else:
        blink_age = phase - blink_start
        # A fast 70 ms close, a tiny contact hold, and a softer 145 ms reopen.
        if blink_age < 0.070:
            blink_open = 1.0 - smoothstep(blink_age / 0.070)
        elif blink_age < 0.095:
            blink_open = 0.0
        else:
            blink_open = smoothstep((blink_age - 0.095) / 0.145)
    sleepy_open = 1.0 - 0.94 * smoothstep((sleepiness - 0.52) / 0.42)
    return max(0.0, min(blink_open, sleepy_open))


def dance_beat_length(duration: float) -> float:
    """Beat length for the four-beat bedtime dance (0.30 .. 0.35 s)."""
    return 0.30 + clamp((duration - 2.0) / 0.4, 0.0, 1.0) * 0.05


def _wish_star_path(age: float, duration: float, target: tuple[float, float], control: tuple[float, float]) -> tuple[float, float, bool, float]:
    """(x, y, visible, sparkle intensity) for the wish star along its quadratic arc."""
    duration = max(0.001, duration)
    action_end = duration * REACTION_ACTION_FRACTION
    flight = smoothstep((age - 0.34) / 0.72)
    back = smoothstep((age - (action_end + 0.10)) / max(0.08, duration - action_end - 0.10))
    path_t = flight * (1.0 - back)
    start_x, start_y = STAR_CUDDLE_POSITION
    inv = 1.0 - path_t
    x = inv * inv * start_x + 2.0 * inv * path_t * control[0] + path_t * path_t * target[0]
    y = inv * inv * start_y + 2.0 * inv * path_t * control[1] + path_t * path_t * target[1]
    arrived = flight >= 0.999 and back < 0.02
    if arrived:
        x += math.sin(age * 2.4) * 1.4
        y += math.cos(age * 2.9) * 2.0
    visible = 0.10 <= age and back < 0.995
    return x, y, visible, 1.0 if arrived else 0.0


def wish_star_position(frame: RobotMotionFrame, surface: str = "companion") -> tuple[float, float, bool, float]:
    """Surface-specific wish star: main floats upper-right (260, 98), companion upper-left (146, 100)."""
    target = WISH_STAR_TARGETS.get(surface, WISH_STAR_TARGETS["companion"])
    control = WISH_STAR_CONTROLS.get(surface, WISH_STAR_CONTROLS["companion"])
    if not frame.motion:
        return target[0], target[1], frame.star_visible, 0.0
    return _wish_star_path(frame.effect_phase, frame.reaction_duration, target, control)


def clamp_right_arm_offset(pose: str, torso_dx: float, arm_dx: float) -> float:
    """Cap the right arm's horizontal offset so its opaque art stays inside RIGHT_ARM_EDGE_X."""
    key = "base" if pose == "base" else pose
    content_max = RIGHT_ARM_CONTENT_MAX_X.get(key)
    if content_max is None:
        return arm_dx
    return min(arm_dx, RIGHT_ARM_EDGE_X - content_max - torso_dx)


def robot_motion_frame(
    *,
    elapsed: float,
    sleepiness: float,
    reaction: int,
    reaction_age: float,
    reaction_duration: float,
    tickle_remaining: float,
    tickle_intensity: float,
    motion_enabled: bool,
) -> RobotMotionFrame:
    """Build the shared cute-robot pose in canonical main-scene coordinates."""
    duration = max(0.001, float(reaction_duration))
    tuck = smoothstep((sleepiness - 0.08) / 0.92)
    reacting = reaction >= 0 and 0.0 <= reaction_age < duration
    tickling = tickle_remaining > 0.0
    tickle_strength = smoothstep(min(1.0, tickle_remaining / 0.32)) if tickling else 0.0
    tickle_wiggle = (
        math.sin(elapsed * (17.0 + tickle_intensity * 6.0))
        * 4.2 * tickle_strength * (0.45 + tickle_intensity * 0.85)
    ) if motion_enabled else 0.0
    tickle_tilt = (
        math.sin(elapsed * (19.0 + tickle_intensity * 5.0)) * 3.0 * tickle_strength
    ) if motion_enabled else 0.0
    breathe = math.sin(elapsed * 0.98) * (1.05 - sleepiness * 0.38) if motion_enabled else 0.0
    idle_tilt = math.sin(elapsed * 0.62) * 2.0 * (1.0 - 0.62 * tuck) if motion_enabled else 0.0

    # Idle posture: sleepiness tucks the body into the quilt, breathing lifts it.
    torso_dx = -tuck * 3.0
    torso_dy = tuck * 5.0 + breathe * 0.30
    body_squish = 0.0
    neck_dx = -tuck * 1.0
    neck_dy = tuck * 1.0 + breathe * 0.20
    head_tilt = -3.0 * tuck + idle_tilt
    antenna_sway = math.sin(elapsed * 1.18) * 2.4 * (1.0 - tuck) if motion_enabled else 0.0
    antenna_glow = 0.38 + (0.20 * (math.sin(elapsed * 1.55) + 1.0) / 2.0 if motion_enabled else 0.20)
    blanket_dy = -tuck * 9.0
    blanket_lift = 0.0
    bed_sink = 0.0
    bed_rock = 0.0
    left_pose = "base"
    right_pose = "base"
    left_dx = left_dy = right_dx = right_dy = 0.0
    star_visible = False
    star_x, star_y = STAR_CUDDLE_POSITION
    star_twinkle = 0.0
    eye_state = "normal"
    eye_scale = 1.0
    wink = 0.0
    wink_eye = 0
    gaze_x = gaze_y = 0.0
    mouth_state = "smile"
    mouth_open = 1.0
    blush = 0.55
    wave = hearts = notes = sparkles = ping = 0.0
    bounce = 0.0
    hop = 0.0
    bubble_dy = 0.0
    reaction_wave = 0.0

    # Arms tuck a touch inward as the quilt rises with sleepiness.
    left_dx += tuck * 2.0
    right_dx -= tuck * 2.0
    left_dy -= tuck * 1.5
    right_dy -= tuck * 1.5

    if reacting:
        if not motion_enabled:
            # Reduced motion: hold the reaction's pose, star, and expression static.
            reaction_wave = 1.0
            if reaction == 0:
                right_pose = "right-wave-up"
                head_tilt += 5.0
                eye_state = "happy"
                mouth_state = "happy"
                blush = 1.0
            elif reaction == 1:
                left_pose, right_pose = "left-cuddle", "right-cuddle"
                head_tilt += -4.0
                star_visible = True
                star_x, star_y = STAR_CUDDLE_POSITION
                star_twinkle = 0.6
                eye_state = "happy"
                mouth_state = "cat"
                blush = 1.0
                antenna_glow = 0.6
            elif reaction == 2:
                left_pose, right_pose = "left-wish", "right-wish"
                head_tilt += -6.0
                star_visible = True
                star_x, star_y = STAR_WISH_POSITION
                star_twinkle = 0.6
                eye_state = "wish"
                mouth_state = "o"
                mouth_open = 0.85
                blush = 0.75
                antenna_glow = 0.9
                gaze_x, gaze_y = -1.5, -1.5
            elif reaction == 3:
                head_tilt += -5.0
                body_squish += 4.8
                neck_dy += 0.7
                blanket_lift = 1.0
                blanket_dy += -1.5
                left_dx += 3.0
                right_dx -= 3.0
                left_dy -= 2.4
                right_dy -= 2.4
                eye_state = "cozy"
                mouth_state = "cat"
                blush = 1.0
                antenna_glow = 0.25
                bed_sink += 1.0
            elif reaction == 4:
                right_pose = "right-boop"
                head_tilt += 7.0
                torso_dx += 1.2
                antenna_glow = 1.0
                eye_state = "wide"
                eye_scale = 1.15
                mouth_state = "o"
                mouth_open = 1.24
                blush = 0.65
                bed_sink += 1.0
            elif reaction == 5:
                left_pose, right_pose = "left-wave-up", "right-dance"
                head_tilt += -6.0
                torso_dx += -1.8
                antenna_glow = 0.6
                eye_state = "happy"
                mouth_state = "happy"
                blush = 1.0
        else:
            action, settle, release = reaction_envelope(reaction_age, duration)
            action_end = duration * REACTION_ACTION_FRACTION
            ant = anticipation(reaction_age)
            reaction_wave = clamp(action, 0.0, 1.0)
            if reaction == 0:
                # Wave: dip/tilt left, then two right-hand waves with a springy bob.
                raise_end = 0.30
                seg_len = max(0.05, (action_end - raise_end) / 4.0)
                bob = 0.0
                if 0.10 <= reaction_age < action_end:
                    if reaction_age < raise_end:
                        right_pose = "right-wave-up"
                    else:
                        segment = min(3, int((reaction_age - raise_end) / seg_len))
                        right_pose = "right-wave-up" if segment % 2 == 0 else "right-wave-out"
                        beat = (reaction_age - raise_end) / seg_len
                        bob = -3.8 * abs(math.sin(math.pi * beat))
                    right_dx += 1.5 * action + 1.2 * math.sin((reaction_age - raise_end) * 2.0 * math.pi / seg_len) * action
                    right_dy += 0.8 * bob
                    left_dx -= 1.2 * action
                    wave = clamp(action, 0.0, 1.0)
                bounce = bob
                head_tilt += -4.2 * ant + 6.0 * action
                torso_dx += -2.0 * ant + 1.4 * action
                torso_dy += 2.4 * ant + bob * 0.55
                neck_dy += bob * 0.5
                antenna_sway += -6.5 * action + 2.0 * math.sin(reaction_age * 7.5) * action
                antenna_glow = clamp(antenna_glow + 0.35 * action, 0.0, 1.0)
                blanket_dy += bob * 0.45 + 0.8 * ant
                bed_sink += abs(bob) * 0.22
                bed_rock += 0.8 * action
                eye_state = "happy"
                mouth_state = "happy"
                blush = 0.55 + 0.45 * clamp(action, 0.0, 1.0)
                bubble_dy = -min(3.0, abs(bob) * 0.45 + abs(ant) * 1.2)
            elif reaction == 1:
                # Cuddle: both paws hug the star at the chest with two squeeze pulses.
                if 0.10 <= reaction_age < action_end:
                    left_pose = "left-cuddle"
                    right_pose = "right-cuddle"
                pulse_start = 0.42
                pulse_period = max(0.34, (action_end - pulse_start) / 2.2)
                pulse_phase = (reaction_age - pulse_start) / pulse_period
                squeeze = 0.0
                if 0.0 <= pulse_phase <= 2.0:
                    squeeze = (0.5 - 0.5 * math.cos(2.0 * math.pi * pulse_phase)) * settle
                lead = smoothstep((reaction_age - 0.10) / 0.32)
                snug = smoothstep((reaction_age - 0.62) / 0.38)
                tilt_target = -5.0 * lead + 9.0 * snug
                star_rise = smoothstep((reaction_age - 0.10) / 0.26)
                star_back = smoothstep((reaction_age - action_end) / 0.16)
                # Pop-in: slide up 7 px, overshoot ~3 px above the rest spot, then settle.
                star_overshoot = smoothstep((reaction_age - 0.28) / 0.10) * (1.0 - smoothstep((reaction_age - 0.38) / 0.16))
                star_visible = 0.10 <= reaction_age < action_end + 0.16
                star_x = STAR_CUDDLE_POSITION[0] + torso_dx * 0.4
                star_y = 221.0 - 7.0 * star_rise - 3.0 * star_overshoot - 1.5 * squeeze + 7.0 * star_back
                star_twinkle = 0.5 + 0.5 * math.sin(reaction_age * 6.0)
                head_tilt += tilt_target * settle - 4.0 * ant
                torso_dx += math.sin(reaction_age * 3.2) * 1.7 * action + 1.0 * ant
                torso_dy += 1.2 * action + 1.4 * squeeze + 1.8 * ant
                neck_dy += -0.8 * squeeze + 0.4 * action
                left_dx += 1.8 * action + 3.0 * squeeze
                right_dx += -1.8 * action - 3.0 * squeeze
                left_dy += -1.4 * squeeze - 1.5 * action
                right_dy += -1.4 * squeeze - 1.5 * action
                antenna_sway += -0.45 * tilt_target * settle + 1.5 * math.sin(reaction_age * 4.0) * action
                antenna_glow = clamp(antenna_glow + 0.30 * action, 0.0, 1.0)
                blanket_dy += -1.5 * action - 1.2 * squeeze
                bed_sink += 1.2 * action + 0.8 * squeeze
                eye_state = "happy"
                mouth_state = "cat"
                blush = 1.0
                hearts = clamp(action, 0.0, 1.0)
                bubble_dy = -min(3.0, abs(squeeze) + 1.2 * action)
            elif reaction == 2:
                # Wish: both paws hold the star, which arcs behind the head and floats up-left.
                if 0.10 <= reaction_age < action_end:
                    left_pose = "left-wish"
                    right_pose = "right-wish"
                star_x, star_y, star_visible, sparkles = _wish_star_path(
                    reaction_age, duration, STAR_WISH_POSITION, STAR_WISH_CONTROL
                )
                star_twinkle = 0.5 + 0.5 * math.sin(reaction_age * 7.0)
                head_tilt += -6.0 * action + 2.0 * ant
                torso_dx += -1.6 * action
                torso_dy += 1.2 * ant + 1.0 * action
                neck_dy += 0.4 * action
                left_dx += -0.6 * action
                right_dx += 0.6 * action
                left_dy += -1.6 * action
                right_dy += -1.6 * action
                antenna_sway += 3.2 * action + 1.5 * math.sin(reaction_age * 5.0) * action
                antenna_glow = clamp(antenna_glow + 0.55 * action, 0.0, 1.0)
                blanket_dy += -1.0 * action
                eye_state = "wish"
                mouth_state = "o"
                mouth_open = 0.85
                blush = 0.55 + 0.20 * clamp(action, 0.0, 1.0)
                gaze_blend = clamp(action + 0.35 * settle, 0.0, 1.0)
                gaze_x, gaze_y = -1.5 * gaze_blend, -1.5 * gaze_blend
                bubble_dy = -min(2.5, 1.0 * action + abs(ant))
            elif reaction == 3:
                # Cozy: the quilt rises, the bot sinks in, sways gently and gets sleepy eyes.
                # Around p=0.62 a short yawn opens the mouth and tips the head 2 degrees back.
                yawn = smoothstep((reaction_age / duration - 0.59) / 0.025) * (1.0 - smoothstep((reaction_age / duration - 0.645) / 0.025))
                head_tilt += -5.0 * action + 2.0 * ant - 2.0 * yawn
                torso_dx += math.sin(reaction_age * 2.6) * 2.4 * action + 0.8 * ant
                torso_dy += -1.2 * ant
                body_squish += 4.8 * action
                neck_dx += math.sin(reaction_age * 2.6 - 0.5) * 1.0 * action
                neck_dy += 0.7 * action
                left_dx += 3.0 * action
                right_dx += -3.0 * action
                left_dy += -2.4 * action
                right_dy += -2.4 * action
                blanket_lift = action
                blanket_dy += math.sin(reaction_age * 2.6) * 0.8 * action - 1.5 * action
                antenna_sway += -2.5 * action
                antenna_glow = clamp(antenna_glow - 0.18 * action, 0.0, 1.0)
                bed_sink += 1.1 * action
                bed_rock += math.sin(reaction_age * 2.6) * 1.0 * action
                eye_state = "cozy"
                if yawn > 0.5:
                    mouth_state = "o"  # yawn: drawn at 4x5 reference size (see _render_face)
                    mouth_open = 2.0
                else:
                    mouth_state = "cat"
                blush = 1.0
                bubble_dy = -min(2.5, 1.2 * action)
            elif reaction == 4:
                # Boop: lean away, hop, tilt +7 toward the raised paw, antenna glows hot.
                if 0.10 <= reaction_age < action_end:
                    right_pose = "right-boop"
                hop_t = clamp((reaction_age - 0.14) / 0.30, 0.0, 1.0)
                hop = -4.2 * action * math.sin(math.pi * hop_t)
                recoil = 0.0
                if reaction_age > 0.12:
                    recoil = math.exp(-(reaction_age - 0.12) * 4.0) * math.sin((reaction_age - 0.12) * 21.0)
                head_tilt += -4.5 * ant + 7.0 * action + 2.4 * recoil * action
                torso_dx += -1.6 * ant + 1.4 * action
                torso_dy += hop + 1.2 * ant
                neck_dy += hop * 0.35
                right_dx += 2.4 * action + 1.6 * recoil * action
                right_dy += hop * 0.4
                left_dx += -0.8 * action
                if reaction_age > 0.12:
                    antenna_sway += (
                        -9.0 * action
                        + 16.0 * math.exp(-(reaction_age - 0.12) * 3.6) * math.sin((reaction_age - 0.12) * 22.0) * action
                    )
                else:
                    antenna_sway += -9.0 * action
                antenna_glow = clamp(0.38 + 0.62 * action, 0.0, 1.0)
                bed_sink += 1.0 * action + abs(hop) * 0.35
                bed_rock += 0.8 * action
                blanket_dy += hop * 0.4
                bounce = hop
                if reaction_age < action_end:
                    eye_state = "wide"
                    eye_scale = 1.15
                    mouth_state = "o"
                    mouth_open = 1.24
                else:
                    eye_state = "happy"
                    mouth_state = "smile"
                blush = 0.55 + 0.10 * clamp(action, 0.0, 1.0)
                ping = clamp(action, 0.0, 1.0)
                bubble_dy = -min(3.0, abs(hop) * 0.5 + abs(ant) * 1.0)
            elif reaction == 5:
                # Dance: four beats alternate arms and side lean, with a wink on beats 2 and 4.
                beat_len = dance_beat_length(duration)
                dance_end = 0.14 + 4.0 * beat_len
                tail = 1.0 - smoothstep((reaction_age - (duration - REACTION_SETTLE_WINDOW)) / REACTION_SETTLE_WINDOW)
                settle = (1.0 - spring_settle(reaction_age - dance_end)) * tail
                action = smoothstep((reaction_age - 0.10) / 0.22) * settle
                reaction_wave = clamp(action, 0.0, 1.0)
                beat_local = 0.0
                beat_sign = 1.0
                lean = 0.0
                bob = 0.0
                if 0.14 <= reaction_age < dance_end:
                    beat = min(3, int((reaction_age - 0.14) / beat_len))
                    beat_local = (reaction_age - 0.14) / beat_len - beat
                    is_a = beat % 2 == 0
                    beat_sign = -1.0 if is_a else 1.0
                    if is_a:
                        left_pose, right_pose = "left-wave-up", "right-dance"
                        target_lean = -7.0
                        previous_lean = 0.0 if beat == 0 else 7.0
                    else:
                        left_pose, right_pose = "left-dance", "right-wave-up"
                        target_lean = 7.0
                        previous_lean = -7.0
                    lean = previous_lean + (target_lean - previous_lean) * smoothstep(beat_local / 0.32)
                    swing = abs(math.sin(math.pi * beat_local))
                    bob = -4.8 * swing * settle
                    if left_pose == "left-wave-up":
                        left_dy += -1.5 * swing * settle
                    if right_pose == "right-wave-up":
                        right_dy += -1.5 * swing * settle
                    if beat in (1, 3) and 0.34 <= beat_local < 0.90:
                        wink = 1.0
                        wink_eye = 2 if beat == 1 else 1
                    bounce = bob
                elif reaction_age >= dance_end:
                    lean = 7.0 * settle
                whip = 9.0 * math.exp(-beat_local * 4.5) * math.sin(beat_local * 11.0) * beat_sign
                head_tilt += lean
                torso_dx += lean * 0.32 + 1.6 * ant
                torso_dy += bob + 2.0 * ant
                neck_dx += lean * 0.18
                neck_dy += bob * 0.35 - 0.6 * ant
                antenna_sway += -0.55 * lean + whip
                antenna_glow = clamp(antenna_glow + 0.30 * action, 0.0, 1.0)
                blanket_dy += bob * 0.55
                bed_sink += 1.0 * action + abs(bob) * 0.3
                bed_rock += lean * 0.16
                eye_state = "happy"
                mouth_state = "happy"
                blush = 1.0
                notes = 1.0
                bubble_dy = -min(3.0, abs(bob) * 0.5 + abs(ant) * 1.0)

    if tickling:
        # Tickle overrides the pose and face with a fast squish and "> <" laughter.
        squish = abs(tickle_wiggle)
        torso_dx += tickle_wiggle
        torso_dy += -squish * 0.35
        neck_dx += tickle_wiggle * 0.35
        head_tilt += tickle_tilt
        left_pose = "base"
        right_pose = "base"
        left_dx += tickle_wiggle * 0.35
        right_dx -= tickle_wiggle * 0.35
        left_dy += -squish * 0.45
        right_dy += -squish * 0.45
        star_visible = False
        wave = hearts = notes = sparkles = ping = 0.0
        eye_state = "squint"
        eye_scale = 1.0
        wink = 0.0
        wink_eye = 0
        mouth_state = "laugh"
        mouth_open = 1.0
        blush = 1.0
        blanket_dy += -squish * 0.3
        bubble_dy = -min(3.0, squish * 0.4)

    head_x = torso_dx + neck_dx
    head_y = torso_dy + body_squish + neck_dy
    eye_openness = robot_blink_openness(elapsed, sleepiness)
    return RobotMotionFrame(
        tuck=tuck, reacting=reacting, reaction=reaction, reaction_age=reaction_age,
        reaction_duration=duration, reaction_wave=reaction_wave, bounce=bounce, hop=hop,
        tickling=tickling, tickle_wiggle=tickle_wiggle, breathe=breathe,
        head_x=head_x, head_y=head_y, head_tilt=head_tilt,
        torso_dx=torso_dx, torso_dy=torso_dy, body_squish=body_squish,
        left_pose=left_pose, right_pose=right_pose,
        left_dx=left_dx, left_dy=left_dy, right_dx=right_dx, right_dy=right_dy,
        antenna_sway=antenna_sway, antenna_glow=clamp(antenna_glow, 0.0, 1.0),
        blanket_dy=blanket_dy, blanket_lift=clamp(blanket_lift, 0.0, 1.0),
        bed_sink=max(0.0, bed_sink), bed_rock=bed_rock,
        star_x=star_x, star_y=star_y, star_visible=star_visible, star_twinkle=star_twinkle,
        eye_state=eye_state, eye_openness=eye_openness, eye_scale=eye_scale,
        wink=wink, wink_eye=wink_eye, gaze_x=gaze_x, gaze_y=gaze_y,
        mouth_state=mouth_state, mouth_open=mouth_open,
        blush=clamp(blush, 0.0, 1.0),
        wave=max(0.0, wave), hearts=max(0.0, hearts), notes=max(0.0, notes),
        sparkles=max(0.0, sparkles), ping=max(0.0, ping),
        effect_phase=reaction_age if reacting else 0.0, bubble_dy=bubble_dy,
        motion=bool(motion_enabled),
    )


def photo_rig_point(surface: str, x: float, y: float) -> tuple[float, float]:
    """Map the canonical main-scene design coordinates to a rig surface."""
    if surface == "companion":
        scale = COMPANION_RIG_SCALE
        offset_x, offset_y = COMPANION_RIG_ORIGIN
        return x * scale + offset_x, y * scale + offset_y
    return x, y


def photo_rig_anchor(surface: str, part: str) -> tuple[float, float]:
    return photo_rig_point(surface, *MAIN_RIG_ANCHORS[part])


def arm_pose_offset(side: str, pose: str) -> tuple[float, float]:
    """Keep every arm asset's shoulder socket on the same canonical joint."""
    base_key = f"arm-{side}"
    pose_key = base_key if pose == "base" else pose
    base_x, base_y = ARM_JOINT_PIVOTS[base_key]
    pose_x, pose_y = ARM_JOINT_PIVOTS[pose_key]
    return base_x - pose_x, base_y - pose_y


def arm_hand_position(side: str, pose: str, torso_dx: float, torso_dy: float, arm_dx: float, arm_dy: float) -> tuple[float, float]:
    """Canonical hand centre for a posed arm after torso and per-arm offsets."""
    anchor_x, anchor_y = MAIN_RIG_ANCHORS[f"arm-{side}"]
    key = f"arm-{side}" if pose == "base" else pose
    hand_dx, hand_dy = ARM_HAND_OFFSETS[key]
    return anchor_x + torso_dx + arm_dx + hand_dx, anchor_y + torso_dy + arm_dy + hand_dy


def nearest_tilt_index(tilts: tuple[float, ...], angle: float) -> int:
    return min(range(len(tilts)), key=lambda index: abs(tilts[index] - angle))


def rotate_screen_point(x: float, y: float, center_x: float, center_y: float, degrees: float) -> tuple[float, float]:
    """Rotate a point around a centre; positive degrees turn clockwise on screen."""
    radians = math.radians(degrees)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    dx, dy = x - center_x, y - center_y
    return center_x + dx * cos_a - dy * sin_a, center_y + dx * sin_a + dy * cos_a


def rotate_face_point(x: float, y: float, tilt: float) -> tuple[float, float]:
    """Rotate a canonical face point around FACE_CENTER (positive = clockwise)."""
    return rotate_screen_point(x, y, FACE_CENTER[0], FACE_CENTER[1], tilt)


def scale_face_point(x: float, y: float) -> tuple[float, float]:
    """Scale a reference face point by FACE_SCALE about FACE_SCALE_ORIGIN (207, 157)."""
    return (
        FACE_SCALE_ORIGIN[0] + (x - FACE_SCALE_ORIGIN[0]) * FACE_SCALE,
        FACE_SCALE_ORIGIN[1] + (y - FACE_SCALE_ORIGIN[1]) * FACE_SCALE,
    )


def scale_head_point(x: float, y: float) -> tuple[float, float]:
    """Scale a reference head-assembly point by HEAD_SCALE about the head centre."""
    return (
        MAIN_RIG_ANCHORS["head"][0] + (x - MAIN_RIG_ANCHORS["head"][0]) * HEAD_SCALE,
        MAIN_RIG_ANCHORS["head"][1] + (y - MAIN_RIG_ANCHORS["head"][1]) * HEAD_SCALE,
    )


def face_screen_point(x: float, y: float, tilt: float, head_x: float, head_y: float, surface: str = "main") -> tuple[float, float]:
    """Reference face point -> scaled about (207, 157), rotated about (207, 158), offset, mapped."""
    scaled_x, scaled_y = scale_face_point(x, y)
    rotated_x, rotated_y = rotate_face_point(scaled_x, scaled_y, tilt)
    return photo_rig_point(surface, rotated_x + head_x, rotated_y + head_y)


def rotated_oval_radii(rx: float, ry: float, tilt: float) -> tuple[float, float]:
    """Axis-aligned bounding radii of an ellipse rotated by ``tilt`` degrees."""
    radians = math.radians(tilt)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    return (
        math.hypot(rx * cos_a, ry * sin_a),
        math.hypot(rx * sin_a, ry * cos_a),
    )


def antenna_base_point(head_x: float, head_y: float, head_tilt: float) -> tuple[float, float]:
    """Antenna foot: canonical (224, 120) rotated around the head centre by the head tilt."""
    base_x, base_y = MAIN_RIG_ANCHORS["antenna"]
    rotated_x, rotated_y = rotate_face_point(base_x, base_y, head_tilt)
    return rotated_x + head_x, rotated_y + head_y


def antenna_orb_point(base_x: float, base_y: float, antenna_tilt: float) -> tuple[float, float]:
    """Orb centre: 38 px above the antenna foot, rotated by the displayed antenna tilt."""
    radians = math.radians(antenna_tilt)
    return base_x + 38.0 * math.sin(radians), base_y - 38.0 * math.cos(radians)


def companion_robot_hit(x: float, y: float) -> bool:
    """Hit-test the rendered character in the canonical photo-rig space."""
    canonical_x = (x - COMPANION_RIG_ORIGIN[0]) / COMPANION_RIG_SCALE
    canonical_y = (y - COMPANION_RIG_ORIGIN[1]) / COMPANION_RIG_SCALE
    head_or_antenna = 130 <= canonical_x <= 284 and 66 <= canonical_y <= 210
    bed_and_body = 118 <= canonical_x <= 296 and 185 <= canonical_y <= 285
    return head_or_antenna or bed_and_body


def reaction_bubble_side(reaction: int) -> str:
    """Companion bubble side for a reaction; tickle keeps the last reaction's side."""
    if 0 <= reaction < len(REACTION_BUBBLE_SIDES):
        return REACTION_BUBBLE_SIDES[reaction]
    return "left"


def bubble_geometry(surface: str, side: str = "left") -> tuple[tuple[float, float, float, float], tuple[float, float], tuple[float, float, float, float]]:
    """Return (box, text centre, tail bbox) for a reaction bubble."""
    if surface == "main":
        return MAIN_BUBBLE_BOX, MAIN_BUBBLE_TEXT, MAIN_BUBBLE_TAIL
    return COMPANION_BUBBLE_BOXES[side], COMPANION_BUBBLE_TEXT[side], COMPANION_BUBBLE_TAILS[side]


def eye_modes(eye_state: str, wink: float, wink_eye: int) -> tuple[str, str]:
    """Per-eye drawing mode ('open', 'happy', 'cozy', 'squint', 'wink')."""
    if eye_state in ("happy", "cozy", "squint"):
        left = right = eye_state
    else:
        left = right = "open"
    if eye_state == "happy" and wink > 0.5:
        if wink_eye == 1:
            left = "wink"
        elif wink_eye == 2:
            right = "wink"
    return left, right


def eye_arc_points(cx: float, cy: float, mode: str, side: int) -> tuple[tuple[float, float], ...]:
    """Closed-eye arc samples; side 0 is the left eye, 1 the right eye."""
    if mode == "squint":
        # Smooth "> <" chevron: ends at (cx∓6, 148/160) bending through (cx±6, 154).
        direction = 1.0 if side == 0 else -1.0
        start = (cx - 6.0 * direction, cy - 6.0)
        corner = (cx + 6.0 * direction, cy)
        end = (cx - 6.0 * direction, cy + 6.0)
        before = (start[0] + (corner[0] - start[0]) * 0.68, start[1] + (corner[1] - start[1]) * 0.68)
        after = (end[0] + (corner[0] - end[0]) * 0.68, end[1] + (corner[1] - end[1]) * 0.68)
        points = [start]
        for index in range(1, 6):
            t = index / 6.0
            inv = 1.0 - t
            points.append((
                inv * inv * before[0] + 2.0 * inv * t * corner[0] + t * t * after[0],
                inv * inv * before[1] + 2.0 * inv * t * corner[1] + t * t * after[1],
            ))
        points.append(end)
        return tuple(points)
    if mode == "cozy":
        # Gentle cup: ends (cx±7, 150.5), bottom (cx, 156), dip 5.5 px.
        return tuple((cx - 7.0 + 14.0 * i / 8.0, cy - 3.5 + 5.5 * math.sin(math.pi * i / 8.0)) for i in range(9))
    if mode == "wink":
        return tuple((cx - 7.0 + 14.0 * i / 8.0, cy - 3.0 + 6.0 * math.sin(math.pi * i / 8.0)) for i in range(9))
    # Happy arc: soft ∩ from (cx±7.5, 157.5) to the apex (cx, 150.5), 7.0 px rise.
    return tuple((cx - 7.5 + 15.0 * i / 8.0, cy + 3.5 - 7.0 * math.sin(math.pi * i / 8.0)) for i in range(9))


def mouth_curve_points(state: str) -> tuple[tuple[float, float], ...]:
    """Open line-mouth samples for 'smile' or the cat 'w'."""
    cx, cy = FACE_MOUTH_CENTER
    if state == "cat":
        # Small "w": x 199.5..214.5, ends at 176.4, dips to 180.0.
        points = []
        for half in range(2):
            for i in range(7):
                t = i / 6.0
                points.append((cx - 7.5 + 7.5 * t + 7.5 * half, cy + 0.4 + 3.6 * math.sin(math.pi * t)))
        return tuple(points)
    # Soft smile: (199.5, 176) -> (207, 180.2) -> (214.5, 176), a gentler 4.2 px dip.
    return tuple((cx - 7.5 + 15.0 * i / 8.0, cy + 4.2 * math.sin(math.pi * i / 8.0)) for i in range(9))


def mouth_fill_points(state: str, openness: float = 1.0) -> tuple[tuple[float, float], ...]:
    """Filled open-mouth polygon for 'happy' (small grin) or 'laugh' (wide laugh)."""
    cx, cy = FACE_MOUTH_CENTER
    # Rounded "D" grin: x 199..215, top ends at 173.4, smile baseline 175.6, bowl 7.2.
    # The tickle laugh is the same shape, wider (x 198..216): top 174.2, baseline 176.4, bowl 8.2.
    if state == "laugh":
        half_width, top_y, baseline, bowl = 9.0, 174.2, 176.4, 8.2 * openness
    else:
        half_width, top_y, baseline, bowl = 8.0, 173.4, 175.6, 7.2 * openness
    top = tuple(
        (cx - half_width + 2.0 * half_width * i / 6.0, top_y + (baseline - top_y) * math.sin(math.pi * i / 6.0))
        for i in range(7)
    )
    bottom = tuple(
        (cx + half_width - 2.0 * half_width * i / 10.0, baseline + bowl * math.sin(math.pi * i / 10.0))
        for i in range(1, 10)
    )
    return top + bottom


def wave_arc_points(hand_x: float, hand_y: float, radius: float, half_extent_deg: float, samples: int = 7) -> tuple[tuple[float, float], ...]:
    """Arc samples beside/above a waving hand, centred on about -70 degrees, kept inside x<=289."""
    points = []
    for index in range(samples):
        t = index / (samples - 1)
        angle = math.radians(WAVE_ARC_CENTER_DEG - half_extent_deg + 2.0 * half_extent_deg * t)
        x = min(289.0, hand_x + 1.0 + radius * math.cos(angle))
        y = max(0.0, hand_y + radius * math.sin(angle))
        points.append((x, y))
    return tuple(points)


def wave_motion_arcs(frame: RobotMotionFrame, right_hand: tuple[float, float]) -> list[tuple[tuple[float, float], ...]]:
    """Three mint arcs around the waving hand (radii 23/28/33) that pulse with the wave tempo."""
    if frame.wave <= 0.02 or frame.right_pose not in ("right-wave-up", "right-wave-out"):
        return []
    hand_x, hand_y = right_hand
    arcs = []
    for index in range(3):
        pulse = 0.5 + 0.5 * math.sin(frame.effect_phase * 2.0 * math.pi / 0.24 - index * 0.9)
        half_extent = 10.0 + 6.0 * pulse * (0.45 + 0.55 * frame.wave)
        arcs.append(wave_arc_points(hand_x, hand_y, WAVE_ARC_RADII[index], half_extent))
    return arcs


def cuddle_hearts(frame: RobotMotionFrame) -> list[tuple[float, float, float, int]]:
    """(x, y, alpha, pooled item index) for each floating heart."""
    if frame.hearts <= 0.02:
        return []
    hearts = []
    for index, (base_x, base_y, _size, delay) in enumerate(HEART_SPECS):
        age = frame.effect_phase - delay
        if not 0.0 <= age <= 0.74:
            continue
        u = age / 0.74
        alpha = smoothstep(u / 0.2) * (1.0 - smoothstep((u - 0.55) / 0.45)) * frame.hearts
        if alpha <= 0.02:
            continue
        x = base_x + frame.head_x * 0.5 + math.sin(u * 4.4 + index * 1.7) * 4.0
        y = base_y + frame.head_y * 0.5 - 34.0 * u
        hearts.append((x, y, alpha, index))
    return hearts


def wish_sparkles(
    frame: RobotMotionFrame,
    star_x: float | None = None,
    star_y: float | None = None,
    visible: bool | None = None,
    intensity: float | None = None,
    orbit_radius: float = 30.0,
) -> list[tuple[float, float, float, int]]:
    """(x, y, alpha, pooled item index) for the three sparkles orbiting the wish star."""
    if star_x is None:
        star_x = frame.star_x
    if star_y is None:
        star_y = frame.star_y
    if visible is None:
        visible = frame.star_visible
    if intensity is None:
        intensity = frame.sparkles
    if intensity <= 0.02 or not visible:
        return []
    phase = frame.effect_phase
    sparkles = []
    for index in range(3):
        angle = phase * 1.9 + index * 2.0 * math.pi / 3.0
        radius = orbit_radius + 2.5 * math.sin(phase * 4.0 + index * 1.3)
        alpha = clamp(0.91 + 0.09 * math.sin(phase * 5.2 + index * 2.1), 0.0, 1.0) * intensity
        if alpha <= 0.02:
            continue
        x = star_x + math.cos(angle) * radius
        y = star_y + math.sin(angle) * radius * 0.8
        sparkles.append((x, y, alpha, index))
    return sparkles


def dance_notes(frame: RobotMotionFrame) -> list[tuple[float, float, float, int]]:
    """(x, y, alpha, pooled item index) for the notes rising at the sides during a dance."""
    if frame.notes <= 0.02:
        return []
    beat_len = dance_beat_length(frame.reaction_duration)
    notes = []
    for index, (base_x, base_y, drift, _offset) in enumerate(NOTE_SPECS):
        spawn = 0.22 + index * beat_len
        age = frame.effect_phase - spawn
        if not 0.0 <= age <= 0.95:
            continue
        u = age / 0.95
        alpha = smoothstep(u / 0.16) * (1.0 - smoothstep((u - 0.55) / 0.45)) * frame.notes
        if alpha <= 0.02:
            continue
        x = base_x + drift * u + math.sin(u * 5.0 + index * 1.4) * 2.5
        y = base_y - 34.0 * u
        notes.append((x, y, alpha, index))
    return notes


def boop_ping_state(age: float, intensity: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """((progress, alpha), (progress, alpha)) for the two expanding boop rings."""
    states: list[tuple[float, float]] = []
    for index in range(2):
        u = (age - (0.16 + index * 0.15)) / 0.46
        if 0.0 <= u < 1.0 and intensity > 0.02:
            states.append((u, (1.0 - u) ** 1.3 * intensity))
        else:
            states.append((-1.0, 0.0))
    return states[0], states[1]


@dataclass
class RobotSurface:
    """Pooled canvas items and caches for one robot surface."""

    name: str
    canvas: tk.Canvas
    rig: dict[str, int] = field(default_factory=dict)
    vector: dict[str, int] = field(default_factory=dict)
    face: dict[str, int] = field(default_factory=dict)
    effects: dict[str, list[int]] = field(default_factory=dict)
    bubble: dict[str, int] = field(default_factory=dict)
    photo: bool = False
    cache: dict[str, object] = field(default_factory=dict)


def rounded_pairs(x1: float, y1: float, x2: float, y2: float, radius: float) -> tuple[tuple[float, float], ...]:
    values = rounded_points(x1, y1, x2, y2, radius)
    return tuple(zip(values[0::2], values[1::2]))


def app_data_dir() -> Path:
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(root) / "DriftOffTimer"


def format_duration(total_seconds: int) -> str:
    total_seconds = max(0, int(total_seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_minutes(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}h {mins}m"
    if hours:
        return f"{hours} hour" + ("s" if hours != 1 else "")
    return f"{mins} minute" + ("s" if mins != 1 else "")


def blend_color(first: str, second: str, amount: float) -> str:
    """Blend two #RRGGBB colors; kept pure so animation colors are testable."""
    amount = max(0.0, min(1.0, amount))
    first_rgb = tuple(int(first[index : index + 2], 16) for index in (1, 3, 5))
    second_rgb = tuple(int(second[index : index + 2], 16) for index in (1, 3, 5))
    mixed = tuple(round(start + (end - start) * amount) for start, end in zip(first_rgb, second_rgb))
    return "#" + "".join(f"{channel:02X}" for channel in mixed)


def countdown_sleepiness(remaining: int, total: int) -> float:
    """Return how sleepy the mascot should look as a countdown advances."""
    if total <= 0:
        return 0.0
    progress = 1.0 - max(0.0, min(1.0, remaining / total))
    return min(1.0, 0.08 + 0.92 * progress)


def rounded_points(x1: float, y1: float, x2: float, y2: float, radius: float) -> tuple[float, ...]:
    return (
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    )


def rounded_rectangle(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, radius: float, **kwargs: object) -> int:
    return canvas.create_polygon(rounded_points(x1, y1, x2, y2, radius), smooth=True, splinesteps=24, **kwargs)


def corner_geometry(screen_width: int, screen_height: int, width: int, height: int, margin: int = 24) -> str:
    """Return a bottom-right Tk geometry string without allowing negative coordinates."""
    x = max(0, screen_width - width - margin)
    y = max(0, screen_height - height - margin)
    return f"{width}x{height}+{x}+{y}"


def primary_work_area(screen_width: int, screen_height: int) -> tuple[int, int, int, int]:
    """Return the primary desktop work area, excluding the Windows taskbar."""
    if os.name == "nt":
        try:
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        except (AttributeError, OSError, ValueError):
            pass
    return 0, 0, screen_width, screen_height


def bounded_corner_geometry(left: int, top: int, area_width: int, area_height: int, width: int, height: int, margin: int = 24) -> str:
    """Place a window in a work area's bottom-right corner without clipping."""
    x = left + max(0, area_width - width - margin)
    y = top + max(0, area_height - height - margin)
    return f"{width}x{height}+{x}+{y}"


def clamp_visible_position(
    x: int,
    y: int,
    screen_left: int,
    screen_top: int,
    screen_width: int,
    screen_height: int,
    window_width: int,
    window_height: int,
    visible: int = 48,
) -> tuple[int, int]:
    """Keep at least a recoverable portion of a floating window on the virtual desktop."""
    visible_x = min(max(1, visible), window_width)
    visible_y = min(max(1, visible), window_height)
    min_x = screen_left - window_width + visible_x
    max_x = screen_left + max(0, screen_width - visible_x)
    min_y = screen_top - window_height + visible_y
    max_y = screen_top + max(0, screen_height - visible_y)
    return max(min_x, min(max_x, x)), max(min_y, min(max_y, y))


def sheep_loader_positions(progress: float, elapsed: float, count: int = COMPANION_SHEEP_COUNT) -> list[tuple[float, float, bool]]:
    """Return non-resetting positions for the three crossed, jumping, and waiting dream sheep."""
    count = max(1, int(count))
    progress = max(0.0, min(1.0, progress))
    positions: list[tuple[float, float, bool]] = []
    for index in range(count):
        stage = progress * count - index
        if stage >= 1.0:
            positions.append((240 + index * 16, 76 + math.sin(elapsed * 1.4 + index) * 0.7, False))
        elif stage < 0.0:
            positions.append((52 + index * 22, 76 + math.sin(elapsed * 1.15 + index) * 0.6, False))
        else:
            start_x = 52 + index * 22
            end_x = 240 + index * 16
            ground_bob = math.sin(elapsed * 7.0 + index * 1.3) * 0.8
            if stage < 0.35:
                # Run up to the fence at ground height.
                local = stage / 0.35
                eased = local * local * (3.0 - 2.0 * local)
                x = start_x + (148 - start_x) * eased
                y = 76 + ground_bob
            elif stage < 0.65:
                # A clean arc puts the sheep directly above the fence halfway.
                local = (stage - 0.35) / 0.30
                eased = local * local * (3.0 - 2.0 * local)
                x = 148 + (220 - 148) * eased
                y = 76 - 25 * math.sin(math.pi * local) + ground_bob * 0.2
            else:
                # Land, then run onward without resetting position.
                local = (stage - 0.65) / 0.35
                eased = local * local * (3.0 - 2.0 * local)
                x = 220 + (end_x - 220) * eased
                y = 76 + ground_bob
            positions.append((x, y, True))
    return positions


def resource_path(relative_path: str) -> Path:
    """Resolve a bundled PyInstaller asset or a source-tree asset."""
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return bundle_root / relative_path


def interaction_sound_name(reaction: int) -> str | None:
    """WAV file name for a robot reaction (0..5); None for idle or unknown reactions."""
    return INTERACTION_SOUND_FILES.get(reaction)


def interaction_sound_path(file_name: str) -> Path:
    """Path of one bundled interaction WAV under assets/sfx."""
    return resource_path(f"assets/sfx/{file_name}")


def play_sound_file(path: Path | str) -> bool:
    """Play one WAV asynchronously through winsound; silent and False on any file or host error."""
    if winsound is None:
        return False
    try:
        target = Path(path)
        if not target.is_file():
            return False
        flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
        flags |= getattr(winsound, "SND_NOSTOP", 0)
        winsound.PlaySound(str(target), flags)
        return True
    except (RuntimeError, OSError, ValueError, TypeError):
        return False


def interaction_sound_enabled(app: object) -> bool:
    """True only when the app carries the interaction-sounds toggle and it is switched on."""
    toggle = getattr(app, "interaction_sounds", None)
    if toggle is None:
        return False
    try:
        return bool(toggle.get())
    except Exception:
        return False


def control_row_padding(bar_width: float) -> float:
    """Side padding that caps the bottom control row at ~900 px and centres it on wide windows."""
    return max(CONTROL_ROW_MIN_PAD, (float(bar_width) - CONTROL_ROW_MAX_WIDTH) / 2.0)


def load_custom_presets(path: Path) -> dict[str, int]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        clean: dict[str, int] = {}
        for name, value in data.items():
            # Saved presets are integral minutes. Reject bools, floats, and
            # numeric strings instead of silently coercing malformed JSON.
            if type(value) is not int:
                continue
            clean_name = name.strip() if isinstance(name, str) else ""
            if clean_name and len(clean_name) <= MAX_PRESET_NAME_LENGTH and 1 <= value <= 24 * 60:
                clean[clean_name] = value
        return clean
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {}


def save_custom_presets(path: Path, presets: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(presets, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def create_gentle_sound(path: Path, duration_seconds: float = 12.0) -> None:
    """Create a very quiet, seamless nightlight-like swell without external audio."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    sample_rate = 22_050
    frame_count = int(sample_rate * duration_seconds)
    frequencies = tuple(round(frequency * duration_seconds) / duration_seconds for frequency in (165.00, 196.00, 247.00))
    bass_frequency = round(82.5 * duration_seconds) / duration_seconds

    try:
        with temporary.open("wb") as raw_audio, wave.open(raw_audio, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(sample_rate)
            frames = bytearray()
            for index in range(frame_count):
                t = index / sample_rate
                phase = t / duration_seconds
                # A slow rise and release is seamless at both ends of the loop.
                swell = 0.22 + 0.50 * (0.5 - 0.5 * math.cos(2 * math.pi * phase))
                shimmer = 0.88 + 0.12 * math.sin(2 * math.pi * (1.0 / duration_seconds) * t)
                sample = sum(math.sin(2 * math.pi * frequency * t) for frequency in frequencies)
                sample += 0.12 * math.sin(2 * math.pi * bass_frequency * t)
                value = int(640 * swell * shimmer * sample / 3.12)
                frames.extend(value.to_bytes(2, byteorder="little", signed=True))
            audio.writeframes(frames)
        temporary.replace(path)
    except (OSError, wave.Error):
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def windows_system_directory() -> Path:
    if os.name == "nt":
        try:
            buffer = ctypes.create_unicode_buffer(32_768)
            length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
            if 0 < length < len(buffer):
                return Path(buffer.value)
        except (AttributeError, OSError):
            pass
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"


def request_windows_shutdown() -> tuple[bool, str]:
    if os.name != "nt":
        return False, "Shutdown is supported only on Windows."
    try:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        shutdown_executable = windows_system_directory() / "shutdown.exe"
        result = subprocess.run(
            [str(shutdown_executable), "/s", "/f", "/t", "0"],
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
            creationflags=creation_flags,
        )
        if result.returncode == 0:
            return True, "Windows accepted the shutdown request."
        detail = (result.stderr or result.stdout).strip()
        return False, detail or f"shutdown.exe returned {result.returncode}."
    except (OSError, ValueError) as exc:
        return False, str(exc)


def keep_system_awake(enabled: bool) -> None:
    if os.name != "nt":
        return
    es_continuous = 0x80000000
    es_system_required = 0x00000001
    flags = es_continuous | (es_system_required if enabled else 0)
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except (AttributeError, OSError):
        pass


def set_windows_app_identity() -> None:
    """Give Windows a stable taskbar identity so the packaged icon is used."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DriftOff.SleepTimer.1.1")
    except (AttributeError, OSError):
        pass


@dataclass
class TimerState:
    total_seconds: int = 0
    deadline: float | None = None
    warning_started: bool = False

    @property
    def running(self) -> bool:
        return self.deadline is not None

    def start(self, seconds: int, now: float | None = None) -> None:
        self.total_seconds = seconds
        self.deadline = (time.monotonic() if now is None else now) + seconds
        self.warning_started = False

    def remaining(self, now: float | None = None) -> int:
        if self.deadline is None:
            return 0
        current = time.monotonic() if now is None else now
        return max(0, math.ceil(self.deadline - current))

    def cancel(self) -> None:
        self.deadline = None
        self.warning_started = False


class AnimatedButton(tk.Canvas):
    """Keyboard-accessible canvas button with hover, press, focus, and pulse feedback."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        text: str,
        command: object,
        width: int,
        height: int = 50,
        background: str,
        base_color: str,
        hover_color: str,
        pressed_color: str,
        disabled_color: str,
        text_color: str,
        disabled_text_color: str = "#7B879B",
        pulse: bool = False,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=background,
            highlightthickness=0,
            borderwidth=0,
            takefocus=1,
            cursor="hand2",
        )
        self._button_width = width
        self._button_height = height
        self._text = text
        self._command = command
        self._colors = {
            "base": base_color,
            "hover": hover_color,
            "pressed": pressed_color,
            "disabled": disabled_color,
            "text": text_color,
            "disabled_text": disabled_text_color,
        }
        self._enabled = True
        self._hovered = False
        self._pressed = False
        self._focused = False
        self._pulse = pulse
        self._mix = 0.0
        self._phase = 0.0
        self._animation_job: str | None = None

        self._shadow_id = rounded_rectangle(self, 4, 6, width - 4, height - 2, 12, fill="#050A12", outline="")
        self._body_id = rounded_rectangle(self, 3, 2, width - 3, height - 6, 12, fill=base_color, outline=base_color, width=2)
        self._text_id = self.create_text(width / 2, (height - 4) / 2, text=text, fill=text_color, font=CANVAS_BUTTON_FONT)

        self.bind("<Enter>", lambda _event: self._set_hover(True))
        self.bind("<Leave>", lambda _event: self._leave())
        self.bind("<ButtonPress-1>", lambda _event: self._set_pressed(True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda _event: self._set_focus(True))
        self.bind("<FocusOut>", lambda _event: self._set_focus(False))
        self.bind("<KeyPress-space>", lambda _event: self._set_pressed(True))
        self.bind("<KeyRelease-space>", self._keyboard_release)
        self.bind("<KeyRelease-Return>", self._keyboard_release)
        self.bind("<Configure>", self._resize)
        self.bind("<Map>", lambda _event: self._wake_animation())
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._animate()

    def _resize(self, event: tk.Event) -> None:
        if event.width > 20:
            self._button_width = event.width
        if event.height > 20:
            self._button_height = event.height
        self._layout_items()

    def _layout_items(self, y_shift: float = 0.0) -> None:
        """Fit the button immediately; resizing must not depend on hover animation."""
        self.coords(self._shadow_id, *rounded_points(4, 6, self._button_width - 4, self._button_height - 2, 12))
        self.coords(self._body_id, *rounded_points(3, 2 + y_shift, self._button_width - 3, self._button_height - 6 + y_shift, 12))
        self.coords(self._text_id, self._button_width / 2, (self._button_height - 4) / 2 + y_shift)

    def _set_hover(self, value: bool) -> None:
        if self._enabled:
            self._hovered = value
            self._wake_animation()

    def _leave(self) -> None:
        self._hovered = False
        self._pressed = False
        self._wake_animation()

    def _set_pressed(self, value: bool) -> None:
        if self._enabled:
            self._pressed = value
            self._wake_animation()

    def _set_focus(self, value: bool) -> None:
        self._focused = value
        self._wake_animation()

    def _release(self, event: tk.Event) -> None:
        should_invoke = self._enabled and self._pressed and 0 <= event.x <= self._button_width and 0 <= event.y <= self._button_height
        self._pressed = False
        if should_invoke:
            self._invoke()

    def _keyboard_release(self, _event: tk.Event) -> str:
        was_pressed = self._pressed
        self._pressed = False
        if self._enabled and (was_pressed or str(_event.keysym) == "Return"):
            self._invoke()
        return "break"

    def _invoke(self) -> None:
        if callable(self._command):
            self._command()

    def configure(self, cnf: object | None = None, **kwargs: object) -> object:
        state = kwargs.pop("state", None)
        text = kwargs.pop("text", None)
        pulse = kwargs.pop("pulse", None)
        command = kwargs.pop("command", None)
        if state is not None:
            self._enabled = state != "disabled"
            if not self._enabled:
                self._hovered = False
                self._pressed = False
            super().configure(cursor="hand2" if self._enabled else "arrow")
        if text is not None:
            self._text = str(text)
            self.itemconfigure(self._text_id, text=self._text)
        if pulse is not None:
            self._pulse = bool(pulse)
        if command is not None:
            self._command = command
        self._wake_animation()
        if cnf is not None or kwargs:
            return super().configure(cnf, **kwargs)
        return None

    config = configure

    def _wake_animation(self) -> None:
        if self._animation_job is None and self.winfo_exists():
            self._animation_job = self.after(1, self._animate)

    def _animate(self) -> None:
        if not self.winfo_exists():
            return
        self._animation_job = None
        self._phase += 0.11
        target = 1.0 if self._hovered else 0.0
        self._mix += (target - self._mix) * 0.24
        if not self._enabled:
            fill = self._colors["disabled"]
            foreground = self._colors["disabled_text"]
        else:
            fill = blend_color(self._colors["base"], self._colors["hover"], self._mix)
            if self._pressed:
                fill = self._colors["pressed"]
            elif self._pulse and not self._hovered:
                pulse_amount = (math.sin(self._phase) + 1.0) * 0.055
                fill = blend_color(fill, "#FFFFFF", pulse_amount)
            foreground = self._colors["text"]
        outline = "#D8D2FF" if self._focused and self._enabled else fill
        y_shift = 2 if self._pressed else 0
        self._layout_items(y_shift)
        self.itemconfigure(self._body_id, fill=fill, outline=outline)
        self.itemconfigure(self._text_id, fill=foreground)
        still_moving = abs(target - self._mix) > 0.012 or self._pressed
        pulse_visible = self._pulse and self._enabled and bool(self.winfo_ismapped())
        if still_moving or pulse_visible:
            self._animation_job = self.after(33, self._animate)

    def _on_destroy(self, _event: tk.Event) -> None:
        if self._animation_job:
            try:
                self.after_cancel(self._animation_job)
            except tk.TclError:
                pass
            self._animation_job = None


class AnimatedMenuItem(tk.Canvas):
    """A lightweight preset row that slides and glows under the pointer."""

    def __init__(self, parent: tk.Misc, text: str, detail: str, command: object, width: int = 255) -> None:
        super().__init__(parent, width=width, height=38, bg="#101C31", highlightthickness=0, cursor="hand2", takefocus=1)
        self._width = width
        self._command = command
        self._name_text = text
        self._detail_text = detail
        self._name_font = tkfont.Font(root=self, font=CANVAS_MENU_NAME_FONT)
        self._detail_font = tkfont.Font(root=self, font=CANVAS_MENU_DETAIL_FONT)
        self._hovered = False
        self._amount = 0.0
        self._job: str | None = None
        self._bg_id = rounded_rectangle(self, 2, 2, width - 2, 36, 9, fill="#14213A", outline="")
        self._text_id = self.create_text(13, 19, text=text, anchor="w", fill="#EEF0FF", font=self._name_font)
        self._detail_id = self.create_text(width - 13, 19, text=detail, anchor="e", fill="#8290AA", font=self._detail_font)
        self._layout_items()
        self.bind("<Enter>", lambda _event: self._set_hover(True))
        self.bind("<Leave>", lambda _event: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda _event: self._invoke())
        self.bind("<KeyRelease-Return>", lambda _event: self._invoke())
        self.bind("<KeyRelease-space>", lambda _event: self._invoke())
        self.bind("<Configure>", self._resize)
        self.bind("<Destroy>", self._destroy, add="+")

    def _resize(self, event: tk.Event) -> None:
        if event.width > 30:
            self._width = event.width
            self._layout_items()

    def _layout_items(self) -> None:
        """Keep menu rows fitted while the window is actively resizing."""
        self.coords(self._bg_id, *rounded_points(2, 2, self._width - 2, 36, 9))
        name_x = 13 + self._amount * 7
        detail_x = self._width - 13
        available = detail_x - self._detail_font.measure(self._detail_text) - name_x - 8
        self.itemconfigure(self._text_id, text=fit_canvas_text(self._name_text, self._name_font, available))
        self.coords(self._text_id, name_x, 19)
        self.coords(self._detail_id, detail_x, 19)

    def _set_hover(self, hovered: bool) -> None:
        self._hovered = hovered
        if self._job is None:
            self._animate()

    def _animate(self) -> None:
        target = 1.0 if self._hovered else 0.0
        self._amount += (target - self._amount) * 0.28
        fill = blend_color("#14213A", "#28365D", self._amount)
        self._layout_items()
        self.itemconfigure(self._bg_id, fill=fill)
        self.itemconfigure(self._text_id, fill=blend_color("#EEF0FF", "#C8C0FF", self._amount))
        if abs(target - self._amount) > 0.015:
            self._job = self.after(24, self._animate)
        else:
            self._amount = target
            self._job = None

    def _invoke(self) -> str:
        if callable(self._command):
            self._command()
        return "break"

    def _destroy(self, _event: tk.Event) -> None:
        if self._job:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None


class TimeStepper(tk.Frame):
    """Editable numeric field with animated minus/plus controls."""

    def __init__(self, parent: tk.Misc, label: str, variable: tk.StringVar, minimum: int, maximum: int, background: str) -> None:
        super().__init__(parent, bg=background)
        self.variable = variable
        self.minimum = minimum
        self.maximum = maximum
        tk.Label(self, text=label.upper(), bg=background, fg="#99A8C0", font=(SOFT_FONT, 9, "bold")).pack(anchor="w", pady=(0, 5))
        row = tk.Frame(self, bg=background)
        row.pack(fill="x")
        minus = AnimatedButton(row, text="−", command=lambda: self.adjust(-1), width=38, height=40, background=background, base_color="#1D2A45", hover_color="#344567", pressed_color="#121D31", disabled_color="#162035", text_color="#D8D2FF")
        minus.pack(side="left")
        self.minus_button = minus
        self.entry = tk.Entry(row, textvariable=variable, justify="center", bg="#15223A", fg="#F6F2FF", insertbackground="#CFC7FF", relief="flat", font=(SOFT_FONT, 14, "bold"), width=4)
        self.entry.pack(side="left", fill="x", expand=True, ipady=9, padx=5)
        plus = AnimatedButton(row, text="+", command=lambda: self.adjust(1), width=38, height=40, background=background, base_color="#1D2A45", hover_color="#344567", pressed_color="#121D31", disabled_color="#162035", text_color="#D8D2FF")
        plus.pack(side="left")
        self.plus_button = plus
        self.entry.bind("<FocusOut>", lambda _event: self.normalize())
        self.entry.bind("<Return>", lambda _event: self.normalize())

    def value(self) -> int:
        try:
            return max(self.minimum, min(self.maximum, int(self.variable.get())))
        except (TypeError, ValueError, tk.TclError):
            return self.minimum

    def normalize(self) -> int:
        value = self.value()
        self.variable.set(str(value))
        return value

    def adjust(self, delta: int) -> None:
        self.variable.set(str(max(self.minimum, min(self.maximum, self.value() + delta))))


# Full-window main UI layout (window-space coordinates in px).
MAIN_WINDOW_DEFAULT = (900, 740)
MAIN_WINDOW_MIN = (780, 710)
MAIN_BAR_HEIGHT = 64
MAIN_DOCK_HEIGHT = 62
MAIN_SCENE_SIZE = 290
BACKDROP_SMALL_SIZE = (900, 740)
BACKDROP_LARGE_SIZE = (1800, 1480)
BACKDROP_WIDE_SIZE = (1800, 1200)
HEADER_EYEBROW = "SLEEP TIMER  \u2022  WINDOWS"
HEADER_TITLE = "Drift Off"
HEADER_SUBTITLE = "Set a gentle countdown. Your computer powers down when the night is done."


def backdrop_scale_plan(width: int, height: int, allow_wide: bool = True) -> tuple[bool, tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Choose a backdrop variant and rational cover scale with minimal cropping."""
    width = max(1, int(width))
    height = max(1, int(height))
    use_wide = allow_wide and width / height >= 1.32
    source_w, source_h = BACKDROP_WIDE_SIZE if use_wide else BACKDROP_LARGE_SIZE
    required = max(width / source_w, height / source_h)
    candidates: list[tuple[float, int, int, int, int]] = []
    for denominator in range(1, 13):
        numerator = max(1, math.ceil(required * denominator - 1e-9))
        image_w = math.ceil(source_w * numerator / denominator)
        image_h = math.ceil(source_h * numerator / denominator)
        while image_w < width or image_h < height:
            numerator += 1
            image_w = math.ceil(source_w * numerator / denominator)
            image_h = math.ceil(source_h * numerator / denominator)
        candidates.append((numerator / denominator, denominator, numerator, image_w, image_h))
    _, denominator, numerator, image_w, image_h = min(candidates)
    offset = (int(round((width - image_w) / 2.0)), int(round((height - image_h) / 2.0)))
    return use_wide, (numerator, denominator), (image_w, image_h), offset


def backdrop_placement(width: int, height: int, allow_wide: bool = True) -> tuple[bool, tuple[int, int], tuple[int, int]]:
    """Return (wide variant, displayed size, offset) for shared crop geometry."""
    use_wide, _ratio, displayed, offset = backdrop_scale_plan(width, height, allow_wide)
    return use_wide, displayed, offset


def scene_crop_rect(width: int, height: int, scene_rect: tuple[float, float, float, float], allow_wide: bool = True) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) crop in displayed-backdrop pixels for the 290x290 scene, clamped in-image."""
    _use_wide, (image_w, image_h), (backdrop_x, backdrop_y) = backdrop_placement(width, height, allow_wide)
    size = MAIN_SCENE_SIZE
    left = int(round(scene_rect[0])) - backdrop_x
    top = int(round(scene_rect[1])) - backdrop_y
    left = max(0, min(left, image_w - size))
    top = max(0, min(top, image_h - size))
    return left, top, left + size, top + size


def canvas_scroll_fraction(target_top: float, region_top: float, region_bottom: float, viewport_height: float) -> float:
    """Convert a desired canvas top offset to yview_moveto's full-region fraction."""
    region_height = max(0.0, float(region_bottom) - float(region_top))
    if region_height <= 0:
        return 0.0
    max_top = max(float(region_top), float(region_bottom) - max(0.0, float(viewport_height)))
    clamped_top = max(float(region_top), min(max_top, float(target_top)))
    return (clamped_top - float(region_top)) / region_height


def main_layout(width: int, height: int) -> dict[str, object]:
    """Window-space rectangles and header anchors for the full-bleed night bedroom UI."""
    width = max(1, int(width))
    height = max(1, int(height))
    compact = width < 840
    margin = 16.0 if compact else 28.0
    top = 14.0 if compact else 20.0
    subtitle_wrap = max(240.0, min(width - margin * 2.0, 380.0 if compact else 470.0))
    subtitle_lines = 2 if compact else 1
    header_bottom = top + 62.0 + subtitle_lines * 17.0 + 6.0
    bar_h = float(MAIN_BAR_HEIGHT)
    bar = (0.0, height - bar_h, float(width), float(height))
    panel_top = header_bottom + 8.0
    # Cap the left glass panel so large windows don't show a dead band under the controls;
    # the status dock stays anchored just above the bottom control bar.
    panel_height_limit = 560.0 if compact else 520.0
    panel_bottom = min(height - bar_h - 10.0, panel_top + panel_height_limit)
    panel_w = 306.0 if compact else 356.0
    panel = (margin, panel_top, margin + panel_w, panel_bottom)
    dock_h = float(MAIN_DOCK_HEIGHT)
    dock_bottom = height - bar_h - 10.0
    dock_top = dock_bottom - dock_h
    right_left = panel[2] + (12.0 if compact else 18.0)
    right_right = width - margin
    right_width = max(float(MAIN_SCENE_SIZE), right_right - right_left)
    dock_w = min(320.0, right_width)
    dock_x = right_left + (right_width - dock_w) / 2.0
    dock = (dock_x, dock_top, dock_x + dock_w, dock_bottom)
    scene_left = right_left + (right_width - float(MAIN_SCENE_SIZE)) / 2.0
    scene_bottom = dock_top - 6.0
    scene_top = max(header_bottom + 4.0, scene_bottom - float(MAIN_SCENE_SIZE))
    scene_bottom = scene_top + float(MAIN_SCENE_SIZE)
    scene = (scene_left, scene_top, scene_left + float(MAIN_SCENE_SIZE), scene_bottom)
    # Grow the countdown with the window. On the shortest layout the header and
    # robot limit its height; a small overlap lets the robot sit in front of the
    # timer card without covering the progress ring.
    timer_height = min(440.0, height * 0.36, (right_width - 24.0) * MAIN_TIMER_DISPLAY_SIZE[1] / MAIN_TIMER_DISPLAY_SIZE[0])
    timer_height = min(timer_height, scene_top + MAIN_TIMER_ROBOT_OVERLAP - (header_bottom + MAIN_TIMER_DISPLAY_GAP))
    timer_height = max(MAIN_TIMER_DISPLAY_SIZE[1], timer_height)
    timer_width = timer_height * MAIN_TIMER_DISPLAY_SIZE[0] / MAIN_TIMER_DISPLAY_SIZE[1]
    timer_bottom = scene_top + MAIN_TIMER_ROBOT_OVERLAP
    timer_display = (
        scene_left + (float(MAIN_SCENE_SIZE) - timer_width) / 2.0,
        timer_bottom - timer_height,
        scene_left + (float(MAIN_SCENE_SIZE) + timer_width) / 2.0,
        timer_bottom,
    )
    return {
        "compact": compact,
        "margin": margin,
        "header_bottom": header_bottom,
        "eyebrow": (margin, top),
        "title": (margin, top + 14.0),
        "subtitle": (margin, top + 62.0),
        "subtitle_wrap": subtitle_wrap,
        "panel": panel,
        "scene": scene,
        "timer_display": timer_display,
        "dock": dock,
        "bar": bar,
    }


class SleepTimerApp(tk.Tk):
    # Centralized night-mode design tokens shared by ttk and canvas widgets.
    BG = "#070B16"
    SURFACE = "#0D1424"
    CARD = "#0C1328"
    CARD_RAISED = "#172238"
    SKY = "#091326"
    GLASS = "#0C1328"
    GLASS_BORDER = "#33406B"
    BAR = "#0A1022"
    BAR_BORDER = "#2A3558"
    DOCK = "#0B1226"
    DOCK_BORDER = "#33406B"
    TEXT = "#F7F5FF"
    MUTED = "#AAB4C8"
    SUBTLE = "#74819A"
    BORDER = "#263653"
    ACCENT = "#9A87FF"
    ACCENT_LIGHT = "#D3CAFF"
    GREEN = "#72E0B8"
    DANGER = "#FF9BAF"
    SPACE_SM = 8
    SPACE_MD = 16
    SPACE_LG = 24

    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME} — Sleep Timer")
        self.geometry(f"{MAIN_WINDOW_DEFAULT[0]}x{MAIN_WINDOW_DEFAULT[1]}")
        # The compact breakpoint is reachable at ordinary desktop sizes; the cap
        # keeps the window inside the 1800x1480 backdrop art so it always covers.
        self.minsize(*MAIN_WINDOW_MIN)
        self.maxsize(*BACKDROP_LARGE_SIZE)
        self.configure(bg=self.BG)
        try:
            self.iconbitmap(default=str(resource_path("assets/drift-off-v2.ico")))
        except tk.TclError:
            pass
        try:
            self._icon_image = tk.PhotoImage(file=str(resource_path("assets/drift-off-icon.png")))
            self.iconphoto(True, self._icon_image)
        except tk.TclError:
            self._icon_image = None
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.preset_path = app_data_dir() / "presets.json"
        self.sound_path = app_data_dir() / "soothing_warning_v2.wav"
        self.custom_presets = load_custom_presets(self.preset_path)
        self.session_presets: dict[str, int] = {}
        self.state = TimerState()
        self.tick_job: str | None = None
        self.sound_enabled = tk.BooleanVar(value=True)
        self.interaction_sounds = tk.BooleanVar(value=True)
        self.reduced_motion = tk.BooleanVar(value=False)
        self.bot_tickle_sound_until = 0.0
        self.selected_preset = tk.StringVar(value="1 hour")
        self.status_text = tk.StringVar(value="Choose a duration, then start your sleep timer.")
        self.detail_text = tk.StringVar(value="Your PC will stay awake while the timer is running.")
        self.time_text = tk.StringVar(value="01:00:00")
        self._testing_sound = False
        self.preview_job: str | None = None
        self.animation_job: str | None = None
        self.animation_started = time.monotonic()
        self.remaining_fraction = 1.0
        self.selector_hover = 0.0
        self.selector_hovered = False
        self.selector_job: str | None = None
        self.preset_menu_open = False
        self.custom_panel_visible = False
        self.preset_selector_enabled = True
        self.panel_job: str | None = None
        self.resize_job: str | None = None
        self.resize_dirty = False
        self.card_padding = 24
        self.custom_name = tk.StringVar(value="My cozy timer")
        self.custom_hours = tk.StringVar(value="0")
        self.custom_minutes = tk.StringVar(value="30")
        self.custom_should_save = tk.BooleanVar(value=True)
        self.custom_error = tk.StringVar(value="")
        self.cursor_canvas_x = 145.0
        self.cursor_canvas_y = 145.0
        self.main_gaze_x = 0.0
        self.main_gaze_y = 0.0
        self.companion_gaze_x = 0.0
        self.companion_gaze_y = 0.0
        self.bot_reaction = -1
        self.bot_reaction_started = -100.0
        self.bot_reaction_duration = 2.15
        self.active_bot_status = BOT_REACTIONS[0][0]
        self.active_bot_bubble = BOT_REACTIONS[0][1]
        self.bot_tickle_until = -100.0
        self.bot_tickle_intensity = 0.0
        self.bot_tickle_copy = TICKLE_LAUGHS[0][0]
        self.main_tickle_pointer: tuple[int, int] | None = None
        self.companion_tickle_pointer: tuple[int, int] | None = None
        self.main_tickle_distance = 0.0
        self.companion_tickle_distance = 0.0
        self.main_tickle_time = 0.0
        self.companion_tickle_time = 0.0
        self.main_tickle_started = 0.0
        self.companion_tickle_started = 0.0
        self.main_tickle_vector: tuple[float, float] | None = None
        self.companion_tickle_vector: tuple[float, float] | None = None
        self.main_tickle_reversals = 0
        self.companion_tickle_reversals = 0
        self.companion_visual_progress = 0.0
        self.companion_dragged = False
        self.companion_click_job: str | None = None
        self.companion_active = False
        self.companion_window: tk.Toplevel | None = None
        self.companion_canvas: tk.Canvas | None = None
        self.companion_drag_origin: tuple[int, int, int, int] | None = None
        self.hero_image: tk.PhotoImage | None = None
        self.rig_images: dict[str, dict[str, object]] = {"main": {}, "companion": {}}
        self.robot_surfaces: dict[str, RobotSurface] = {}
        self.sheep_source_image: tk.PhotoImage | None = None
        self.companion_sheep_image: tk.PhotoImage | None = None

        self._configure_styles()
        self._load_character_art()
        self._build_ui()
        self._bind_left_scroll_events(self.left_content)
        self._bind_custom_scroll_events(self.custom_content)
        self._build_companion()
        self._refresh_preset_list()
        self._update_preview()
        self._animate_scene()
        self.bind("<Escape>", self._handle_escape)
        self.bind("<Unmap>", self._handle_root_unmap, add="+")
        self.bind("<Configure>", self._schedule_responsive_layout, add="+")
        self.bind_all("<Motion>", self._track_cursor, add="+")

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Root.TFrame", background=self.BG)
        style.configure("Card.TFrame", background=self.CARD)
        style.configure("Eyebrow.TLabel", background=self.BG, foreground=self.ACCENT_LIGHT, font=(SOFT_FONT, 9, "bold"))
        style.configure("Title.TLabel", background=self.BG, foreground=self.TEXT, font=(DISPLAY_FONT, 28, "bold"))
        style.configure("Subtitle.TLabel", background=self.BG, foreground=self.MUTED, font=(SOFT_FONT, 11))
        style.configure("CardTitle.TLabel", background=self.CARD, foreground=self.TEXT, font=(DISPLAY_FONT, 13, "bold"))
        style.configure("DialogTitle.TLabel", background=self.CARD, foreground=self.TEXT, font=(DISPLAY_FONT, 18, "bold"))
        style.configure("Field.TLabel", background=self.CARD, foreground="#D6DCEC", font=(SOFT_FONT, 10, "bold"))
        style.configure("Muted.TLabel", background=self.CARD, foreground=self.MUTED, font=(SOFT_FONT, 10))
        style.configure("Status.TLabel", background=self.DOCK, foreground=self.TEXT, font=(SOFT_FONT, 11, "bold"))
        style.configure("Detail.TLabel", background=self.DOCK, foreground=self.MUTED, font=(SOFT_FONT, 10))
        style.configure("TCheckbutton", background=self.CARD, foreground="#E4E8F3", font=(SOFT_FONT, 10), padding=(0, 3))
        style.map("TCheckbutton", background=[("active", self.CARD)], indicatorcolor=[("selected", self.ACCENT)])
        style.configure("Safety.TLabel", background="#1A2038", foreground="#FFD3DC", font=(SOFT_FONT, 10), padding=(10, 8))
        style.configure("Custom.TEntry", fieldbackground="#15223A", foreground=self.TEXT, bordercolor="#354767", insertcolor="#D8D2FF", padding=8, font=(SOFT_FONT, 11))
        style.configure("Night.Vertical.TScrollbar", background="#344461", troughcolor="#101A30", bordercolor="#101A30", arrowcolor="#D3DDF1", lightcolor="#344461", darkcolor="#344461", relief="flat", arrowsize=11, width=12)
        style.map("Night.Vertical.TScrollbar", background=[("active", "#53698D")], arrowcolor=[("active", "#FFFFFF")])

    def _load_character_art(self) -> None:
        """Load the blank-face v3 photo rig; vector art remains the complete fallback."""
        for variant in ("main", "companion"):
            try:
                base = {
                    part: tk.PhotoImage(file=str(resource_path(f"assets/robot-rig-{part}-{variant}.png")))
                    for part in RIG_PARTS
                }
                base["star"] = tk.PhotoImage(file=str(resource_path(f"assets/robot-prop-star-{variant}.png")))
                heads = [
                    tk.PhotoImage(file=str(resource_path(f"assets/robot-rig-head-{index}-{variant}.png")))
                    for index in range(len(HEAD_TILTS))
                ]
                antennas = [
                    tk.PhotoImage(file=str(resource_path(f"assets/robot-rig-antenna-{index}-{variant}.png")))
                    for index in range(len(ANTENNA_TILTS))
                ]
                arms = {
                    "arm-left": tk.PhotoImage(file=str(resource_path(f"assets/robot-rig-arm-left-{variant}.png"))),
                    "arm-right": tk.PhotoImage(file=str(resource_path(f"assets/robot-rig-arm-right-{variant}.png"))),
                    **{
                        pose: tk.PhotoImage(file=str(resource_path(f"assets/robot-pose-{pose}-{variant}.png")))
                        for pose in RIG_POSES
                    },
                }
            except (tk.TclError, OSError):
                base, heads, antennas, arms = {}, [], [], []
            self.rig_images[variant] = {"base": base, "head": heads, "antenna": antennas, "arms": arms}
        try:
            self.sheep_source_image = tk.PhotoImage(file=str(resource_path("assets/dream-sheep.png")))
            self.companion_sheep_image = self.sheep_source_image.subsample(48, 48)
        except (tk.TclError, OSError):
            self.sheep_source_image = None
            self.companion_sheep_image = None

    def _build_ui(self) -> None:
        """Full-window night bedroom backdrop with the header, panels, scene, and controls layered on top."""
        # 1. Full-bleed backdrop canvas (bottom layer).
        self.backdrop_canvas = tk.Canvas(self, bg=self.BG, highlightthickness=0, borderwidth=0, takefocus=0)
        self.backdrop_canvas.pack(fill="both", expand=True)
        self.backdrop_full: tk.PhotoImage | None = None
        self.backdrop_wide_full: tk.PhotoImage | None = None
        self.backdrop_image: tk.PhotoImage | None = None
        self.backdrop_image_key: tuple[bool, int, int] | None = None
        self.backdrop_item: int | None = None
        self.backdrop_x = 0
        self.backdrop_y = 0
        self.hero_fallback: tk.PhotoImage | None = None
        self.hero_item: int | None = None
        self.hero_source: tuple[object, ...] = ("none",)
        self._load_backdrop()
        self._create_header()

        # 2. Left glass panel: a real padded frame (so the preset menu and custom
        # panel keep their existing place() geometry) inside a 1 px border wrapper.
        self.left_panel = tk.Frame(self, bg=self.GLASS_BORDER, highlightthickness=0)
        self.left_card = tk.Frame(self.left_panel, bg=self.CARD, highlightthickness=0)
        self.left_card.pack(fill="both", expand=True, padx=1, pady=1)
        self.left_scroll_canvas = tk.Canvas(self.left_card, bg=self.CARD, highlightthickness=0, borderwidth=0, yscrollincrement=1)
        self.left_scrollbar = ttk.Scrollbar(self.left_card, orient="vertical", command=self.left_scroll_canvas.yview, style="Night.Vertical.TScrollbar")
        self.left_scroll_canvas.configure(yscrollcommand=self.left_scrollbar.set)
        self.left_scroll_canvas.pack(side="left", fill="both", expand=True)
        self.left_content = tk.Frame(self.left_scroll_canvas, bg=self.CARD, padx=24, pady=24)
        self.left_scroll_window = self.left_scroll_canvas.create_window((0, 0), window=self.left_content, anchor="nw")
        self.left_scroll_sync_job: str | None = None
        self.left_scroll_canvas.bind("<Configure>", self._resize_left_content)
        self.left_content.bind("<Configure>", self._schedule_left_scroll_sync, add="+")
        left = self.left_content
        left.bind("<Configure>", self._schedule_responsive_layout, add="+")
        ttk.Label(left, text="PLAN YOUR NIGHT", style="Field.TLabel").pack(anchor="w")
        self.question_label = tk.Label(left, text="When should your PC turn off?", bg=self.CARD, fg=self.TEXT, font=(DISPLAY_FONT, 16, "bold"), justify="left", anchor="w")
        self.question_label.pack(fill="x", anchor="w", pady=(3, 2))
        self.preset_help_label = tk.Label(left, text="Choose a preset or make your own.", bg=self.CARD, fg=self.MUTED, font=(SOFT_FONT, 10), justify="left", anchor="w")
        self.preset_help_label.pack(fill="x", anchor="w", pady=(0, 8))
        self.preset_selector = tk.Canvas(left, height=52, bg=self.CARD, highlightthickness=0, takefocus=1, cursor="hand2")
        self.preset_selector.pack(fill="x", pady=(8, 12))
        self.selector_bg = rounded_rectangle(self.preset_selector, 2, 2, 280, 50, 12, fill="#17243D", outline="#3A4A72", width=1)
        self.selector_font = tkfont.Font(root=self.preset_selector, font=CANVAS_SELECTOR_NAME_FONT)
        self.selector_text = self.preset_selector.create_text(16, 20, text="1 hour", anchor="w", fill=self.TEXT, font=self.selector_font)
        self.selector_detail = self.preset_selector.create_text(16, 37, text="60 minutes", anchor="w", fill="#8E9DB6", font=CANVAS_SELECTOR_DETAIL_FONT)
        self.selector_arrow = self.preset_selector.create_text(260, 26, text="⌄", fill=self.ACCENT_LIGHT, font=CANVAS_SELECTOR_ARROW_FONT)
        self.preset_selector.bind("<Configure>", self._resize_selector)
        self.preset_selector.bind("<Enter>", lambda _event: self._set_selector_hover(True))
        self.preset_selector.bind("<Leave>", lambda _event: self._set_selector_hover(False))
        self.preset_selector.bind("<ButtonRelease-1>", lambda _event: self.toggle_preset_menu())
        self.preset_selector.bind("<KeyRelease-Return>", lambda _event: self.toggle_preset_menu())
        self.preset_selector.bind("<KeyRelease-space>", lambda _event: self.toggle_preset_menu())

        preset_actions = tk.Frame(left, bg=self.CARD)
        preset_actions.pack(fill="x")
        self.custom_button = AnimatedButton(preset_actions, text="+ Make your own", command=self.show_custom_panel, width=135, height=42, background=self.CARD, base_color="#22304A", hover_color="#35486B", pressed_color="#18243A", disabled_color="#172237", text_color="#E5E8F7")
        self.custom_button.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.remove_button = AnimatedButton(preset_actions, text="Remove", command=self.remove_selected_preset, width=105, height=42, background=self.CARD, base_color="#22304A", hover_color="#45314D", pressed_color="#241B2A", disabled_color="#172237", text_color="#E5E8F7")
        self.remove_button.pack(side="left", fill="x", expand=True, padx=(5, 0))

        tk.Frame(left, bg="#2B3656", height=1).pack(fill="x", pady=12)
        ttk.Label(left, text="COMFORT SETTINGS", style="Field.TLabel").pack(anchor="w")
        ttk.Checkbutton(left, text="Play a soft rising night pulse", variable=self.sound_enabled).pack(anchor="w", pady=(7, 5))
        ttk.Checkbutton(left, text="Reduce ambient animation", variable=self.reduced_motion, command=self._on_motion_preference_changed).pack(anchor="w", pady=(0, 5))
        ttk.Checkbutton(left, text="Play gentle robot sounds", variable=self.interaction_sounds).pack(anchor="w", pady=(0, 5))
        self.preview_button = AnimatedButton(left, text="Preview soothing sound", command=self.preview_sound, width=250, height=42, background=self.CARD, base_color="#1D2D49", hover_color="#304667", pressed_color="#142039", disabled_color="#172237", text_color="#DDE5F5")
        self.preview_button.pack(fill="x", pady=(5, 0))

        note = ttk.Label(
            left,
            text="Save work first. At zero, Windows closes apps; unsaved changes may be lost.",
            style="Safety.TLabel",
            wraplength=270,
            justify="left",
        )
        note.pack(side="bottom", fill="x", pady=(12, 0))
        self.note_label = note

        self.preset_menu = tk.Frame(self.left_card, bg="#101C31", highlightbackground="#3A4A6B", highlightthickness=1)
        self._build_custom_panel()

        # 3. Robot scene over the backdrop: its hero image is a live 290x290 crop of
        # the backdrop beneath the scene, so the robot blends into the room.
        self.canvas = tk.Canvas(self, width=MAIN_SCENE_SIZE, height=MAIN_SCENE_SIZE, bg=self.SKY, highlightthickness=0, borderwidth=0, cursor="arrow", takefocus=1)
        self._load_hero_art()
        self._create_night_sky()
        self._create_sleep_bot()

        # The timer is a separate group on the bedroom canvas. Keeping its ring
        # directly over the sky avoids an opaque rectangle cutting through the
        # art; the robot is a distinct widget that can overlap in front of it.
        self.timer_canvas = self.backdrop_canvas
        self.timer_display_scale = 1.0
        self.timer_display_origin = (0.0, 0.0)
        self.timer_canvas.create_oval(42, 15, 138, 111, outline="#556787", width=6, tags=("timer_display", "timer_ring_background"))
        self.progress_arc = self.timer_canvas.create_arc(42, 15, 138, 111, start=90, extent=0, style="arc", outline=self.ACCENT, width=6, tags=("timer_display",))
        self.progress_dot = self.timer_canvas.create_oval(86, 11, 94, 19, fill=self.ACCENT_LIGHT, outline="", state="hidden", tags=("timer_display",))
        self.timer_canvas.create_text(90, MAIN_TIMER_LABEL_Y, text="TIME LEFT", fill="#0A1022", font=MAIN_TIMER_LABEL_FONT, tags=("timer_display", "time_label_shadow"))
        self.timer_canvas.create_text(90, MAIN_TIMER_LABEL_Y - 1, text="TIME LEFT", fill="#DCE4F8", font=MAIN_TIMER_LABEL_FONT, tags=("timer_display", "time_label"))
        self.timer_glow_ids = [
            self.timer_canvas.create_text(90 + dx, MAIN_TIMER_TEXT_Y + dy, text=self.time_text.get(), fill="#26324F", font=MAIN_TIMER_TEXT_FONT, tags=("timer_display",))
            for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2))
        ]
        self.timer_text_id = self.timer_canvas.create_text(90, MAIN_TIMER_TEXT_Y, text=self.time_text.get(), fill=self.TEXT, font=MAIN_TIMER_TEXT_FONT, tags=("timer_display",))
        self.timer_canvas.create_text(90, MAIN_TIMER_DETAIL_Y, text="until shutdown", fill="#E2E8F8", font=MAIN_TIMER_DETAIL_FONT, tags=("timer_display", "shutdown_label"))
        for timer_item in (*self.timer_glow_ids, self.timer_text_id):
            self.timer_canvas.tag_raise(timer_item)
        self.timer_canvas.tag_raise("time_label")
        self.timer_canvas.tag_raise("shutdown_label")
        self.canvas.tag_bind("sleep_bot", "<Enter>", lambda _event: self.canvas.configure(cursor="hand2"))
        self.canvas.tag_bind("sleep_bot", "<Leave>", self._leave_main_bot)
        self.canvas.tag_bind("sleep_bot", "<Motion>", self._tickle_main_bot)
        self.canvas.tag_bind("sleep_bot", "<ButtonRelease-1>", self._react_to_bot_click)

        # 4. Status dock under the scene: a compact glass pill, readable over the art.
        self.status_dock = tk.Frame(self, bg=self.DOCK, highlightbackground=self.DOCK_BORDER, highlightthickness=1)
        self.status_label = tk.Label(self.status_dock, textvariable=self.status_text, bg=self.DOCK, fg=self.TEXT, font=(SOFT_FONT, -13, "bold"), anchor="center", justify="center", wraplength=296)
        self.status_label.pack(fill="x", padx=10, pady=(6, 0))
        self.detail_label = tk.Label(self.status_dock, textvariable=self.detail_text, bg=self.DOCK, fg="#AAB4C8", font=(SOFT_FONT, -12), anchor="center", justify="center", wraplength=296)
        self.detail_label.pack(fill="x", padx=10, pady=(1, 6))

        # 5. Bottom glass control bar with the three existing buttons.
        self.control_bar = tk.Frame(self, bg=self.BAR, highlightthickness=0)
        tk.Frame(self.control_bar, bg=self.BAR_BORDER, height=1).pack(side="top", fill="x")
        controls = tk.Frame(self.control_bar, bg=self.BAR)
        controls.pack(fill="both", expand=True, padx=(24, 24), pady=(9, 9))
        self.control_row = controls
        self.start_button = AnimatedButton(
            controls,
            text="Start sleep timer  ✦",
            command=self.start_timer,
            width=200,
            height=44,
            background=self.BAR,
            base_color=self.ACCENT,
            hover_color="#A397FF",
            pressed_color="#6F5FE0",
            disabled_color="#30394C",
            text_color="#FFFFFF",
            pulse=True,
        )
        self.start_button.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.cancel_button = AnimatedButton(
            controls,
            text="Cancel timer",
            command=self.cancel_timer,
            width=200,
            height=44,
            background=self.BAR,
            base_color="#372337",
            hover_color="#58304F",
            pressed_color="#2A1A2A",
            disabled_color="#1A2334",
            text_color="#FFB4C1",
        )
        self.cancel_button.configure(state="disabled")
        self.cancel_button.pack(side="left", fill="x", expand=True, padx=(5, 5))

        self.companion_button = AnimatedButton(
            controls,
            text="Send robot to corner",
            command=self.enter_companion_mode,
            width=220,
            height=44,
            background=self.BAR,
            base_color="#18253B",
            hover_color="#2A3A59",
            pressed_color="#111B2D",
            disabled_color="#111A2A",
            text_color="#CFC8FF",
        )
        self.companion_button.configure(state="disabled")
        self.companion_button.pack(side="left", fill="x", expand=True, padx=(5, 0))

        self._apply_responsive_layout()

    def _build_companion(self) -> None:
        """Build the transparent desktop companion once and keep it hidden until needed."""
        key = "#010203"
        window = tk.Toplevel(self)
        window.withdraw()
        window.overrideredirect(True)
        window.configure(bg=key)
        window.attributes("-topmost", True)
        try:
            window.attributes("-transparentcolor", key)
        except tk.TclError:
            # The app targets Windows, where transparentcolor is available. Keeping
            # the chroma background is a usable fallback on other Tk builds.
            pass
        try:
            window.attributes("-toolwindow", True)
        except tk.TclError:
            pass

        canvas = tk.Canvas(window, width=COMPANION_WIDTH, height=COMPANION_HEIGHT, bg=key, highlightthickness=0, borderwidth=0, cursor="hand2")
        canvas.pack()
        self.companion_window = window
        self.companion_canvas = canvas

        # Crisp opaque surfaces produce a cleaner silhouette than stippling when
        # Windows applies the chroma-key transparency around the widget.
        self.companion_dream = rounded_rectangle(canvas, 12, 8, 328, 96, 28, fill="#111A2E", outline="#8172E8", width=2)
        # The status card becomes a thought cloud leading to the centered robot,
        # matching the user's sketch without overlapping the character scene.
        canvas.create_oval(150, 89, 166, 105, fill="#17233D", outline="#8172E8")
        canvas.create_oval(162, 105, 173, 116, fill="#17233D", outline="#8172E8")
        canvas.create_oval(29, 18, 35, 24, fill=self.GREEN, outline="")
        canvas.create_text(42, 21, text="LIVE", anchor="w", fill="#AAB8D2", font=(SOFT_FONT, -11, "bold"))
        canvas.create_text(170, 20, text="SHUTDOWN IN", fill="#C6CFE1", font=(SOFT_FONT, -11, "bold"))
        self.companion_time_glows = [
            canvas.create_text(170 + dx, 43 + dy, text=self.time_text.get(), fill="#3B4777", font=(DISPLAY_FONT, -28, "bold"))
            for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2))
        ]
        self.companion_time_shadow = canvas.create_text(172, 45, text=self.time_text.get(), fill="#080D19", font=(DISPLAY_FONT, -28, "bold"))
        self.companion_time_id = canvas.create_text(170, 43, text=self.time_text.get(), fill=self.TEXT, font=(DISPLAY_FONT, -28, "bold"))
        self.companion_fence = (
            canvas.create_line(178, 61, 178, 86, fill="#D5B684", width=3, capstyle="round"),
            canvas.create_line(190, 61, 190, 86, fill="#D5B684", width=3, capstyle="round"),
            canvas.create_line(174, 67, 194, 67, fill="#F0D09C", width=3, capstyle="round"),
            canvas.create_line(174, 79, 194, 79, fill="#F0D09C", width=3, capstyle="round"),
        )
        self.companion_open_bg = rounded_rectangle(canvas, 279, 13, 324, 35, 10, fill="#241F47", outline="#7467C8", width=1, tags=("companion_open",))
        self.companion_open_icon = canvas.create_text(301, 24, text="Open", fill="#EEE9FF", font=(SOFT_FONT, -12, "bold"), tags=("companion_open",))
        self.companion_sheep: list[tuple[int, ...]] = []
        self.companion_sheep_active: list[bool | None] = []
        self.companion_sheep_sprites: list[int] = []
        for _index in range(COMPANION_SHEEP_COUNT):
            body = canvas.create_oval(0, 0, 1, 1, fill="#F4F1FF", outline="#B9B2E7", width=1)
            wool_left = canvas.create_oval(0, 0, 1, 1, fill="#FFFFFF", outline="")
            wool_top = canvas.create_oval(0, 0, 1, 1, fill="#FFFFFF", outline="")
            wool_right = canvas.create_oval(0, 0, 1, 1, fill="#FFFFFF", outline="")
            head = canvas.create_oval(0, 0, 1, 1, fill="#756F91", outline="#A9A2C7")
            ear = canvas.create_line(0, 0, 1, 1, fill="#756F91", width=2, capstyle="round")
            front_leg = canvas.create_line(0, 0, 1, 1, fill="#8D86AA", width=2, capstyle="round")
            back_leg = canvas.create_line(0, 0, 1, 1, fill="#8D86AA", width=2, capstyle="round")
            self.companion_sheep.append((body, wool_left, wool_top, wool_right, head, ear, front_leg, back_leg))
            self.companion_sheep_active.append(None)
            if self.companion_sheep_image is not None:
                for item in self.companion_sheep[-1]:
                    canvas.itemconfigure(item, state="hidden")
                self.companion_sheep_sprites.append(canvas.create_image(0, 0, image=self.companion_sheep_image, state="hidden"))
        for fence_part in self.companion_fence:
            canvas.tag_raise(fence_part)
        self.companion_hint_bg = rounded_rectangle(canvas, 71, 70, 269, 91, 9, fill="#1B2945", outline="#6579A3", width=1, state="hidden")
        self.companion_hint_text = canvas.create_text(170, 80, text="", fill="#E0E5F2", font=(SOFT_FONT, -12, "bold"), state="hidden")

        # The desktop remains genuinely transparent around the robot. A sparse
        # star field supplies the night motif without rebuilding a dark oval.
        self.companion_stars = tuple(
            canvas.create_text(
                x, y, text="✦", fill="#8F85E8" if index % 2 else "#BDF5FF",
                font=(SOFT_FONT, -round(size * 4 / 3), "bold"),
            )
            for index, (x, y, size) in enumerate(COMPANION_STAR_POINTS)
        )
        self._create_robot_surface("companion", canvas)

        menu = tk.Menu(window, tearoff=0, bg="#111A2E", fg=self.TEXT, activebackground="#312957", activeforeground=self.TEXT, font=(SOFT_FONT, 10), relief="flat", borderwidth=1)
        menu.add_command(label="Open Drift Off", command=self.exit_companion_mode)
        menu.add_separator()
        menu.add_command(label="Cancel shutdown timer", command=self._cancel_from_companion)
        self.companion_menu = menu
        canvas.bind("<Double-Button-1>", self._handle_companion_double_click)
        canvas.bind("<ButtonPress-1>", self._start_companion_drag)
        canvas.bind("<B1-Motion>", self._drag_companion)
        canvas.bind("<ButtonRelease-1>", self._release_companion_drag)
        canvas.bind("<Motion>", self._tickle_companion_bot)
        canvas.bind("<Leave>", self._leave_companion_bot)
        canvas.bind("<ButtonRelease-3>", self._show_companion_menu)
        canvas.tag_bind("companion_open", "<ButtonRelease-1>", self._open_companion_from_icon)
        canvas.tag_bind("companion_open", "<Enter>", lambda _event: canvas.configure(cursor="hand2"))
        window.bind("<Escape>", lambda _event: self.exit_companion_mode())

    def _handle_root_unmap(self, _event: tk.Event) -> None:
        if self.state.running and not self.companion_active:
            self.after_idle(self._enter_companion_if_iconic)

    def _enter_companion_if_iconic(self) -> None:
        try:
            if self.wm_state() == "iconic" and self.state.running:
                self.enter_companion_mode()
        except tk.TclError:
            pass

    def enter_companion_mode(self) -> None:
        if not self.state.running or self.companion_window is None:
            return
        self.companion_active = True
        self.companion_visual_progress = max(0.0, min(1.0, 1.0 - self.remaining_fraction))
        self._set_companion_hint("ROBOT · react   OPEN · double-click", emphasized=False)
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        work_left, work_top, work_width, work_height = primary_work_area(screen_width, screen_height)
        self.companion_window.geometry(
            bounded_corner_geometry(work_left, work_top, work_width, work_height, COMPANION_WIDTH, COMPANION_HEIGHT)
        )
        self.companion_window.deiconify()
        self.companion_window.lift()
        self.withdraw()

    def exit_companion_mode(self) -> None:
        if self.companion_window is not None:
            self.companion_window.withdraw()
        self.companion_active = False
        self.deiconify()
        self.lift()
        self.focus_force()

    def _start_companion_drag(self, event: tk.Event) -> None:
        if self.companion_window is None:
            return
        self.companion_drag_origin = (event.x_root, event.y_root, self.companion_window.winfo_x(), self.companion_window.winfo_y())
        self.companion_dragged = False
        self._set_companion_hint("OPEN · click once more   DRAG · move", emphasized=True)

    def _drag_companion(self, event: tk.Event) -> None:
        if self.companion_window is None or self.companion_drag_origin is None:
            return
        start_x, start_y, window_x, window_y = self.companion_drag_origin
        if abs(event.x_root - start_x) + abs(event.y_root - start_y) > 5:
            if not self.companion_dragged and self.companion_click_job:
                self.after_cancel(self.companion_click_job)
                self.companion_click_job = None
            self.companion_dragged = True
        x = window_x + event.x_root - start_x
        y = window_y + event.y_root - start_y
        if os.name == "nt":
            try:
                metrics = ctypes.windll.user32.GetSystemMetrics
                screen_left, screen_top = metrics(76), metrics(77)
                screen_width, screen_height = metrics(78), metrics(79)
            except (AttributeError, OSError):
                screen_left, screen_top = self.winfo_vrootx(), self.winfo_vrooty()
                screen_width, screen_height = self.winfo_vrootwidth(), self.winfo_vrootheight()
        else:
            screen_left, screen_top = self.winfo_vrootx(), self.winfo_vrooty()
            screen_width, screen_height = self.winfo_vrootwidth(), self.winfo_vrootheight()
        x, y = clamp_visible_position(x, y, screen_left, screen_top, screen_width, screen_height, COMPANION_WIDTH, COMPANION_HEIGHT)
        self.companion_window.geometry(f"+{x}+{y}")

    def _release_companion_drag(self, event: tk.Event | None) -> None:
        if self.companion_drag_origin is None:
            return
        hit_robot = event is None or companion_robot_hit(float(event.x), float(event.y))
        if not self.companion_dragged and hit_robot:
            delay = 350
            if os.name == "nt":
                try:
                    delay = int(ctypes.windll.user32.GetDoubleClickTime()) + 20
                except (AttributeError, OSError, ValueError):
                    pass
            if self.companion_click_job:
                self.after_cancel(self.companion_click_job)
            self.companion_click_job = self.after(delay, self._commit_companion_click)
        else:
            self._set_companion_hint("ROBOT · react   OPEN · double-click", emphasized=False)
        self.companion_drag_origin = None

    def _commit_companion_click(self) -> None:
        self.companion_click_job = None
        if self.companion_active:
            self._trigger_bot_reaction()
            self._set_companion_hint("ROBOT · react   OPEN · double-click", emphasized=False)

    def _handle_companion_double_click(self, _event: tk.Event) -> str:
        if self.companion_click_job:
            self.after_cancel(self.companion_click_job)
            self.companion_click_job = None
        self.companion_drag_origin = None
        self._set_companion_hint("Opening Drift Off…", emphasized=True)
        if self.companion_window is not None:
            self.companion_window.update_idletasks()
        self.exit_companion_mode()
        return "break"

    def _open_companion_from_icon(self, _event: tk.Event) -> str:
        """Open immediately from the visible icon without scheduling a reaction."""
        if self.companion_click_job:
            self.after_cancel(self.companion_click_job)
            self.companion_click_job = None
        self.companion_drag_origin = None
        self.exit_companion_mode()
        return "break"

    def _set_companion_hint(self, text: str, *, emphasized: bool) -> None:
        if self.companion_canvas is None:
            return
        # The open icon and right-click control pill are now the persistent
        # affordances; the former instruction banner intentionally stays hidden.
        self.companion_canvas.itemconfigure(self.companion_hint_text, state="hidden")
        self.companion_canvas.itemconfigure(self.companion_hint_bg, state="hidden")

    def _tickle_main_bot(self, event: tk.Event) -> None:
        point = (int(event.x), int(event.y))
        self._record_tickle_motion("main", point, time.monotonic())

    def _leave_main_bot(self, _event: tk.Event) -> None:
        self.main_tickle_pointer = None
        self.main_tickle_distance = 0.0
        self.main_tickle_vector = None
        self.main_tickle_reversals = 0
        self.canvas.configure(cursor="arrow")

    def _tickle_companion_bot(self, event: tk.Event) -> None:
        if self.companion_drag_origin is not None:
            return
        point = (int(event.x), int(event.y))
        over_robot = companion_robot_hit(*point)
        if over_robot:
            self._record_tickle_motion("companion", point, time.monotonic())
        else:
            self.companion_tickle_pointer = None
            self.companion_tickle_distance = 0.0
            self.companion_tickle_vector = None
            self.companion_tickle_reversals = 0

    def _leave_companion_bot(self, _event: tk.Event) -> None:
        self.companion_tickle_pointer = None
        self.companion_tickle_distance = 0.0
        self.companion_tickle_vector = None
        self.companion_tickle_reversals = 0

    def _record_tickle_motion(self, prefix: str, point: tuple[int, int], now: float) -> None:
        """Require deliberate direction changes, then scale laughter by wiggle speed."""
        pointer_name = f"{prefix}_tickle_pointer"
        previous = getattr(self, pointer_name)
        last_time_name = f"{prefix}_tickle_time"
        started_name = f"{prefix}_tickle_started"
        distance_name = f"{prefix}_tickle_distance"
        vector_name = f"{prefix}_tickle_vector"
        reversals_name = f"{prefix}_tickle_reversals"
        last_time = getattr(self, last_time_name, 0.0)

        if previous is None or now - last_time > 0.30:
            setattr(self, pointer_name, point)
            setattr(self, last_time_name, now)
            setattr(self, started_name, now)
            setattr(self, distance_name, 0.0)
            setattr(self, vector_name, None)
            setattr(self, reversals_name, 0)
            return

        dx = float(point[0] - previous[0])
        dy = float(point[1] - previous[1])
        segment = math.hypot(dx, dy)
        previous_vector = getattr(self, vector_name, None)
        reversals = getattr(self, reversals_name, 0)
        if segment >= 1.5 and previous_vector is not None:
            previous_length = max(0.001, math.hypot(*previous_vector))
            direction_dot = (dx * previous_vector[0] + dy * previous_vector[1]) / (segment * previous_length)
            if direction_dot < -0.25:
                reversals += 1

        total_distance = getattr(self, distance_name, 0.0) + segment
        started = getattr(self, started_name, now)
        if total_distance >= 32.0 and reversals >= 2:
            gesture_duration = max(0.04, now - started)
            self._start_bot_tickle(total_distance / gesture_duration)
            total_distance = 0.0
            reversals = 0
            started = now

        setattr(self, pointer_name, point)
        setattr(self, last_time_name, now)
        setattr(self, started_name, started)
        setattr(self, distance_name, total_distance)
        setattr(self, vector_name, (dx, dy) if segment >= 1.5 else previous_vector)
        setattr(self, reversals_name, reversals)

    def _start_bot_tickle(self, pointer_speed: float = 120.0) -> None:
        now = time.monotonic()
        elapsed = now - self.animation_started
        intensity = max(0.0, min(1.0, (pointer_speed - 70.0) / 480.0))
        self.bot_tickle_intensity = max(self.bot_tickle_intensity * 0.65, intensity)
        self.bot_tickle_until = max(self.bot_tickle_until, elapsed + 0.62 + intensity * 0.48)
        tier = 0 if intensity < 0.34 else 1 if intensity < 0.72 else 2
        choices = [line for line in TICKLE_LAUGHS[tier] if line != self.bot_tickle_copy]
        self.bot_tickle_copy = random.choice(choices or list(TICKLE_LAUGHS[tier]))
        self.canvas.itemconfigure(self.bot_reaction_text, text=self.bot_tickle_copy)
        self._play_tickle_sound(now)

    def _play_interaction_sound(self, reaction: int) -> bool:
        """Play the one-shot WAV mapped to a robot reaction (0..5) when the sounds checkbox is on."""
        if not interaction_sound_enabled(self):
            return False
        file_name = interaction_sound_name(reaction)
        if file_name is None:
            return False
        return play_sound_file(interaction_sound_path(file_name))

    def _play_tickle_sound(self, now: float | None = None) -> bool:
        """Play the tickle giggle, rate-limited to at most one per TICKLE_SOUND_MIN_INTERVAL seconds."""
        if not interaction_sound_enabled(self):
            return False
        current = time.monotonic() if now is None else now
        if current < getattr(self, "bot_tickle_sound_until", 0.0):
            return False
        self.bot_tickle_sound_until = current + TICKLE_SOUND_MIN_INTERVAL
        return play_sound_file(interaction_sound_path(TICKLE_SOUND_FILE))

    def _create_robot_surface(self, surface: str, canvas: tk.Canvas) -> None:
        """Create every pooled robot item once: vector fallback, rig, face, effects, bubble."""
        state = RobotSurface(name=surface, canvas=canvas)
        scale = COMPANION_RIG_SCALE if surface == "companion" else 1.0
        tags = ("sleep_bot",) if surface == "main" else ()

        def create(kind: str, *args: object, **kwargs: object) -> int:
            if tags:
                kwargs.setdefault("tags", tags)
            return getattr(canvas, f"create_{kind}")(*args, **kwargs)

        # Vector fallback items: drawn only while the generated rig is unavailable.
        vector: dict[str, int] = {
            "shadow": create("oval", 0, 0, 1, 1, fill="#050A15", outline=""),
            "bed": create("polygon", *rounded_points(0, 0, 1, 1, 18), smooth=True, splinesteps=24, fill="#2E3F63", outline="#6A7EA6", width=2),
            "pillow": create("polygon", *rounded_points(0, 0, 1, 1, 12), smooth=True, splinesteps=24, fill="#F3ECFF", outline="#C4B6FF", width=1),
            "torso": create("polygon", *rounded_points(0, 0, 1, 1, 22), smooth=True, splinesteps=24, fill="#8B78EE", outline="#CBC3FF", width=2),
            "blanket": create("polygon", *rounded_points(0, 0, 1, 1, 20), smooth=True, splinesteps=24, fill="#7162CC", outline="#B5A8FF", width=2),
            "head": create("polygon", *rounded_points(0, 0, 1, 1, 34), smooth=True, splinesteps=24, fill="#E4E1FF", outline="#A596FF", width=3),
            "ear-left": create("polygon", *rounded_points(0, 0, 1, 1, 9.0 * HEAD_SCALE), smooth=True, splinesteps=24, fill="#8F7CF8", outline="#C4B9FF"),
            "ear-right": create("polygon", *rounded_points(0, 0, 1, 1, 9.0 * HEAD_SCALE), smooth=True, splinesteps=24, fill="#8F7CF8", outline="#C4B9FF"),
            "antenna-stem": create("line", 0, 0, 1, 1, fill="#C4B9FF", width=3 * scale, capstyle="round"),
            "antenna-tip": create("oval", 0, 0, 1, 1, fill=self.GREEN, outline="#C3FFE5", width=2),
            "arm-left": create("line", 0, 0, 1, 1, fill="#C9BEFA", width=11 * scale, capstyle="round"),
            "arm-right": create("line", 0, 0, 1, 1, fill="#C9BEFA", width=11 * scale, capstyle="round"),
        }
        state.vector = vector

        photo = bool(self.rig_images[surface]["base"])
        state.photo = photo
        if photo:
            for item in vector.values():
                canvas.itemconfigure(item, state="hidden")
            base_images = self.rig_images[surface]["base"]
            arms = self.rig_images[surface]["arms"]
            for part in RIG_Z_ORDER:
                if part == "star":
                    image = base_images["star"]
                elif part == "head":
                    image = self.rig_images[surface]["head"][3]
                elif part == "antenna":
                    image = self.rig_images[surface]["antenna"][3]
                elif part in ("arm-left", "arm-right"):
                    image = arms[part]
                else:
                    image = base_images[part]
                anchor = photo_rig_anchor(surface, part)
                options: dict[str, object] = {"image": image}
                if part == "antenna":
                    options["anchor"] = "s"
                if tags:
                    options["tags"] = tags
                state.rig[part] = canvas.create_image(*anchor, **options)
                if part == "star":
                    canvas.itemconfigure(state.rig[part], state="hidden")

        face = state.face
        for side in ("left", "right"):
            face[f"glow-{side}"] = create("oval", 0, 0, 1, 1, fill=FACE_EYE_GLOW_COLOR, outline="", state="hidden")
            face[f"eye-{side}"] = create("oval", 0, 0, 1, 1, fill=FACE_MINT, outline="", state="hidden")
            for highlight in ("hi1", "hi2", "wish"):
                face[f"{highlight}-{side}"] = create("oval", 0, 0, 1, 1, fill=FACE_HIGHLIGHT, outline="", state="hidden")
            face[f"arc-{side}"] = create("line", 0, 0, 1, 1, fill=FACE_MINT, width=3.2 * FACE_SCALE * scale, capstyle="round", joinstyle="round", state="hidden")
            face[f"lash-{side}"] = create("line", 0, 0, 1, 1, fill=FACE_MINT, width=2.4 * FACE_SCALE * scale, capstyle="round", state="hidden")
            face[f"brow-{side}"] = create("line", 0, 0, 1, 1, fill=FACE_MINT, width=2.6 * FACE_SCALE * scale, capstyle="round", state="hidden")
            face[f"blush-halo-{side}"] = create("oval", 0, 0, 1, 1, fill=FACE_BLUSH_HALO_COLOR, outline="", state="hidden")
            face[f"blush-{side}"] = create("oval", 0, 0, 1, 1, fill=FACE_BLUSH_CORE_COLOR, outline="", state="hidden")
        face["mouth-line"] = create("line", 0, 0, 1, 1, fill=FACE_MINT, width=2.9 * FACE_SCALE * scale, capstyle="round", joinstyle="round", state="hidden")
        face["mouth-fill"] = create("polygon", 0, 0, 1, 1, fill=FACE_MINT, outline="", state="hidden")
        face["mouth-oval"] = create("oval", 0, 0, 1, 1, fill=FACE_MINT, outline="", state="hidden")

        # The companion sits over the transparent desktop, so its pooled effects use deeper tones.
        companion = surface == "companion"
        wave_color = COMPANION_WAVE_COLOR if companion else WAVE_MINT
        heart_color = COMPANION_HEART_COLOR if companion else HEART_PINK
        note_color = COMPANION_NOTE_COLOR if companion else NOTE_GOLD
        ping_color = COMPANION_PING_COLOR if companion else PING_MINT
        sparkle_colors = COMPANION_SPARKLE_COLORS if companion else (SPARKLE_GOLD, SPARKLE_GOLD, SPARKLE_GOLD)
        effects: dict[str, list[int]] = {
            # Optional 1 px dark under-stroke, drawn beneath the companion's wave arcs only.
            "wave-under": [create("line", 0, 0, 1, 1, fill=COMPANION_WAVE_UNDERSTROKE, width=4.2 * scale, capstyle="round", joinstyle="round", state="hidden") for _ in range(3)],
            "wave": [create("line", 0, 0, 1, 1, fill=wave_color, width=2.4 * scale, capstyle="round", joinstyle="round", state="hidden") for _ in range(3)],
            "hearts": [
                create("text", 0, 0, text="\u2665", fill=heart_color, font=(SOFT_FONT, -round(size * 4 / 3), "bold"), state="hidden")
                for _x, _y, size, _delay in HEART_SPECS
            ],
            "notes": [
                create("text", 0, 0, text=glyph, fill=note_color, font=(SOFT_FONT, -round(size * 4 / 3), "bold"), state="hidden")
                for glyph, size in zip(("\u266a", "\u266b", "\u266a"), (15, 13, 17))
            ],
            "sparkles": [
                create("text", 0, 0, text="\u2726", fill=sparkle_colors[index], font=(SOFT_FONT, -round(size * 4 / 3), "bold"), state="hidden")
                for index, size in enumerate((16, 13, 15))
            ],
            "ping-rings": [create("oval", 0, 0, 1, 1, outline=ping_color, width=2.0 * scale, state="hidden") for _ in range(2)],
            "ping-lines": [create("line", 0, 0, 1, 1, fill=ping_color, width=2.2 * scale, capstyle="round", state="hidden") for _ in range(3)],
            "antenna-halo": [create("oval", 0, 0, 1, 1, fill="#2E6E68", outline="", state="hidden")],
            "zs": [
                create("text", 0, 0, text=glyph, fill=COMPANION_Z_COLOR if companion else self.ACCENT_LIGHT, font=(DISPLAY_FONT, -round(size * 4 / 3), "bold"), state="hidden")
                for glyph, size in zip(("z", "Z", "Z"), (11, 14, 18))
            ],
        }
        state.effects = effects
        halo = effects["antenna-halo"][0]
        if photo:
            canvas.tag_lower(halo, state.rig["antenna"])
        else:
            canvas.tag_lower(halo, vector["antenna-stem"])

        box, text_center, tail = bubble_geometry(surface, "left")
        bubble_radius = 14.0 if surface == "main" else 16.0
        state.bubble["tail"] = create("oval", *tail, fill="#202D4C", outline="#9B8DF0", state="hidden")
        state.bubble["box"] = create(
            "polygon", *rounded_points(*box, bubble_radius), smooth=True, splinesteps=24,
            fill="#202D4C", outline="#9B8DF0", width=2, state="hidden",
        )
        state.bubble["text"] = create(
            "text", text_center[0], text_center[1], text="", fill="#FFF8FF",
            font=(SOFT_FONT, -12 if surface == "main" else -13, "bold"),
            width=100 if surface == "main" else 94, justify="center", state="hidden",
        )
        self.robot_surfaces[surface] = state

    def _render_vector_robot(self, state: RobotSurface, frame: RobotMotionFrame, face_tilt: float, base_x: float, base_y: float, orb_x: float, orb_y: float, torso_y: float, left_hand: tuple[float, float], right_hand: tuple[float, float], right_dx: float) -> None:
        """Fallback vector robot loosely matching the canonical v3 anchors."""
        surface = state.name
        canvas = state.canvas
        vector = state.vector
        scale = COMPANION_RIG_SCALE if surface == "companion" else 1.0

        def pt(x: float, y: float) -> tuple[float, float]:
            return photo_rig_point(surface, x, y)

        def flat(points: list[tuple[float, float]]) -> list[float]:
            out: list[float] = []
            for x, y in points:
                px, py = pt(x, y)
                out.extend((px, py))
            return out

        def rotated(points: tuple[tuple[float, float], ...], dx: float, dy: float) -> list[tuple[float, float]]:
            out = []
            for x, y in points:
                rx, ry = rotate_face_point(x, y, face_tilt)
                out.append((rx + dx, ry + dy))
            return out

        bed_rock, bed_sink = frame.bed_rock, frame.bed_sink
        torso_dx = frame.torso_dx
        blanket_dy = frame.blanket_dy - frame.blanket_lift * BLANKET_LIFT_PX + bed_sink * 0.5
        canvas.coords(vector["shadow"], *flat([(130 + bed_rock * 0.5, 268 + bed_sink), (286 + bed_rock * 0.5, 281 + bed_sink)]))
        canvas.coords(vector["bed"], *flat([(px + bed_rock, py + bed_sink) for px, py in rounded_pairs(120, 198, 292, 278, 18)]))
        canvas.coords(vector["pillow"], *flat([(px + torso_dx * 0.4 + bed_rock * 0.4, py + bed_sink * 0.5) for px, py in rounded_pairs(134, 188, 198, 224, 12)]))
        canvas.coords(vector["torso"], *flat([(px + torso_dx, py + torso_y) for px, py in rounded_pairs(180, 176, 234, 238, 22)]))
        canvas.coords(vector["blanket"], *flat([(px + torso_dx * 0.25 + bed_rock * 0.5, py + blanket_dy) for px, py in rounded_pairs(130, 226, 284, 278, 20)]))
        canvas.coords(vector["head"], *flat(rotated(rounded_pairs(*PHOTO_HEAD_BOUNDS, 34.0 * HEAD_SCALE), frame.head_x, frame.head_y)))
        left_ear = scale_head_point(130.0, 140.0) + scale_head_point(152.0, 176.0)
        right_ear = scale_head_point(262.0, 140.0) + scale_head_point(284.0, 176.0)
        canvas.coords(vector["ear-left"], *flat(rotated(rounded_pairs(*left_ear, 9.0 * HEAD_SCALE), frame.head_x, frame.head_y)))
        canvas.coords(vector["ear-right"], *flat(rotated(rounded_pairs(*right_ear, 9.0 * HEAD_SCALE), frame.head_x, frame.head_y)))
        canvas.coords(vector["antenna-stem"], *flat([(base_x, base_y), (orb_x, orb_y)]))
        tip_x, tip_y = pt(orb_x, orb_y)
        tip_radius = 8.0 * scale
        canvas.coords(vector["antenna-tip"], tip_x - tip_radius, tip_y - tip_radius, tip_x + tip_radius, tip_y + tip_radius)
        left_anchor = MAIN_RIG_ANCHORS["arm-left"]
        right_anchor = MAIN_RIG_ANCHORS["arm-right"]
        left_shoulder = (left_anchor[0] + torso_dx + frame.left_dx, left_anchor[1] + torso_y + frame.left_dy)
        right_shoulder = (right_anchor[0] + torso_dx + right_dx, right_anchor[1] + torso_y + frame.right_dy)
        canvas.coords(vector["arm-left"], *flat([left_shoulder, left_hand]))
        canvas.coords(vector["arm-right"], *flat([right_shoulder, right_hand]))

    def _render_face(self, state: RobotSurface, frame: RobotMotionFrame, tilt: float, head_x: float, head_y: float, gaze_x: float, gaze_y: float) -> None:
        """Draw the live mint face through one rotation helper so it follows the head tilt."""
        canvas = state.canvas
        face = state.face
        surface = state.name
        scale = COMPANION_RIG_SCALE if surface == "companion" else 1.0

        def fp(x: float, y: float) -> tuple[float, float]:
            return face_screen_point(x, y, tilt, head_x, head_y, surface)

        def flat(points: object) -> list[float]:
            out: list[float] = []
            for x, y in points:  # type: ignore[misc]
                px, py = fp(x, y)
                out.extend((px, py))
            return out

        modes = eye_modes(frame.eye_state, frame.wink, frame.wink_eye)
        openness = clamp(frame.eye_openness, 0.0, 1.0)
        eye_scale = frame.eye_scale
        for index, side in enumerate(("left", "right")):
            cx = FACE_EYE_CENTERS[index]
            cy = FACE_EYE_Y
            mode = modes[index]
            if mode == "open" and openness < 0.24:
                mode = "cozy"
            if mode == "open":
                rx = FACE_EYE_RADII[0] * eye_scale * FACE_SCALE
                ry = FACE_EYE_RADII[1] * eye_scale * FACE_SCALE * openness
                ex, ey = fp(cx + gaze_x, cy + gaze_y)
                glow_rx, glow_ry = rotated_oval_radii((rx + FACE_EYE_GLOW * eye_scale * FACE_SCALE) * scale, (ry + FACE_EYE_GLOW * eye_scale * FACE_SCALE) * scale, tilt)
                canvas.coords(face[f"glow-{side}"], ex - glow_rx, ey - glow_ry, ex + glow_rx, ey + glow_ry)
                canvas.itemconfigure(face[f"glow-{side}"], state="normal")
                eye_rx, eye_ry = rotated_oval_radii(rx * scale, ry * scale, tilt)
                canvas.coords(face[f"eye-{side}"], ex - eye_rx, ey - eye_ry, ex + eye_rx, ey + eye_ry)
                canvas.itemconfigure(face[f"eye-{side}"], state="normal")
                canvas.itemconfigure(face[f"arc-{side}"], state="hidden")
                canvas.itemconfigure(face[f"lash-{side}"], state="hidden")
                show_highlights = openness >= 0.55
                wish_eye = frame.eye_state == "wish"
                highlight_specs = (
                    (("hi1", FACE_WISH_HIGHLIGHTS[0]), ("hi2", FACE_WISH_HIGHLIGHTS[1]), ("wish", FACE_WISH_HIGHLIGHTS[2]))
                    if wish_eye
                    else (("hi1", FACE_EYE_HIGHLIGHTS[0]), ("hi2", FACE_EYE_HIGHLIGHTS[1]), ("wish", None))
                )
                for key, spec in highlight_specs:
                    item = face[f"{key}-{side}"]
                    if show_highlights and spec is not None:
                        dx, dy, hrx, hry = spec
                        hx, hy = fp(cx + gaze_x + dx * eye_scale, cy + gaze_y + dy * eye_scale)
                        half_w, half_h = rotated_oval_radii(hrx * eye_scale * FACE_SCALE * scale, hry * eye_scale * FACE_SCALE * scale, tilt)
                        canvas.coords(item, hx - half_w, hy - half_h, hx + half_w, hy + half_h)
                        canvas.itemconfigure(item, state="normal")
                    else:
                        canvas.itemconfigure(item, state="hidden")
                brow = face[f"brow-{side}"]
                if frame.eye_state == "wide":
                    # Curved raised brow: quad (cx±6.5, 141.6) -> control (cx±1, 134.8) -> (cx∓4.5, 140.6).
                    direction = -1.0 if index == 0 else 1.0
                    start = (cx + 6.5 * direction, 141.6)
                    control = (cx + 1.0 * direction, 134.8)
                    end = (cx - 4.5 * direction, 140.6)
                    brow_points = []
                    for sample in range(7):
                        t = sample / 6.0
                        inv = 1.0 - t
                        brow_points.append((
                            inv * inv * start[0] + 2.0 * inv * t * control[0] + t * t * end[0],
                            inv * inv * start[1] + 2.0 * inv * t * control[1] + t * t * end[1],
                        ))
                    canvas.coords(brow, *flat(brow_points))
                    canvas.itemconfigure(brow, state="normal")
                else:
                    canvas.itemconfigure(brow, state="hidden")
            else:
                for key in (f"glow-{side}", f"eye-{side}", f"hi1-{side}", f"hi2-{side}", f"wish-{side}", f"brow-{side}"):
                    canvas.itemconfigure(face[key], state="hidden")
                points = eye_arc_points(cx, cy, mode, index)
                arc = face[f"arc-{side}"]
                canvas.coords(arc, *flat(points))
                canvas.itemconfigure(arc, state="normal", width=(3.0 if mode == "squint" else 3.2) * FACE_SCALE * scale)
                lash = face[f"lash-{side}"]
                if mode in ("happy", "cozy", "wink"):
                    side_dir = -1.0 if index == 0 else 1.0
                    lash_specs = {
                        "happy": ((7.4, 156.8), (10.0, 154.3)),
                        "cozy": ((6.4, 151.4), (9.4, 149.2)),
                        "wink": ((7.0, 152.6), (9.2, 151.2)),
                    }
                    (outer_dx, outer_y), (tip_dx, tip_y) = lash_specs[mode]
                    canvas.coords(lash, *flat(((cx + outer_dx * side_dir, outer_y), (cx + tip_dx * side_dir, tip_y))))
                    canvas.itemconfigure(lash, state="normal")
                else:
                    canvas.itemconfigure(lash, state="hidden")

        blush_mix = clamp((frame.blush - 0.55) / 0.45, 0.0, 1.0)
        core_color = blend_color(FACE_BLUSH_CORE_NEUTRAL, FACE_BLUSH_CORE_COLOR, blush_mix)
        halo_color = blend_color(FACE_BLUSH_HALO_NEUTRAL, FACE_BLUSH_HALO_COLOR, blush_mix)
        for index, side in enumerate(("left", "right")):
            halo = face[f"blush-halo-{side}"]
            core = face[f"blush-{side}"]
            if frame.blush > 0.02:
                bx, by = fp(*FACE_BLUSH_CENTERS[index])
                halo_rx, halo_ry = rotated_oval_radii(FACE_BLUSH_HALO_RADII[0] * FACE_SCALE * scale, FACE_BLUSH_HALO_RADII[1] * FACE_SCALE * scale, tilt)
                core_rx, core_ry = rotated_oval_radii(FACE_BLUSH_RADII[0] * FACE_SCALE * scale, FACE_BLUSH_RADII[1] * FACE_SCALE * scale, tilt)
                canvas.coords(halo, bx - halo_rx, by - halo_ry, bx + halo_rx, by + halo_ry)
                canvas.itemconfigure(halo, state="normal", fill=halo_color)
                canvas.coords(core, bx - core_rx, by - core_ry, bx + core_rx, by + core_ry)
                canvas.itemconfigure(core, state="normal", fill=core_color)
            else:
                canvas.itemconfigure(halo, state="hidden")
                canvas.itemconfigure(core, state="hidden")

        mouth_line, mouth_fill, mouth_oval = face["mouth-line"], face["mouth-fill"], face["mouth-oval"]
        canvas.itemconfigure(mouth_line, state="hidden")
        canvas.itemconfigure(mouth_fill, state="hidden")
        canvas.itemconfigure(mouth_oval, state="hidden")
        mouth = frame.mouth_state
        if mouth in ("smile", "cat"):
            canvas.coords(mouth_line, *flat(mouth_curve_points(mouth)))
            canvas.itemconfigure(mouth_line, state="normal", width=(2.6 if mouth == "cat" else 2.9) * FACE_SCALE * scale)
        elif mouth in ("happy", "laugh"):
            canvas.coords(mouth_fill, *flat(mouth_fill_points(mouth, frame.mouth_open)))
            canvas.itemconfigure(mouth_fill, state="normal")
        elif mouth == "o":
            ox, oy = fp(FACE_MOUTH_CENTER[0], FACE_MOUTH_CENTER[1] + 2.0)
            if frame.eye_state == "wish":
                base_rx, base_ry = 2.6, 3.4
            elif frame.eye_state == "wide":
                base_rx, base_ry = 3.2, 4.8
            elif frame.eye_state == "cozy" and frame.mouth_open >= 1.5:
                base_rx, base_ry = 4.0, 5.0  # cozy yawn
            else:
                base_rx, base_ry = 3.0, 3.8
            rx, ry = rotated_oval_radii(base_rx * FACE_SCALE * scale, base_ry * FACE_SCALE * scale, tilt)
            canvas.coords(mouth_oval, ox - rx, oy - ry, ox + rx, oy + ry)
            canvas.itemconfigure(mouth_oval, state="normal")

    def _render_effects(self, state: RobotSurface, frame: RobotMotionFrame, orb: tuple[float, float], right_hand: tuple[float, float], elapsed: float, sleepiness: float, motion_enabled: bool, star_state: tuple[float, float, bool, float]) -> None:
        """Place the pooled reaction particles, antenna halo, and sleep Zs."""
        canvas = state.canvas
        effects = state.effects
        surface = state.name
        scale = COMPANION_RIG_SCALE if surface == "companion" else 1.0

        def pt(x: float, y: float) -> tuple[float, float]:
            return photo_rig_point(surface, x, y)

        def flat(points: object) -> list[float]:
            out: list[float] = []
            for x, y in points:  # type: ignore[misc]
                px, py = pt(x, y)
                out.extend((px, py))
            return out

        companion = surface == "companion"
        heart_base = COMPANION_HEART_COLOR if companion else HEART_PINK
        note_base = COMPANION_NOTE_COLOR if companion else NOTE_GOLD
        ping_base = COMPANION_PING_COLOR if companion else PING_MINT
        arcs = wave_motion_arcs(frame, right_hand)
        for index, item in enumerate(effects["wave"]):
            if index < len(arcs):
                canvas.coords(item, *flat(arcs[index]))
                canvas.itemconfigure(item, state="normal")
            else:
                canvas.itemconfigure(item, state="hidden")
        for index, item in enumerate(effects["wave-under"]):
            if companion and index < len(arcs):
                canvas.coords(item, *flat(arcs[index]))
                canvas.itemconfigure(item, state="normal")
            else:
                canvas.itemconfigure(item, state="hidden")

        hearts = {index: (x, y, alpha) for x, y, alpha, index in cuddle_hearts(frame)}
        for index, item in enumerate(effects["hearts"]):
            if index in hearts:
                x, y, alpha = hearts[index]
                canvas.coords(item, *pt(x, y))
                canvas.itemconfigure(item, state="normal", fill=blend_color(EFFECT_FADE_COLOR, heart_base, alpha))
            else:
                canvas.itemconfigure(item, state="hidden")

        notes = {index: (x, y, alpha) for x, y, alpha, index in dance_notes(frame)}
        for index, item in enumerate(effects["notes"]):
            if index in notes:
                x, y, alpha = notes[index]
                canvas.coords(item, *pt(x, y))
                canvas.itemconfigure(item, state="normal", fill=blend_color(EFFECT_FADE_COLOR, note_base, alpha))
            else:
                canvas.itemconfigure(item, state="hidden")

        star_x, star_y, star_visible, star_sparkles = star_state
        # The main star floats near the right edge, so its sparkles orbit a tighter radius.
        sparkle_orbit = 20.0 if surface == "main" else 26.0
        sparkles = {
            index: (x, y, alpha)
            for x, y, alpha, index in wish_sparkles(frame, star_x, star_y, star_visible, star_sparkles, sparkle_orbit)
        }
        for index, item in enumerate(effects["sparkles"]):
            if index in sparkles:
                x, y, alpha = sparkles[index]
                sparkle_base = COMPANION_SPARKLE_COLORS[index] if companion else SPARKLE_GOLD
                canvas.coords(item, *pt(x, y))
                canvas.itemconfigure(item, state="normal", fill=blend_color(EFFECT_FADE_COLOR, sparkle_base, alpha))
            else:
                canvas.itemconfigure(item, state="hidden")

        ring_states = boop_ping_state(frame.effect_phase, frame.ping)
        active_u = -1.0
        active_alpha = 0.0
        orb_px, orb_py = pt(*orb)
        for index, (progress, alpha) in enumerate(ring_states):
            item = effects["ping-rings"][index]
            if progress >= 0.0 and alpha > 0.02:
                radius = (9.0 + 24.0 * progress) * scale
                canvas.coords(item, orb_px - radius, orb_py - radius, orb_px + radius, orb_py + radius)
                canvas.itemconfigure(item, state="normal", outline=blend_color(EFFECT_FADE_COLOR, ping_base, alpha))
                if alpha > active_alpha:
                    active_alpha, active_u = alpha, progress
            else:
                canvas.itemconfigure(item, state="hidden")
        for index, item in enumerate(effects["ping-lines"]):
            if active_u >= 0.0:
                angle = math.radians(-64.0 + index * 64.0)
                inner = 18.0 + 12.0 * active_u
                outer = inner + 5.5
                start = (orb[0] + math.cos(angle) * inner, orb[1] + math.sin(angle) * inner)
                end = (orb[0] + math.cos(angle) * outer, orb[1] + math.sin(angle) * outer)
                canvas.coords(item, *flat((start, end)))
                canvas.itemconfigure(item, state="normal", fill=blend_color(EFFECT_FADE_COLOR, ping_base, active_alpha))
            else:
                canvas.itemconfigure(item, state="hidden")

        halo = effects["antenna-halo"][0]
        glow = clamp(frame.antenna_glow, 0.0, 1.0)
        if glow > 0.18:
            radius = (10.5 + 3.0 * glow) * scale
            canvas.coords(halo, orb_px - radius, orb_py - radius, orb_px + radius, orb_py + radius)
            halo_alpha = 0.18 + 0.50 * clamp((glow - 0.25) / 0.75, 0.0, 1.0)
            canvas.itemconfigure(halo, state="normal", fill=blend_color(EFFECT_FADE_COLOR, ANTENNA_HALO_MINT, halo_alpha))
        else:
            canvas.itemconfigure(halo, state="hidden")

        for index, item in enumerate(effects["zs"]):
            if self.state.running and sleepiness >= (0.12 + index * 0.22):
                rise = (elapsed * (7.0 + index * 1.5) + index * 17.0) % 56.0 if motion_enabled else 14.0 + index * 12.0
                zx = PHOTO_FACE_CENTER[0] + frame.head_x + 40.0 + index * 8.0 + (math.sin(elapsed + index) * 2.0 if motion_enabled else 0.0)
                zy = PHOTO_HEAD_BOUNDS[1] + frame.head_y + 16.0 - rise
                canvas.coords(item, *pt(zx, zy))
                if companion:
                    z_color, z_floor = COMPANION_Z_COLOR, COMPANION_Z_FLOOR
                else:
                    z_color, z_floor = self.ACCENT_LIGHT, 0.80
                canvas.itemconfigure(item, state="normal", fill=blend_color(EFFECT_FADE_COLOR, z_color, z_floor + (1.0 - z_floor) * sleepiness))
            else:
                canvas.itemconfigure(item, state="hidden")

    def _render_bubble(self, state: RobotSurface, frame: RobotMotionFrame) -> None:
        """Show and place the pooled reaction bubble; main uses one top-left box."""
        canvas = state.canvas
        bubble = state.bubble
        cache = state.cache
        show = frame.reacting or frame.tickling
        if cache.get("bubble_visible") != show:
            flag = "normal" if show else "hidden"
            for key in ("tail", "box", "text"):
                canvas.itemconfigure(bubble[key], state=flag)
            cache["bubble_visible"] = show
        if not show:
            return
        surface = state.name
        side = "left" if surface == "main" else reaction_bubble_side(self.bot_reaction)
        radius = 14.0 if surface == "main" else 16.0
        if cache.get("bubble_side") != side:
            box, text_center, tail = bubble_geometry(surface, side)
            canvas.coords(bubble["box"], *rounded_points(*box, radius))
            canvas.coords(bubble["tail"], *tail)
            canvas.coords(bubble["text"], text_center[0], text_center[1])
            cache["bubble_side"] = side
        message = self.bot_tickle_copy if frame.tickling else self.active_bot_bubble
        if cache.get("bubble_message") != message:
            canvas.itemconfigure(bubble["text"], text=message)
            cache["bubble_message"] = message
        dy = frame.bubble_dy
        if cache.get("bubble_dy") != dy:
            box, text_center, tail = bubble_geometry(surface, side)
            canvas.coords(bubble["box"], *rounded_points(box[0], box[1] + dy, box[2], box[3] + dy, radius))
            canvas.coords(bubble["tail"], tail[0], tail[1] + dy, tail[2], tail[3] + dy)
            canvas.coords(bubble["text"], text_center[0], text_center[1] + dy)
            cache["bubble_dy"] = dy

    def _render_robot_surface(self, surface: str, frame: RobotMotionFrame, gaze_x: float, gaze_y: float, elapsed: float, sleepiness: float, motion_enabled: bool) -> None:
        """Render one shared frame on either surface: rig or vector, face, effects, bubble, Zs."""
        state = self.robot_surfaces.get(surface)
        if state is None:
            return
        canvas = state.canvas
        cache = state.cache
        head_index = nearest_tilt_index(HEAD_TILTS, frame.head_tilt)
        face_tilt = HEAD_TILTS[head_index]
        antenna_tilt = clamp(frame.head_tilt + frame.antenna_sway, ANTENNA_TILTS[0], ANTENNA_TILTS[-1])
        antenna_index = nearest_tilt_index(ANTENNA_TILTS, antenna_tilt)
        shown_antenna_tilt = ANTENNA_TILTS[antenna_index]
        head_x, head_y = frame.head_x, frame.head_y
        base_x, base_y = antenna_base_point(head_x, head_y, face_tilt)
        orb_x, orb_y = antenna_orb_point(base_x, base_y, shown_antenna_tilt)
        torso_y = frame.torso_dy + frame.body_squish
        left_hand = arm_hand_position("left", frame.left_pose, frame.torso_dx, torso_y, frame.left_dx, frame.left_dy)
        # Cap the right arm's horizontal reach so opaque wave-out/dance art never clips at x=290.
        right_dx = clamp_right_arm_offset(frame.right_pose, frame.torso_dx, frame.right_dx)
        right_hand = arm_hand_position("right", frame.right_pose, frame.torso_dx, torso_y, right_dx, frame.right_dy)
        star_x, star_y, star_visible, star_sparkles = frame.star_x, frame.star_y, frame.star_visible, frame.sparkles
        if frame.reacting and frame.reaction == 2:
            # The main scene floats the wish star upper-right, clear of the countdown text.
            star_x, star_y, star_visible, star_sparkles = wish_star_position(frame, surface)

        if state.photo:
            rig = state.rig
            images = self.rig_images[surface]
            if cache.get("head_index") != head_index:
                canvas.itemconfigure(rig["head"], image=images["head"][head_index])
                cache["head_index"] = head_index
            if cache.get("antenna_index") != antenna_index:
                canvas.itemconfigure(rig["antenna"], image=images["antenna"][antenna_index])
                cache["antenna_index"] = antenna_index
            pose_state = (frame.left_pose, frame.right_pose)
            if cache.get("pose_state") != pose_state:
                arms = images["arms"]
                canvas.itemconfigure(rig["arm-left"], image=arms["arm-left"] if frame.left_pose == "base" else arms.get(frame.left_pose, arms["arm-left"]))
                canvas.itemconfigure(rig["arm-right"], image=arms["arm-right"] if frame.right_pose == "base" else arms.get(frame.right_pose, arms["arm-right"]))
                cache["pose_state"] = pose_state
            if cache.get("star_visible") != star_visible:
                canvas.itemconfigure(rig["star"], state="normal" if star_visible else "hidden")
                cache["star_visible"] = star_visible
            canvas.coords(rig["bed"], *photo_rig_point(surface, MAIN_RIG_ANCHORS["bed"][0] + frame.bed_rock, MAIN_RIG_ANCHORS["bed"][1] + frame.bed_sink))
            canvas.coords(rig["torso"], *photo_rig_point(surface, MAIN_RIG_ANCHORS["torso"][0] + frame.torso_dx, MAIN_RIG_ANCHORS["torso"][1] + torso_y))
            canvas.coords(rig["blanket"], *photo_rig_point(
                surface,
                MAIN_RIG_ANCHORS["blanket"][0] + frame.torso_dx * 0.25 + frame.bed_rock * 0.5,
                MAIN_RIG_ANCHORS["blanket"][1] + frame.blanket_dy - frame.blanket_lift * BLANKET_LIFT_PX + frame.bed_sink * 0.5,
            ))
            if star_visible:
                canvas.coords(rig["star"], *photo_rig_point(surface, star_x, star_y))
            canvas.coords(rig["head"], *photo_rig_point(surface, MAIN_RIG_ANCHORS["head"][0] + head_x, MAIN_RIG_ANCHORS["head"][1] + head_y))
            canvas.coords(rig["antenna"], *photo_rig_point(surface, base_x, base_y))
            canvas.coords(rig["arm-left"], *photo_rig_point(surface, MAIN_RIG_ANCHORS["arm-left"][0] + frame.torso_dx + frame.left_dx, MAIN_RIG_ANCHORS["arm-left"][1] + torso_y + frame.left_dy))
            canvas.coords(rig["arm-right"], *photo_rig_point(surface, MAIN_RIG_ANCHORS["arm-right"][0] + frame.torso_dx + right_dx, MAIN_RIG_ANCHORS["arm-right"][1] + torso_y + frame.right_dy))
        else:
            self._render_vector_robot(state, frame, face_tilt, base_x, base_y, orb_x, orb_y, torso_y, left_hand, right_hand, right_dx)

        self._render_face(state, frame, face_tilt, head_x, head_y, gaze_x, gaze_y)
        self._render_effects(state, frame, (orb_x, orb_y), right_hand, elapsed, sleepiness, motion_enabled, (star_x, star_y, star_visible, star_sparkles))
        self._render_bubble(state, frame)

    def _show_companion_menu(self, event: tk.Event) -> None:
        try:
            self.companion_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.companion_menu.grab_release()

    def _cancel_from_companion(self) -> None:
        self.exit_companion_mode()
        self.cancel_timer()

    def _build_custom_panel(self) -> None:
        self.custom_panel = tk.Frame(self.left_card, bg=self.CARD)
        self.custom_scroll_canvas = tk.Canvas(self.custom_panel, bg=self.CARD, highlightthickness=0, borderwidth=0, yscrollincrement=1)
        self.custom_scrollbar = ttk.Scrollbar(self.custom_panel, orient="vertical", command=self.custom_scroll_canvas.yview, style="Night.Vertical.TScrollbar")
        self.custom_scroll_canvas.configure(yscrollcommand=self.custom_scrollbar.set)
        self.custom_scroll_canvas.pack(side="left", fill="both", expand=True)
        self.custom_content = tk.Frame(self.custom_scroll_canvas, bg=self.CARD)
        self.custom_scroll_window = self.custom_scroll_canvas.create_window((0, 0), window=self.custom_content, anchor="nw")
        self.custom_scroll_sync_job: str | None = None
        self.custom_scroll_canvas.bind("<Configure>", self._resize_custom_content)
        self.custom_content.bind("<Configure>", self._schedule_custom_scroll_sync, add="+")
        self.custom_error.trace_add("write", lambda *_args: self._schedule_custom_scroll_sync())

        header = tk.Frame(self.custom_content, bg=self.CARD)
        header.pack(fill="x", pady=(2, 12))
        back = AnimatedButton(header, text="Back", command=self.hide_custom_panel, width=72, height=38, background=self.CARD, base_color="#1D2A45", hover_color="#354567", pressed_color="#121D31", disabled_color="#162035", text_color="#D8D2FF")
        back.pack(anchor="e")
        self.custom_back_button = back
        tk.Label(header, text="Create a cozy timer", bg=self.CARD, fg=self.TEXT, font=(DISPLAY_FONT, 19, "bold"), wraplength=270, justify="left").pack(anchor="w", fill="x", pady=(4, 0))

        self.custom_help_label = tk.Label(self.custom_content, text="Type a time or tap the controls. Everything stays right here.", bg=self.CARD, fg=self.MUTED, font=(SOFT_FONT, 10), wraplength=270, justify="left")
        self.custom_help_label.pack(anchor="w", pady=(0, 14))
        tk.Label(self.custom_content, text="PRESET NAME", bg=self.CARD, fg="#A9B5C9", font=(SOFT_FONT, 9, "bold")).pack(anchor="w", pady=(0, 5))
        self.custom_name_entry = tk.Entry(self.custom_content, textvariable=self.custom_name, bg="#15223A", fg=self.TEXT, insertbackground="#D8D2FF", relief="flat", font=(SOFT_FONT, 11))
        self.custom_name_entry.pack(fill="x", ipady=9, pady=(0, 14))

        self.custom_steppers = tk.Frame(self.custom_content, bg=self.CARD)
        self.custom_steppers.pack(fill="x")
        self.hour_stepper = TimeStepper(self.custom_steppers, "Hours", self.custom_hours, 0, 24, self.CARD)
        self.hour_stepper.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.minute_stepper = TimeStepper(self.custom_steppers, "Minutes", self.custom_minutes, 0, 59, self.CARD)
        self.minute_stepper.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.custom_steppers_stacked = False

        ttk.Checkbutton(self.custom_content, text="Keep this preset for next time", variable=self.custom_should_save).pack(anchor="w", pady=(14, 4))
        self.custom_error_label = tk.Label(self.custom_content, textvariable=self.custom_error, bg=self.CARD, fg="#FFB4C1", font=(SOFT_FONT, 9), wraplength=270)
        self.custom_error_label.pack(anchor="w", pady=(0, 8))
        self.custom_use_button = AnimatedButton(self.custom_content, text="Use this timer  ✦", command=self._submit_custom_panel, width=270, height=48, background=self.CARD, base_color=self.ACCENT, hover_color="#A397FF", pressed_color="#6F5FE0", disabled_color="#30394C", text_color="#FFFFFF", pulse=True)
        self.custom_use_button.pack(fill="x", pady=(3, 0))

    def _resize_selector(self, event: tk.Event) -> None:
        width = max(80, event.width)
        self.preset_selector.coords(self.selector_bg, *rounded_points(2, 2, width - 2, 50, 12))
        self.preset_selector.coords(self.selector_arrow, width - 20, 25)
        self._fit_selector_name()

    def _fit_selector_name(self) -> None:
        available = max(0, self.preset_selector.winfo_width() - 56)
        name = fit_canvas_text(self.selected_preset.get(), self.selector_font, available)
        self.preset_selector.itemconfigure(self.selector_text, text=name)

    def _schedule_responsive_layout(self, event: tk.Event | None = None) -> None:
        self.resize_dirty = True
        if self.resize_job:
            return
        # Coalesce at most one frame instead of trailing-edge debouncing. The UI
        # now tracks a live window drag rather than snapping after the pointer stops.
        self.resize_job = self.after(16, self._apply_responsive_layout)

    def _resize_left_content(self, event: tk.Event) -> None:
        self.left_scroll_canvas.itemconfigure(self.left_scroll_window, width=max(1, event.width))
        self._schedule_left_scroll_sync()

    def _resize_custom_content(self, event: tk.Event) -> None:
        self.custom_scroll_canvas.itemconfigure(self.custom_scroll_window, width=max(1, event.width))
        self._schedule_custom_scroll_sync()

    def _bind_left_scroll_events(self, widget: tk.Widget) -> None:
        widget.bind("<MouseWheel>", self._scroll_left_content, add="+")
        if widget.winfo_class() in {
            "Canvas", "Button", "TButton", "Checkbutton", "TCheckbutton",
            "Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "Combobox", "TCombobox",
        }:
            widget.bind("<FocusIn>", self._reveal_left_focus, add="+")
        for child in widget.winfo_children():
            self._bind_left_scroll_events(child)

    def _bind_custom_scroll_events(self, widget: tk.Widget) -> None:
        widget.bind("<MouseWheel>", self._scroll_custom_content, add="+")
        if widget.winfo_class() in {
            "Canvas", "Button", "TButton", "Checkbutton", "TCheckbutton",
            "Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "Combobox", "TCombobox",
        }:
            widget.bind("<FocusIn>", self._reveal_custom_focus, add="+")
        for child in widget.winfo_children():
            self._bind_custom_scroll_events(child)

    def _scroll_left_content(self, event: tk.Event) -> str | None:
        return self._scroll_panel_content(event, self.left_scroll_canvas, self.left_scrollbar)

    def _scroll_custom_content(self, event: tk.Event) -> str | None:
        return self._scroll_panel_content(event, self.custom_scroll_canvas, self.custom_scrollbar)

    def _scroll_panel_content(self, event: tk.Event, canvas: tk.Canvas, scrollbar: ttk.Scrollbar) -> str | None:
        if not scrollbar.winfo_manager():
            return None
        units = int(-event.delta / 120)
        if units == 0 and event.delta:
            units = -1 if event.delta > 0 else 1
        canvas.yview_scroll(units * 24, "units")
        return "break"

    def _reveal_left_focus(self, event: tk.Event) -> None:
        self._reveal_panel_focus(event, self.left_scroll_canvas, self.left_scrollbar)

    def _reveal_custom_focus(self, event: tk.Event) -> None:
        self._reveal_panel_focus(event, self.custom_scroll_canvas, self.custom_scrollbar)

    def _reveal_panel_focus(self, event: tk.Event, canvas: tk.Canvas, scrollbar: ttk.Scrollbar) -> None:
        if not scrollbar.winfo_ismapped():
            return
        self.update_idletasks()
        widget = event.widget
        canvas_top = canvas.winfo_rooty()
        canvas_bottom = canvas_top + canvas.winfo_height()
        widget_top = widget.winfo_rooty()
        widget_bottom = widget_top + widget.winfo_height()
        current_top = canvas.canvasy(0)
        target_top = None
        if widget_top < canvas_top:
            target_top = current_top - (canvas_top - widget_top) - 12
        elif widget_bottom > canvas_bottom:
            target_top = current_top + (widget_bottom - canvas_bottom) + 12
        if target_top is None:
            return
        scroll_region = canvas.bbox("all")
        if not scroll_region:
            return
        region_top, region_bottom = scroll_region[1], scroll_region[3]
        canvas.yview_moveto(canvas_scroll_fraction(target_top, region_top, region_bottom, canvas.winfo_height()))

    def _schedule_left_scroll_sync(self, _event: tk.Event | None = None) -> None:
        if self.left_scroll_sync_job is None and self.winfo_exists():
            self.left_scroll_sync_job = self.after_idle(self._sync_left_scroll)

    def _schedule_custom_scroll_sync(self, _event: tk.Event | None = None) -> None:
        if self.custom_scroll_sync_job is None and self.winfo_exists():
            self.custom_scroll_sync_job = self.after_idle(self._sync_custom_scroll)

    def _sync_left_scroll(self) -> None:
        self.left_scroll_sync_job = None
        if not self.winfo_exists():
            return
        self._sync_panel_scroll(self.left_scroll_canvas, self.left_content, self.left_scroll_window, self.left_scrollbar)

    def _sync_custom_scroll(self) -> None:
        self.custom_scroll_sync_job = None
        if not self.winfo_exists():
            return
        self._layout_custom_steppers()
        self._sync_panel_scroll(self.custom_scroll_canvas, self.custom_content, self.custom_scroll_window, self.custom_scrollbar)

    def _layout_custom_steppers(self) -> None:
        available = self.custom_scroll_canvas.winfo_width()
        required = self.hour_stepper.winfo_reqwidth() + self.minute_stepper.winfo_reqwidth() + 12
        stacked = required > available
        if stacked == self.custom_steppers_stacked:
            return
        self.hour_stepper.pack_forget()
        self.minute_stepper.pack_forget()
        if stacked:
            self.hour_stepper.pack(fill="x", pady=(0, 12))
            self.minute_stepper.pack(fill="x")
        else:
            self.hour_stepper.pack(side="left", fill="x", expand=True, padx=(0, 6))
            self.minute_stepper.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.custom_steppers_stacked = stacked

    def _sync_panel_scroll(self, canvas: tk.Canvas, content: tk.Frame, window: int, scrollbar: ttk.Scrollbar) -> None:
        canvas_height = canvas.winfo_height()
        content_height = content.winfo_reqheight()
        needs_scroll = content_height > canvas_height + 1
        if needs_scroll and not scrollbar.winfo_manager():
            scrollbar.pack(side="right", fill="y", before=canvas)
        elif not needs_scroll and scrollbar.winfo_manager():
            scrollbar.pack_forget()
        canvas_width = canvas.winfo_width()
        window_height = max(content_height, canvas_height)
        canvas.itemconfigure(window, width=canvas_width, height=window_height)
        canvas.configure(scrollregion=(0, 0, canvas_width, window_height))

    def _resize_timer_display(self, rect: tuple[float, float, float, float]) -> None:
        """Scale the ring, countdown, and labels together inside their own card."""
        height = rect[3] - rect[1]
        scale = height / MAIN_TIMER_DISPLAY_SIZE[1]
        if abs(scale - self.timer_display_scale) > 0.0001:
            ratio = scale / self.timer_display_scale
            origin_x, origin_y = self.timer_display_origin
            self.timer_canvas.scale("timer_display", origin_x, origin_y, ratio, ratio)
            self.timer_display_scale = scale
        origin_x, origin_y = self.timer_display_origin
        move_x, move_y = rect[0] - origin_x, rect[1] - origin_y
        if move_x or move_y:
            self.timer_canvas.move("timer_display", move_x, move_y)
            self.timer_display_origin = (rect[0], rect[1])
        ring_width = max(6, round(6 * scale))
        self.timer_canvas.itemconfigure("timer_ring_background", width=ring_width)
        self.timer_canvas.itemconfigure(self.progress_arc, width=ring_width)
        text_size = min(76, max(31, round(32 * scale)))
        font = tkfont.Font(root=self.timer_canvas, family=DISPLAY_FONT, size=-text_size, weight="bold")
        while font.measure("24:00:00") > 110 * scale and text_size > 26:
            text_size -= 1
            font.configure(size=-text_size)
        timer_font = (DISPLAY_FONT, -text_size, "bold")
        self.timer_canvas.itemconfigure(self.timer_text_id, font=timer_font)
        for glow, (dx, dy) in zip(self.timer_glow_ids, ((2, 0), (-2, 0), (0, 2), (0, -2))):
            self.timer_canvas.itemconfigure(glow, font=timer_font)
            offset = min(1.5, scale)
            self.timer_canvas.coords(glow, rect[0] + 90 * scale + dx * offset, rect[1] + MAIN_TIMER_TEXT_Y * scale + dy * offset)
        label_size = min(24, max(12, round(10 * scale)))
        self.timer_canvas.itemconfigure("time_label_shadow", font=(SOFT_FONT, -label_size, "bold"))
        self.timer_canvas.itemconfigure("time_label", font=(SOFT_FONT, -label_size, "bold"))
        self.timer_canvas.itemconfigure("shutdown_label", font=(SOFT_FONT, -label_size))

    def _apply_responsive_layout(self) -> None:
        self.resize_job = None
        self.resize_dirty = False
        if not self.winfo_exists():
            return
        window_width = self.winfo_width()
        window_height = self.winfo_height()
        if window_width <= 1 or window_height <= 1:
            window_width, window_height = MAIN_WINDOW_DEFAULT
        layout = main_layout(window_width, window_height)
        compact = bool(layout["compact"])
        card_padding = 15 if compact else 22
        self.card_padding = card_padding
        panel = layout["panel"]
        scene = layout["scene"]
        timer_display = layout["timer_display"]
        dock = layout["dock"]
        bar = layout["bar"]
        self.left_panel.place(x=int(panel[0]), y=int(panel[1]), width=int(panel[2] - panel[0]), height=int(panel[3] - panel[1]))
        self.left_content.configure(padx=card_padding, pady=card_padding)
        self.question_label.configure(font=(DISPLAY_FONT, 14 if compact else 16, "bold"))
        self._schedule_left_scroll_sync()
        self._schedule_custom_scroll_sync()
        self.canvas.place(x=int(scene[0]), y=int(scene[1]), width=MAIN_SCENE_SIZE, height=MAIN_SCENE_SIZE)
        self._resize_timer_display(timer_display)
        self.status_dock.place(x=int(dock[0]), y=int(dock[1]), width=int(dock[2] - dock[0]), height=int(dock[3] - dock[1]))
        self.control_bar.place(x=int(bar[0]), y=int(bar[1]), width=int(bar[2] - bar[0]), height=int(bar[3] - bar[1]))
        # Cap the button row at ~900 px and centre it on wide windows.
        row_pad = int(round(control_row_padding(float(bar[2] - bar[0]))))
        self.control_row.pack_configure(padx=(row_pad, row_pad))
        # Backdrop: re-centre and (re)select the subsample/full image, then re-crop the scene hero.
        self._update_backdrop_geometry(window_width, window_height)
        self._update_scene_backdrop(window_width, window_height, scene)
        # Header text over the sky (main item + offset dark shadow).
        for item, shadow, (hx, hy), (sx, sy) in (
            (self.eyebrow_item, self.eyebrow_shadow, layout["eyebrow"], (1.0, 2.0)),
            (self.title_item, self.title_shadow, layout["title"], (1.0, 2.0)),
            (self.subtitle_item, self.subtitle_shadow, layout["subtitle"], (1.0, 1.0)),
        ):
            self.backdrop_canvas.coords(item, hx, hy)
            self.backdrop_canvas.coords(shadow, hx + sx, hy + sy)
        wrap = float(layout["subtitle_wrap"])
        self.backdrop_canvas.itemconfigure(self.subtitle_item, width=wrap)
        self.backdrop_canvas.itemconfigure(self.subtitle_shadow, width=wrap)
        # Let Tk finish distributing the newly placed geometry before measuring the panel.
        self.update_idletasks()
        inner_width = max(120, self._left_inner_size()[0])
        # Safety.TLabel draws its own 10 px side padding, so its text must wrap narrower than the panel.
        self.note_label.configure(wraplength=max(100, inner_width - 22))
        self.question_label.configure(wraplength=inner_width)
        self.preset_help_label.configure(wraplength=inner_width)
        self.custom_help_label.configure(wraplength=inner_width)
        self.custom_error_label.configure(wraplength=inner_width)
        dock_inner = max(120, int(dock[2] - dock[0]) - 24)
        self.status_label.configure(wraplength=dock_inner)
        self.detail_label.configure(wraplength=dock_inner)

        if self.preset_menu_open:
            self._position_preset_menu()
        if self.custom_panel_visible:
            panel_width, panel_height = self._left_inner_size()
            try:
                panel_x = int(float(self.custom_panel.place_info().get("x", 0)))
            except (TypeError, ValueError, tk.TclError):
                panel_x = 0
            if self.panel_job is None:
                panel_x = 0
            else:
                panel_x = max(0, min(panel_x, panel_width))
            self.custom_panel.place_configure(x=panel_x, relwidth=1.0, relheight=1.0)

    def _left_inner_size(self) -> tuple[int, int]:
        return (
            max(1, self.left_scroll_canvas.winfo_width() - self.card_padding * 2),
            max(1, self.left_scroll_canvas.winfo_height() - self.card_padding * 2),
        )

    def _set_selector_hover(self, hovered: bool) -> None:
        if not self.preset_selector_enabled:
            return
        self.selector_hovered = hovered
        if self.selector_job is None:
            self._animate_selector()

    def _animate_selector(self) -> None:
        target = 1.0 if self.selector_hovered else 0.0
        self.selector_hover += (target - self.selector_hover) * 0.25
        self.preset_selector.itemconfigure(self.selector_bg, fill=blend_color("#17243D", "#26385A", self.selector_hover), outline=blend_color("#344867", self.ACCENT_LIGHT, self.selector_hover))
        self.preset_selector.itemconfigure(self.selector_arrow, fill=blend_color(self.ACCENT_LIGHT, "#F1EEFF", self.selector_hover))
        if abs(target - self.selector_hover) > 0.015:
            self.selector_job = self.after(24, self._animate_selector)
        else:
            self.selector_hover = target
            self.selector_job = None

    def toggle_preset_menu(self) -> str:
        if not self.preset_selector_enabled:
            return "break"
        if self.preset_menu_open:
            self._close_preset_menu()
        else:
            self._open_preset_menu()
        return "break"

    def _open_preset_menu(self) -> None:
        if self.custom_panel_visible:
            return
        self._populate_preset_menu()
        self.update_idletasks()
        self.preset_menu_open = True
        self._position_preset_menu()
        self.preset_menu.lift()
        self.preset_selector.itemconfigure(self.selector_arrow, text="⌃")

    def _position_preset_menu(self) -> None:
        if not self.preset_menu_open:
            return
        try:
            available = (
                self.left_card.winfo_rooty()
                + self.left_card.winfo_height()
                - self.preset_selector.winfo_rooty()
                - 62
            )
        except tk.TclError:
            return
        desired = len(self.all_presets) * 40 + 10
        menu_height = max(72, min(300, desired, max(72, available)))
        if desired > menu_height and not self.preset_menu_scrollbar.winfo_manager():
            self.preset_menu_scrollbar.pack(side="right", fill="y", pady=5, before=self.preset_menu_canvas)
        elif desired <= menu_height and self.preset_menu_scrollbar.winfo_manager():
            self.preset_menu_scrollbar.pack_forget()
        self.preset_menu.place(in_=self.preset_selector, x=0, y=54, relwidth=1.0, height=menu_height)

    def _close_preset_menu(self) -> None:
        self.preset_menu.place_forget()
        self.preset_menu_open = False
        self.preset_selector.itemconfigure(self.selector_arrow, text="⌄")

    def _populate_preset_menu(self) -> None:
        for child in self.preset_menu.winfo_children():
            child.destroy()
        menu_canvas = tk.Canvas(self.preset_menu, bg="#101C31", highlightthickness=0, borderwidth=0)
        self.preset_menu_canvas = menu_canvas
        inner = tk.Frame(menu_canvas, bg="#101C31")
        inner_window = menu_canvas.create_window((0, 0), window=inner, anchor="nw")
        scrollbar = ttk.Scrollbar(self.preset_menu, orient="vertical", command=menu_canvas.yview, style="Night.Vertical.TScrollbar")
        self.preset_menu_scrollbar = scrollbar
        menu_canvas.pack(side="left", fill="both", expand=True, padx=(5, 0), pady=5)
        menu_canvas.configure(yscrollcommand=scrollbar.set)
        inner.bind("<Configure>", lambda _event: menu_canvas.configure(scrollregion=menu_canvas.bbox("all")))
        menu_canvas.bind("<Configure>", lambda event: menu_canvas.itemconfigure(inner_window, width=event.width))
        for name, minutes in self.all_presets.items():
            item = AnimatedMenuItem(inner, name, format_minutes(minutes), lambda chosen=name: self._select_preset(chosen))
            item.pack(fill="x", pady=1)
            item.bind("<MouseWheel>", lambda event, canvas=menu_canvas: canvas.yview_scroll(-1 if event.delta > 0 else 1, "units"), add="+")
            item.bind("<FocusIn>", lambda event, canvas=menu_canvas, bar=scrollbar: self._reveal_panel_focus(event, canvas, bar), add="+")

    def _select_preset(self, name: str) -> None:
        self.selected_preset.set(name)
        self._close_preset_menu()
        self._update_preview()
        self.status_text.set("Ready when you are.")

    def show_custom_panel(self) -> None:
        if self.state.running or self.custom_panel_visible:
            return
        self._close_preset_menu()
        self.custom_panel_visible = True
        self.custom_error.set("")
        self.left_card.update_idletasks()
        width, height = self._left_inner_size()
        self.custom_panel.place(x=width, y=0, relwidth=1.0, relheight=1.0)
        self.custom_scroll_canvas.yview_moveto(0.0)
        self._schedule_custom_scroll_sync()
        self.custom_panel.lift()
        self._slide_custom_panel(width, False)
        self.custom_name_entry.focus_set()
        self.custom_name_entry.select_range(0, "end")

    def hide_custom_panel(self) -> None:
        if not self.custom_panel_visible:
            return
        try:
            current = int(float(self.custom_panel.place_info().get("x", 0)))
        except (TypeError, ValueError, tk.TclError):
            current = 0
        self._slide_custom_panel(current, True)

    def _slide_custom_panel(self, current: int, hiding: bool) -> None:
        if self.panel_job:
            try:
                self.after_cancel(self.panel_job)
            except tk.TclError:
                pass
            self.panel_job = None
        width, height = self._left_inner_size()
        target = width if hiding else 0
        current = max(0, min(current, width))
        self.custom_panel.place_configure(relwidth=1.0, relheight=1.0)
        distance = target - current
        if abs(distance) <= 3:
            self.custom_panel.place_configure(x=target)
            if hiding:
                self.custom_panel.place_forget()
                self.custom_panel_visible = False
            return
        next_x = round(current + distance * 0.28)
        self.custom_panel.place_configure(x=next_x)
        self.panel_job = self.after(16, lambda: self._slide_custom_panel(next_x, hiding))

    def _submit_custom_panel(self) -> None:
        hours = self.hour_stepper.normalize()
        minutes = self.minute_stepper.normalize()
        total_minutes = hours * 60 + minutes
        if not 1 <= total_minutes <= 24 * 60:
            self.custom_error.set("Choose a time from 1 minute to 24 hours.")
            return
        name = self.custom_name.get().strip() or format_minutes(total_minutes)
        if len(name) > MAX_PRESET_NAME_LENGTH:
            self.custom_error.set(f"Keep the preset name to {MAX_PRESET_NAME_LENGTH} characters or fewer.")
            return
        self.accept_custom_timer(name, total_minutes, self.custom_should_save.get())
        self.hide_custom_panel()

    def _handle_escape(self, _event: tk.Event) -> None:
        if self.custom_panel_visible:
            self.hide_custom_panel()
        elif self.preset_menu_open:
            self._close_preset_menu()
        elif self.state.running:
            self.cancel_timer()

    def _track_cursor(self, event: tk.Event) -> None:
        if not hasattr(self, "canvas"):
            return
        try:
            self.cursor_canvas_x = event.x_root - self.canvas.winfo_rootx()
            self.cursor_canvas_y = event.y_root - self.canvas.winfo_rooty()
        except tk.TclError:
            pass

    def _on_motion_preference_changed(self) -> None:
        """Apply the animation preference immediately without affecting timer state."""
        if self.animation_job:
            try:
                self.after_cancel(self.animation_job)
            except tk.TclError:
                pass
            self.animation_job = None
        if not self.state.running:
            message = "Reduced motion is on." if self.reduced_motion.get() else "Ambient animation is on."
            self.status_text.set(message)
        self.animation_job = self.after(1, self._animate_scene)

    def _load_backdrop(self) -> None:
        """Load standard and wide bedroom art for proportional window coverage."""
        try:
            self.backdrop_full = tk.PhotoImage(file=str(resource_path("assets/night-bedroom.png")))
        except (tk.TclError, OSError):
            self.backdrop_full = None
        try:
            self.backdrop_wide_full = tk.PhotoImage(file=str(resource_path("assets/night-bedroom-wide.png")))
        except (tk.TclError, OSError):
            self.backdrop_wide_full = None
        if self.backdrop_full is not None:
            self.backdrop_item = self.backdrop_canvas.create_image(0, 0, image=self.backdrop_full, anchor="nw", tags=("backdrop",))

    def _create_header(self) -> None:
        """Header text lives on the backdrop canvas over the darkened sky (shadow copies sit underneath)."""
        canvas = self.backdrop_canvas
        self.eyebrow_shadow = canvas.create_text(0, 0, text=HEADER_EYEBROW, anchor="nw", fill="#040812", font=(SOFT_FONT, -12, "bold"), tags=("header",))
        self.title_shadow = canvas.create_text(0, 0, text=HEADER_TITLE, anchor="nw", fill="#040812", font=(DISPLAY_FONT, -39, "bold"), tags=("header",))
        self.subtitle_shadow = canvas.create_text(0, 0, text=HEADER_SUBTITLE, anchor="nw", fill="#040812", font=(SOFT_FONT, -13), width=440, tags=("header",))
        self.eyebrow_item = canvas.create_text(0, 0, text=HEADER_EYEBROW, anchor="nw", fill="#C3CDE8", font=(SOFT_FONT, -12, "bold"), tags=("header",))
        self.title_item = canvas.create_text(0, 0, text=HEADER_TITLE, anchor="nw", fill="#FFFFFF", font=(DISPLAY_FONT, -39, "bold"), tags=("header",))
        self.subtitle_item = canvas.create_text(0, 0, text=HEADER_SUBTITLE, anchor="nw", fill="#D0D8EE", font=(SOFT_FONT, -13), width=440, tags=("header",))

    def _update_backdrop_geometry(self, width: int, height: int) -> tuple[int, int]:
        """Cover the window with the closest scaled bedroom aspect and gentle crop."""
        if self.backdrop_full is None or self.backdrop_item is None:
            self.backdrop_x = self.backdrop_y = 0
            return 0, 0
        use_wide, (numerator, denominator), (image_w, image_h), (backdrop_x, backdrop_y) = backdrop_scale_plan(
            width, height, self.backdrop_wide_full is not None
        )
        key = (use_wide, numerator, denominator)
        if key != self.backdrop_image_key or self.backdrop_image is None:
            source = self.backdrop_wide_full if use_wide else self.backdrop_full
            if numerator == denominator:
                self.backdrop_image = source
            else:
                scaled = tk.PhotoImage(master=self, width=image_w, height=image_h)
                self.tk.call(scaled, "copy", source, "-zoom", numerator, numerator, "-subsample", denominator, denominator)
                self.backdrop_image = scaled
            self.backdrop_image_key = key
            self.backdrop_canvas.itemconfigure(self.backdrop_item, image=self.backdrop_image)
        self.backdrop_x, self.backdrop_y = backdrop_x, backdrop_y
        self.backdrop_canvas.coords(self.backdrop_item, self.backdrop_x, self.backdrop_y)
        return self.backdrop_x, self.backdrop_y

    def _update_scene_backdrop(self, window_width: int, window_height: int, scene: tuple[float, float, float, float]) -> None:
        """Copy the backdrop pixels under the 290x290 scene into the scene's hero image (fallback: square art)."""
        canvas = self.canvas
        item = self.hero_item
        size = MAIN_SCENE_SIZE
        source = self.backdrop_image
        cropped = False
        if source is not None and item is not None and source.width() >= size and source.height() >= size:
            left, top, right, bottom = scene_crop_rect(window_width, window_height, scene, self.backdrop_wide_full is not None)
            try:
                if self.hero_image is None or self.hero_image is self.hero_fallback or self.hero_image.width() != size or self.hero_image.height() != size:
                    self.hero_image = tk.PhotoImage(master=self, width=size, height=size)
                self.tk.call(self.hero_image, "copy", source, "-from", left, top, right, bottom, "-to", 0, 0)
                canvas.itemconfigure(item, image=self.hero_image, state="normal")
                self.hero_source = ("backdrop", left, top, self.backdrop_image_key)
                cropped = True
            except tk.TclError:
                cropped = False
        if not cropped:
            if self.hero_fallback is not None:
                try:
                    self.hero_image = self.hero_fallback
                    canvas.itemconfigure(item, image=self.hero_image, state="normal")
                    self.hero_source = ("fallback", 0, 0, False)
                except tk.TclError:
                    pass
        # The bedroom art carries its own stars, so the synthetic twinkle dots only show on the flat fallback.
        for star in getattr(self, "sky_stars", ()):
            canvas.itemconfigure(star, state="hidden" if cropped else "normal")

    def _load_hero_art(self) -> None:
        """Scene hero placeholder: the square bedroom fallback until the live backdrop crop replaces it."""
        try:
            self.hero_fallback = tk.PhotoImage(file=str(resource_path("assets/moonlit-bedroom-square.png")))
        except (tk.TclError, OSError):
            self.hero_fallback = None
        self.hero_image = self.hero_fallback
        try:
            if self.hero_image is not None:
                self.hero_item = self.canvas.create_image(145, 145, image=self.hero_image, anchor="center", tags=("hero_art",))
            else:
                self.hero_item = self.canvas.create_image(145, 145, anchor="center", tags=("hero_art",))
        except tk.TclError:
            self.hero_item = None
            self.hero_image = None

    def _create_night_sky(self) -> None:
        """Draw a tiny reusable sky; no canvas objects are allocated during animation."""
        no_art = self.backdrop_full is None and self.hero_fallback is None
        if no_art:
            self.canvas.create_oval(205, 17, 249, 61, fill="#F5E9B8", outline="#FFF4C9", width=1)
            self.canvas.create_oval(217, 10, 256, 52, fill=self.SKY, outline=self.SKY)
        star_points = ((31, 37), (61, 24), (91, 52), (139, 24), (174, 42), (261, 31),
                       (21, 89), (272, 91), (44, 182), (252, 174), (73, 207), (270, 213))
        self.sky_stars: list[int] = []
        for index, (x, y) in enumerate(star_points):
            radius = 1.2 if index % 3 else 1.8
            self.sky_stars.append(self.canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill="#8FA9D7", outline="",
            ))
        if no_art:
            self.canvas.create_line(14, 75, 72, 75, 84, 68, 112, 68, fill="#15284A", width=7, smooth=True)
            self.canvas.create_line(188, 79, 222, 79, 231, 73, 272, 73, fill="#142746", width=6, smooth=True)

    def _create_sleep_bot(self) -> None:
        """Create the pooled robot scene once; animation only moves existing items."""
        self._create_robot_surface("main", self.canvas)
        state = self.robot_surfaces["main"]
        self.bot_reaction_bubble = state.bubble["box"]
        self.bot_reaction_tail = state.bubble["tail"]
        self.bot_reaction_text = state.bubble["text"]

    def _react_to_bot_click(self, _event: tk.Event) -> str:
        self._trigger_bot_reaction()
        return "break"

    def _trigger_bot_reaction(self) -> None:
        previous_pose = getattr(self, "bot_reaction", -1)
        if previous_pose < 0:
            # Keep the first greeting familiar and deterministic for startup/tests.
            pose = 0
            status, bubble = BOT_REACTION_VARIANTS[pose][0]
        else:
            pose = random.choice([index for index in range(len(BOT_REACTION_VARIANTS)) if index != previous_pose])
            variants = [copy for copy in BOT_REACTION_VARIANTS[pose] if copy[1] != getattr(self, "active_bot_bubble", "")]
            status, bubble = random.choice(variants or list(BOT_REACTION_VARIANTS[pose]))
        self.bot_reaction = pose
        self.bot_reaction_started = time.monotonic() - self.animation_started
        self.bot_reaction_duration = random.uniform(*REACTION_DURATION_RANGES[pose])
        self.active_bot_status = status
        self.active_bot_bubble = bubble
        if not self.state.running:
            self.status_text.set(status)
        self.canvas.itemconfigure(self.bot_reaction_text, text=bubble)
        # Main clicks and companion clicks both come through here, so both get the reaction sound.
        self._play_interaction_sound(pose)

    def _animate_scene(self) -> None:
        if not self.winfo_exists():
            return
        elapsed = time.monotonic() - self.animation_started
        motion_enabled = not self.reduced_motion.get()
        sleepiness = countdown_sleepiness(self.state.remaining(), self.state.total_seconds) if self.state.running else 0.04
        if self.companion_active:
            self._animate_companion(elapsed, sleepiness)
            # Idle at 15 FPS, but sample fast gestures at 30 FPS so the pop-out
            # follows the same canonical arcs as the main scene.
            active_gesture = elapsed < self.bot_tickle_until or 0.0 <= elapsed - self.bot_reaction_started < self.bot_reaction_duration
            delay = 33 if active_gesture and motion_enabled else 66 if motion_enabled else 200
            self.animation_job = self.after(delay, self._animate_scene)
            return
        pulse = (math.sin(elapsed * 0.82) + 1.0) / 2.0 if motion_enabled else 0.5
        for index, star in enumerate(self.sky_stars):
            twinkle = 0.22 + 0.48 * ((math.sin(elapsed * (0.55 + index % 3 * 0.13) + index * 1.7) + 1.0) / 2.0) if motion_enabled else 0.46
            self.canvas.itemconfigure(star, fill=blend_color(self.SKY, "#E8EDFF", twinkle))
        timer_glow = blend_color("#1F2954", self.ACCENT_LIGHT, 0.08 + pulse * 0.10)
        for text_glow in self.timer_glow_ids:
            self.timer_canvas.itemconfigure(text_glow, fill=timer_glow)

        reaction_age = elapsed - self.bot_reaction_started
        frame = robot_motion_frame(
            elapsed=elapsed,
            sleepiness=sleepiness,
            reaction=self.bot_reaction,
            reaction_age=reaction_age,
            reaction_duration=self.bot_reaction_duration,
            tickle_remaining=self.bot_tickle_until - elapsed,
            tickle_intensity=self.bot_tickle_intensity,
            motion_enabled=motion_enabled,
        )
        if abs(frame.gaze_x) > 0.05 or abs(frame.gaze_y) > 0.05:
            target_eye_dx, target_eye_dy = frame.gaze_x, frame.gaze_y
        else:
            gaze_dx = self.cursor_canvas_x - (PHOTO_FACE_CENTER[0] + frame.head_x)
            gaze_dy = self.cursor_canvas_y - (PHOTO_FACE_CENTER[1] + frame.head_y)
            gaze_length = max(1.0, math.hypot(gaze_dx, gaze_dy))
            gaze_scale = min(2.8, gaze_length / 40.0) / gaze_length
            target_eye_dx = gaze_dx * gaze_scale * (1.0 - sleepiness)
            target_eye_dy = gaze_dy * gaze_scale * (1.0 - sleepiness)
        gaze_step = gaze_ease(50.0 if self.winfo_viewable() else 180.0) if motion_enabled else 1.0
        self.main_gaze_x += (target_eye_dx - self.main_gaze_x) * gaze_step
        self.main_gaze_y += (target_eye_dy - self.main_gaze_y) * gaze_step
        self._render_robot_surface("main", frame, self.main_gaze_x, self.main_gaze_y, elapsed, sleepiness, motion_enabled)

        if self.state.running:
            theta = math.radians(90 - 360 * self.remaining_fraction)
            scale = self.timer_display_scale
            dot_x = self.timer_display_origin[0] + scale * (90 + 48 * math.cos(theta))
            dot_y = self.timer_display_origin[1] + scale * (63 - 48 * math.sin(theta))
            dot_radius = scale * (5 + ((math.sin(elapsed * 4) + 1) * 1.1 if motion_enabled else 1.1))
            self.timer_canvas.coords(self.progress_dot, dot_x - dot_radius, dot_y - dot_radius, dot_x + dot_radius, dot_y + dot_radius)
            self.timer_canvas.itemconfigure(self.progress_dot, state="normal", fill=self.GREEN if self.state.warning_started else self.ACCENT_LIGHT)
        else:
            self.timer_canvas.itemconfigure(self.progress_dot, state="hidden")

        delay = (50 if self.winfo_viewable() else 180) if motion_enabled else 200
        self.animation_job = self.after(delay, self._animate_scene)

    def _animate_companion(self, elapsed: float, sleepiness: float) -> None:
        """Animate the transparent corner scene without allocating new canvas items."""
        canvas = self.companion_canvas
        if canvas is None:
            return

        motion_enabled = not self.reduced_motion.get()
        target_progress = max(0.0, min(1.0, 1.0 - self.remaining_fraction))
        self.companion_visual_progress += (target_progress - self.companion_visual_progress) * 0.24
        if abs(target_progress - self.companion_visual_progress) < 0.00001:
            self.companion_visual_progress = target_progress
        progress = self.companion_visual_progress
        dream_pulse = (math.sin(elapsed * 0.72) + 1.0) / 2.0 if motion_enabled else 0.5
        canvas.itemconfigure(self.companion_dream, outline=blend_color("#7164C4", self.ACCENT_LIGHT, 0.35 + dream_pulse * 0.25))
        glow_color = blend_color("#3B4777", self.ACCENT_LIGHT, 0.12 + dream_pulse * 0.16)
        for glow in self.companion_time_glows:
            canvas.itemconfigure(glow, fill=glow_color)

        sheep_elapsed = elapsed if motion_enabled else 0.0
        for index, (sheep, (x, y, active)) in enumerate(zip(self.companion_sheep, sheep_loader_positions(progress, sheep_elapsed, len(self.companion_sheep)))):
            self._position_companion_sheep(index, sheep, x, y, active, sheep_elapsed)

        reaction_age = elapsed - self.bot_reaction_started
        frame = robot_motion_frame(
            elapsed=elapsed,
            sleepiness=sleepiness,
            reaction=self.bot_reaction,
            reaction_age=reaction_age,
            reaction_duration=self.bot_reaction_duration,
            tickle_remaining=self.bot_tickle_until - elapsed,
            tickle_intensity=self.bot_tickle_intensity,
            motion_enabled=motion_enabled,
        )
        if abs(frame.gaze_x) > 0.05 or abs(frame.gaze_y) > 0.05:
            target_gaze_dx, target_gaze_dy = frame.gaze_x, frame.gaze_y
        else:
            try:
                pointer_x = canvas.winfo_pointerx() - canvas.winfo_rootx()
                pointer_y = canvas.winfo_pointery() - canvas.winfo_rooty()
                pointer_x = (pointer_x - COMPANION_RIG_ORIGIN[0]) / COMPANION_RIG_SCALE
                pointer_y = (pointer_y - COMPANION_RIG_ORIGIN[1]) / COMPANION_RIG_SCALE
            except tk.TclError:
                pointer_x, pointer_y = PHOTO_FACE_CENTER
            gaze_dx = pointer_x - (PHOTO_FACE_CENTER[0] + frame.head_x)
            gaze_dy = pointer_y - (PHOTO_FACE_CENTER[1] + frame.head_y)
            gaze_length = max(1.0, math.hypot(gaze_dx, gaze_dy))
            gaze_scale = min(2.8, gaze_length / 40.0) / gaze_length
            target_gaze_dx = gaze_dx * gaze_scale * (1.0 - sleepiness)
            target_gaze_dy = gaze_dy * gaze_scale * (1.0 - sleepiness)
        active_gesture = elapsed < self.bot_tickle_until or 0.0 <= reaction_age < self.bot_reaction_duration
        gaze_step = gaze_ease(33.0 if active_gesture else 66.0) if motion_enabled else 1.0
        self.companion_gaze_x += (target_gaze_dx - self.companion_gaze_x) * gaze_step
        self.companion_gaze_y += (target_gaze_dy - self.companion_gaze_y) * gaze_step
        self._render_robot_surface("companion", frame, self.companion_gaze_x, self.companion_gaze_y, elapsed, sleepiness, motion_enabled)

    def _position_companion_sheep(self, index: int, sheep: tuple[int, ...], x: float, y: float, active: bool, elapsed: float = 0.0) -> None:
        """Move one pooled cartoon sheep to a new loading-bar position."""
        canvas = self.companion_canvas
        if canvas is None:
            return
        if self.companion_sheep_image is not None and index < len(self.companion_sheep_sprites):
            sprite = self.companion_sheep_sprites[index]
            canvas.coords(sprite, x, y - 2)
            canvas.itemconfigure(sprite, state="normal")
            for item in sheep:
                canvas.itemconfigure(item, state="hidden")
            self.companion_sheep_active[index] = active
            return
        body, wool_left, wool_top, wool_right, head, ear, front_leg, back_leg = sheep
        canvas.coords(body, x - 10, y - 8, x + 9, y + 6)
        canvas.coords(wool_left, x - 12, y - 7, x - 2, y + 3)
        canvas.coords(wool_top, x - 5, y - 12, x + 6, y - 2)
        canvas.coords(wool_right, x + 2, y - 9, x + 12, y + 2)
        canvas.coords(head, x + 7, y - 5, x + 15, y + 4)
        canvas.coords(ear, x + 10, y - 4, x + 16, y - 8)
        running = active and y > 68
        leg_swing = math.sin(elapsed * 10.0 + index * 1.7) * 3 if running else (3 if active else 0)
        canvas.coords(front_leg, x + 5, y + 4, x + 8 + leg_swing, y + 10)
        canvas.coords(back_leg, x - 6, y + 4, x - 8 - leg_swing, y + 10)
        if self.companion_sheep_active[index] is not active:
            wool = "#FFFDFD" if active else "#F1EEFF"
            outline = "#BDF5FF" if active else "#B9B2E7"
            canvas.itemconfigure(body, fill=wool, outline=outline, width=2 if active else 1)
            for item in (wool_left, wool_top, wool_right):
                canvas.itemconfigure(item, fill=wool)
            self.companion_sheep_active[index] = active

    @property
    def all_presets(self) -> dict[str, int]:
        return {**DEFAULT_PRESETS, **self.custom_presets, **self.session_presets}

    def _refresh_preset_list(self, select: str | None = None) -> None:
        custom_names = set(self.custom_presets) | set(self.session_presets)
        values = list(DEFAULT_PRESETS) + sorted(custom_names, key=str.casefold)
        if select in values:
            self.selected_preset.set(select)
        elif self.selected_preset.get() not in values:
            self.selected_preset.set("1 hour")
        if self.preset_menu_open:
            self._populate_preset_menu()
        self._update_preview()

    def _update_preview(self) -> None:
        name = self.selected_preset.get()
        minutes = self.all_presets.get(name, 60)
        self._fit_selector_name()
        self.preset_selector.itemconfigure(self.selector_detail, text=format_minutes(minutes))
        if not self.state.running:
            self.time_text.set(format_duration(minutes * 60))
            self.timer_canvas.itemconfigure(self.timer_text_id, text=self.time_text.get())
            for text_glow in self.timer_glow_ids:
                self.timer_canvas.itemconfigure(text_glow, text=self.time_text.get())
            self.timer_canvas.itemconfigure(self.progress_arc, extent=0)
            self.remaining_fraction = 1.0
        is_custom = name in self.custom_presets or name in self.session_presets
        self.remove_button.configure(state="normal" if is_custom and not self.state.running else "disabled")

    def accept_custom_timer(self, name: str, minutes: int, should_save: bool) -> None:
        if name in DEFAULT_PRESETS:
            name = f"{name} (custom)"
        if should_save:
            self.session_presets.pop(name, None)
            self.custom_presets[name] = minutes
            try:
                save_custom_presets(self.preset_path, self.custom_presets)
            except OSError as exc:
                messagebox.showwarning("Preset not saved", f"This timer will work now, but the preset could not be saved.\n\n{exc}", parent=self)
        else:
            # Session-only custom timers still appear in the list until the app closes.
            self.session_presets[name] = minutes
        self._refresh_preset_list(select=name)
        self.status_text.set(f"Custom timer ready: {format_minutes(minutes)}.")

    def remove_selected_preset(self) -> None:
        name = self.selected_preset.get()
        if name not in self.custom_presets and name not in self.session_presets:
            return
        remaining = {key: value for key, value in self.custom_presets.items() if key != name}
        if name in self.custom_presets:
            try:
                save_custom_presets(self.preset_path, remaining)
            except OSError as exc:
                messagebox.showerror("Could not remove preset", str(exc), parent=self)
                return
        self.custom_presets = remaining
        self.session_presets.pop(name, None)
        self._refresh_preset_list(select="1 hour")
        self.status_text.set("Custom preset removed.")

    def start_timer(self) -> None:
        if self.state.running:
            return
        minutes = self.all_presets.get(self.selected_preset.get())
        if minutes is None:
            return
        if self._testing_sound:
            self._stop_sound()
        self._close_preset_menu()
        if self.custom_panel_visible:
            if self.panel_job:
                try:
                    self.after_cancel(self.panel_job)
                except tk.TclError:
                    pass
                self.panel_job = None
            self.custom_panel.place_forget()
            self.custom_panel_visible = False
        self.state.start(minutes * 60)
        keep_system_awake(True)
        self.start_button.configure(state="disabled", text="Timer is drifting…", pulse=False)
        self.cancel_button.configure(state="normal", pulse=True)
        self.preset_selector_enabled = False
        self.preset_selector.configure(cursor="arrow")
        self.preset_selector.itemconfigure(self.selector_bg, fill="#152036", outline="#26344B")
        self.custom_button.configure(state="disabled")
        self.remove_button.configure(state="disabled")
        self.preview_button.configure(state="disabled", pulse=False)
        self.companion_button.configure(state="normal", pulse=True)
        self.status_text.set("Sleep timer is running")
        self.detail_text.set("Minimize to see the robot and time.")
        self._tick()

    def start_stream_deck_timer(self, minutes: int) -> None:
        """Start a session-only timer and reveal the corner companion."""
        if not 1 <= minutes <= 1440:
            raise ValueError("Stream Deck duration must be from 1 to 1440 minutes")
        self.accept_custom_timer(f"Stream Deck {minutes} min", minutes, False)
        self.start_timer()
        self.enter_companion_mode()

    def _tick(self) -> None:
        if not self.state.running:
            return
        remaining = self.state.remaining()
        self.time_text.set(format_duration(remaining))
        self.timer_canvas.itemconfigure(self.timer_text_id, text=self.time_text.get())
        for text_glow in self.timer_glow_ids:
            self.timer_canvas.itemconfigure(text_glow, text=self.time_text.get())
        if self.companion_canvas is not None:
            self.companion_canvas.itemconfigure(self.companion_time_id, text=self.time_text.get())
            self.companion_canvas.itemconfigure(self.companion_time_shadow, text=self.time_text.get())
            for glow in self.companion_time_glows:
                self.companion_canvas.itemconfigure(glow, text=self.time_text.get())
        fraction = remaining / self.state.total_seconds if self.state.total_seconds else 0
        self.remaining_fraction = fraction
        self.timer_canvas.itemconfigure(self.progress_arc, extent=-359.9 * fraction)

        if 0 < remaining <= FINAL_WARNING_SECONDS and not self.state.warning_started:
            self.state.warning_started = True
            self.status_text.set("Shutdown is one minute away")
            self.detail_text.set("Cancel now to keep the computer on.")
            self.timer_canvas.itemconfigure(self.progress_arc, outline=self.GREEN)
            if self.sound_enabled.get():
                self._play_sound(loop=True)

        if remaining <= 0:
            self._finish_timer()
            return
        self.tick_job = self.after(250, self._tick)

    def cancel_timer(self) -> None:
        if not self.state.running:
            return
        if self.tick_job:
            self.after_cancel(self.tick_job)
            self.tick_job = None
        self.state.cancel()
        keep_system_awake(False)
        self._stop_sound()
        self._reset_controls()
        self.status_text.set("Timer cancelled. Your computer will stay on.")
        self.detail_text.set("Choose another duration whenever you're ready.")

    def _finish_timer(self) -> None:
        self.tick_job = None
        self.state.cancel()
        keep_system_awake(False)
        self._stop_sound()
        self.status_text.set("Requesting Windows shutdown…")
        self.detail_text.set("No confirmation is needed; open apps will be closed.")
        self.update_idletasks()
        ok, detail = request_windows_shutdown()
        if not ok:
            self._reset_controls()
            self.status_text.set("Windows did not start the shutdown.")
            self.detail_text.set(self._fit_dock_detail(detail))
            messagebox.showerror("Shutdown could not start", detail, parent=self)

    def _fit_dock_detail(self, detail: str) -> str:
        """Keep a useful shutdown error visible in the fixed-height dock."""
        font = tkfont.Font(root=self, font=(SOFT_FONT, -12))
        width = max(120, self.status_dock.winfo_width() - 24)
        return fit_canvas_text(" ".join(detail.split()), font, width)

    def _reset_controls(self) -> None:
        if self.companion_active:
            self.exit_companion_mode()
        self.start_button.configure(state="normal", text="Start sleep timer  ✦", pulse=True)
        self.cancel_button.configure(state="disabled", pulse=False)
        self.preset_selector_enabled = True
        self.preset_selector.configure(cursor="hand2")
        self.preset_selector.itemconfigure(self.selector_bg, fill="#17243D", outline="#344867")
        self.custom_button.configure(state="normal")
        self.preview_button.configure(state="normal")
        self.companion_button.configure(state="disabled", pulse=False)
        self.timer_canvas.itemconfigure(self.progress_arc, outline=self.ACCENT, extent=0)
        self._update_preview()

    def _ensure_sound(self) -> bool:
        if winsound is None:
            return False
        try:
            if not self.sound_path.exists():
                create_gentle_sound(self.sound_path)
            return True
        except OSError:
            return False

    def _play_sound(self, loop: bool) -> None:
        if not self._ensure_sound():
            return
        flags = winsound.SND_FILENAME | winsound.SND_ASYNC
        if loop:
            flags |= winsound.SND_LOOP
        try:
            winsound.PlaySound(str(self.sound_path), flags)
        except RuntimeError:
            pass

    def _stop_sound(self) -> None:
        self._testing_sound = False
        if self.preview_job:
            try:
                self.after_cancel(self.preview_job)
            except tk.TclError:
                pass
            self.preview_job = None
        if winsound is not None:
            try:
                winsound.PlaySound(None, 0)
            except RuntimeError:
                pass
        if hasattr(self, "preview_button") and self.preview_button.winfo_exists():
            self.preview_button.configure(text="Preview soothing sound", pulse=False)

    def preview_sound(self) -> None:
        if self._testing_sound:
            self._stop_sound()
            self.status_text.set("Sound preview stopped.")
            self.preview_button.configure(text="Preview soothing sound", pulse=False)
            return
        self._testing_sound = True
        self._play_sound(loop=True)
        self.status_text.set("Previewing a soft rising night pulse…")
        self.preview_button.configure(text="Stop preview", pulse=True)
        self.preview_job = self.after(6000, self._end_preview)

    def _end_preview(self) -> None:
        self.preview_job = None
        if self._testing_sound:
            self._stop_sound()
            self.status_text.set("Sound preview complete.")
            self.preview_button.configure(text="Preview soothing sound", pulse=False)

    def on_close(self) -> None:
        if self.state.running and not messagebox.askyesno(
            "Cancel the timer?",
            "Closing Drift Off will cancel the active sleep timer. Close anyway?",
            parent=self,
        ):
            return
        if self.tick_job:
            self.after_cancel(self.tick_job)
        if self.animation_job:
            self.after_cancel(self.animation_job)
            self.animation_job = None
        if self.selector_job:
            self.after_cancel(self.selector_job)
            self.selector_job = None
        if self.panel_job:
            self.after_cancel(self.panel_job)
            self.panel_job = None
        if self.resize_job:
            self.after_cancel(self.resize_job)
            self.resize_job = None
        if self.left_scroll_sync_job:
            self.after_cancel(self.left_scroll_sync_job)
            self.left_scroll_sync_job = None
        if self.custom_scroll_sync_job:
            self.after_cancel(self.custom_scroll_sync_job)
            self.custom_scroll_sync_job = None
        if self.companion_click_job:
            self.after_cancel(self.companion_click_job)
            self.companion_click_job = None
        self.state.cancel()
        keep_system_awake(False)
        self._stop_sound()
        self.destroy()


def parse_launch_minutes(arguments: list[str]) -> int | None:
    return parse_launch_request(arguments)[0]


def parse_launch_request(arguments: list[str]) -> tuple[int | None, str | None, int | None]:
    if not arguments:
        return None, None, None
    if len(arguments) not in (2, 4, 6) or arguments[0] != "--stream-deck-start-minutes" or not arguments[1].isdecimal():
        raise ValueError("Expected --stream-deck-start-minutes followed by whole minutes")
    minutes = int(arguments[1])
    if not 1 <= minutes <= 1440:
        raise ValueError("Stream Deck duration must be from 1 to 1440 minutes")
    request_id = None
    deadline_ms = None
    if len(arguments) >= 4:
        request_id = arguments[3]
        if arguments[2] != "--stream-deck-request-id" or len(request_id) != 32 or any(char not in "0123456789abcdef" for char in request_id):
            raise ValueError("Invalid Stream Deck request identifier")
    if len(arguments) == 6:
        if arguments[4] != "--stream-deck-deadline-ms" or not arguments[5].isdecimal():
            raise ValueError("Invalid Stream Deck request deadline")
        deadline_ms = int(arguments[5])
        if deadline_ms <= 0:
            raise ValueError("Invalid Stream Deck request deadline")
    return minutes, request_id, deadline_ms


def write_stream_deck_ack(request_id: str | None, success: bool) -> None:
    if request_id is None:
        return
    try:
        folder = app_data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"streamdeck-ack-{request_id}.txt").write_text("OK" if success else "NO", encoding="ascii")
    except OSError:
        pass


def install_stream_deck_plugin() -> bool:
    """Install the bundled local plugin beside Stream Deck's other plugins."""
    if not getattr(sys, "frozen", False) or sys.platform != "win32":
        return False
    source = resource_path("streamdeck/com.driftoff.timer.sdPlugin")
    destination_root = Path(os.environ.get("APPDATA", "")) / "Elgato/StreamDeck/Plugins"
    if not source.is_dir() or not destination_root.is_dir():
        return False
    try:
        shutil.copytree(source, destination_root / source.name, dirs_exist_ok=True)
        folder = app_data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        exe = Path(sys.executable).resolve()
        digest = hashlib.sha256(exe.read_bytes()).hexdigest()
        (folder / "streamdeck-app-capability.json").write_text(
            json.dumps({"protocol": 2, "sha256": digest}), encoding="utf-8"
        )
        path_file = folder / "streamdeck-app-path.txt"
        path_file.write_text(str(exe), encoding="utf-8")
        return True
    except OSError:
        return False


STREAM_DECK_PORT = 39742


def stream_deck_request_expired(deadline_ms: int | None) -> bool:
    return deadline_ms is not None and time.time_ns() // 1_000_000 >= deadline_ms


def disarm_stream_deck_timer(app: SleepTimerApp) -> None:
    """Do not leave a shutdown deadline armed if UI cancellation fails."""
    try:
        app.cancel_timer()
    except Exception:
        app.state.cancel()
        keep_system_awake(False)


def run_stream_deck_request(app: SleepTimerApp, minutes: int, expired=lambda: False) -> bool:
    """Only acknowledge a timer when its companion is visible and the request is live."""
    if expired():
        return False
    try:
        if app.state.running:
            disarm_stream_deck_timer(app)
        if app.companion_active:
            app.exit_companion_mode()
        if expired():
            return False
        app.start_stream_deck_timer(minutes)
        success = bool(app.state.running and app.companion_active and not expired())
    except Exception:
        success = False
    if not success and app.state.running:
        disarm_stream_deck_timer(app)
    return success


@dataclass
class StreamDeckCommand:
    minutes: int
    deadline_ms: int | None
    completed: threading.Event = field(default_factory=threading.Event)
    cancelled: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    result: bool = False

    def expired(self) -> bool:
        return self.cancelled.is_set() or stream_deck_request_expired(self.deadline_ms)


def forward_stream_deck_timer(minutes: int, deadline_ms: int | None = None) -> bool:
    if stream_deck_request_expired(deadline_ms):
        return False
    try:
        token = (app_data_dir() / "streamdeck-token.txt").read_text(encoding="ascii")
        with socket.create_connection(("127.0.0.1", STREAM_DECK_PORT), timeout=2) as connection:
            connection.settimeout(5)
            payload = f"{token}:{minutes}"
            if deadline_ms is not None:
                payload += f":{deadline_ms}"
            connection.sendall(f"{payload}\n".encode("ascii"))
            return connection.recv(16) == b"OK\n"
    except (OSError, UnicodeError):
        return False


def handle_stream_deck_connection(connection: socket.socket, token: str,
                                  commands: queue.Queue[StreamDeckCommand]) -> None:
    connection.settimeout(2)
    raw = connection.recv(256).decode("ascii", errors="replace").strip()
    parts = raw.split(":")
    secret = parts[0]
    duration = parts[1] if len(parts) > 1 else ""
    deadline = parts[2] if len(parts) > 2 else None
    if (len(parts) in (2, 3) and secrets.compare_digest(secret, token)
            and duration.isdecimal() and 1 <= int(duration) <= 1440
            and (deadline is None or deadline.isdecimal())):
        command = StreamDeckCommand(int(duration), int(deadline) if deadline else None)
        if not command.expired():
            commands.put(command)
            command.completed.wait(3)
        with command.lock:
            if not command.completed.is_set():
                command.cancelled.set()
            success = command.completed.is_set() and command.result
        connection.sendall(b"OK\n" if success else b"NO\n")
    else:
        connection.sendall(b"NO\n")


def serve_stream_deck_commands(commands: queue.Queue[StreamDeckCommand]) -> None:
    token = secrets.token_hex(32)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1", STREAM_DECK_PORT))
            server.listen(2)
            folder = app_data_dir()
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "streamdeck-token.txt").write_text(token, encoding="ascii")
            while True:
                with server.accept()[0] as connection:
                    try:
                        handle_stream_deck_connection(connection, token, commands)
                    except OSError:
                        # A disconnected launcher must not stop future button presses.
                        continue
    except OSError:
        return


def main(arguments: list[str] | None = None) -> int:
    launch_arguments = sys.argv[1:] if arguments is None else arguments
    if launch_arguments == ["--stream-deck-register"]:
        return 0 if install_stream_deck_plugin() else 2
    try:
        minutes, request_id, deadline_ms = parse_launch_request(launch_arguments)
    except ValueError:
        return 2
    if stream_deck_request_expired(deadline_ms):
        write_stream_deck_ack(request_id, False)
        return 2
    mutex = None
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        mutex = kernel32.CreateMutexW(None, False, "Local\\DriftOffTimerApp")
        if mutex and kernel32.GetLastError() == 183:
            kernel32.CloseHandle(mutex)
            forwarded = minutes is not None and forward_stream_deck_timer(minutes, deadline_ms)
            write_stream_deck_ack(request_id, forwarded)
            return 0 if forwarded else 2
    try:
        set_windows_app_identity()
        install_stream_deck_plugin()
        app = SleepTimerApp()
        commands: queue.Queue[StreamDeckCommand] = queue.Queue()
        threading.Thread(target=serve_stream_deck_commands, args=(commands,), daemon=True).start()
        def poll_commands() -> None:
            try:
                while True:
                    command = commands.get_nowait()
                    success = run_stream_deck_request(app, command.minutes, command.expired)
                    with command.lock:
                        if success and command.expired():
                            disarm_stream_deck_timer(app)
                            success = False
                        command.result = success
                        command.completed.set()
            except queue.Empty:
                pass
            app.after(100, poll_commands)
        app.after(100, poll_commands)
        if minutes is not None:
            def start_requested_timer() -> None:
                success = run_stream_deck_request(app, minutes, lambda: stream_deck_request_expired(deadline_ms))
                write_stream_deck_ack(request_id, success)
            app.after_idle(start_requested_timer)
        app.mainloop()
        return 0
    finally:
        if mutex:
            ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    raise SystemExit(main())
