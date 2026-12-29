import inspect
import json
import math
import re
import socket
import struct
import tempfile
import threading
import tkinter as tk
import unittest
import wave
import zlib
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import app
from tools.capture_safety import disarm_shutdown_for_capture, refresh_timer_for_capture
from app import (
    MAIN_RIG_ANCHORS,
    COMPANION_STAR_POINTS,
    MAIN_TIMER_DETAIL_Y,
    MAIN_TIMER_LABEL_Y,
    MAIN_TIMER_TEXT_Y,
    MAX_PRESET_NAME_LENGTH,
    TimerState,
    arm_pose_offset,
    blend_color,
    companion_robot_hit,
    clamp_visible_position,
    bounded_corner_geometry,
    corner_geometry,
    countdown_sleepiness,
    create_gentle_sound,
    format_duration,
    format_minutes,
    gaze_ease,
    load_custom_presets,
    robot_blink_openness,
    robot_motion_frame,
    save_custom_presets,
    sheep_loader_positions,
)

ASSET_ROOT = Path(app.__file__).resolve().parent / "assets"


class StreamDeckLaunchTests(unittest.TestCase):
    def test_launch_minutes_are_bounded(self):
        self.assertEqual(app.parse_launch_minutes([]), None)
        self.assertEqual(app.parse_launch_minutes(["--stream-deck-start-minutes", "30"]), 30)
        for value in ("0", "1441", "abc"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                app.parse_launch_minutes(["--stream-deck-start-minutes", value])
        self.assertEqual(app.main(["--stream-deck-start-minutes", "0"]), 2)
        self.assertEqual(app.parse_launch_request(["--stream-deck-start-minutes", "60", "--stream-deck-request-id", "a" * 32]), (60, "a" * 32, None))
        self.assertEqual(app.parse_launch_request(["--stream-deck-start-minutes", "60", "--stream-deck-request-id", "a" * 32, "--stream-deck-deadline-ms", "123"]), (60, "a" * 32, 123))
        with self.assertRaises(ValueError):
            app.parse_launch_request(["--stream-deck-start-minutes", "60", "--stream-deck-request-id", "../bad"])
        with self.assertRaises(ValueError):
            app.parse_launch_request(["--stream-deck-start-minutes", "60", "--stream-deck-request-id", "a" * 32, "--stream-deck-deadline-ms", "bad"])

    def test_first_run_creates_plugin_path_and_acknowledgement(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "bundled-plugin"
            source.mkdir()
            (source / "manifest.json").write_text("{}", encoding="utf-8")
            plugins = root / "Roaming/Elgato/StreamDeck/Plugins"
            plugins.mkdir(parents=True)
            data = root / "Local/DriftOffTimer"
            with mock.patch.object(app.sys, "platform", "win32"), mock.patch.object(app.sys, "frozen", True, create=True), mock.patch.object(app, "resource_path", return_value=source), mock.patch.object(app, "app_data_dir", return_value=data), mock.patch.dict(app.os.environ, {"APPDATA": str(root / "Roaming")}):
                self.assertTrue(app.install_stream_deck_plugin())
                self.assertTrue((data / "streamdeck-app-path.txt").exists())
                capability = json.loads((data / "streamdeck-app-capability.json").read_text(encoding="utf-8"))
                self.assertEqual(capability["protocol"], 2)
                self.assertEqual(capability["sha256"], app.hashlib.sha256(Path(app.sys.executable).read_bytes()).hexdigest())
                self.assertTrue((plugins / source.name / "manifest.json").exists())
                app.write_stream_deck_ack("a" * 32, True)
                self.assertEqual((data / ("streamdeck-ack-" + "a" * 32 + ".txt")).read_text(encoding="ascii"), "OK")

    def test_headless_registration_does_not_construct_app(self):
        with mock.patch.object(app, "install_stream_deck_plugin", return_value=True) as install, mock.patch.object(app, "SleepTimerApp") as window:
            self.assertEqual(app.main(["--stream-deck-register"]), 0)
            install.assert_called_once_with()
            window.assert_not_called()
        with mock.patch.object(app, "install_stream_deck_plugin", return_value=False), mock.patch.object(app, "SleepTimerApp") as window:
            self.assertEqual(app.main(["--stream-deck-register"]), 2)
            window.assert_not_called()

    def test_stream_deck_uses_existing_start_and_companion_paths(self):
        target = mock.Mock()
        app.SleepTimerApp.start_stream_deck_timer(target, 30)
        target.accept_custom_timer.assert_called_once_with("Stream Deck 30 min", 30, False)
        target.start_timer.assert_called_once_with()
        target.enter_companion_mode.assert_called_once_with()
        with self.assertRaises(ValueError):
            app.SleepTimerApp.start_stream_deck_timer(target, 0)

    def test_failed_companion_transition_cancels_started_timer(self):
        target = mock.Mock()
        target.state.running = False
        target.companion_active = False
        def partial_start(_minutes):
            target.state.running = True
            raise RuntimeError("companion unavailable")
        target.start_stream_deck_timer.side_effect = partial_start
        def cancel():
            target.state.running = False
        target.cancel_timer.side_effect = cancel
        self.assertFalse(app.run_stream_deck_request(target, 60))
        target.cancel_timer.assert_called_once_with()
        self.assertFalse(target.state.running)

    def test_failed_ui_cancellation_still_disarms_shutdown(self):
        target = mock.Mock()
        target.state.running = True
        target.cancel_timer.side_effect = RuntimeError("window closed")
        with mock.patch.object(app, "keep_system_awake") as keep_awake:
            app.disarm_stream_deck_timer(target)
        target.state.cancel.assert_called_once_with()
        keep_awake.assert_called_once_with(False)

    def test_expired_request_preserves_existing_timer(self):
        target = mock.Mock()
        target.state.running = True
        target.companion_active = True
        self.assertFalse(app.run_stream_deck_request(target, 60, lambda: True))
        target.cancel_timer.assert_not_called()
        target.start_stream_deck_timer.assert_not_called()

    def test_request_expiring_during_start_cancels_timer(self):
        target = mock.Mock()
        target.state.running = False
        target.companion_active = False
        checks = iter((False, False, True))
        def partial_start(_minutes):
            target.state.running = True
            target.companion_active = True
        target.start_stream_deck_timer.side_effect = partial_start
        target.cancel_timer.side_effect = lambda: setattr(target.state, "running", False)
        self.assertFalse(app.run_stream_deck_request(target, 60, lambda: next(checks)))
        target.cancel_timer.assert_called_once_with()

    def test_expired_cli_returns_without_constructing_window(self):
        with mock.patch.object(app, "SleepTimerApp") as window, mock.patch.object(app, "write_stream_deck_ack") as ack:
            self.assertEqual(app.main(["--stream-deck-start-minutes", "60", "--stream-deck-request-id", "a" * 32, "--stream-deck-deadline-ms", "1"]), 2)
        window.assert_not_called()
        ack.assert_called_once_with("a" * 32, False)

    def test_existing_instance_command_requires_valid_token(self):
        with tempfile.TemporaryDirectory() as folder:
            commands = __import__("queue").Queue()
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            with mock.patch.object(app, "app_data_dir", return_value=Path(folder)), mock.patch.object(app, "STREAM_DECK_PORT", port):
                thread = threading.Thread(target=app.serve_stream_deck_commands, args=(commands,), daemon=True)
                thread.start()
                token_file = Path(folder) / "streamdeck-token.txt"
                for _ in range(100):
                    if token_file.exists():
                        break
                    threading.Event().wait(.01)
                self.assertTrue(token_file.exists())
                def acknowledge():
                    command = commands.get(timeout=2)
                    self.assertEqual(command.minutes, 30)
                    with command.lock:
                        command.result = True
                        command.completed.set()
                worker = threading.Thread(target=acknowledge)
                worker.start()
                self.assertTrue(app.forward_stream_deck_timer(30))
                worker.join(timeout=2)
                self.assertFalse(app.forward_stream_deck_timer(0))

    def test_forwarded_request_is_cancelled_after_server_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            commands = __import__("queue").Queue()
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            with mock.patch.object(app, "app_data_dir", return_value=Path(folder)), mock.patch.object(app, "STREAM_DECK_PORT", port):
                threading.Thread(target=app.serve_stream_deck_commands, args=(commands,), daemon=True).start()
                token_file = Path(folder) / "streamdeck-token.txt"
                for _ in range(100):
                    if token_file.exists():
                        break
                    threading.Event().wait(.01)
                self.assertTrue(token_file.exists())
                self.assertFalse(app.forward_stream_deck_timer(60))
                command = commands.get_nowait()
                self.assertTrue(command.cancelled.is_set())
                target = mock.Mock()
                target.state.running = True
                self.assertFalse(app.run_stream_deck_request(target, command.minutes, command.expired))
                target.cancel_timer.assert_not_called()
                target.start_stream_deck_timer.assert_not_called()


def png_size(name):
    """Read PNG dimensions from the IHDR chunk (stdlib only)."""
    with (ASSET_ROOT / name).open("rb") as stream:
        header = stream.read(24)
    return struct.unpack(">II", header[16:24])


def decode_rgba_png(name):
    """Minimal stdlib RGBA PNG decoder for alpha/pixel assertions on the generated art."""
    data = (ASSET_ROOT / name).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{name} is not a PNG")
    offset = 8
    idat = bytearray()
    width = height = 0
    while offset < len(data):
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        kind = data[offset + 4 : offset + 8]
        chunk = data[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if kind == b"IHDR":
            width, height, depth, color_type, _compression, _filtering, interlace = struct.unpack(">IIBBBBB", chunk)
            if (depth, color_type, interlace) != (8, 6, 0):
                raise ValueError(f"unsupported PNG layout in {name}: {depth}/{color_type}/{interlace}")
        elif kind == b"IDAT":
            idat.extend(chunk)
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width * 4
    rows = []
    previous = bytearray(stride)
    position = 0
    for _y in range(height):
        filter_type = raw[position]
        position += 1
        row = bytearray(raw[position : position + stride])
        position += stride
        if filter_type == 1:
            for i in range(4, stride):
                row[i] = (row[i] + row[i - 4]) & 0xFF
        elif filter_type == 2:
            for i in range(stride):
                row[i] = (row[i] + previous[i]) & 0xFF
        elif filter_type == 3:
            for i in range(stride):
                left = row[i - 4] if i >= 4 else 0
                row[i] = (row[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(stride):
                left = row[i - 4] if i >= 4 else 0
                up = previous[i]
                upper_left = previous[i - 4] if i >= 4 else 0
                estimate = left + up - upper_left
                pa, pb, pc = abs(estimate - left), abs(estimate - up), abs(estimate - upper_left)
                chosen = left if (pa <= pb and pa <= pc) else up if pb <= pc else upper_left
                row[i] = (row[i] + chosen) & 0xFF
        elif filter_type != 0:
            raise ValueError(f"unsupported PNG filter {filter_type} in {name}")
        rows.append(row)
        previous = row

    def pixel(x, y):
        start = x * 4
        row = rows[y]
        return row[start], row[start + 1], row[start + 2], row[start + 3]

    return width, height, pixel


def frame_at(
    reaction,
    age,
    *,
    duration=None,
    sleepiness=0.04,
    motion=True,
    elapsed=0.0,
    tickle=0.0,
    tickle_intensity=0.0,
):
    if duration is None:
        duration = sum(app.REACTION_DURATION_RANGES[reaction]) / 2.0 if reaction >= 0 else 2.0
    return robot_motion_frame(
        elapsed=elapsed,
        sleepiness=sleepiness,
        reaction=reaction,
        reaction_age=age,
        reaction_duration=duration,
        tickle_remaining=tickle,
        tickle_intensity=tickle_intensity,
        motion_enabled=motion,
    )


def rotate_point(x, y, tilt, head_x=0.0, head_y=0.0):
    rx, ry = app.rotate_face_point(x, y, tilt)
    return rx + head_x, ry + head_y


def ear_pod_points():
    """Reference ear pod (130..152, 140..176) scaled with the head assembly."""
    x1, y1 = app.scale_head_point(130.0, 140.0)
    x2, y2 = app.scale_head_point(152.0, 176.0)
    return app.rounded_pairs(x1, y1, x2, y2, 9.0 * app.HEAD_SCALE)


def ear_pod_bounds(tilt, head_x, head_y):
    xs, ys = [], []
    for x, y in ear_pod_points():
        rx, ry = rotate_point(x, y, tilt, head_x, head_y)
        xs.append(rx)
        ys.append(ry)
    return min(xs), min(ys), max(xs), max(ys)


def boxes_overlap(first, second):
    return not (first[2] <= second[0] or second[2] <= first[0] or first[3] <= second[1] or second[3] <= first[1])


class FormattingTests(unittest.TestCase):
    def test_formats_countdown(self):
        self.assertEqual(format_duration(0), "00:00:00")
        self.assertEqual(format_duration(3661), "01:01:01")

    def test_formats_minutes(self):
        self.assertEqual(format_minutes(1), "1 minute")
        self.assertEqual(format_minutes(45), "45 minutes")
        self.assertEqual(format_minutes(60), "1 hour")
        self.assertEqual(format_minutes(135), "2h 15m")

    def test_animation_helpers(self):
        self.assertEqual(blend_color("#000000", "#FFFFFF", 0.5), "#808080")
        self.assertEqual(blend_color("#123456", "#FFFFFF", -1), "#123456")
        self.assertAlmostEqual(countdown_sleepiness(100, 100), 0.08)
        self.assertEqual(countdown_sleepiness(0, 100), 1.0)
        # Two 33 ms companion samples should converge like one 66 ms idle sample.
        two_fast_steps = 1.0 - (1.0 - gaze_ease(33.0)) ** 2
        self.assertAlmostEqual(two_fast_steps, gaze_ease(66.0), places=7)

    def test_robot_blink_varies_and_eases_without_changing_proportions(self):
        self.assertEqual(robot_blink_openness(0.0, 0.0), 1.0)
        first_blink_midpoint = 4.2 - 0.12
        self.assertLess(robot_blink_openness(first_blink_midpoint, 0.0), 0.15)
        self.assertGreater(robot_blink_openness(4.3, 0.0), 0.95)
        self.assertLess(robot_blink_openness(0.0, 0.9), 0.2)

    def test_one_robot_motion_frame_drives_both_surfaces(self):
        frame = frame_at(0, 0.5, duration=2.0)
        self.assertTrue(frame.reacting)
        self.assertEqual(frame.right_pose, "right-wave-up")
        self.assertEqual(frame.left_pose, "base")
        head_anchor_x, head_anchor_y = MAIN_RIG_ANCHORS["head"]
        main_head = app.photo_rig_point("main", head_anchor_x + frame.head_x, head_anchor_y + frame.head_y)
        companion_head = app.photo_rig_point("companion", head_anchor_x + frame.head_x, head_anchor_y + frame.head_y)
        expected_companion = app.photo_rig_point("companion", *main_head)
        self.assertEqual(companion_head, expected_companion)

        still = frame_at(-1, 99.0, sleepiness=0.35, motion=False)
        self.assertFalse(still.reacting)
        self.assertEqual(still.breathe, 0.0)
        self.assertEqual(still.antenna_sway, 0.0)

        reduced_reaction = frame_at(5, 0.5, duration=2.0, sleepiness=0.35, motion=False)
        self.assertEqual(reduced_reaction.bounce, 0.0)
        self.assertEqual(reduced_reaction.tickle_wiggle, 0.0)
        self.assertEqual(reduced_reaction.wave, 0.0)
        self.assertEqual(reduced_reaction.notes, 0.0)
        self.assertEqual(reduced_reaction.breathe, 0.0)

    def test_main_countdown_coordinates_belong_to_its_own_panel(self):
        self.assertEqual((MAIN_TIMER_LABEL_Y, MAIN_TIMER_TEXT_Y, MAIN_TIMER_DETAIL_Y), (10, 66, 118))
        self.assertLess(MAIN_TIMER_LABEL_Y, MAIN_TIMER_TEXT_Y)
        self.assertLess(MAIN_TIMER_TEXT_Y, MAIN_TIMER_DETAIL_Y)
        self.assertLess(MAIN_TIMER_DETAIL_Y, app.MAIN_TIMER_DISPLAY_SIZE[1])
        self.assertGreaterEqual(app.MAIN_TIMER_DISPLAY_GAP, 8.0)
        self.assertEqual(countdown_sleepiness(50, 0), 0.0)

    def test_raised_head_and_antenna_attachment_are_canonical(self):
        self.assertEqual(MAIN_RIG_ANCHORS["head"], (207, 158))
        self.assertEqual(MAIN_RIG_ANCHORS["antenna"], (222, 122))
        self.assertEqual(MAIN_RIG_ANCHORS["bed"], (207, 218))
        self.assertEqual(MAIN_RIG_ANCHORS["torso"], (207, 206))
        self.assertEqual(MAIN_RIG_ANCHORS["blanket"], (207, 250))
        self.assertEqual(MAIN_RIG_ANCHORS["arm-left"], (172, 194))
        self.assertEqual(MAIN_RIG_ANCHORS["arm-right"], (242, 194))
        self.assertEqual(MAIN_RIG_ANCHORS["star"], (207, 215))
        self.assertEqual(app.HEAD_SCALE, 0.86)
        self.assertEqual(app.PHOTO_HEAD_BOUNDS, (156, 119, 258, 198))
        self.assertEqual(app.PHOTO_FACE_CENTER, (207, 157))
        self.assertEqual(app.COMPANION_RIG_SCALE, 220 / 210)
        self.assertEqual(app.COMPANION_RIG_ORIGIN, (-46.857142857142854, 36.76190476190476))
        self.assertEqual(app.photo_rig_point("companion", 207, 68), (170.0, 108.0))
        self.assertEqual(app.photo_rig_point("companion", 207, 278), (170.0, 328.0))

    def test_head_and_antenna_draw_in_front_of_arms(self):
        # Final staging: star under the arms, arms above torso/blanket, head + antenna on top.
        self.assertEqual(app.RIG_Z_ORDER, ("bed", "torso", "blanket", "star", "arm-left", "arm-right", "head", "antenna"))
        self.assertLess(app.RIG_Z_ORDER.index("torso"), app.RIG_Z_ORDER.index("arm-left"))
        self.assertLess(app.RIG_Z_ORDER.index("blanket"), app.RIG_Z_ORDER.index("arm-left"))
        self.assertLess(app.RIG_Z_ORDER.index("star"), app.RIG_Z_ORDER.index("arm-left"))
        self.assertLess(app.RIG_Z_ORDER.index("arm-left"), app.RIG_Z_ORDER.index("head"))
        self.assertLess(app.RIG_Z_ORDER.index("arm-right"), app.RIG_Z_ORDER.index("antenna"))
        # No render path raises arm items above the head or antenna.
        for method in (
            app.SleepTimerApp._render_robot_surface,
            app.SleepTimerApp._render_face,
            app.SleepTimerApp._render_effects,
            app.SleepTimerApp._render_bubble,
            app.SleepTimerApp._render_vector_robot,
            app.SleepTimerApp._animate_scene,
            app.SleepTimerApp._animate_companion,
        ):
            source = inspect.getsource(method)
            for line in source.splitlines():
                if "tag_raise" in line or "tag_lower" in line:
                    self.assertNotIn("arm", line, f"{method.__name__}: {line.strip()}")
                    self.assertNotIn("head", line, f"{method.__name__}: {line.strip()}")
        setup = inspect.getsource(app.SleepTimerApp._create_robot_surface)
        self.assertNotIn("tag_raise", setup)
        self.assertIn("for part in RIG_Z_ORDER", setup)

    def test_timer_display_is_separate_from_the_robot_scene(self):
        self.assertEqual((MAIN_TIMER_LABEL_Y, MAIN_TIMER_TEXT_Y, MAIN_TIMER_DETAIL_Y), (10, 66, 118))
        self.assertEqual(app.MAIN_TIMER_DISPLAY_SIZE, (180.0, 148.0))
        text_left, text_top, text_right, text_bottom = app.MAIN_TIMER_TEXT_BOX
        self.assertGreater(text_left, 0.0)
        self.assertLess(text_right, app.MAIN_TIMER_DISPLAY_SIZE[0])
        self.assertGreater(text_top, MAIN_TIMER_LABEL_Y + 4)
        self.assertLess(text_bottom, MAIN_TIMER_DETAIL_Y - 4)
        for width, height in ((780, 710), (900, 740), (1200, 900), (1800, 1480)):
            layout = app.main_layout(width, height)
            timer, scene = layout["timer_display"], layout["scene"]
            self.assertGreater(timer[2] - timer[0], 180.0)
            self.assertGreater(timer[3] - timer[1], 148.0)
            self.assertAlmostEqual((timer[0] + timer[2]) / 2.0, (scene[0] + scene[2]) / 2.0)
            self.assertEqual(timer[3] - app.MAIN_TIMER_ROBOT_OVERLAP, scene[1])
            self.assertGreaterEqual(timer[1], layout["header_bottom"] + app.MAIN_TIMER_DISPLAY_GAP)
            self.assertTrue(boxes_overlap(timer, scene))

    def test_companion_corner_geometry(self):
        self.assertEqual(corner_geometry(1920, 1080, 250, 205), "250x205+1646+851")
        self.assertEqual(corner_geometry(200, 150, 250, 205), "250x205+0+0")
        self.assertEqual(bounded_corner_geometry(0, 0, 1920, 1040, 340, 330), "340x330+1556+686")
        self.assertEqual(bounded_corner_geometry(-1920, 20, 1920, 1000, 340, 330), "340x330+-364+666")

    def test_companion_position_keeps_recoverable_area_visible(self):
        bounds = (-1920, 0, 3840, 1080)
        self.assertEqual(clamp_visible_position(-5000, -5000, *bounds, 250, 205), (-2122, -157))
        self.assertEqual(clamp_visible_position(5000, 5000, *bounds, 250, 205), (1872, 1032))
        self.assertEqual(clamp_visible_position(120, 80, *bounds, 250, 205), (120, 80))

    def test_companion_reactions_are_limited_to_the_robot(self):
        self.assertTrue(companion_robot_hit(170, 260))  # bed and body
        self.assertTrue(companion_robot_hit(170, 135))  # antenna
        self.assertTrue(companion_robot_hit(100, 200))  # left ear pod
        self.assertTrue(companion_robot_hit(240, 200))  # right ear pod
        self.assertFalse(companion_robot_hit(50, 50))  # cloud corner
        self.assertFalse(companion_robot_hit(310, 25))
        self.assertFalse(companion_robot_hit(170, 95))  # gap under the cloud
        self.assertFalse(companion_robot_hit(330, 320))  # right of the bed
        self.assertFalse(companion_robot_hit(20, 310))  # left of the bed
        self.assertTrue(companion_robot_hit(170, 318))  # quilt bottom is still draggable/clickable

    def test_companion_transform_places_robot_inside_canvas_below_cloud(self):
        bed_w, bed_h = png_size("robot-rig-bed-main.png")
        head_w, head_h = png_size("robot-rig-head-3-main.png")
        antenna_w, antenna_h = png_size("robot-rig-antenna-3-main.png")
        robot_left = min(MAIN_RIG_ANCHORS["bed"][0] - bed_w / 2, MAIN_RIG_ANCHORS["head"][0] - head_w / 2)
        robot_right = max(MAIN_RIG_ANCHORS["bed"][0] + bed_w / 2, MAIN_RIG_ANCHORS["head"][0] + head_w / 2)
        robot_top = MAIN_RIG_ANCHORS["antenna"][1] - antenna_h
        robot_bottom = MAIN_RIG_ANCHORS["bed"][1] + bed_h / 2
        left, top = app.photo_rig_point("companion", robot_left, robot_top)
        right, bottom = app.photo_rig_point("companion", robot_right, robot_bottom)
        self.assertGreaterEqual(left, 0.0)
        self.assertLessEqual(right, app.COMPANION_WIDTH)
        self.assertGreaterEqual(top, 0.0)
        self.assertLessEqual(bottom, app.COMPANION_HEIGHT)
        self.assertGreater(top, app.COMPANION_CLOUD_BOTTOM)
        self.assertLessEqual(bottom, 328.0 + 0.01)
        # Cloud tail bubbles end above the robot's head and clear of the antenna orb top.
        head_top = app.photo_rig_point("companion", MAIN_RIG_ANCHORS["head"][0], MAIN_RIG_ANCHORS["head"][1] - head_h / 2)[1]
        for bubble in app.COMPANION_CLOUD_TAIL_BUBBLES:
            self.assertLess(bubble[3], head_top)
        self.assertGreater(app.photo_rig_point("companion", MAIN_RIG_ANCHORS["antenna"][0], MAIN_RIG_ANCHORS["antenna"][1] - 38)[1], app.COMPANION_CLOUD_BOTTOM)

    def test_companion_stars_stay_in_transparent_margin_around_robot(self):
        self.assertGreaterEqual(len(COMPANION_STAR_POINTS), 8)
        for x, y, size in COMPANION_STAR_POINTS:
            self.assertTrue(0 < x < app.COMPANION_WIDTH)
            self.assertTrue(96 < y < app.COMPANION_HEIGHT)
            self.assertTrue(x < 110 or x > 235, (x, y))
            self.assertGreater(size, 0)

    def test_sheep_loader_moves_three_spaced_sheep_across_fence(self):
        # Round-3: three sheep at wider spacing (start x 52+i*22, wait-right x 240+i*16).
        self.assertEqual(app.COMPANION_SHEEP_COUNT, 3)
        start = sheep_loader_positions(0.0, 1.3)
        middle = sheep_loader_positions(0.5, 1.3)
        complete = sheep_loader_positions(1.0, 1.3)
        self.assertEqual(len(start), 3)
        self.assertEqual(len(middle), 3)
        self.assertEqual(len(complete), 3)
        self.assertEqual([round(p[0]) for p in start], [52, 74, 96])  # two waiting left, one setting off
        self.assertEqual(sum(active for _x, _y, active in start), 1)
        self.assertLess(start[1][0], 107)
        # Progress 0.5: sheep 0 waits right at 240..272, sheep 1 is mid-jump at 184, sheep 2 still waits left at 96.
        self.assertEqual([(round(p[0]), p[2]) for p in middle], [(240, False), (184, True), (96, False)])
        self.assertGreater(sum(x > 190 for x, _y, active in middle if not active), 0)
        self.assertEqual([round(p[0]) for p in complete], [240, 256, 272])
        self.assertTrue(all(x > 190 and not active for x, _y, active in complete))
        self.assertEqual([round(p[0]) for p in sheep_loader_positions(0.0, 0.0)], [52, 74, 96])
        same_progress_later = sheep_loader_positions(0.1, 99.0)
        self.assertAlmostEqual(middle[1][0], 184.0)
        self.assertAlmostEqual(sheep_loader_positions(0.1, 0.0)[0][0], same_progress_later[0][0])
        before_crossing = sheep_loader_positions(0.1999, 2.0)
        after_crossing = sheep_loader_positions(0.2001, 2.0)
        self.assertLess(max(abs(before[0] - after[0]) for before, after in zip(before_crossing, after_crossing)), 1.0)
        # Sheep never leave the 340-wide companion canvas.
        for progress in (0.0, 0.25, 0.5, 0.75, 1.0):
            for x, _y, _active in sheep_loader_positions(progress, 1.3):
                self.assertTrue(20.0 <= x <= 300.0, (progress, x))

    def test_sheep_runs_jumps_lands_and_runs_out(self):
        # With 3 sheep, sheep 0's stage is progress*3: run-up 0.04 (stage 0.12), jump peak 0.5/3, run-out 0.30 (stage 0.9).
        run_up = sheep_loader_positions(0.04, 0.0)[0]
        jump_peak = sheep_loader_positions(0.5 / 3.0, 0.0)[0]
        run_out = sheep_loader_positions(0.30, 0.0)[0]

        self.assertLess(run_up[0], 148)
        self.assertAlmostEqual(run_up[1], 76.0, delta=1.0)
        self.assertAlmostEqual(jump_peak[0], 184.0, delta=0.1)
        self.assertLess(jump_peak[1], 65)
        self.assertGreater(run_out[0], 220)
        self.assertAlmostEqual(run_out[1], 76.0, delta=1.0)


class RobotAssetTests(unittest.TestCase):
    def test_active_runtime_asset_set_is_exactly_73_files(self):
        names = app.runtime_asset_names()
        self.assertEqual(len(names), 73)
        self.assertEqual(len(set(names)), 73)
        on_disk = {path.name for path in ASSET_ROOT.iterdir() if path.suffix in (".png", ".ico")}
        on_disk |= {f"sfx/{path.name}" for path in (ASSET_ROOT / "sfx").glob("*.wav")}
        self.assertEqual(set(names), on_disk)
        for name in names:
            path = ASSET_ROOT / name
            self.assertTrue(path.is_file(), name)
            self.assertGreater(path.stat().st_size, 512, name)
        # The seven WAVs are runtime assets; the credits note is documentation only.
        self.assertEqual(sorted(name for name in names if name.startswith("sfx/")), sorted(f"sfx/{name}" for name in app.INTERACTION_SOUND_NAMES))
        self.assertNotIn("sfx/CREDITS.md", names)
        self.assertTrue((ASSET_ROOT / "sfx" / "CREDITS.md").is_file())

    def test_rig_asset_dimensions_and_companion_scale(self):
        expected = {
            "robot-rig-bed": (184, 120),
            "robot-rig-torso": (86, 66),
            "robot-rig-blanket": (180, 64),
            "robot-rig-arm-left": (160, 160),
            "robot-rig-arm-right": (160, 160),
            "robot-prop-star": (64, 64),
            **{f"robot-rig-head-{index}": (160, 128) for index in range(7)},
            **{f"robot-rig-antenna-{index}": (64, 54) for index in range(7)},
            **{f"robot-pose-{pose}": (160, 160) for pose in app.RIG_POSES},
        }
        self.assertEqual(len(expected), 30)
        for stem, main_size in expected.items():
            self.assertEqual(png_size(f"{stem}-main.png"), main_size, stem)
            self.assertEqual(
                png_size(f"{stem}-companion.png"),
                (round(main_size[0] * app.COMPANION_RIG_SCALE), round(main_size[1] * app.COMPANION_RIG_SCALE)),
                stem,
            )

    def test_companion_art_is_a_scaled_export_of_the_main_art(self):
        # Share of opaque pixels must scale with area, proving the companion is a resize, not separate art.
        for stem in ("robot-pose-right-wave-up", "robot-rig-head-3", "robot-rig-arm-left"):
            main_w, main_h, main_pixel = decode_rgba_png(f"{stem}-main.png")
            comp_w, comp_h, comp_pixel = decode_rgba_png(f"{stem}-companion.png")
            main_opaque = sum(1 for y in range(main_h) for x in range(main_w) if main_pixel(x, y)[3] >= 128)
            comp_opaque = sum(1 for y in range(comp_h) for x in range(comp_w) if comp_pixel(x, y)[3] >= 128)
            ratio = comp_opaque / main_opaque
            expected = app.COMPANION_RIG_SCALE ** 2
            self.assertAlmostEqual(ratio, expected, delta=0.12, msg=stem)
            # The opaque shoulder socket survives the resize in the companion sprite.
            if stem.startswith("robot-rig-arm"):
                self.assertGreaterEqual(comp_pixel(84, 84)[3], 200, stem)

    def test_every_arm_asset_keeps_one_opaque_shoulder_socket(self):
        expected_pose_keys = {"arm-left", "arm-right", *app.RIG_POSES}
        self.assertEqual(set(app.ARM_JOINT_PIVOTS), expected_pose_keys)
        self.assertEqual(set(app.ARM_HAND_OFFSETS), expected_pose_keys)
        self.assertEqual(set(app.ARM_JOINT_PIVOTS.values()), {(80.0, 80.0)})
        self.assertEqual(app.ARM_CANVAS_SIZE, (160, 160))
        for key in sorted(expected_pose_keys):
            stem = f"robot-rig-{key}" if key.startswith("arm-") else f"robot-pose-{key}"
            width, height, pixel = decode_rgba_png(f"{stem}-main.png")
            self.assertEqual((width, height), app.ARM_CANVAS_SIZE, stem)
            pivot_x, pivot_y = (int(value) for value in app.ARM_JOINT_PIVOTS[key])
            self.assertEqual((pivot_x, pivot_y), (80, 80))
            self.assertEqual((pivot_x, pivot_y), (width // 2, height // 2), "pivot must be the image centre")
            self.assertGreaterEqual(pixel(pivot_x, pivot_y)[3], 250, f"{stem} pivot pixel must be opaque")
            side = "left" if "left" in key else "right"
            pose = "base" if key.startswith("arm-") else key
            self.assertEqual(arm_pose_offset(side, pose), (0.0, 0.0), stem)

    def test_pose_sprites_keep_their_hands_inside_the_main_scene(self):
        # Hand offsets are relative to the shoulder anchors; every pose hand must stay on the 290 canvas.
        for key, (dx, dy) in app.ARM_HAND_OFFSETS.items():
            anchor_x, anchor_y = MAIN_RIG_ANCHORS["arm-left" if key.startswith(("arm-left", "left-")) else "arm-right"]
            hand_x, hand_y = anchor_x + dx, anchor_y + dy
            self.assertLessEqual(hand_x, 290.0, key)
            self.assertGreaterEqual(hand_x, 0.0, key)
            self.assertTrue(0.0 <= hand_y <= 290.0, key)

    def test_tilt_variants_match_the_live_face_rotation_direction(self):
        self.assertEqual(app.HEAD_TILTS, (-9, -6, -3, 0, 3, 6, 9))
        self.assertEqual(app.ANTENNA_TILTS, (-18, -12, -6, 0, 6, 12, 18))
        for index in range(7):
            self.assertEqual(png_size(f"robot-rig-head-{index}-main.png"), (160, 128))
            self.assertEqual(png_size(f"robot-rig-antenna-{index}-main.png"), (64, 54))

        def ear_centres(index):
            width, height, pixel = decode_rgba_png(f"robot-rig-head-{index}-main.png")
            points = [
                (x, y)
                for y in range(40, height)
                for x in range(width)
                if (lambda r, g, b, a: a > 200 and g > 200 and r < 160 and b > 170)(*pixel(x, y))
            ]
            left = [point for point in points if point[0] < 80]
            right = [point for point in points if point[0] >= 80]
            return (sum(p[1] for p in left) / len(left), sum(p[1] for p in right) / len(right))

        left0, right0 = ear_centres(0)
        left6, right6 = ear_centres(6)
        self.assertGreater(left0, right0 + 10, "tilt -9 art tilts counter-clockwise (left side down)")
        self.assertGreater(right6, left6 + 10, "tilt +9 art tilts clockwise (right side down)")
        # The face rotation helper turns positive tilts clockwise too, so the face follows the head art.
        right_eye_x, right_eye_y = app.rotate_face_point(228.0, 154.0, 9.0)
        left_eye_x, left_eye_y = app.rotate_face_point(186.0, 154.0, 9.0)
        self.assertGreater(right_eye_y, 154.0)
        self.assertLess(left_eye_y, 154.0)
        self.assertEqual(app.nearest_tilt_index(app.HEAD_TILTS, 4.4), 4)
        self.assertEqual(app.nearest_tilt_index(app.HEAD_TILTS, 4.6), 5)
        self.assertEqual(app.nearest_tilt_index(app.HEAD_TILTS, -5.0), 1)
        self.assertEqual(app.nearest_tilt_index(app.HEAD_TILTS, -3.6), 2)
        self.assertEqual(app.nearest_tilt_index(app.ANTENNA_TILTS, -10.0), 1)
        self.assertEqual(app.nearest_tilt_index(app.ANTENNA_TILTS, 40.0), 6)

    def test_antenna_foot_and_orb_geometry(self):
        self.assertEqual(app.antenna_base_point(0.0, 0.0, 0.0), (222.0, 122.0))
        base_x, base_y = app.antenna_base_point(0.0, 0.0, 9.0)
        self.assertGreater(base_x, 222.0)  # clockwise head tilt carries the antenna foot right and down
        self.assertGreater(base_y, 122.0)
        orb_x, orb_y = app.antenna_orb_point(222.0, 122.0, 18.0)
        self.assertAlmostEqual(orb_x, 222.0 + 38.0 * math.sin(math.radians(18.0)))
        self.assertAlmostEqual(orb_y, 122.0 - 38.0 * math.cos(math.radians(18.0)))


class FaceGeometryTests(unittest.TestCase):
    def test_face_landmarks_match_the_contract(self):
        self.assertEqual(app.FACE_CENTER, (207.0, 158.0))
        self.assertEqual(app.PHOTO_FACE_CENTER, (207, 157))
        self.assertEqual(app.FACE_SCALE, 0.86)
        self.assertEqual(app.FACE_SCALE_ORIGIN, (207.0, 157.0))
        self.assertEqual(app.FACE_EYE_CENTERS, (186.0, 228.0))
        self.assertEqual(app.FACE_EYE_Y, 154.0)
        self.assertEqual(app.FACE_EYE_RADII, (7.0, 8.0))
        self.assertEqual(app.FACE_EYE_GLOW, 1.4)
        self.assertEqual(app.FACE_BLUSH_CENTERS, ((173.5, 170.5), (240.5, 170.5)))
        self.assertEqual(app.FACE_BLUSH_RADII, (8.2, 4.8))
        self.assertEqual(app.FACE_BLUSH_HALO_RADII, (10.5, 5.8))
        self.assertEqual(app.FACE_MOUTH_CENTER, (207.0, 176.0))
        # Displayed (shrunk) face landmarks: 0.86 scale about (207, 157).
        for index, expected_x in enumerate((188.94, 225.06)):
            ex, ey = app.face_screen_point(app.FACE_EYE_CENTERS[index], app.FACE_EYE_Y, 0.0, 0.0, 0.0, "main")
            self.assertAlmostEqual(ex, expected_x, places=2)
            self.assertAlmostEqual(ey, 154.42, places=2)
        for index, expected_x in enumerate((178.19, 235.81)):
            bx, by = app.face_screen_point(*app.FACE_BLUSH_CENTERS[index], 0.0, 0.0, 0.0, "main")
            self.assertAlmostEqual(bx, expected_x, places=2)
            self.assertAlmostEqual(by, 168.61, places=2)
        mx, my = app.face_screen_point(*app.FACE_MOUTH_CENTER, 0.0, 0.0, 0.0, "main")
        self.assertAlmostEqual(mx, 207.0, places=6)
        self.assertAlmostEqual(my, 173.34, places=2)
        self.assertAlmostEqual(app.FACE_EYE_RADII[0] * app.FACE_SCALE, 6.02)
        self.assertAlmostEqual(app.FACE_EYE_RADII[1] * app.FACE_SCALE, 6.88)
        self.assertAlmostEqual(app.FACE_BLUSH_RADII[0] * app.FACE_SCALE, 7.052)
        # Two solid pre-blended Tk colours replace canvas alpha for the blush.
        # Round-2 polish: lighter pre-blended blush solids.
        self.assertEqual(app.FACE_BLUSH_CORE_COLOR, "#DB84AE")
        self.assertEqual(app.FACE_BLUSH_HALO_COLOR, "#8A537F")
        self.assertEqual(app.FACE_BLUSH_CORE_NEUTRAL, "#AC749D")
        self.assertEqual(app.FACE_BLUSH_HALO_NEUTRAL, "#634673")
        for color in (app.FACE_BLUSH_CORE_COLOR, app.FACE_BLUSH_HALO_COLOR, app.FACE_BLUSH_CORE_NEUTRAL, app.FACE_BLUSH_HALO_NEUTRAL):
            self.assertRegex(color, r"^#[0-9A-F]{6}$")
        self.assertEqual(app.FACE_WISH_HIGHLIGHTS, ((-3.3, -4.1, 2.6, 3.0), (1.9, 1.5, 1.3, 1.5), (-4.6, -1.2, 1.0, 1.2)))
        self.assertLess(app.FACE_WISH_HIGHLIGHTS[2][0], 0.0)  # third wish highlight sits up-left
        self.assertLess(app.FACE_WISH_HIGHLIGHTS[2][1], 0.0)

    def test_face_rotation_helper_scales_then_rotates_about_207_158_then_offsets_and_maps(self):
        self.assertEqual(app.rotate_face_point(207.0, 158.0, 9.0), (207.0, 158.0))
        self.assertEqual(app.scale_face_point(207.0, 157.0), (207.0, 157.0))
        self.assertEqual(app.scale_face_point(186.0, 154.0), (207.0 - 21.0 * 0.86, 157.0 - 3.0 * 0.86))
        for tilt in (-9.0, -3.0, 0.0, 6.0, 9.0):
            for x, y in ((186.0, 154.0), (228.0, 154.0), (207.0, 181.4), (173.5, 170.5), (240.5, 170.5)):
                sx, sy = app.scale_face_point(x, y)
                rx, ry = app.rotate_face_point(sx, sy, tilt)
                dx, dy = sx - 207.0, sy - 158.0
                radians = math.radians(tilt)
                self.assertAlmostEqual(rx, 207.0 + dx * math.cos(radians) - dy * math.sin(radians), places=9)
                self.assertAlmostEqual(ry, 158.0 + dx * math.sin(radians) + dy * math.cos(radians), places=9)
                main_point = app.face_screen_point(x, y, tilt, 3.0, -2.0, "main")
                self.assertAlmostEqual(main_point[0], rx + 3.0, places=9)
                self.assertAlmostEqual(main_point[1], ry - 2.0, places=9)
                companion_point = app.face_screen_point(x, y, tilt, 3.0, -2.0, "companion")
                self.assertEqual(companion_point, app.photo_rig_point("companion", rx + 3.0, ry - 2.0))
        self.assertEqual(app.rotate_face_point(207.0 + 5.0, 158.0, 90.0), (207.0, 158.0 + 5.0))
        # Positive tilt stays clockwise after the shrink: the right eye moves down, the left eye up.
        self.assertGreater(app.face_screen_point(228.0, 154.0, 9.0, 0.0, 0.0)[1], 154.42)
        self.assertLess(app.face_screen_point(186.0, 154.0, 9.0, 0.0, 0.0)[1], 154.42)

    def test_rotated_oval_radii_match_a_rotated_ellipse_bounding_box(self):
        rx, ry = app.rotated_oval_radii(7.4, 4.4, 0.0)
        self.assertAlmostEqual(rx, 7.4)
        self.assertAlmostEqual(ry, 4.4)
        rx, ry = app.rotated_oval_radii(7.4, 4.4, 90.0)
        self.assertAlmostEqual(rx, 4.4)
        self.assertAlmostEqual(ry, 7.4)
        rx, ry = app.rotated_oval_radii(7.0, 8.0, 9.0)
        self.assertAlmostEqual(rx, 7.0, delta=0.05)
        self.assertAlmostEqual(ry, 8.0, delta=0.05)

    def test_eye_arcs_are_wide_curved_and_centred_on_each_eye(self):
        for index, cx in enumerate(app.FACE_EYE_CENTERS):
            cy = app.FACE_EYE_Y
            happy = app.eye_arc_points(cx, cy, "happy", index)
            self.assertEqual(len(happy), 9)
            xs = [p[0] for p in happy]
            ys = [p[1] for p in happy]
            self.assertAlmostEqual(min(xs), cx - 7.5)
            self.assertAlmostEqual(max(xs), cx + 7.5)
            self.assertAlmostEqual(max(ys), cy + 3.5)  # ends at 157.5
            self.assertAlmostEqual(min(ys), cy - 3.5)  # soft peak at 150.5 (rise 7.0)
            cozy = app.eye_arc_points(cx, cy, "cozy", index)
            self.assertAlmostEqual(min(p[1] for p in cozy), cy - 3.5)  # ends at 150.5
            self.assertAlmostEqual(max(p[1] for p in cozy), cy + 2.0)  # bottom at 156.0
            squint = app.eye_arc_points(cx, cy, "squint", index)
            self.assertGreaterEqual(len(squint), 6)  # smooth sampled chevron, not a sharp 3-point tick
            direction = 1.0 if index == 0 else -1.0
            self.assertAlmostEqual(squint[0][0], cx - 6.0 * direction)
            self.assertAlmostEqual(squint[-1][0], cx - 6.0 * direction)
            self.assertAlmostEqual(squint[0][1], cy - 6.0)
            self.assertAlmostEqual(squint[-1][1], cy + 6.0)
            # The rounded tip stays between the eye centre and the full +-6 corner point.
            tip_distance = min(abs(p[0] - cx) for p in squint)
            self.assertGreater(tip_distance, 3.0)
            self.assertLess(tip_distance, 5.5)
            self.assertAlmostEqual(abs(squint[len(squint) // 2][0] - cx), 4.08, delta=0.1)
            self.assertAlmostEqual(squint[len(squint) // 2][1], cy)
        left = app.eye_arc_points(186.0, 154.0, "squint", 0)
        right = app.eye_arc_points(228.0, 154.0, "squint", 1)
        self.assertGreater(max(p[0] for p in left), 186.0)  # ">" points inward
        self.assertLess(min(p[0] for p in right), 228.0)  # "<" points inward
        self.assertAlmostEqual(max(p[0] for p in left) - 186.0, 4.08, delta=0.1)
        self.assertAlmostEqual(228.0 - min(p[0] for p in right), 4.08, delta=0.1)
        # Displayed geometry is the reference shape scaled by 0.86 about (207, 157).
        for index, cx in enumerate(app.FACE_EYE_CENTERS):
            happy = app.eye_arc_points(cx, 154.0, "happy", index)
            left_end = app.face_screen_point(*happy[0], 0.0, 0.0, 0.0, "main")
            right_end = app.face_screen_point(*happy[-1], 0.0, 0.0, 0.0, "main")
            apex = app.face_screen_point(*happy[len(happy) // 2], 0.0, 0.0, 0.0, "main")
            self.assertAlmostEqual(right_end[0] - left_end[0], 15.0 * 0.86, places=6)
            self.assertAlmostEqual(left_end[1], 157.0 + 0.5 * 0.86, places=6)
            self.assertAlmostEqual(apex[1], 157.0 - 6.5 * 0.86, places=6)

    def test_mouth_shapes_are_curved_and_match_the_contract(self):
        smile = app.mouth_curve_points("smile")
        self.assertAlmostEqual(min(p[0] for p in smile), 199.5)
        self.assertAlmostEqual(max(p[0] for p in smile), 214.5)
        self.assertAlmostEqual(min(p[1] for p in smile), 176.0)
        self.assertAlmostEqual(max(p[1] for p in smile), 180.2, delta=0.05)  # gentler 4.2 dip
        self.assertEqual(smile[len(smile) // 2], (207.0, 180.2))
        # Displayed smile: 15 * 0.86 wide, apex 180.2 -> y 176.95.
        smile_shown = [app.face_screen_point(px, py, 0.0, 0.0, 0.0, "main") for px, py in smile]
        self.assertAlmostEqual(max(p[0] for p in smile_shown) - min(p[0] for p in smile_shown), 15.0 * 0.86, places=6)
        self.assertAlmostEqual(max(p[1] for p in smile_shown), 157.0 + (180.2 - 157.0) * 0.86, places=6)
        cat = app.mouth_curve_points("cat")
        self.assertAlmostEqual(min(p[0] for p in cat), 199.5)
        self.assertAlmostEqual(max(p[0] for p in cat), 214.5)
        self.assertEqual(cat[len(cat) // 2], (207.0, 176.4))  # the centre peak of the "w"
        self.assertAlmostEqual(min(p[1] for p in cat), 176.4)
        self.assertAlmostEqual(max(p[1] for p in cat), 180.0, delta=0.05)
        happy = app.mouth_fill_points("happy")
        xs = [p[0] for p in happy]
        ys = [p[1] for p in happy]
        self.assertAlmostEqual(min(xs), 199.0)
        self.assertAlmostEqual(max(xs), 215.0)
        self.assertAlmostEqual(min(ys), 173.4)
        self.assertAlmostEqual(max(ys), 182.8, delta=0.05)
        self.assertAlmostEqual(max(ys) - min(ys), 9.4, delta=0.1)
        self.assertTrue(abs((min(ys) + max(ys)) / 2 - 178.1) < 0.2)
        self.assertGreater(len(happy), 12)  # sampled rounded "D" grin, not a triangle
        rounded = [p for p in happy if p[1] > 176.0]
        self.assertGreaterEqual(len(rounded), 9)
        # Displayed grin: 16 * 0.86 wide, top 173.4 -> y 171.10, bowl bottom 182.8 -> y 179.19.
        shown = [app.face_screen_point(px, py, 0.0, 0.0, 0.0, "main") for px, py in happy]
        shown_xs = [p[0] for p in shown]
        shown_ys = [p[1] for p in shown]
        self.assertAlmostEqual(max(shown_xs) - min(shown_xs), 16.0 * 0.86, places=6)
        self.assertAlmostEqual(min(shown_ys), 157.0 + (173.4 - 157.0) * 0.86, places=6)
        self.assertAlmostEqual(max(shown_ys), 157.0 + (182.8 - 157.0) * 0.86, places=6)
        laugh = app.mouth_fill_points("laugh")
        self.assertAlmostEqual(min(p[0] for p in laugh), 198.0)
        self.assertAlmostEqual(max(p[0] for p in laugh), 216.0)
        self.assertAlmostEqual(min(p[1] for p in laugh), 174.2)
        self.assertAlmostEqual(max(p[1] for p in laugh), 184.6, delta=0.05)
        self.assertGreater(max(p[1] for p in laugh), max(ys) + 1.5)
        self.assertGreater(len(set(round(p[1], 2) for p in laugh)), 6)
        # Displayed laugh: 18 * 0.86 wide, bottom 184.6 -> y 180.74.
        laugh_shown = [app.face_screen_point(px, py, 0.0, 0.0, 0.0, "main") for px, py in laugh]
        self.assertAlmostEqual(max(p[0] for p in laugh_shown) - min(p[0] for p in laugh_shown), 18.0 * 0.86, places=6)
        self.assertAlmostEqual(max(p[1] for p in laugh_shown), 157.0 + (184.6 - 157.0) * 0.86, places=6)

    def test_eye_modes_cover_wink_and_fixed_expressions(self):
        self.assertEqual(app.eye_modes("normal", 0.0, 0), ("open", "open"))
        self.assertEqual(app.eye_modes("wish", 0.0, 0), ("open", "open"))
        self.assertEqual(app.eye_modes("wide", 0.0, 0), ("open", "open"))
        self.assertEqual(app.eye_modes("happy", 1.0, 2), ("happy", "wink"))
        self.assertEqual(app.eye_modes("happy", 1.0, 1), ("wink", "happy"))
        self.assertEqual(app.eye_modes("happy", 0.0, 2), ("happy", "happy"))
        self.assertEqual(app.eye_modes("cozy", 0.0, 0), ("cozy", "cozy"))
        self.assertEqual(app.eye_modes("squint", 0.0, 0), ("squint", "squint"))


class ReactionChoreographyTests(unittest.TestCase):
    def test_reaction_copy_and_ranges_are_preserved(self):
        self.assertEqual(len(app.BOT_REACTIONS), 6)
        self.assertEqual(len(app.BOT_REACTION_VARIANTS), 6)
        self.assertTrue(all(len(variants) == 3 for variants in app.BOT_REACTION_VARIANTS))
        self.assertEqual(len(app.TICKLE_LAUGHS), 3)
        self.assertEqual(app.REACTION_DURATION_RANGES, ((1.45, 1.75), (1.9, 2.3), (1.8, 2.2), (1.6, 2.0), (1.15, 1.45), (2.0, 2.4)))
        for reaction, label in enumerate(BOT_LABELS):
            self.assertEqual(app.BOT_REACTIONS[reaction][1], label)

    def test_wave_anticipation_two_waves_and_settle(self):
        duration = 1.6
        early = frame_at(0, 0.12, duration=duration)
        self.assertLess(early.head_tilt, -1.5)  # dip / tilt left before the wave
        self.assertEqual(early.right_pose, "right-wave-up")
        action_end = duration * app.REACTION_ACTION_FRACTION
        segment = (action_end - 0.30) / 4.0
        poses = [frame_at(0, 0.30 + segment * (index + 0.5), duration=duration).right_pose for index in range(4)]
        self.assertEqual(poses, ["right-wave-up", "right-wave-out", "right-wave-up", "right-wave-out"])
        middle = frame_at(0, 0.30 + segment * 0.5, duration=duration)
        self.assertEqual(middle.left_pose, "base")
        self.assertGreater(middle.head_tilt, 4.5)
        self.assertEqual((middle.eye_state, middle.mouth_state), ("happy", "happy"))
        self.assertEqual(middle.blush, 1.0)
        self.assertGreater(middle.wave, 0.5)
        self.assertNotEqual(middle.bounce, 0.0)
        self.assertLess(middle.bounce, 0.0)
        self.assertGreater(middle.antenna_sway, -8.0)
        self.assertLess(middle.antenna_sway, 0.0)
        late = frame_at(0, action_end + 0.02, duration=duration)
        self.assertEqual(late.right_pose, "base")
        end = frame_at(0, duration - 0.01, duration=duration)
        self.assertLess(abs(end.head_tilt), 0.6)
        self.assertEqual(end.wave, 0.0)
        after = frame_at(0, duration + 0.05, duration=duration)
        self.assertFalse(after.reacting)
        self.assertEqual(after.right_pose, "base")
        self.assertEqual(after.eye_state, "normal")
        self.assertEqual(after.blush, 0.55)

    def test_cuddle_hugs_the_star_with_two_squeeze_pulses(self):
        duration = 2.1
        action_end = duration * app.REACTION_ACTION_FRACTION
        early = frame_at(1, 0.20, duration=duration)
        self.assertEqual((early.left_pose, early.right_pose), ("left-cuddle", "right-cuddle"))
        self.assertTrue(early.star_visible)
        self.assertGreater(early.star_y, 211.0)
        # Cuddle is a blissful hug: happy ^ ^ eyes + content cat "w" mouth (cozy keeps the relaxed cup).
        self.assertEqual((early.eye_state, early.mouth_state), ("happy", "cat"))
        self.assertEqual(early.blush, 1.0)
        period = max(0.34, (action_end - 0.42) / 2.2)
        peak_one = frame_at(1, 0.42 + period * 0.5, duration=duration)
        between = frame_at(1, 0.42 + period * 1.0, duration=duration)
        peak_two = frame_at(1, 0.42 + period * 1.5, duration=duration)
        self.assertGreater(peak_one.left_dx, between.left_dx + 1.5)
        self.assertLess(peak_one.right_dx, between.right_dx - 1.5)
        self.assertGreater(peak_two.left_dx, between.left_dx + 1.5)
        self.assertAlmostEqual(peak_one.left_dx - between.left_dx, 3.0, delta=0.3)  # +-3 px squeeze pulses
        self.assertAlmostEqual(peak_one.star_x, 207.0, delta=2.5)
        self.assertAlmostEqual(peak_one.star_y, 214.0, delta=2.5)
        self.assertGreater(peak_one.hearts, 0.5)
        # Star pop-in overshoots ~3 px above the rest spot before settling.
        overshoot = frame_at(1, 0.38, duration=duration)
        self.assertTrue(overshoot.star_visible)
        self.assertLess(overshoot.star_y, 211.8)
        settled = frame_at(1, 0.56, duration=duration)
        self.assertGreater(settled.star_y, 212.5)
        self.assertLess(settled.star_y, 215.0)
        self.assertLess(frame_at(1, 0.45, duration=duration).head_tilt, -3.5)  # gathers left
        self.assertGreater(frame_at(1, 1.25, duration=duration).head_tilt, 2.0)  # then tilts right
        self.assertFalse(frame_at(1, action_end + 0.20, duration=duration).star_visible)
        self.assertEqual(frame_at(1, action_end + 0.20, duration=duration).right_pose, "base")

    def test_wish_star_arcs_behind_the_head_to_the_upper_left(self):
        duration = 2.0
        action_end = duration * app.REACTION_ACTION_FRACTION
        early = frame_at(2, 0.45, duration=duration)
        self.assertEqual((early.left_pose, early.right_pose), ("left-wish", "right-wish"))
        self.assertTrue(early.star_visible)
        self.assertLess(math.hypot(early.star_x - 207.0, early.star_y - 214.0), 12.0)
        self.assertEqual(early.sparkles, 0.0)
        middle = frame_at(2, 0.7, duration=duration)
        self.assertTrue(middle.star_visible)
        behind_x, behind_y = app.rotate_face_point(middle.star_x, middle.star_y, 0.0)
        self.assertGreater(behind_x, app.PHOTO_HEAD_BOUNDS[0])  # passes behind the shrunken head shell
        self.assertLess(behind_x, app.PHOTO_HEAD_BOUNDS[2])
        self.assertGreater(behind_y, app.PHOTO_HEAD_BOUNDS[1])
        self.assertLess(behind_y, app.PHOTO_HEAD_BOUNDS[3])
        arrived = frame_at(2, 1.12, duration=duration)
        self.assertTrue(arrived.star_visible)
        self.assertAlmostEqual(arrived.star_x, 146.0, delta=2.0)
        self.assertAlmostEqual(arrived.star_y, 100.0, delta=2.5)
        self.assertEqual(arrived.sparkles, 1.0)
        self.assertEqual((arrived.eye_state, arrived.mouth_state), ("wish", "o"))
        self.assertAlmostEqual(arrived.blush, 0.75, delta=0.05)
        self.assertAlmostEqual(arrived.gaze_x, -1.5, delta=0.02)  # wish gaze up-left (-1.5, -1.5)
        self.assertAlmostEqual(arrived.gaze_y, -1.5, delta=0.02)
        self.assertLess(arrived.head_tilt, -4.5)
        self.assertGreater(arrived.antenna_glow, 0.6)
        returning = frame_at(2, action_end + 0.30, duration=duration)
        self.assertTrue(returning.star_visible)
        self.assertLess(math.hypot(returning.star_x - 207.0, returning.star_y - 214.0), math.hypot(returning.star_x - 146.0, returning.star_y - 100.0))
        self.assertEqual(returning.sparkles, 0.0)

    def test_cozy_lifts_the_blanket_and_sinks_into_bed(self):
        duration = 1.8
        frame = frame_at(3, 0.8, duration=duration)
        self.assertEqual((frame.left_pose, frame.right_pose), ("base", "base"))
        self.assertGreater(frame.blanket_lift, 0.95)
        total_blanket_dy = frame.blanket_dy - app.BLANKET_LIFT_PX * frame.blanket_lift
        self.assertLess(total_blanket_dy, -10.0)
        self.assertGreater(total_blanket_dy, -14.5)
        self.assertTrue(4.5 <= frame.head_y <= 7.0, frame.head_y)
        self.assertGreater(frame.body_squish, 4.5)  # slightly stronger sink
        self.assertTrue(-6.0 <= frame.head_tilt <= -4.0, frame.head_tilt)
        self.assertEqual((frame.eye_state, frame.mouth_state), ("cozy", "cat"))
        self.assertEqual(frame.blush, 1.0)
        # Short yawn around p=0.62: mouth opens to "o" and the head tips 2 degrees further back.
        before_yawn = frame_at(3, 0.50 * duration, duration=duration)
        yawn = frame_at(3, 0.62 * duration, duration=duration)
        after_yawn = frame_at(3, 0.72 * duration, duration=duration)
        self.assertEqual(before_yawn.mouth_state, "cat")
        self.assertEqual((yawn.eye_state, yawn.mouth_state), ("cozy", "o"))
        self.assertGreaterEqual(yawn.mouth_open, 1.5)  # renderer draws the 4x5 reference yawn oval
        self.assertAlmostEqual(yawn.head_tilt - before_yawn.head_tilt, -2.0, delta=0.6)
        self.assertEqual(after_yawn.mouth_state, "cat")
        self.assertGreater(frame.torso_dx, 1.0)  # gentle side sway
        self.assertLess(frame.torso_dx, 3.0)
        self.assertLess(frame.antenna_sway, 0.0)
        ending = frame_at(3, duration - 0.01, duration=duration)
        self.assertLess(abs(ending.blanket_lift), 0.1)
        self.assertLess(abs(ending.head_y), 0.5)
        after = frame_at(3, duration + 0.01, duration=duration)
        self.assertFalse(after.reacting)
        self.assertEqual(after.eye_state, "normal")
        self.assertEqual(after.blanket_lift, 0.0)

    def test_boop_leans_away_hops_glows_and_settles_happy(self):
        duration = 1.3
        action_end = duration * app.REACTION_ACTION_FRACTION
        early = frame_at(4, 0.07, duration=duration)
        self.assertLess(early.head_tilt, -0.3)  # anticipation leans away
        self.assertEqual(early.right_pose, "base")
        hit = frame_at(4, 0.42, duration=duration)
        self.assertEqual(hit.right_pose, "right-boop")
        self.assertGreater(hit.head_tilt, 5.5)
        self.assertEqual(hit.eye_state, "wide")
        self.assertEqual(hit.eye_scale, 1.15)
        self.assertEqual(hit.mouth_state, "o")
        self.assertGreater(hit.mouth_open, 1.1)
        self.assertEqual(hit.antenna_glow, 1.0)
        self.assertGreater(hit.ping, 0.9)
        self.assertAlmostEqual(hit.blush, 0.65, delta=0.03)
        self.assertLess(hit.hop, -0.5)
        self.assertEqual(hit.bounce, hit.hop)
        self.assertLess(hit.antenna_sway, -1.0)  # antenna lags the quick tilt
        self.assertLess(hit.torso_dy, 0.0)  # tiny hop lifts the body
        settle = frame_at(4, action_end + 0.06, duration=duration)
        self.assertEqual(settle.right_pose, "base")
        self.assertEqual((settle.eye_state, settle.mouth_state), ("happy", "smile"))
        rings = app.boop_ping_state(0.40, 1.0)
        self.assertGreaterEqual(rings[0][0], 0.0)
        self.assertGreater(rings[1][0], 0.0)
        self.assertLess(rings[1][0], rings[0][0])
        self.assertEqual(app.boop_ping_state(5.0, 1.0), ((-1.0, 0.0), (-1.0, 0.0)))
        self.assertEqual(app.boop_ping_state(0.4, 0.0), ((-1.0, 0.0), (-1.0, 0.0)))

    def test_dance_alternates_beats_leans_winks_and_notes(self):
        duration = 2.2
        beat = app.dance_beat_length(duration)
        self.assertTrue(0.30 <= beat <= 0.35)
        start = 0.14
        beat_a = frame_at(5, start + beat * 0.5, duration=duration)
        self.assertEqual((beat_a.left_pose, beat_a.right_pose), ("left-wave-up", "right-dance"))
        self.assertLess(beat_a.head_tilt, -5.0)
        self.assertEqual(beat_a.wink, 0.0)
        self.assertLess(beat_a.bounce, -3.0)
        beat_b = frame_at(5, start + beat * 1.5, duration=duration)
        self.assertEqual((beat_b.left_pose, beat_b.right_pose), ("left-dance", "right-wave-up"))
        self.assertGreater(beat_b.head_tilt, 5.0)
        self.assertEqual((beat_b.wink, beat_b.wink_eye), (1.0, 2))
        self.assertEqual(app.eye_modes(beat_b.eye_state, beat_b.wink, beat_b.wink_eye), ("happy", "wink"))
        beat_c = frame_at(5, start + beat * 2.5, duration=duration)
        self.assertEqual((beat_c.left_pose, beat_c.right_pose), ("left-wave-up", "right-dance"))
        self.assertLess(beat_c.head_tilt, -5.0)
        self.assertEqual(beat_c.wink, 0.0)
        beat_d = frame_at(5, start + beat * 3.5, duration=duration)
        self.assertEqual((beat_d.left_pose, beat_d.right_pose), ("left-dance", "right-wave-up"))
        self.assertEqual((beat_d.wink, beat_d.wink_eye), (1.0, 1))
        self.assertEqual(app.eye_modes(beat_d.eye_state, beat_d.wink, beat_d.wink_eye), ("wink", "happy"))
        for frame in (beat_a, beat_b, beat_c, beat_d):
            self.assertEqual((frame.eye_state, frame.mouth_state), ("happy", "happy"))
            self.assertEqual(frame.blush, 1.0)
            self.assertGreater(frame.notes, 0.5)
            self.assertGreater(frame.bed_sink, 0.9)
            self.assertNotEqual(frame.bed_rock, 0.0)
        settle = frame_at(5, start + beat * 4.0 + 0.35, duration=duration)
        self.assertEqual((settle.left_pose, settle.right_pose), ("base", "base"))
        self.assertLess(abs(settle.head_tilt), 2.5)
        self.assertEqual(settle.wink, 0.0)
        end = frame_at(5, duration - 0.005, duration=duration)
        self.assertLess(abs(end.head_tilt), 0.3)

    def test_idle_breathing_drift_and_sleepiness_tuck(self):
        awake = frame_at(-1, 0.0, sleepiness=0.04, elapsed=1.6)
        self.assertFalse(awake.reacting)
        self.assertEqual((awake.left_pose, awake.right_pose), ("base", "base"))
        self.assertNotEqual(awake.breathe, 0.0)
        self.assertNotEqual(awake.head_tilt, 0.0)
        self.assertLessEqual(abs(awake.head_tilt), 2.0)
        self.assertNotEqual(awake.antenna_sway, 0.0)
        self.assertLessEqual(abs(awake.antenna_sway), 2.4)
        self.assertEqual((awake.eye_state, awake.mouth_state), ("normal", "smile"))
        self.assertAlmostEqual(awake.blush, 0.55)
        self.assertFalse(awake.star_visible)
        self.assertGreater(awake.antenna_glow, 0.3)
        self.assertLess(awake.antenna_glow, 0.62)

        sleepy = frame_at(-1, 0.0, sleepiness=1.0, elapsed=1.6)
        self.assertGreater(sleepy.tuck, 0.99)
        self.assertGreater(sleepy.head_y, 5.0)
        self.assertLess(sleepy.head_tilt, -2.0)
        self.assertLess(sleepy.blanket_dy, -8.5)
        self.assertGreater(sleepy.blanket_lift, 0.0 - 0.001)
        self.assertLess(sleepy.blanket_dy - 12.0 * sleepy.blanket_lift, -8.5)
        self.assertLess(robot_blink_openness(1.6, 1.0), 0.24)  # eyes half-close / shut

    def test_reduced_motion_holds_static_reaction_state(self):
        expected = {
            0: ("base", "right-wave-up", 5.0, "happy", "happy", 1.0),
            1: ("left-cuddle", "right-cuddle", -4.0, "happy", "cat", 1.0),
            2: ("left-wish", "right-wish", -6.0, "wish", "o", 0.75),
            3: ("base", "base", -5.0, "cozy", "cat", 1.0),
            4: ("base", "right-boop", 7.0, "wide", "o", 0.65),
            5: ("left-wave-up", "right-dance", -6.0, "happy", "happy", 1.0),
        }
        for reaction, (left, right, tilt, eyes, mouth, blush) in expected.items():
            with self.subTest(reaction=reaction):
                frame = frame_at(reaction, 0.5, duration=2.0, sleepiness=0.04, motion=False)
                self.assertTrue(frame.reacting)
                self.assertEqual(frame.reaction_wave, 1.0)
                self.assertEqual((frame.left_pose, frame.right_pose), (left, right))
                self.assertAlmostEqual(frame.head_tilt, tilt, delta=0.01)
                self.assertEqual((frame.eye_state, frame.mouth_state), (eyes, mouth))
                self.assertAlmostEqual(frame.blush, blush, delta=0.02)
                self.assertEqual(frame.bounce, 0.0)
                self.assertEqual(frame.hop, 0.0)
                self.assertEqual(frame.antenna_sway, 0.0)
                self.assertEqual(frame.bed_rock, 0.0)
                self.assertEqual(frame.breathe, 0.0)
                self.assertEqual((frame.wave, frame.hearts, frame.notes, frame.sparkles, frame.ping), (0.0, 0.0, 0.0, 0.0, 0.0))
                self.assertEqual(frame.wink, 0.0)
        cuddle = frame_at(1, 0.5, duration=2.0, motion=False)
        self.assertTrue(cuddle.star_visible)
        self.assertEqual((cuddle.star_x, cuddle.star_y), app.STAR_CUDDLE_POSITION)
        self.assertEqual(app.STAR_CUDDLE_POSITION, (207.0, 214.0))
        wish = frame_at(2, 0.5, duration=2.0, motion=False)
        self.assertTrue(wish.star_visible)
        self.assertEqual((wish.star_x, wish.star_y), (146.0, 100.0))
        self.assertEqual((wish.gaze_x, wish.gaze_y), (-1.5, -1.5))
        cozy = frame_at(3, 0.5, duration=2.0, motion=False)
        self.assertEqual(cozy.blanket_lift, 1.0)
        self.assertGreater(cozy.head_y, 4.0)
        boop = frame_at(4, 0.5, duration=2.0, motion=False)
        self.assertEqual(boop.antenna_glow, 1.0)
        self.assertEqual(boop.eye_scale, 1.15)
        dance = frame_at(5, 0.5, duration=2.0, motion=False)
        self.assertLess(dance.head_tilt, -5.0)

    def test_tickle_overrides_with_squint_laugh_and_wiggle(self):
        frame = frame_at(-1, 0.0, sleepiness=0.04, elapsed=0.3, tickle=0.3, tickle_intensity=1.0)
        self.assertTrue(frame.tickling)
        self.assertEqual((frame.left_pose, frame.right_pose), ("base", "base"))
        self.assertEqual((frame.eye_state, frame.mouth_state), ("squint", "laugh"))
        self.assertEqual(frame.blush, 1.0)
        self.assertFalse(frame.star_visible)
        self.assertEqual((frame.wave, frame.hearts, frame.notes, frame.sparkles, frame.ping), (0.0, 0.0, 0.0, 0.0, 0.0))
        self.assertNotEqual(frame.tickle_wiggle, 0.0)
        self.assertLessEqual(abs(frame.tickle_wiggle), 6.0)
        self.assertLessEqual(abs(frame.torso_dx - frame.tickle_wiggle), 0.01)
        self.assertNotEqual(frame.left_dx, 0.0)
        self.assertGreater(frame.head_tilt, -3.8)
        self.assertLess(frame.head_tilt, 4.0)
        still = frame_at(-1, 0.0, sleepiness=0.04, elapsed=0.3, tickle=0.3, tickle_intensity=1.0, motion=False)
        self.assertTrue(still.tickling)
        self.assertEqual(still.tickle_wiggle, 0.0)
        self.assertEqual(still.head_tilt, 0.0)
        self.assertEqual((still.eye_state, still.mouth_state), ("squint", "laugh"))
        self.assertEqual(still.blush, 1.0)

    def test_tickle_during_a_reaction_overrides_pose_and_face(self):
        frame = frame_at(0, 0.35, duration=1.6, sleepiness=0.04, elapsed=0.3, tickle=0.3, tickle_intensity=1.0)
        self.assertTrue(frame.reacting)
        self.assertTrue(frame.tickling)
        self.assertEqual((frame.left_pose, frame.right_pose), ("base", "base"))
        self.assertEqual((frame.eye_state, frame.mouth_state), ("squint", "laugh"))
        self.assertEqual(frame.wave, 0.0)
        self.assertEqual(frame.blush, 1.0)


# The six short bubble labels keep their existing mojibake-safe wording.
BOT_LABELS = ("hi there!", "squish ♥", "wish ✦", "cozy!", "boop!", "tiny dance ♪")


class EffectTests(unittest.TestCase):
    def test_wave_arcs_travel_with_the_hand_and_stay_inside_the_main_scene(self):
        def frame_hand(sample):
            # Mirror the renderer: the right arm's horizontal offset is clamped before the hand is placed.
            right_dx = app.clamp_right_arm_offset(sample.right_pose, sample.torso_dx, sample.right_dx)
            return app.arm_hand_position("right", sample.right_pose, sample.torso_dx, sample.torso_dy + sample.body_squish, right_dx, sample.right_dy)

        frame = frame_at(0, 0.50, duration=1.6, elapsed=0.0)
        hand = frame_hand(frame)
        arcs = app.wave_motion_arcs(frame, hand)
        self.assertEqual(len(arcs), 3)
        self.assertEqual(app.WAVE_ARC_RADII, (25.5, 29.5, 33.0))
        self.assertEqual(app.WAVE_ARC_CENTER_DEG, -70.0)
        for index, arc in enumerate(arcs):
            self.assertEqual(len(arc), 7)
            for x, y in arc:
                self.assertLessEqual(x, 289.0 + 1e-9)  # never clipped at the scene's right edge
                self.assertGreaterEqual(x, 0.0)
                self.assertGreaterEqual(y, 0.0)
                self.assertLessEqual(y, 290.0)
                distance = math.hypot(x - hand[0], y - hand[1])
                self.assertGreater(distance, 17.0)  # clear of the palm/fingertips
                self.assertLessEqual(distance, app.WAVE_ARC_RADII[index] + 1.5)  # radii 25.5/29.5/33 from the hand
        # Fingertip geometry of the open waving hand (generator construction): palm radius 10.4 + middle
        # finger 10.2 + fill half-width 3.1 = 23.7 px reach; the inner arc must clear it by more than 1 px.
        fingertip_fill_reach = 10.4 + 10.2 + 6.2 / 2.0
        self.assertAlmostEqual(fingertip_fill_reach, 23.7)
        self.assertGreater(app.WAVE_ARC_RADII[0], fingertip_fill_reach + 1.0)
        # Pure geometry away from the edge: arcs centred on -70 deg; production half-extents span 10..16 deg
        # (10 + 6 * pulse * (0.45 + 0.55 * wave)); radii 25.5/29.5/33 px.
        self.assertEqual(app.wave_arc_points(200.0, 160.0, 25.5, 16.0, samples=33), app.wave_arc_points(200.0, 160.0, 25.5, 16.0, samples=33))
        for index, radius in enumerate(app.WAVE_ARC_RADII):
            for extent in (10.0, 13.0, 16.0):
                arc = app.wave_arc_points(200.0, 160.0, radius, extent, samples=9)
                angles = [math.degrees(math.atan2(y - 160.0, x - 201.0)) for x, y in arc]
                self.assertAlmostEqual((min(angles) + max(angles)) / 2.0, -70.0, delta=0.01)
                self.assertAlmostEqual(max(angles) - min(angles), 2.0 * extent, delta=0.05)
                for x, y in arc:
                    self.assertAlmostEqual(math.hypot(x - 201.0, y - 160.0), radius, places=6)
        # Real fingertip geometry from the open-hand sprites (opaque pixels on the far side of the palm).
        fingertip_pixels = {}
        for pose, stem, offset in (
            ("right-wave-up", "robot-pose-right-wave-up", (26.0, -55.0)),
            ("right-wave-out", "robot-pose-right-wave-out", (24.0, -44.0)),
        ):
            width, height, pixel = decode_rgba_png(f"{stem}-main.png")
            palm_x, palm_y = 80.0 + offset[0], 80.0 + offset[1]
            norm = math.hypot(offset[0], offset[1])
            dir_x, dir_y = offset[0] / norm, offset[1] / norm
            tips = []
            for y in range(height):
                for x in range(width):
                    if pixel(x, y)[3] >= 128:
                        dx, dy = x - palm_x, y - palm_y
                        if math.hypot(dx, dy) <= 40.0 and dx * dir_x + dy * dir_y > 0.0:
                            tips.append((dx, dy))
            fingertip_pixels[pose] = tips
            tip_reach = max(math.hypot(dx, dy) for dx, dy in tips)
            self.assertLess(tip_reach, app.WAVE_ARC_RADII[0])  # inner arc centreline sits outside the opaque fingertips
            self.assertGreater(app.WAVE_ARC_RADII[0] - tip_reach, 0.0)
        # Every sampled wave frame: arcs stay inside the scene, keep clear of the real fingertip pixels,
        # and the inner arc centreline never dips inside the opaque fingertip reach.
        clearances = []
        for age in (0.31, 0.36, 0.42, 0.50, 0.58, 0.66, 0.76, 0.95, 1.15, 1.30):
            sample = frame_at(0, age, duration=1.6, elapsed=0.0)
            sample_hand = frame_hand(sample)
            pose = sample.right_pose
            if pose not in fingertip_pixels:
                continue
            for arc_index, arc in enumerate(app.wave_motion_arcs(sample, sample_hand)):
                self.assertLessEqual(max(p[0] for p in arc), 289.0 + 1e-9)
                self.assertGreaterEqual(min(p[1] for p in arc), 0.0)
                for x, y in arc:
                    ax, ay = x - sample_hand[0], y - sample_hand[1]
                    if arc_index == 0:
                        # Inner arc centreline stays outside every opaque fingertip pixel.
                        self.assertGreater(math.hypot(ax, ay), max(math.hypot(dx, dy) for dx, dy in fingertip_pixels[pose]))
                    clearance = min(math.hypot(ax - dx, ay - dy) for dx, dy in fingertip_pixels[pose])
                    self.assertGreater(clearance, 0.45, (pose, age, round(clearance, 2)))
                    clearances.append(clearance)
        self.assertGreaterEqual(len(clearances), 150)  # 9 wave frames x 3 arcs x 7 samples
        moved = frame_at(0, 0.30 + 0.26, duration=1.6, elapsed=0.0)
        self.assertNotEqual(hand, frame_hand(moved))
        self.assertEqual(app.wave_motion_arcs(frame_at(0, 1.5, duration=1.6), hand), [])

    def test_cuddle_hearts_float_up_fade_and_are_clear_of_face_and_star(self):
        duration = 2.1
        # Round-3: the top heart moved from (170, 112) to (240, 124) so it clears "until shutdown" and the timer.
        self.assertEqual(app.HEART_SPECS, ((134.0, 146.0, 15, 0.30), (262.0, 134.0, 13, 0.58), (240.0, 124.0, 17, 0.86)))
        seen = {}
        right_box = app.COMPANION_BUBBLE_BOXES["right"]
        for age in (0.45, 0.70, 0.95, 1.20, 1.45, 1.55, 1.62, 1.85, 1.95, 2.05):
            frame = frame_at(1, age, duration=duration, elapsed=0.0)
            for x, y, alpha, index in app.cuddle_hearts(frame):
                self.assertTrue(0.0 < alpha <= 1.0)
                seen.setdefault(index, []).append((age, y, alpha))
                # The main timer now occupies its own responsive panel above the robot canvas.
                cx, cy = app.photo_rig_point("companion", x, y)
                self.assertGreaterEqual(cx, 0.0)
                self.assertLessEqual(cx, app.COMPANION_WIDTH)
                self.assertGreaterEqual(cy, app.COMPANION_CLOUD_BOTTOM)
                self.assertLessEqual(cy, app.COMPANION_HEIGHT)
                # Hearts float around the head, never across the companion face screen (core face region).
                face_x1, face_y1 = app.photo_rig_point("companion", 170.0 + frame.head_x, 130.0 + frame.head_y)
                face_x2, face_y2 = app.photo_rig_point("companion", 244.0 + frame.head_x, 186.0 + frame.head_y)
                self.assertFalse(face_x1 <= cx <= face_x2 and face_y1 <= cy <= face_y2, (age, index, cx, cy))
                # The right-side heart only grazes the right bubble while it is faded out behind it.
                inside_bubble = right_box[0] <= cx <= right_box[2] and right_box[1] <= cy <= right_box[3]
                if inside_bubble:
                    self.assertLessEqual(alpha, 0.25, (age, index, cx, cy, alpha))
        self.assertEqual(set(seen), {0, 1, 2})
        for index, samples in seen.items():
            self.assertGreaterEqual(len(samples), 2, index)
            self.assertLess(samples[-1][1], samples[0][1], "hearts rise")  # 34 px rise
        first = frame_at(1, 0.45, duration=duration, elapsed=0.0)
        self.assertTrue(any(index == 0 for _x, _y, _a, index in app.cuddle_hearts(first)))
        # Heart 0 lives on the left at canonical (134, 146), heart 1 at (262, 134) and the top heart at (240, 124).
        self.assertEqual([spec[:2] for spec in app.HEART_SPECS], [(134.0, 146.0), (262.0, 134.0), (240.0, 124.0)])
        # Main-scene heart geometry is independent of the timer panel's local canvas coordinates.

    def test_wish_sparkles_orbit_the_floating_star(self):
        frame = frame_at(2, 1.12, duration=2.0, elapsed=0.0)
        sparkles = app.wish_sparkles(frame)
        self.assertEqual(len(sparkles), 3)
        for x, y, alpha, _index in sparkles:
            self.assertTrue(0.0 < alpha <= 1.0)
            self.assertGreaterEqual(alpha, 0.81)  # brighter sparkles (min alpha 0.82)
            distance = math.hypot(x - frame.star_x, y - frame.star_y)
            self.assertGreater(distance, 21.0)  # orbits outside the 64 px star silhouette
            self.assertLess(distance, 36.0)
        self.assertEqual(app.wish_sparkles(frame_at(2, 0.5, duration=2.0, elapsed=0.0)), [])
        self.assertEqual(app.wish_sparkles(frame_at(2, 1.12, duration=2.0, elapsed=0.0, motion=False)), [])

    def test_wish_star_targets_are_surface_specific_and_stay_inside_robot_canvas(self):
        main_target = app.WISH_STAR_TARGETS["main"]
        comp_target = app.WISH_STAR_TARGETS["companion"]
        self.assertEqual(main_target, (258.0, 98.0))
        self.assertEqual(comp_target, (146.0, 100.0))
        self.assertEqual(app.WISH_STAR_CONTROLS["main"], (218.0, 140.0))
        self.assertEqual(app.WISH_STAR_CONTROLS["companion"], (172.0, 148.0))
        self.assertEqual(app.STAR_WISH_POSITION, comp_target)
        # Main: star + glow disc (radius ~27) stays in the robot's scene and away from its bubble.
        star_radius = 27.0
        main_star_box = (main_target[0] - star_radius, main_target[1] - star_radius, main_target[0] + star_radius, main_target[1] + star_radius)
        self.assertEqual(main_star_box, (231.0, 71.0, 285.0, 125.0))
        # The full 64x64 star sprite (alpha>0 bbox 0..63) must not clip its faint glow at x=289.
        star_w, star_h, star_pixel = decode_rgba_png("robot-prop-star-main.png")
        self.assertEqual((star_w, star_h), (64, 64))
        glow_x = [x for x in range(star_w) for y in range(star_h) if star_pixel(x, y)[3] > 0]
        glow_y = [y for x in range(star_w) for y in range(star_h) if star_pixel(x, y)[3] > 0]
        star_left = main_target[0] - star_w / 2.0 + min(glow_x)
        star_right = main_target[0] - star_w / 2.0 + max(glow_x)
        star_top = main_target[1] - star_h / 2.0 + min(glow_y)
        star_bottom = main_target[1] - star_h / 2.0 + max(glow_y)
        self.assertGreaterEqual(star_left, 0.0)
        self.assertLessEqual(star_right, 289.0)
        self.assertGreaterEqual(star_top, 0.0)
        self.assertLessEqual(star_bottom, 290.0)
        self.assertGreaterEqual(main_star_box[0], 0.0)
        self.assertLessEqual(main_star_box[2], 290.0)
        self.assertGreaterEqual(main_star_box[1], 0.0)
        self.assertLessEqual(main_star_box[3], 290.0)
        self.assertFalse(boxes_overlap(main_star_box, app.MAIN_BUBBLE_BOX))
        # Companion: star stays upper-left inside the canvas, below the cloud and right of nothing that covers it.
        cx, cy = app.photo_rig_point("companion", *comp_target)
        self.assertAlmostEqual(cx, 106.10, delta=0.1)
        self.assertAlmostEqual(cy, 141.52, delta=0.1)
        comp_radius = star_radius * app.COMPANION_RIG_SCALE
        comp_star_box = (cx - comp_radius, cy - comp_radius, cx + comp_radius, cy + comp_radius)
        self.assertGreaterEqual(comp_star_box[0], 0.0)
        self.assertLessEqual(comp_star_box[2], app.COMPANION_WIDTH)
        self.assertGreater(comp_star_box[1], app.COMPANION_CLOUD_BOTTOM)
        self.assertLessEqual(comp_star_box[3], app.COMPANION_HEIGHT)
        wish_side = app.reaction_bubble_side(2)
        self.assertEqual(wish_side, "right")
        self.assertFalse(boxes_overlap(comp_star_box, app.COMPANION_BUBBLE_BOXES[wish_side]))
        self.assertFalse(boxes_overlap(comp_star_box, app.COMPANION_BUBBLE_TAILS[wish_side]))

        duration = 2.0
        arrived = frame_at(2, 1.12, duration=duration)
        mx, my, m_visible, m_sparkles = app.wish_star_position(arrived, "main")
        self.assertTrue(m_visible)
        self.assertEqual(m_sparkles, 1.0)
        self.assertAlmostEqual(mx, 258.0, delta=2.0)
        self.assertAlmostEqual(my, 98.0, delta=2.5)
        self.assertGreater(mx, 207.0)  # floats to the upper-right on main
        cx2, cy2, c_visible, c_sparkles = app.wish_star_position(arrived, "companion")
        self.assertTrue(c_visible)
        self.assertEqual(c_sparkles, 1.0)
        self.assertAlmostEqual(cx2, 146.0, delta=2.0)
        self.assertAlmostEqual(cy2, 100.0, delta=2.5)
        self.assertEqual((cx2, cy2, c_visible, c_sparkles), (arrived.star_x, arrived.star_y, arrived.star_visible, arrived.sparkles))
        # Both surfaces share the same timing: chest start, behind-head mid-point, static target in reduced motion.
        early = frame_at(2, 0.45, duration=duration)
        for surface in ("main", "companion"):
            ex, ey, _, _ = app.wish_star_position(early, surface)
            self.assertLess(math.hypot(ex - 207.0, ey - 214.0), 12.0)
        mid = frame_at(2, 0.70, duration=duration)
        for surface in ("main", "companion"):
            bx, by, _, _ = app.wish_star_position(mid, surface)
            self.assertGreaterEqual(bx, app.PHOTO_HEAD_BOUNDS[0])
            self.assertLessEqual(bx, app.PHOTO_HEAD_BOUNDS[2])
            self.assertGreaterEqual(by, app.PHOTO_HEAD_BOUNDS[1])
            self.assertLessEqual(by, app.PHOTO_HEAD_BOUNDS[3])
        still = frame_at(2, 0.5, duration=duration, motion=False)
        self.assertEqual(app.wish_star_position(still, "main"), (258.0, 98.0, True, 0.0))
        self.assertEqual(app.wish_star_position(still, "companion"), (146.0, 100.0, True, 0.0))
        # Main sparkles keep their whole glyph inside the 290 scene.
        for sx, sy, alpha, _index in app.wish_sparkles(arrived, mx, my, True, 1.0, 20.0):
            self.assertTrue(0.0 < alpha <= 1.0)
            self.assertGreaterEqual(sx - 6.0, 0.0)
            self.assertLessEqual(sx + 6.0, 290.0)
            self.assertGreaterEqual(sy - 6.0, 0.0)
            self.assertLessEqual(sy + 6.0, 290.0)
        # The shared renderer uses the surface helper and the tighter main orbit.
        render_source = inspect.getsource(app.SleepTimerApp._render_robot_surface)
        self.assertIn("wish_star_position(frame, surface)", render_source)
        effects_source = inspect.getsource(app.SleepTimerApp._render_effects)
        self.assertIn('sparkle_orbit = 20.0 if surface == "main" else 26.0', effects_source)

    def test_motion_keeps_right_arm_opaque_content_inside_the_main_scene(self):
        # Opaque right-arm content edge at rest for every right-side pose (alpha >= 128).
        anchor_x, pivot_x = app.MAIN_RIG_ANCHORS["arm-right"][0], app.ARM_JOINT_PIVOTS["arm-right"][0]
        right_poses = ("base", "right-wave-up", "right-wave-out", "right-dance", "right-boop", "right-cuddle", "right-wish")
        edges = {}
        for pose in right_poses:
            stem = "robot-rig-arm-right" if pose == "base" else f"robot-pose-{pose}"
            width, height, pixel = decode_rgba_png(f"{stem}-main.png")
            opaque_right = max(x for x in range(width) for y in range(height) if pixel(x, y)[3] >= 128)
            edges[pose] = anchor_x - pivot_x + opaque_right
        # Constants in app.py are conservative upper bounds for the generated art.
        for pose in right_poses:
            self.assertGreaterEqual(app.RIGHT_ARM_CONTENT_MAX_X[pose] + 0.01, edges[pose], pose)
            self.assertLessEqual(edges[pose], 288.0, pose)
        self.assertEqual(app.RIGHT_ARM_EDGE_X, 289.0)
        self.assertAlmostEqual(app.clamp_right_arm_offset("right-wave-out", 2.0, 3.0), -1.0)
        self.assertAlmostEqual(app.clamp_right_arm_offset("right-dance", 2.24, 0.0), -0.24)
        self.assertAlmostEqual(app.clamp_right_arm_offset("right-boop", 0.0, 2.4), 2.4)
        self.assertAlmostEqual(app.clamp_right_arm_offset("base", 0.0, 1.0), 1.0)
        max_unclamped = 0.0
        checked = 0
        for reaction in (-1, 0, 1, 2, 3, 4, 5):
            duration = sum(app.REACTION_DURATION_RANGES[reaction]) / 2.0 if reaction >= 0 else 2.0
            for sleepiness in (0.04, 0.55, 0.95):
                for step in range(61):
                    age = 0.0 if reaction < 0 else duration * step / 60.0
                    frame = frame_at(
                        reaction, age, duration=duration, sleepiness=sleepiness,
                        tickle=(0.35 if reaction < 0 and step == 0 else 0.0),
                        tickle_intensity=(1.0 if reaction < 0 and step == 0 else 0.0),
                    )
                    if not (frame.reacting or frame.tickling):
                        continue
                    pose = frame.right_pose
                    unclamped = edges[pose] + frame.torso_dx + frame.right_dx
                    max_unclamped = max(max_unclamped, unclamped)
                    right_dx = app.clamp_right_arm_offset(pose, frame.torso_dx, frame.right_dx)
                    extent = edges[pose] + frame.torso_dx + right_dx
                    self.assertLessEqual(extent, 289.5, (reaction, age, sleepiness, pose, extent))
                    if pose in ("right-wave-out", "right-dance"):
                        self.assertLessEqual(extent, 289.0 + 1e-9, (reaction, age, sleepiness, pose, extent))
                    checked += 1
        self.assertGreater(checked, 500)
        self.assertGreater(max_unclamped, 289.5, "the clamp must actually be exercised by the choreography")
        render_source = inspect.getsource(app.SleepTimerApp._render_robot_surface)
        self.assertIn("clamp_right_arm_offset(frame.right_pose, frame.torso_dx, frame.right_dx)", render_source)

    def test_dance_notes_rise_from_both_sides_and_fade(self):
        duration = 2.2
        seen = set()
        for age in (0.35, 0.65, 0.95, 1.25, 1.55, 1.85):
            frame = frame_at(5, age, duration=duration, elapsed=0.0)
            for x, y, alpha, index in app.dance_notes(frame):
                self.assertTrue(0.0 < alpha <= 1.0)
                seen.add(index)
                cx, cy = app.photo_rig_point("companion", x, y)
                self.assertTrue(0.0 <= cx <= app.COMPANION_WIDTH)
                self.assertTrue(app.COMPANION_CLOUD_BOTTOM <= cy <= app.COMPANION_HEIGHT)
        self.assertEqual(seen, {0, 1, 2})
        self.assertEqual(app.dance_notes(frame_at(5, 2.15, duration=duration, elapsed=0.0)), [])

    def test_bubble_side_mapping_and_geometry(self):
        self.assertEqual([app.reaction_bubble_side(index) for index in range(6)], ["left", "right", "right", "right", "left", "left"])
        self.assertEqual(app.reaction_bubble_side(-1), "left")
        self.assertEqual(app.reaction_bubble_side(99), "left")
        box, text_center, tail = app.bubble_geometry("main")
        self.assertEqual((box, text_center, tail), (app.MAIN_BUBBLE_BOX, app.MAIN_BUBBLE_TEXT, app.MAIN_BUBBLE_TAIL))
        for side in ("left", "right"):
            box, text_center, tail = app.bubble_geometry("companion", side)
            self.assertEqual(box, app.COMPANION_BUBBLE_BOXES[side])
            self.assertEqual(text_center, app.COMPANION_BUBBLE_TEXT[side])
            self.assertEqual(tail, app.COMPANION_BUBBLE_TAILS[side])

    def test_companion_bubbles_sit_below_the_cloud_and_above_the_robot(self):
        for side, box in app.COMPANION_BUBBLE_BOXES.items():
            self.assertGreater(box[0], 0.0)
            self.assertLess(box[2], app.COMPANION_WIDTH)
            self.assertGreater(box[1], app.COMPANION_CLOUD_BOTTOM + 4.0)
            self.assertLess(box[3], 155.0)  # robot head top is companion y ~155
            self.assertLessEqual(box[3], 148.0)
            tail = app.COMPANION_BUBBLE_TAILS[side]
            self.assertGreater(tail[0], 0.0)
            self.assertLess(tail[2], app.COMPANION_WIDTH)
            self.assertGreater(tail[1], box[1])
            self.assertGreater(tail[3], box[3] - 12.0)
            self.assertLessEqual(tail[3], 152.0)
            # Tail sits at the bubble's inner bottom corner, pointing toward the robot.
            if side == "left":
                self.assertGreaterEqual(tail[0], box[2] - 18.0)
                self.assertLessEqual(tail[2], box[2])
            else:
                self.assertGreaterEqual(tail[0], box[0])
                self.assertLessEqual(tail[2], box[0] + 18.0)

    def test_no_bubble_covers_hands_star_or_face(self):
        samples = {
            0: (0.30, 0.60, 0.90, 1.10),
            1: (0.30, 0.70, 1.10, 1.40, 1.65),
            2: (0.50, 0.80, 1.10, 1.30, 1.55),
            3: (0.50, 0.90, 1.30),
            4: (0.20, 0.40, 0.60, 0.85),
            5: (0.35, 0.70, 1.00, 1.30, 1.60),
        }
        for reaction, ages in samples.items():
            side = app.reaction_bubble_side(reaction)
            box = app.COMPANION_BUBBLE_BOXES[side]
            tail = app.COMPANION_BUBBLE_TAILS[side]
            for sleepiness in (0.04, 0.95):
                for age in ages:
                    frame = frame_at(reaction, age, sleepiness=sleepiness)
                    for dy in (frame.bubble_dy, -3.0):
                        shifted_box = (box[0], box[1] + dy, box[2], box[3] + dy)
                        shifted_tail = (tail[0], tail[1] + dy, tail[2], tail[3] + dy)
                        torso_y = frame.torso_dy + frame.body_squish
                        left_hand = app.arm_hand_position("left", frame.left_pose, frame.torso_dx, torso_y, frame.left_dx, frame.left_dy)
                        right_hand = app.arm_hand_position("right", frame.right_pose, frame.torso_dx, torso_y, frame.right_dx, frame.right_dy)
                        for hand in (left_hand, right_hand):
                            hx, hy = app.photo_rig_point("companion", *hand)
                            self.assertFalse(shifted_box[0] - 12.0 <= hx <= shifted_box[2] + 12.0 and shifted_box[1] - 12.0 <= hy <= shifted_box[3] + 12.0, (reaction, age, side, hand))
                            self.assertFalse(shifted_tail[0] - 12.0 <= hx <= shifted_tail[2] + 12.0 and shifted_tail[1] - 12.0 <= hy <= shifted_tail[3] + 12.0, (reaction, age, side, hand))
                        if frame.star_visible:
                            sx, sy = app.photo_rig_point("companion", frame.star_x, frame.star_y)
                            star_radius = 30.0
                            self.assertFalse(shifted_box[0] - star_radius <= sx <= shifted_box[2] + star_radius and shifted_box[1] - star_radius <= sy <= shifted_box[3] + star_radius, (reaction, age, side, frame.star_x, frame.star_y))
                            self.assertFalse(shifted_tail[0] - star_radius <= sx <= shifted_tail[2] + star_radius and shifted_tail[1] - star_radius <= sy <= shifted_tail[3] + star_radius, (reaction, age, side))
                    # The bubble never reaches the companion head/face band.
                    head_top = app.photo_rig_point("companion", app.PHOTO_HEAD_BOUNDS[0], app.PHOTO_HEAD_BOUNDS[1] + frame.head_y)[1]
                    self.assertLess(box[3] + frame.bubble_dy, head_top - 1.0, (reaction, age, sleepiness))
                    self.assertLess(tail[3] + frame.bubble_dy, head_top + 12.0, (reaction, age, sleepiness))

    def test_main_bubble_stays_clear_of_head_and_ear_pods(self):
        box = app.MAIN_BUBBLE_BOX
        tail = app.MAIN_BUBBLE_TAIL
        self.assertGreater(box[0], 0.0)
        self.assertLess(box[2], app.PHOTO_HEAD_BOUNDS[0])  # left of the shrunken head shell (x 157)
        self.assertGreater(tail[2], box[2] - 20.0)
        self.assertLessEqual(tail[2], 124.0)
        self.assertLessEqual(max(box[2], tail[2]), 140.0)  # clear of the left ear pod (x >= ~140.8 at rest)
        self.assertLess(tail[2], app.PHOTO_HEAD_BOUNDS[0])
        self.assertLessEqual(box[3], 148.0)
        # Over sampled frames no point of the tilting left ear pod enters the bubble box or tail.
        for reaction in range(6):
            for sleepiness in (0.04, 0.5, 1.0):
                for age in (0.15, 0.35, 0.6, 0.9, 1.2, 1.5, 1.8):
                    frame = frame_at(reaction, age, sleepiness=sleepiness)
                    if not frame.reacting:
                        continue
                    head_index = app.nearest_tilt_index(app.HEAD_TILTS, frame.head_tilt)
                    tilt = app.HEAD_TILTS[head_index]
                    dy = frame.bubble_dy
                    moving_box = (box[0], box[1] + dy, box[2], box[3] + dy)
                    moving_tail = (tail[0], tail[1] + dy, tail[2], tail[3] + dy)
                    for ex, ey in ear_pod_points():
                        ex, ey = rotate_point(ex, ey, tilt, frame.head_x, frame.head_y)
                        self.assertFalse(moving_box[0] <= ex <= moving_box[2] and moving_box[1] <= ey <= moving_box[3], (reaction, age, sleepiness, tilt, ex, ey))
                        self.assertFalse(moving_tail[0] <= ex <= moving_tail[2] and moving_tail[1] <= ey <= moving_tail[3], (reaction, age, sleepiness, tilt, ex, ey))
                    self.assertGreaterEqual(frame.bubble_dy, -3.0)
                    self.assertLess(frame.bubble_dy, 0.5)

    def test_main_bubble_text_uses_short_variants_that_fit(self):
        # The long status strings stay in the status label; bubbles keep the short labels/tickle copy.
        self.assertTrue(all(len(variant[1]) <= 16 for variants in app.BOT_REACTION_VARIANTS for variant in variants))
        self.assertTrue(all(len(line) <= 18 for tier in app.TICKLE_LAUGHS for line in tier))
        box = app.MAIN_BUBBLE_BOX
        self.assertGreaterEqual(box[2] - box[0], 100.0)
        self.assertEqual(app.MAIN_BUBBLE_TEXT, ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))


def opaque_alpha_rows(name):
    """(width, height, rows of alpha bytes) for the companion alpha-clean test."""
    width, height, pixel = decode_rgba_png(name)
    return width, height, [bytes(pixel(x, y)[3] for x in range(width)) for y in range(height)]


class UILayoutTests(unittest.TestCase):
    def test_timer_and_custom_controls_fit_at_200_percent_tk_scaling(self):
        try:
            display_probe = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        display_probe.withdraw()
        display_probe.update()
        display_probe.destroy()

        original_init = tk.Tk.__init__

        def high_dpi_init(window, *args, **kwargs):
            original_init(window, *args, **kwargs)
            window.tk.call("tk", "scaling", 2.6667)

        with mock.patch.object(tk.Tk, "__init__", high_dpi_init):
            timer = app.SleepTimerApp()
        try:
            timer.update()
            timer.timer_canvas.itemconfigure(timer.timer_text_id, text="24:00:00")
            timer.update_idletasks()
            canvas = timer.timer_canvas
            for item in (timer.timer_text_id, *timer.timer_glow_ids, "time_label", "shutdown_label"):
                with self.subTest(item=item):
                    left, top, right, bottom = canvas.bbox(item)
                    self.assertGreaterEqual(left, 0)
                    self.assertGreaterEqual(top, 0)
                    self.assertLessEqual(right, canvas.winfo_width())
                    self.assertLessEqual(bottom, canvas.winfo_height())

            timer.geometry("780x710")
            timer.update()
            for button in (
                timer.start_button, timer.cancel_button, timer.companion_button,
                timer.custom_button, timer.remove_button, timer.preview_button,
            ):
                with self.subTest(button=button._text):
                    left, top, right, bottom = button.bbox(button._text_id)
                    self.assertGreaterEqual(left, 4)
                    self.assertGreaterEqual(top, 0)
                    self.assertLessEqual(right, button.winfo_width() - 4)
                    self.assertLessEqual(bottom, button.winfo_height())

            header_title = timer.backdrop_canvas.bbox(timer.title_item)
            header_subtitle = timer.backdrop_canvas.bbox(timer.subtitle_item)
            self.assertLessEqual(header_title[3], header_subtitle[1])
            self.assertLessEqual(header_subtitle[3], app.main_layout(780, 710)["panel"][1])
            self.assertTrue(timer.status_label.winfo_ismapped())
            self.assertTrue(timer.detail_label.winfo_ismapped())
            timer.status_text.set("Sleep timer is running")
            timer.detail_text.set("Minimize to see the robot and time.")
            timer.update()
            self.assertLessEqual(timer.status_label.winfo_reqheight(), timer.status_label.winfo_height())
            self.assertLessEqual(timer.detail_label.winfo_reqheight(), timer.detail_label.winfo_height())

            timer.custom_presets.clear()  # In-memory only; keep the test independent of local settings.
            timer.session_presets.clear()
            timer._refresh_preset_list()
            timer._open_preset_menu()
            timer.update()
            self.assertEqual(len(timer.all_presets), len(app.DEFAULT_PRESETS))
            self.assertTrue(timer.preset_menu_scrollbar.winfo_ismapped())
            timer._close_preset_menu()

            long_name = "X" * app.MAX_PRESET_NAME_LENGTH
            timer.session_presets[long_name] = 30
            timer._refresh_preset_list(select=long_name)
            timer.update()
            selector = timer.preset_selector
            name_box = selector.bbox(timer.selector_text)
            detail_box = selector.bbox(timer.selector_detail)
            arrow_box = selector.bbox(timer.selector_arrow)
            self.assertLess(name_box[2], arrow_box[0])
            self.assertLessEqual(name_box[3], detail_box[1])
            self.assertGreaterEqual(arrow_box[1], 0)
            self.assertLessEqual(arrow_box[3], selector.winfo_height())
            self.assertEqual(timer.selected_preset.get(), long_name)
            self.assertTrue(selector.itemcget(timer.selector_text, "text").endswith("…"))
            timer._select_preset(long_name)
            timer.update()
            self.assertTrue(timer.detail_label.winfo_ismapped())
            self.assertLessEqual(timer.status_label.winfo_reqheight(), timer.status_label.winfo_height())

            timer._open_preset_menu()
            timer.update()
            menu_canvas = next(child for child in timer.preset_menu.winfo_children() if child.winfo_class() == "Canvas")
            menu_scrollbar = next(child for child in timer.preset_menu.winfo_children() if child.winfo_class() == "TScrollbar")
            self.assertTrue(menu_scrollbar.winfo_ismapped())
            rows = menu_canvas.winfo_children()[0].winfo_children()
            for row in rows:
                with self.subTest(preset=row._name_text):
                    self.assertLess(row.bbox(row._text_id)[2], row.bbox(row._detail_id)[0])
            menu_canvas.yview_moveto(0)
            rows[-1].event_generate("<FocusIn>")
            timer.update()
            self.assertGreater(menu_canvas.yview()[0], 0)
            timer._close_preset_menu()

            timer.show_custom_panel()
            timer._slide_custom_panel(0, False)
            timer.update()
            self.assertTrue(timer.custom_scrollbar.winfo_ismapped())
            self.assertTrue(timer.custom_steppers_stacked)
            self.assertTrue(timer.custom_back_button.winfo_ismapped())
            self.assertEqual(timer.custom_back_button.winfo_width(), 72)
            self.assertTrue(timer.minute_stepper.plus_button.winfo_ismapped())
            self.assertEqual(timer.minute_stepper.plus_button.winfo_width(), 38)
            timer.custom_scroll_canvas.yview_moveto(1.0)
            timer.update()
            timer.custom_hours.set("0")
            timer.custom_minutes.set("0")
            timer._submit_custom_panel()
            timer.update()
            self.assertGreaterEqual(int(float(timer.custom_scroll_canvas.cget("scrollregion").split()[-1])), timer.custom_content.winfo_reqheight())
            self.assertEqual(timer.custom_use_button.winfo_height(), timer.custom_use_button.winfo_reqheight())
            timer.custom_scroll_canvas.yview_moveto(0.0)
            timer._reveal_custom_focus(mock.Mock(widget=timer.custom_use_button))
            timer.update()
            self.assertLessEqual(
                timer.custom_use_button.winfo_rooty() + timer.custom_use_button.winfo_height(),
                timer.custom_scroll_canvas.winfo_rooty() + timer.custom_scroll_canvas.winfo_height(),
            )
            self.assertTrue(timer.custom_use_button.winfo_ismapped())
            timer.custom_scroll_canvas.yview_moveto(1.0)
            timer.update()
            viewport_top = timer.custom_scroll_canvas.winfo_rooty()
            viewport_bottom = viewport_top + timer.custom_scroll_canvas.winfo_height()
            button_top = timer.custom_use_button.winfo_rooty()
            button_bottom = button_top + timer.custom_use_button.winfo_height()
            self.assertGreaterEqual(button_top, viewport_top)
            self.assertLessEqual(button_bottom, viewport_bottom)
        finally:
            timer.on_close()

    def test_canvas_scroll_fraction_uses_full_content_height(self):
        self.assertAlmostEqual(app.canvas_scroll_fraction(120, 0, 720, 480), 1 / 6)
        self.assertEqual(app.canvas_scroll_fraction(-20, 0, 720, 480), 0)
        self.assertAlmostEqual(app.canvas_scroll_fraction(900, 0, 720, 480), 1 / 3)
        self.assertEqual(app.canvas_scroll_fraction(10, 5, 5, 100), 0)

    SUPPORTED_SIZES = ((900, 740), (780, 710), (1200, 900))
    # Layout-only sizes: 901x741 is the first window beyond the 900x740 subsample; 1800x1480 is the
    # maxsize cap; 1920x1080 checks the layout math even though the window cannot exceed 1800x1480.
    EXTRA_SIZES = ((901, 741), (1800, 1480), (1920, 1080), (780, 1100), (780, 1300), (840, 1100))

    def test_backdrop_assets_replace_the_old_wide_bedroom(self):
        self.assertEqual(png_size("night-bedroom.png"), (1800, 1480))
        self.assertEqual(png_size("moonlit-bedroom-square.png"), (290, 290))
        project = Path(app.__file__).resolve().parent
        self.assertTrue((project / "design" / "night-bedroom-open-sky-source.png").is_file())
        self.assertTrue((project / "design" / "moonlit-bedroom-source.png").is_file())  # original source preserved
        background_generator = (project / "tools" / "generate_app_background.py").read_text(encoding="utf-8")
        self.assertIn('SOURCE = DESIGN / "night-bedroom-open-sky-source.png"', background_generator)
        self.assertFalse((ASSET_ROOT / "moonlit-bedroom.png").exists())
        names = app.runtime_asset_names()
        self.assertEqual(len(names), 73)
        self.assertIn("night-bedroom.png", names)
        self.assertIn("moonlit-bedroom-square.png", names)
        self.assertNotIn("moonlit-bedroom.png", names)
        self.assertEqual(app.UNCHANGED_ASSETS, ("drift-off-v2.ico", "drift-off-icon.png", "moonlit-bedroom-square.png", "night-bedroom.png", "night-bedroom-wide.png", "dream-sheep.png"))
        self.assertEqual(app.MAIN_WINDOW_DEFAULT, (900, 740))
        self.assertEqual(app.MAIN_WINDOW_MIN, (780, 710))
        self.assertEqual((app.MAIN_BAR_HEIGHT, app.MAIN_DOCK_HEIGHT, app.MAIN_SCENE_SIZE), (64, 62, 290))
        self.assertEqual(app.BACKDROP_SMALL_SIZE, (900, 740))
        # The window is capped at the 1800x1480 backdrop art so a maximized window is always covered.
        self.assertEqual(app.BACKDROP_LARGE_SIZE, (1800, 1480))
        self.assertEqual(app.BACKDROP_LARGE_SIZE, png_size("night-bedroom.png"))
        self.assertEqual(app.BACKDROP_WIDE_SIZE, png_size("night-bedroom-wide.png"))

    def test_window_is_capped_at_the_backdrop_size(self):
        source = Path(app.__file__).resolve().read_text(encoding="utf-8")
        self.assertIn("self.maxsize(*BACKDROP_LARGE_SIZE)", source)
        self.assertIn("self.minsize(*MAIN_WINDOW_MIN)", source)
        self.assertEqual(app.BACKDROP_LARGE_SIZE, (1800, 1480))

    def test_main_layout_fits_and_never_overlaps_at_supported_sizes(self):
        for width, height in self.SUPPORTED_SIZES + self.EXTRA_SIZES:
            with self.subTest(size=(width, height)):
                layout = app.main_layout(width, height)
                panel, scene, timer, dock, bar = layout["panel"], layout["scene"], layout["timer_display"], layout["dock"], layout["bar"]
                for name, rect in (("panel", panel), ("scene", scene), ("timer_display", timer), ("dock", dock), ("bar", bar)):
                    self.assertEqual(len(rect), 4, name)
                    self.assertGreaterEqual(rect[0], 0.0, name)
                    self.assertGreaterEqual(rect[1], 0.0, name)
                    self.assertLessEqual(rect[2], width + 1e-6, name)
                    self.assertLessEqual(rect[3], height + 1e-6, name)
                    self.assertLess(rect[0], rect[2], name)
                    self.assertLess(rect[1], rect[3], name)
                # Control bar spans the bottom; scene is 290x290; dock is the glass pill.
                self.assertEqual(bar, (0.0, height - 64.0, float(width), float(height)))
                self.assertEqual(scene[2] - scene[0], 290.0)
                self.assertEqual(scene[3] - scene[1], 290.0)
                self.assertAlmostEqual(dock[3] - dock[1], 62.0)
                self.assertLessEqual(dock[2] - dock[0], 320.0 + 1e-6)
                self.assertGreaterEqual(dock[2] - dock[0], 250.0)
                self.assertGreater(timer[2] - timer[0], app.MAIN_TIMER_DISPLAY_SIZE[0])
                self.assertGreater(timer[3] - timer[1], app.MAIN_TIMER_DISPLAY_SIZE[1])
                self.assertAlmostEqual((timer[2] - timer[0]) / (timer[3] - timer[1]), 180.0 / 148.0)
                self.assertEqual(timer[3] - app.MAIN_TIMER_ROBOT_OVERLAP, scene[1])
                # The timer sits just behind the robot; all other regions stay separate.
                rects = [("panel", panel), ("timer_display", timer), ("scene", scene), ("dock", dock), ("bar", bar)]
                for first in range(len(rects)):
                    for second in range(first + 1, len(rects)):
                        if {rects[first][0], rects[second][0]} == {"timer_display", "scene"}:
                            continue
                        self.assertFalse(boxes_overlap(rects[first][1], rects[second][1]), (rects[first][0], rects[second][0]))
                header_bottom = float(layout["header_bottom"])
                for name, rect in rects:
                    self.assertLessEqual(header_bottom, rect[1], f"header overlaps {name}")
                self.assertLessEqual(panel[3], bar[1])
                self.assertLessEqual(dock[3], bar[1])
                self.assertLessEqual(scene[3], dock[1])
                # Header text anchors sit inside the header band, to the right of the left margin.
                for key in ("eyebrow", "title", "subtitle"):
                    x, y = layout[key]
                    self.assertGreaterEqual(x, 0.0)
                    self.assertLess(y + 6.0, header_bottom)
                    self.assertLessEqual(x, width - float(layout["margin"]))
                wrap = float(layout["subtitle_wrap"])
                self.assertGreaterEqual(wrap, 240.0)
                self.assertLessEqual(wrap, width - 2.0 * float(layout["margin"]) + 1e-6)

    def test_header_scales_and_compact_breakpoint(self):
        regular = app.main_layout(900, 740)
        compact = app.main_layout(780, 710)
        large = app.main_layout(1200, 900)
        self.assertFalse(regular["compact"])
        self.assertTrue(compact["compact"])
        self.assertFalse(large["compact"])
        self.assertEqual(regular["eyebrow"], (28.0, 20.0))
        self.assertEqual(regular["title"], (28.0, 34.0))
        self.assertEqual(regular["subtitle"], (28.0, 82.0))
        self.assertEqual(compact["eyebrow"], (16.0, 14.0))
        self.assertEqual(compact["title"], (16.0, 28.0))
        self.assertEqual(compact["subtitle"], (16.0, 76.0))
        # Subtitle wrap: 453 px text fits on one line at 900 wide, wraps at 780 wide.
        self.assertEqual(regular["subtitle_wrap"], 470.0)
        self.assertEqual(compact["subtitle_wrap"], 380.0)
        self.assertEqual(large["subtitle_wrap"], 470.0)
        self.assertLess(compact["header_bottom"], compact["panel"][1])
        self.assertLess(regular["header_bottom"], regular["panel"][1])
        # Left panel keeps a consistent width; the scene sits right of the panel.
        self.assertEqual(regular["panel"][2] - regular["panel"][0], 356.0)
        self.assertEqual(compact["panel"][2] - compact["panel"][0], 306.0)
        self.assertGreater(regular["scene"][0], regular["panel"][2])
        self.assertGreater(compact["scene"][0], compact["panel"][2])
        self.assertGreater(large["scene"][0], large["panel"][2])

    def test_backdrop_cover_plan_preserves_standard_and_wide_compositions(self):
        self.assertEqual(app.backdrop_scale_plan(900, 740), (False, (1, 2), (900, 740), (0, 0)))
        self.assertEqual(app.backdrop_scale_plan(780, 710), (False, (1, 2), (900, 740), (-60, -15)))
        self.assertEqual(app.backdrop_scale_plan(1200, 900), (True, (3, 4), (1350, 900), (-75, 0)))
        self.assertEqual(app.backdrop_scale_plan(1500, 1000), (True, (5, 6), (1500, 1000), (0, 0)))
        self.assertEqual(app.backdrop_scale_plan(1800, 1480), (False, (1, 1), (1800, 1480), (0, 0)))
        for width, height in self.SUPPORTED_SIZES + self.EXTRA_SIZES + ((1000, 760), (1400, 1000)):
            with self.subTest(size=(width, height)):
                use_wide, (numerator, denominator), (image_w, image_h), (x, y) = app.backdrop_scale_plan(width, height)
                source_w, source_h = app.BACKDROP_WIDE_SIZE if use_wide else app.BACKDROP_LARGE_SIZE
                self.assertGreaterEqual(image_w, width)
                self.assertGreaterEqual(image_h, height)
                self.assertEqual(image_w, math.ceil(source_w * numerator / denominator))
                self.assertEqual(image_h, math.ceil(source_h * numerator / denominator))
                self.assertEqual((x, y), (round((width - image_w) / 2), round((height - image_h) / 2)))

    def test_scene_crop_rect_uses_the_shared_backdrop_placement(self):
        # The crop helper and the renderer share backdrop_placement/scene_crop_rect; no duplicated math.
        for width, height in self.SUPPORTED_SIZES + self.EXTRA_SIZES + ((1000, 760), (1400, 1000)):
            with self.subTest(size=(width, height)):
                layout = app.main_layout(width, height)
                scene = layout["scene"]
                _use_wide, (image_w, image_h), (backdrop_x, backdrop_y) = app.backdrop_placement(width, height)
                left, top, right, bottom = app.scene_crop_rect(width, height, scene)
                self.assertGreaterEqual(left, 0, (width, height, left))
                self.assertGreaterEqual(top, 0)
                self.assertLessEqual(right, image_w, (width, height))
                self.assertLessEqual(bottom, image_h)
                self.assertEqual(right - left, 290)
                self.assertEqual(bottom - top, 290)
                # Exact crop: scene top-left in window space minus the backdrop offset (inside the image).
                self.assertEqual(left, max(0, min(int(round(scene[0])) - backdrop_x, image_w - 290)))
                self.assertEqual(top, max(0, min(int(round(scene[1])) - backdrop_y, image_h - 290)))
        # 900x740 default: 1:1 subsample, crop == scene rect == (492, 308)-(782, 598).
        self.assertEqual(app.main_layout(900, 740)["scene"], (492.0, 308.0, 782.0, 598.0))
        self.assertEqual(app.main_layout(900, 740)["panel"], (28.0, 113.0, 384.0, 633.0))  # height capped at 520
        self.assertEqual(app.main_layout(900, 740)["dock"], (477.0, 604.0, 797.0, 666.0))
        self.assertEqual(app.scene_crop_rect(900, 740, app.main_layout(900, 740)["scene"]), (492, 308, 782, 598))
        # Compact 780x710: centred 900x740 art at (-60, -15) -> crop (464, 293)-(754, 583).
        self.assertEqual(app.scene_crop_rect(780, 710, app.main_layout(780, 710)["scene"]), (464, 293, 754, 583))
        # 1200x900 uses the wide crop and keeps the 290px robot scene aligned.
        left, top, right, bottom = app.scene_crop_rect(1200, 900, app.main_layout(1200, 900)["scene"])
        self.assertEqual((right - left, bottom - top), (290, 290))
        # 1800x1480 (maxsize): full art at (0, 0).
        left, top, right, bottom = app.scene_crop_rect(1800, 1480, app.main_layout(1800, 1480)["scene"])
        self.assertEqual((left, top), tuple(int(round(v)) for v in app.main_layout(1800, 1480)["scene"][:2]))
        self.assertLessEqual(right, 1800)
        self.assertLessEqual(bottom, 1480)
        # 1920x1080 is layout-only; this ratio selects the wide art and still gives a valid scene crop.
        self.assertEqual(app.main_layout(1920, 1080)["scene"], (1002.0, 648.0, 1292.0, 938.0))
        crop = app.scene_crop_rect(1920, 1080, app.main_layout(1920, 1080)["scene"])
        self.assertEqual((crop[2] - crop[0], crop[3] - crop[1]), (290, 290))
        # A scene pushed outside the image is clamped inside the crop bounds.
        self.assertEqual(app.scene_crop_rect(900, 740, (900.0, 700.0, 1190.0, 990.0)), (610, 450, 900, 740))
        self.assertEqual(app.scene_crop_rect(900, 740, (-50.0, -40.0, 240.0, 250.0)), (0, 0, 290, 290))

    def test_backdrop_and_header_wiring_uses_the_new_asset(self):
        source = Path(app.__file__).resolve().read_text(encoding="utf-8")
        self.assertIn("assets/night-bedroom.png", source)
        self.assertIn("assets/night-bedroom-wide.png", source)
        self.assertIn("assets/moonlit-bedroom-square.png", source)
        self.assertIn('"-subsample", denominator, denominator', source)
        self.assertIn('self.tk.call(self.hero_image, "copy", source, "-from"', source)
        # The geometry helpers drive both the renderer and these tests.
        backdrop_source = inspect.getsource(app.SleepTimerApp._update_backdrop_geometry)
        self.assertIn("backdrop_scale_plan(", backdrop_source)
        crop_source = inspect.getsource(app.SleepTimerApp._update_scene_backdrop)
        self.assertIn("scene_crop_rect(window_width, window_height, scene", crop_source)
        layout_source = inspect.getsource(app.SleepTimerApp._apply_responsive_layout)
        self.assertIn("self._update_scene_backdrop(window_width, window_height, scene)", layout_source)
        self.assertIn("self._update_backdrop_geometry(window_width, window_height)", layout_source)
        # The crop helper is the single source of truth: _update_scene_backdrop no longer recomputes offsets.
        self.assertNotIn("self.backdrop_x", crop_source)
        self.assertNotIn("backdrop_placement", crop_source)
        self.assertIn("self.backdrop_canvas.pack(fill=\"both\", expand=True)", source)
        self.assertIn("self.control_bar.place(", source)
        self.assertIn("self.status_dock.place(", source)
        self.assertIn("self.left_panel.place(", source)
        self.assertIn("self.canvas.place(", source)
        # Round-3 left-panel polish: bottom-packed note and capped control row.
        # The custom button's reachability is covered by the live DPI test above.
        self.assertIn('note.pack(side="bottom", fill="x", pady=(12, 0))', source)
        self.assertIn("self.control_row.pack_configure(padx=(row_pad, row_pad))", source)
        self.assertIn("control_row_padding(float(bar[2] - bar[0]))", source)

    def test_left_panel_dead_band_is_capped_and_dock_stays_anchored(self):
        # Panel caps at 520 px (compact 560) so tall windows keep the controls together; the dock
        # stays pinned just above the 64 px bar.
        for width, height in self.SUPPORTED_SIZES + self.EXTRA_SIZES + ((1400, 1000),):
            with self.subTest(size=(width, height)):
                layout = app.main_layout(width, height)
                panel, dock, bar = layout["panel"], layout["dock"], layout["bar"]
                compact = bool(layout["compact"])
                self.assertEqual(layout["compact"], width < 840)
                limit = 560.0 if compact else 520.0
                self.assertLessEqual(panel[3] - panel[1], limit + 1e-6)
                self.assertEqual(dock[3], height - float(app.MAIN_BAR_HEIGHT) - 10.0)
                self.assertEqual(dock[3] - dock[1], float(app.MAIN_DOCK_HEIGHT))
                self.assertLessEqual(panel[3], bar[1])
                self.assertLessEqual(panel[3], dock[3])
        # 900x740: panel 113..633 (520 tall), dock 604..666 -> no dead band in the controls.
        layout = app.main_layout(900, 740)
        self.assertAlmostEqual(layout["panel"][3] - layout["panel"][1], 520.0)
        self.assertEqual(layout["panel"][3], 633.0)
        self.assertEqual(layout["dock"], (477.0, 604.0, 797.0, 666.0))
        # 1200x900: panel capped at 633 while the dock stays at 764..826 (backdrop shows in the gap).
        layout = app.main_layout(1200, 900)
        self.assertEqual(layout["panel"], (28.0, 113.0, 384.0, 633.0))
        self.assertEqual(layout["dock"][3], 826.0)
        self.assertEqual(layout["dock"][1], 764.0)
        self.assertEqual(layout["bar"][1], 836.0)
        self.assertLessEqual(layout["panel"][3] + 100.0, layout["bar"][1])
        # 780x710 compact: height-limited at 636 (512 tall <= 560 limit); dock pinned above the bar.
        layout = app.main_layout(780, 710)
        self.assertEqual(layout["panel"], (16.0, 124.0, 322.0, 636.0))
        self.assertEqual(layout["dock"], (389.0, 574.0, 709.0, 636.0))
        # 1800x1480: panel stays compact-height at the top; dock at the bottom above the bar.
        layout = app.main_layout(1800, 1480)
        self.assertAlmostEqual(layout["panel"][3] - layout["panel"][1], 520.0)
        self.assertEqual(layout["dock"][3], 1406.0)
        self.assertEqual(layout["dock"][1], 1344.0)

    def test_control_row_is_capped_and_centred_on_wide_windows(self):
        self.assertEqual(app.CONTROL_ROW_MAX_WIDTH, 900.0)
        self.assertEqual(app.CONTROL_ROW_MIN_PAD, 24.0)
        self.assertEqual(app.control_row_padding(780), 24.0)
        self.assertEqual(app.control_row_padding(900), 24.0)
        self.assertEqual(app.control_row_padding(960), 30.0)
        self.assertEqual(app.control_row_padding(1200), 150.0)
        self.assertEqual(app.control_row_padding(1800), 450.0)
        self.assertEqual(app.control_row_padding(2400), 750.0)
        # Sanity: the padded row never exceeds 900 px; wide windows use equal side margins (centred).
        for width in (960, 1200, 1400, 1800, 1920):
            pad = app.control_row_padding(float(width))
            inner = width - 2.0 * pad
            self.assertLessEqual(inner, 900.0 + 1e-6)
            self.assertGreaterEqual(pad, 24.0)
            self.assertAlmostEqual(pad, (width - inner) / 2.0, places=6)  # equal side margins keep it centred
            if width >= 948.0:
                self.assertAlmostEqual(inner, 900.0, places=6)

    def test_dead_ui_tokens_are_removed(self):
        self.assertFalse(hasattr(app, "RIG_LAYERS"))
        self.assertFalse(hasattr(app, "FACE_SCREEN_COLOR"))

    def test_bed_and_blanket_stay_inside_the_main_scene_with_a_margin(self):
        # Right-edge cleanup: the bed and quilt must keep at least 4 px of dark margin in the 290 scene.
        for part in ("bed", "blanket"):
            with self.subTest(part=part):
                width, height, pixel = decode_rgba_png(f"robot-rig-{part}-main.png")
                anchor_x, anchor_y = app.MAIN_RIG_ANCHORS[part]
                left_world = anchor_x - width / 2.0
                top_world = anchor_y - height / 2.0
                opaque = [(x, y) for y in range(height) for x in range(width) if pixel(x, y)[3] >= 128]
                xs = [x for x, _y in opaque]
                ys = [y for _x, y in opaque]
                right = left_world + max(xs)
                left = left_world + min(xs)
                top = top_world + min(ys)
                bottom = top_world + max(ys)
                self.assertLessEqual(right, 286.0, f"{part} right edge must leave >=4 px margin")
                self.assertGreaterEqual(left, 4.0, f"{part} left edge must leave >=4 px margin")
                self.assertGreaterEqual(top, 4.0)
                self.assertLessEqual(bottom, 286.0)

    def test_companion_art_has_no_wide_halo_for_the_chroma_key(self):
        # Every alpha>0 pixel of each companion PNG must sit within 2 px of an alpha>=128 pixel.
        stems = [
            *(f"robot-rig-{part}" for part in app.RIG_PARTS),
            *(f"robot-rig-head-{index}" for index in range(len(app.HEAD_TILTS))),
            *(f"robot-rig-antenna-{index}" for index in range(len(app.ANTENNA_TILTS))),
            "robot-rig-arm-left", "robot-rig-arm-right",
            *(f"robot-pose-{pose}" for pose in app.RIG_POSES),
            "robot-prop-star",
        ]
        self.assertEqual(len(stems), 30)
        failures = []
        for stem in stems:
            name = f"{stem}-companion.png"
            width, height, rows = opaque_alpha_rows(name)
            opaque_masks = [bytes(1 if alpha >= 128 else 0 for alpha in row) for row in rows]
            translucent = [(x, y) for y, row in enumerate(rows) for x, alpha in enumerate(row) if 0 < alpha < 128]
            for x, y in translucent:
                near = False
                for yy in range(max(0, y - 2), min(height, y + 3)):
                    if opaque_masks[yy][max(0, x - 2):x + 3].count(1):
                        near = True
                        break
                if not near:
                    failures.append((name, x, y))
                    break
        self.assertEqual(failures, [], "companion PNGs must not carry glow/haze beyond 2 px of opaque art")


class InteractionSoundTests(unittest.TestCase):
    def test_sfx_wavs_are_valid_mono_16bit_44k_clips(self):
        self.assertEqual(app.INTERACTION_SOUND_NAMES, ("wave.wav", "cuddle.wav", "wish.wav", "cozy.wav", "boop.wav", "dance.wav", "tickle.wav"))
        for name in app.INTERACTION_SOUND_NAMES:
            path = ASSET_ROOT / "sfx" / name
            self.assertTrue(path.is_file(), name)
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 1, name)
                self.assertEqual(wav.getsampwidth(), 2, name)
                self.assertEqual(wav.getframerate(), 44100, name)
                self.assertEqual(wav.getcomptype(), "NONE", name)
                duration = wav.getnframes() / float(wav.getframerate())
                self.assertGreaterEqual(duration, 0.05, name)
                self.assertLessEqual(duration, 1.0, name)
        self.assertEqual(set(app.SOUND_ASSETS), {f"sfx/{name}" for name in app.INTERACTION_SOUND_NAMES})
        self.assertEqual(len(app.SOUND_ASSETS), 7)
        self.assertNotIn("sfx/CREDITS.md", app.runtime_asset_names())
        self.assertTrue((ASSET_ROOT / "sfx" / "CREDITS.md").is_file())

    def test_reaction_sound_mapping_is_complete(self):
        self.assertEqual(app.INTERACTION_SOUND_FILES, {0: "wave.wav", 1: "cuddle.wav", 2: "wish.wav", 3: "cozy.wav", 4: "boop.wav", 5: "dance.wav"})
        self.assertEqual([app.interaction_sound_name(i) for i in range(6)], ["wave.wav", "cuddle.wav", "wish.wav", "cozy.wav", "boop.wav", "dance.wav"])
        self.assertIsNone(app.interaction_sound_name(-1))
        self.assertIsNone(app.interaction_sound_name(6))
        self.assertEqual(app.TICKLE_SOUND_FILE, "tickle.wav")
        self.assertEqual(app.TICKLE_SOUND_MIN_INTERVAL, 0.45)
        for index in range(6):
            file_name = app.interaction_sound_name(index)
            path = app.interaction_sound_path(file_name)
            self.assertEqual(path.name, file_name)
            self.assertTrue(path.is_file(), str(path))
            self.assertEqual(path.parent.name, "sfx")
        self.assertEqual(app.interaction_sound_path("tickle.wav").name, "tickle.wav")

    def test_toggle_defaults_on_and_checkbox_follows_motion_toggle(self):
        init_source = inspect.getsource(app.SleepTimerApp.__init__)
        self.assertIn("self.interaction_sounds = tk.BooleanVar(value=True)", init_source)
        self.assertIn("self.sound_enabled = tk.BooleanVar(value=True)", init_source)
        ui_source = inspect.getsource(app.SleepTimerApp._build_ui)
        self.assertIn('text="Play gentle robot sounds", variable=self.interaction_sounds', ui_source)
        motion_index = ui_source.index('text="Reduce ambient animation"')
        sounds_index = ui_source.index('text="Play gentle robot sounds"')
        self.assertLess(motion_index, sounds_index)  # right after "Reduce ambient animation"
        self.assertLess(ui_source.index('text="Play a soft rising night pulse"'), motion_index)
        # Independent toggle: its own BooleanVar, no command wired to the final-minute sound option.
        self.assertNotIn("variable=self.interaction_sounds, command=", ui_source)
        self.assertNotIn("variable=self.sound_enabled, command=", ui_source)

    def test_reaction_sound_plays_only_when_toggle_is_on(self):
        toggle_on = SimpleNamespace(interaction_sounds=SimpleNamespace(get=lambda: True))
        toggle_off = SimpleNamespace(interaction_sounds=SimpleNamespace(get=lambda: False))
        with mock.patch.object(app, "play_sound_file", return_value=True) as play:
            for reaction in range(6):
                self.assertTrue(app.SleepTimerApp._play_interaction_sound(toggle_on, reaction))
            self.assertEqual([call.args[0].name for call in play.call_args_list], ["wave.wav", "cuddle.wav", "wish.wav", "cozy.wav", "boop.wav", "dance.wav"])
            self.assertTrue(all(call.args[0].parent.name == "sfx" for call in play.call_args_list))
            play.reset_mock()
            self.assertFalse(app.SleepTimerApp._play_interaction_sound(toggle_off, 0))
            play.assert_not_called()
            # Idle/unknown reactions never play; a missing or broken toggle is silent and never crashes.
            self.assertFalse(app.SleepTimerApp._play_interaction_sound(toggle_on, -1))
            self.assertFalse(app.SleepTimerApp._play_interaction_sound(toggle_on, 9))
            play.assert_not_called()
            self.assertFalse(app.SleepTimerApp._play_interaction_sound(SimpleNamespace(), 0))
            play.assert_not_called()
            broken = SimpleNamespace(interaction_sounds=SimpleNamespace(get=mock.Mock(side_effect=RuntimeError("no tk"))))
            self.assertFalse(app.SleepTimerApp._play_interaction_sound(broken, 0))
            play.assert_not_called()

    def test_trigger_plays_mapped_sound_for_main_and_companion_clicks(self):
        # _trigger_bot_reaction is the single trigger seam for main clicks, companion clicks and the companion ring click.
        for method in (app.SleepTimerApp._react_to_bot_click, app.SleepTimerApp._commit_companion_click):
            self.assertIn("_trigger_bot_reaction", inspect.getsource(method), method.__name__)
        fake_app = SimpleNamespace(
            bot_reaction=-1,
            bot_reaction_started=-100.0,
            animation_started=0.0,
            state=SimpleNamespace(running=True),
            status_text=mock.Mock(),
            canvas=mock.Mock(),
            timer_canvas=mock.Mock(),
            bot_reaction_text=42,
            interaction_sounds=SimpleNamespace(get=lambda: True),
        )
        fake_app._play_interaction_sound = lambda reaction: app.SleepTimerApp._play_interaction_sound(fake_app, reaction)
        with mock.patch.object(app, "play_sound_file", return_value=True) as play, mock.patch.object(app.time, "monotonic", return_value=2.0):
            app.SleepTimerApp._trigger_bot_reaction(fake_app)
        pose = fake_app.bot_reaction
        self.assertEqual(pose, 0)
        self.assertEqual(play.call_count, 1)
        self.assertEqual(play.call_args.args[0].name, app.INTERACTION_SOUND_FILES[pose])
        # Toggle off suppresses the whole chain (no PlaySound, no crash).
        fake_app.interaction_sounds = SimpleNamespace(get=lambda: False)
        with mock.patch.object(app, "play_sound_file", return_value=True) as play, mock.patch.object(app.time, "monotonic", return_value=3.0):
            app.SleepTimerApp._trigger_bot_reaction(fake_app)
        play.assert_not_called()

    def test_tickle_sound_is_rate_limited(self):
        fake_app = SimpleNamespace(
            animation_started=0.0,
            bot_tickle_intensity=0.0,
            bot_tickle_until=-100.0,
            bot_tickle_copy="hehe!",
            canvas=mock.Mock(),
            bot_reaction_text=42,
            interaction_sounds=SimpleNamespace(get=lambda: True),
        )
        fake_app._play_tickle_sound = lambda now=None: app.SleepTimerApp._play_tickle_sound(fake_app, now)
        # 10.0 plays (cooldown to 10.45), 10.2 suppressed, 10.5 plays (to 10.95), 10.9 suppressed, 11.0 plays.
        with mock.patch.object(app, "play_sound_file", return_value=True) as play, mock.patch.object(app.time, "monotonic", side_effect=[10.0, 10.2, 10.5, 10.9, 11.0]):
            for _ in range(5):
                app.SleepTimerApp._start_bot_tickle(fake_app, 150.0)
        self.assertEqual(play.call_count, 3)
        self.assertTrue(all(call.args[0].name == "tickle.wav" and call.args[0].parent.name == "sfx" for call in play.call_args_list))
        self.assertEqual(fake_app.canvas.itemconfigure.call_count, 5)
        # Toggle off: no tickle sound, and the cooldown is not consumed.
        fake_app_off = SimpleNamespace(
            animation_started=0.0, bot_tickle_intensity=0.0, bot_tickle_until=-100.0, bot_tickle_copy="hehe!",
            canvas=mock.Mock(), bot_reaction_text=42, interaction_sounds=SimpleNamespace(get=lambda: False),
        )
        fake_app_off._play_tickle_sound = lambda now=None: app.SleepTimerApp._play_tickle_sound(fake_app_off, now)
        with mock.patch.object(app, "play_sound_file", return_value=True) as play, mock.patch.object(app.time, "monotonic", side_effect=[1.0, 1.1]):
            app.SleepTimerApp._start_bot_tickle(fake_app_off, 150.0)
            app.SleepTimerApp._start_bot_tickle(fake_app_off, 150.0)
        play.assert_not_called()
        self.assertFalse(hasattr(fake_app_off, "bot_tickle_sound_until"))

    def test_play_sound_file_is_guarded_and_silent_on_errors(self):
        # No winsound, missing file, host errors -> False and no exception.
        with mock.patch.object(app, "winsound", None):
            self.assertFalse(app.play_sound_file(ASSET_ROOT / "sfx" / "wave.wav"))
        self.assertFalse(app.play_sound_file(ASSET_ROOT / "sfx" / "does-not-exist.wav"))
        self.assertFalse(app.play_sound_file(ASSET_ROOT / "sfx"))
        fake_winsound = mock.Mock()
        fake_winsound.SND_FILENAME = 0x20000
        fake_winsound.SND_ASYNC = 0x1
        fake_winsound.SND_NODEFAULT = 0x2
        fake_winsound.SND_NOSTOP = 0x10
        with mock.patch.object(app, "winsound", fake_winsound):
            self.assertTrue(app.play_sound_file(ASSET_ROOT / "sfx" / "wave.wav"))
            fake_winsound.PlaySound.assert_called_once_with(str(ASSET_ROOT / "sfx" / "wave.wav"), 0x20000 | 0x1 | 0x2 | 0x10)
            fake_winsound.PlaySound.reset_mock()
            fake_winsound.PlaySound.side_effect = RuntimeError("no audio device")
            self.assertFalse(app.play_sound_file(ASSET_ROOT / "sfx" / "wave.wav"))
            fake_winsound.PlaySound.side_effect = OSError("driver missing")
            self.assertFalse(app.play_sound_file(ASSET_ROOT / "sfx" / "wave.wav"))
        # SND_ASYNC is requested so playback never blocks the animation loop.
        play_source = inspect.getsource(app.play_sound_file)
        self.assertIn("winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT", play_source)


class CompanionPaletteTests(unittest.TestCase):
    def test_companion_effect_colours_are_deeper_while_main_keeps_pastels(self):
        self.assertEqual((app.WAVE_MINT, app.HEART_PINK, app.NOTE_GOLD, app.SPARKLE_GOLD, app.PING_MINT), ("#9DFFE0", "#FF9CC6", "#FFE29C", "#FFE9A8", "#8CFFE4"))
        self.assertEqual(app.COMPANION_WAVE_COLOR, "#4FD9B8")
        self.assertEqual(app.COMPANION_WAVE_UNDERSTROKE, "#2A5A52")
        self.assertEqual(app.COMPANION_HEART_COLOR, "#FF7FA8")
        self.assertEqual(app.COMPANION_NOTE_COLOR, "#FFC96B")
        self.assertEqual(app.COMPANION_SPARKLE_COLORS, ("#FFD27A", "#7FE8D0", "#FFD27A"))
        self.assertEqual(app.COMPANION_PING_COLOR, "#4FD9B8")
        self.assertEqual(app.COMPANION_Z_COLOR, "#E9E4FF")
        self.assertEqual(app.COMPANION_Z_FLOOR, 0.85)
        self.assertEqual(app.blend_color(app.EFFECT_FADE_COLOR, app.COMPANION_HEART_COLOR, 1.0), "#FF7FA8")
        self.assertEqual(app.blend_color(app.EFFECT_FADE_COLOR, app.HEART_PINK, 1.0), "#FF9CC6")
        create_source = inspect.getsource(app.SleepTimerApp._create_robot_surface)
        for snippet in (
            'companion = surface == "companion"',
            "wave_color = COMPANION_WAVE_COLOR if companion else WAVE_MINT",
            "heart_color = COMPANION_HEART_COLOR if companion else HEART_PINK",
            "note_color = COMPANION_NOTE_COLOR if companion else NOTE_GOLD",
            "ping_color = COMPANION_PING_COLOR if companion else PING_MINT",
            "sparkle_colors = COMPANION_SPARKLE_COLORS if companion else (SPARKLE_GOLD, SPARKLE_GOLD, SPARKLE_GOLD)",
            '"wave-under": [create("line", 0, 0, 1, 1, fill=COMPANION_WAVE_UNDERSTROKE',
            "COMPANION_Z_COLOR if companion else self.ACCENT_LIGHT",
        ):
            self.assertIn(snippet, create_source)
        render_source = inspect.getsource(app.SleepTimerApp._render_effects)
        for snippet in (
            'companion = surface == "companion"',
            "heart_base = COMPANION_HEART_COLOR if companion else HEART_PINK",
            "note_base = COMPANION_NOTE_COLOR if companion else NOTE_GOLD",
            "ping_base = COMPANION_PING_COLOR if companion else PING_MINT",
            "sparkle_base = COMPANION_SPARKLE_COLORS[index] if companion else SPARKLE_GOLD",
            "if companion and index < len(arcs):",
            "z_color, z_floor = COMPANION_Z_COLOR, COMPANION_Z_FLOOR",
            "z_color, z_floor = self.ACCENT_LIGHT, 0.80",
            "z_floor + (1.0 - z_floor) * sleepiness",
        ):
            self.assertIn(snippet, render_source)
        # Companion base colours are deeper (lower luminance) than the main pastels; main glow floor stays 0.80.
        def luminance(hex_color):
            red, green, blue = (int(hex_color[index:index + 2], 16) for index in (1, 3, 5))
            return 0.2126 * red + 0.7152 * green + 0.0722 * blue
        for companion_color, main_color in (
            (app.COMPANION_WAVE_COLOR, app.WAVE_MINT),
            (app.COMPANION_HEART_COLOR, app.HEART_PINK),
            (app.COMPANION_NOTE_COLOR, app.NOTE_GOLD),
            (app.COMPANION_PING_COLOR, app.PING_MINT),
            (app.COMPANION_SPARKLE_COLORS[0], app.SPARKLE_GOLD),
        ):
            self.assertLess(luminance(companion_color), luminance(main_color), (companion_color, main_color))
        self.assertGreater(app.COMPANION_Z_FLOOR, 0.80)  # Zs blend less toward the dark fade colour on the companion
        self.assertLess(luminance(app.COMPANION_WAVE_UNDERSTROKE), luminance(app.COMPANION_WAVE_COLOR))


class CaptureSafetyTests(unittest.TestCase):
    def test_manual_timer_refresh_leaves_no_countdown_callback_armed(self):
        timer = SimpleNamespace(tick_job=None, after_cancel=mock.Mock())

        def schedule_next_tick():
            timer.tick_job = "after#1"

        timer._tick = schedule_next_tick
        refresh_timer_for_capture(timer)

        timer.after_cancel.assert_called_once_with("after#1")
        self.assertIsNone(timer.tick_job)

    def test_capture_expiry_cancels_timer_without_calling_shutdown_handler(self):
        real_finish = mock.Mock(name="real_finish_timer")
        timer = SimpleNamespace(
            cancel_timer=mock.Mock(),
            _finish_timer=real_finish,
        )

        disarm_shutdown_for_capture(timer)
        timer._finish_timer()

        timer.cancel_timer.assert_called_once_with()
        self.assertIsNone(timer.tick_job)
        real_finish.assert_not_called()


class TimerStateTests(unittest.TestCase):
    def test_monotonic_countdown_and_cancel(self):
        timer = TimerState()
        timer.start(120, now=10.0)
        self.assertEqual(timer.remaining(now=10.2), 120)
        self.assertEqual(timer.remaining(now=70.0), 60)
        self.assertEqual(timer.remaining(now=131.0), 0)
        timer.cancel()
        self.assertFalse(timer.running)


class InteractionTests(unittest.TestCase):
    def test_render_path_never_allocates_canvas_items(self):
        # Animation only mutates pooled items; item creation is confined to setup methods.
        for method in (
            app.SleepTimerApp._animate_scene,
            app.SleepTimerApp._animate_companion,
            app.SleepTimerApp._render_robot_surface,
            app.SleepTimerApp._render_face,
            app.SleepTimerApp._render_effects,
            app.SleepTimerApp._render_bubble,
            app.SleepTimerApp._render_vector_robot,
            app.SleepTimerApp._trigger_bot_reaction,
        ):
            source = inspect.getsource(method)
            self.assertNotIn(".create_", source, method.__name__)
            self.assertNotIn("create_oval", source, method.__name__)
            self.assertNotIn("create_line", source, method.__name__)
            self.assertNotIn("create_text", source, method.__name__)
            self.assertNotIn("create_image", source, method.__name__)
            self.assertNotIn("create_polygon", source, method.__name__)
        setup_source = inspect.getsource(app.SleepTimerApp._create_robot_surface)
        self.assertIn('create("oval"', setup_source)
        self.assertIn('create("text"', setup_source)
        self.assertIn('create("line"', setup_source)
        self.assertIn('create("polygon"', setup_source)

    def test_canvas_controls_relayout_immediately_on_resize(self):
        button = SimpleNamespace(_button_width=100, _button_height=40, _layout_items=mock.Mock())
        app.AnimatedButton._resize(button, SimpleNamespace(width=246, height=52))
        self.assertEqual((button._button_width, button._button_height), (246, 52))
        button._layout_items.assert_called_once_with()

        menu_item = SimpleNamespace(_width=120, _layout_items=mock.Mock())
        app.AnimatedMenuItem._resize(menu_item, SimpleNamespace(width=275))
        self.assertEqual(menu_item._width, 275)
        menu_item._layout_items.assert_called_once_with()

    def test_responsive_layout_coalesces_without_trailing_edge_cancellation(self):
        fake_app = SimpleNamespace(
            resize_dirty=False,
            resize_job=None,
            after=mock.Mock(return_value="layout-frame"),
            _apply_responsive_layout=mock.Mock(),
        )
        app.SleepTimerApp._schedule_responsive_layout(fake_app)
        app.SleepTimerApp._schedule_responsive_layout(fake_app)
        self.assertTrue(fake_app.resize_dirty)
        self.assertEqual(fake_app.resize_job, "layout-frame")
        fake_app.after.assert_called_once_with(16, fake_app._apply_responsive_layout)

    def test_companion_photo_rig_is_one_scaled_main_rig(self):
        for part, main_anchor in app.MAIN_RIG_ANCHORS.items():
            self.assertEqual(app.photo_rig_anchor("main", part), main_anchor)
            expected = app.photo_rig_point("companion", *main_anchor)
            self.assertEqual(app.photo_rig_anchor("companion", part), expected)

    def test_keyboard_button_invokes_on_return_and_completed_space_press(self):
        invoke = mock.Mock()
        fake_button = SimpleNamespace(_pressed=False, _enabled=True, _invoke=invoke)

        result = app.AnimatedButton._keyboard_release(fake_button, SimpleNamespace(keysym="Return"))
        self.assertEqual(result, "break")
        invoke.assert_called_once_with()

        invoke.reset_mock()
        fake_button._pressed = True
        result = app.AnimatedButton._keyboard_release(fake_button, SimpleNamespace(keysym="space"))
        self.assertEqual(result, "break")
        self.assertFalse(fake_button._pressed)
        invoke.assert_called_once_with()

    def test_keyboard_button_ignores_unpressed_space_and_disabled_return(self):
        invoke = mock.Mock()
        fake_button = SimpleNamespace(_pressed=False, _enabled=True, _invoke=invoke)
        app.AnimatedButton._keyboard_release(fake_button, SimpleNamespace(keysym="space"))
        invoke.assert_not_called()

        fake_button._enabled = False
        app.AnimatedButton._keyboard_release(fake_button, SimpleNamespace(keysym="Return"))
        invoke.assert_not_called()

    def test_robot_reaction_preserves_running_timer_status(self):
        fake_app = SimpleNamespace(
            bot_reaction=-1,
            bot_reaction_started=-100.0,
            animation_started=0.0,
            state=SimpleNamespace(running=True),
            status_text=mock.Mock(),
            canvas=mock.Mock(),
            bot_reaction_text=42,
            _play_interaction_sound=mock.Mock(),
        )
        with mock.patch.object(app.time, "monotonic", return_value=2.0):
            app.SleepTimerApp._trigger_bot_reaction(fake_app)
        fake_app._play_interaction_sound.assert_called_once_with(0)
        fake_app.status_text.set.assert_not_called()
        fake_app.canvas.itemconfigure.assert_called_once_with(42, text="hi there!")
        self.assertEqual(fake_app.bot_reaction, 0)
        low, high = app.REACTION_DURATION_RANGES[0]
        self.assertTrue(low <= fake_app.bot_reaction_duration <= high)

    def test_triggered_reactions_cycle_durations_and_variants(self):
        fake_app = SimpleNamespace(
            bot_reaction=0,
            bot_reaction_started=-100.0,
            animation_started=0.0,
            state=SimpleNamespace(running=False),
            status_text=mock.Mock(),
            canvas=mock.Mock(),
            bot_reaction_text=42,
            active_bot_bubble="hi there!",
            _play_interaction_sound=mock.Mock(),
        )
        with mock.patch.object(app.time, "monotonic", return_value=2.0):
            app.SleepTimerApp._trigger_bot_reaction(fake_app)
        fake_app._play_interaction_sound.assert_called_once_with(fake_app.bot_reaction)
        fake_app.status_text.set.assert_called_once_with(fake_app.active_bot_status)
        self.assertNotEqual(fake_app.bot_reaction, 0)
        low, high = app.REACTION_DURATION_RANGES[fake_app.bot_reaction]
        self.assertTrue(low <= fake_app.bot_reaction_duration <= high)
        label = fake_app.active_bot_bubble
        self.assertIn(label, [variant[1] for variant in app.BOT_REACTION_VARIANTS[fake_app.bot_reaction]])
        self.assertNotEqual(label, "hi there!")

    def test_escape_closes_the_topmost_ui_layer_before_cancelling(self):
        fake_app = SimpleNamespace(
            custom_panel_visible=True,
            preset_menu_open=True,
            state=SimpleNamespace(running=True),
            hide_custom_panel=mock.Mock(),
            _close_preset_menu=mock.Mock(),
            cancel_timer=mock.Mock(),
        )
        app.SleepTimerApp._handle_escape(fake_app, None)
        fake_app.hide_custom_panel.assert_called_once_with()
        fake_app._close_preset_menu.assert_not_called()
        fake_app.cancel_timer.assert_not_called()

        fake_app.custom_panel_visible = False
        app.SleepTimerApp._handle_escape(fake_app, None)
        fake_app._close_preset_menu.assert_called_once_with()
        fake_app.cancel_timer.assert_not_called()

        fake_app.preset_menu_open = False
        app.SleepTimerApp._handle_escape(fake_app, None)
        fake_app.cancel_timer.assert_called_once_with()

    def test_companion_single_click_schedules_one_reaction(self):
        fake_app = SimpleNamespace(
            companion_drag_origin=(100, 100, 20, 20),
            companion_dragged=False,
            companion_click_job=None,
            after=mock.Mock(return_value="click-job"),
            after_cancel=mock.Mock(),
            _commit_companion_click=mock.Mock(),
        )

        with mock.patch.object(app.os, "name", "posix"):
            app.SleepTimerApp._release_companion_drag(fake_app, None)

        self.assertIsNone(fake_app.companion_drag_origin)
        self.assertEqual(fake_app.companion_click_job, "click-job")
        fake_app.after.assert_called_once_with(350, fake_app._commit_companion_click)
        fake_app.after_cancel.assert_not_called()

    def test_companion_cloud_click_only_moves_and_does_not_react(self):
        fake_app = SimpleNamespace(
            companion_drag_origin=(100, 100, 20, 20),
            companion_dragged=False,
            companion_click_job=None,
            after=mock.Mock(),
            after_cancel=mock.Mock(),
            _set_companion_hint=mock.Mock(),
        )

        app.SleepTimerApp._release_companion_drag(fake_app, SimpleNamespace(x=50, y=50))

        self.assertIsNone(fake_app.companion_drag_origin)
        self.assertIsNone(fake_app.companion_click_job)
        fake_app.after.assert_not_called()

    def test_companion_double_click_cancels_pending_click_and_opens(self):
        window = mock.Mock()
        fake_app = SimpleNamespace(
            companion_click_job="click-job",
            companion_drag_origin=(100, 100, 20, 20),
            companion_window=window,
            after_cancel=mock.Mock(),
            _set_companion_hint=mock.Mock(),
            exit_companion_mode=mock.Mock(),
        )

        result = app.SleepTimerApp._handle_companion_double_click(fake_app, None)

        self.assertEqual(result, "break")
        fake_app.after_cancel.assert_called_once_with("click-job")
        self.assertIsNone(fake_app.companion_click_job)
        self.assertIsNone(fake_app.companion_drag_origin)
        window.update_idletasks.assert_called_once_with()
        fake_app.exit_companion_mode.assert_called_once_with()

    def test_companion_open_icon_opens_without_scheduling_a_reaction(self):
        fake_app = SimpleNamespace(
            companion_click_job="click-job",
            companion_drag_origin=(100, 100, 20, 20),
            after_cancel=mock.Mock(),
            exit_companion_mode=mock.Mock(),
        )

        result = app.SleepTimerApp._open_companion_from_icon(fake_app, None)

        self.assertEqual(result, "break")
        fake_app.after_cancel.assert_called_once_with("click-job")
        self.assertIsNone(fake_app.companion_click_job)
        self.assertIsNone(fake_app.companion_drag_origin)
        fake_app.exit_companion_mode.assert_called_once_with()

    def test_companion_drag_cancels_pending_click_and_never_commits_it(self):
        window = mock.Mock()
        fake_app = SimpleNamespace(
            companion_drag_origin=(100, 100, 20, 20),
            companion_dragged=False,
            companion_click_job="click-job",
            companion_window=window,
            after=mock.Mock(),
            after_cancel=mock.Mock(),
            _set_companion_hint=mock.Mock(),
            winfo_vrootx=lambda: 0,
            winfo_vrooty=lambda: 0,
            winfo_vrootwidth=lambda: 1920,
            winfo_vrootheight=lambda: 1080,
        )

        with mock.patch.object(app.os, "name", "posix"):
            app.SleepTimerApp._drag_companion(fake_app, SimpleNamespace(x_root=110, y_root=100))
            app.SleepTimerApp._release_companion_drag(fake_app, None)

        self.assertIsNone(fake_app.companion_drag_origin)
        self.assertTrue(fake_app.companion_dragged)
        self.assertIsNone(fake_app.companion_click_job)
        fake_app.after.assert_not_called()
        fake_app.after_cancel.assert_called_once_with("click-job")
        fake_app._set_companion_hint.assert_called_once()

    def test_tickle_requires_back_and_forth_wiggle_before_reacting(self):
        fake_app = SimpleNamespace(
            main_tickle_pointer=None,
            main_tickle_distance=0.0,
            main_tickle_time=0.0,
            main_tickle_started=0.0,
            main_tickle_vector=None,
            main_tickle_reversals=0,
            _start_bot_tickle=mock.Mock(),
        )
        straight_points = [0, 8, 16, 24, 32]
        wiggle_points = [20, 32, 20, 32]
        times = [index * 0.04 for index in range(len(straight_points) + len(wiggle_points))]

        for x, timestamp in zip(straight_points, times):
            app.SleepTimerApp._record_tickle_motion(fake_app, "main", (x, 0), timestamp)
        fake_app._start_bot_tickle.assert_not_called()
        for x, timestamp in zip(wiggle_points, times[len(straight_points):]):
            app.SleepTimerApp._record_tickle_motion(fake_app, "main", (x, 0), timestamp)

        fake_app._start_bot_tickle.assert_called_once()
        self.assertGreater(fake_app._start_bot_tickle.call_args.args[0], 100)


class TimerInteractionTests(unittest.TestCase):
    def test_start_timer_enters_running_state_and_locks_editing(self):
        state = TimerState()
        fake_app = SimpleNamespace(
            state=state,
            all_presets={"1 hour": 60},
            selected_preset=SimpleNamespace(get=lambda: "1 hour"),
            _testing_sound=False,
            _close_preset_menu=mock.Mock(),
            custom_panel_visible=False,
            start_button=mock.Mock(),
            cancel_button=mock.Mock(),
            preset_selector_enabled=True,
            preset_selector=mock.Mock(),
            selector_bg=7,
            custom_button=mock.Mock(),
            remove_button=mock.Mock(),
            preview_button=mock.Mock(),
            companion_button=mock.Mock(),
            status_text=mock.Mock(),
            detail_text=mock.Mock(),
            _tick=mock.Mock(),
        )
        with mock.patch.object(app, "keep_system_awake") as keep_awake:
            app.SleepTimerApp.start_timer(fake_app)

        self.assertTrue(state.running)
        self.assertEqual(state.total_seconds, 3600)
        keep_awake.assert_called_once_with(True)
        start_configuration = fake_app.start_button.configure.call_args.kwargs
        self.assertEqual(start_configuration["state"], "disabled")
        self.assertFalse(start_configuration["pulse"])
        fake_app.cancel_button.configure.assert_called_once_with(state="normal", pulse=True)
        self.assertFalse(fake_app.preset_selector_enabled)
        fake_app.custom_button.configure.assert_called_once_with(state="disabled")
        fake_app.preview_button.configure.assert_called_once_with(state="disabled", pulse=False)
        fake_app.companion_button.configure.assert_called_once_with(state="normal", pulse=True)
        fake_app._tick.assert_called_once_with()

    def test_cancel_timer_stops_jobs_sound_and_keep_awake(self):
        state = TimerState()
        state.start(60, now=0.0)
        fake_app = SimpleNamespace(
            state=state,
            tick_job="tick-1",
            after_cancel=mock.Mock(),
            _stop_sound=mock.Mock(),
            _reset_controls=mock.Mock(),
            status_text=mock.Mock(),
            detail_text=mock.Mock(),
        )
        with mock.patch.object(app, "keep_system_awake") as keep_awake:
            app.SleepTimerApp.cancel_timer(fake_app)

        self.assertFalse(state.running)
        self.assertIsNone(fake_app.tick_job)
        fake_app.after_cancel.assert_called_once_with("tick-1")
        keep_awake.assert_called_once_with(False)
        fake_app._stop_sound.assert_called_once_with()
        fake_app._reset_controls.assert_called_once_with()

    def test_tick_emits_final_warning_and_sound_only_once(self):
        state = SimpleNamespace(
            running=True,
            remaining=mock.Mock(return_value=60),
            total_seconds=120,
            warning_started=False,
        )
        time_text = mock.Mock()
        time_text.get.return_value = "00:01:00"
        fake_app = SimpleNamespace(
            state=state,
            time_text=time_text,
            canvas=mock.Mock(),
            timer_canvas=mock.Mock(),
            timer_text_id=1,
            timer_glow_ids=[2, 3],
            companion_canvas=None,
            progress_arc=4,
            remaining_fraction=1.0,
            status_text=mock.Mock(),
            detail_text=mock.Mock(),
            sound_enabled=SimpleNamespace(get=lambda: True),
            _play_sound=mock.Mock(),
            _finish_timer=mock.Mock(),
            _tick=mock.Mock(),
            after=mock.Mock(return_value="next-tick"),
            tick_job=None,
            GREEN="#00FF00",
        )

        app.SleepTimerApp._tick(fake_app)
        app.SleepTimerApp._tick(fake_app)

        self.assertTrue(state.warning_started)
        fake_app._play_sound.assert_called_once_with(loop=True)
        fake_app._finish_timer.assert_not_called()
        self.assertEqual(fake_app.after.call_count, 2)
        self.assertEqual(fake_app.tick_job, "next-tick")
        fake_app.timer_canvas.itemconfigure.assert_any_call(1, text="00:01:00")
        fake_app.timer_canvas.itemconfigure.assert_any_call(4, extent=-179.95)
        fake_app.canvas.itemconfigure.assert_not_called()

    def test_failed_shutdown_restores_controls_and_reports_detail(self):
        state = SimpleNamespace(cancel=mock.Mock())
        fake_app = SimpleNamespace(
            tick_job="old-tick",
            state=state,
            _stop_sound=mock.Mock(),
            _fit_dock_detail=mock.Mock(side_effect=lambda detail: detail),
            status_text=mock.Mock(),
            detail_text=mock.Mock(),
            update_idletasks=mock.Mock(),
            _reset_controls=mock.Mock(),
        )
        with (
            mock.patch.object(app, "keep_system_awake") as keep_awake,
            mock.patch.object(app, "request_windows_shutdown", return_value=(False, "access denied")),
            mock.patch.object(app.messagebox, "showerror") as showerror,
        ):
            app.SleepTimerApp._finish_timer(fake_app)

        self.assertIsNone(fake_app.tick_job)
        state.cancel.assert_called_once_with()
        keep_awake.assert_called_once_with(False)
        fake_app._stop_sound.assert_called_once_with()
        fake_app._reset_controls.assert_called_once_with()
        fake_app.detail_text.set.assert_called_with("access denied")
        fake_app._fit_dock_detail.assert_called_once_with("access denied")
        showerror.assert_called_once_with("Shutdown could not start", "access denied", parent=fake_app)


class PresetTests(unittest.TestCase):
    def test_round_trip_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "presets.json"
            save_custom_presets(path, {"Movie night": 150})
            self.assertEqual(load_custom_presets(path), {"Movie night": 150})
            path.write_text(json.dumps({"Good": 10, "Too long": 5000, "Bad": "x"}), encoding="utf-8")
            self.assertEqual(load_custom_presets(path), {"Good": 10})

    def test_non_finite_preset_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "presets.json"
            path.write_text('{"Good": 10, "Infinite": Infinity, "Huge": 1e999}', encoding="utf-8")
            self.assertEqual(load_custom_presets(path), {"Good": 10})

    def test_malformed_types_and_oversized_names_are_not_coerced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "presets.json"
            oversized = "x" * (MAX_PRESET_NAME_LENGTH + 1)
            path.write_text(
                json.dumps({"Integer": 10, "Boolean": True, "Float": 12.5, "String": "15", oversized: 20}),
                encoding="utf-8",
            )
            self.assertEqual(load_custom_presets(path), {"Integer": 10})

    def test_build_uses_one_reviewed_pyinstaller_version_without_auto_install(self):
        build_script = (Path(__file__).parent / "build_exe.bat").read_text(encoding="utf-8")
        self.assertIn('set "REQUIRED_PYINSTALLER_VERSION=6.22.3"', build_script)
        self.assertNotIn("pip install", build_script.lower())
        self.assertIn("py -3 -B -m unittest -v", build_script)
        self.assertIn("--version-file version_info.txt", build_script)
        self.assertIn("--distpath release", build_script)
        self.assertIn("--onefile", build_script)
        self.assertIn("--windowed", build_script)
        # Full-window backdrop: night-bedroom.png replaces the old moonlit-bedroom.png 1:1.
        self.assertIn("assets\\night-bedroom.png;assets", build_script)
        self.assertNotIn("moonlit-bedroom.png;assets", build_script)

    def test_build_bundles_every_active_runtime_asset_and_no_removed_asset(self):
        build_script = (Path(__file__).parent / "build_exe.bat").read_text(encoding="utf-8")
        bundled = [name.replace("\\", "/") for name in re.findall(r'--add-data "assets\\([^;"]+);assets(?:\\sfx)?"', build_script)]
        self.assertEqual(len(bundled), 73)
        self.assertEqual(len(set(bundled)), 73)
        self.assertEqual(set(bundled), set(app.runtime_asset_names()))
        # The seven interaction WAVs are bundled into assets\sfx; CREDITS.md is not.
        for name in app.INTERACTION_SOUND_NAMES:
            self.assertIn(f"sfx/{name}", bundled)
            self.assertIn(f'--add-data "assets\\sfx\\{name};assets\\sfx"', build_script)
        self.assertNotIn("CREDITS.md", build_script)
        self.assertEqual(len(re.findall(r'--add-data "assets\\sfx\\[^"]+;assets\\sfx"', build_script)), 7)
        removed = (
            "robot-rig-ears-main.png", "robot-rig-ears-companion.png",
            "robot-rig-head-main.png", "robot-rig-head-companion.png",
            "robot-rig-antenna-main.png", "robot-rig-antenna-companion.png",
            "robot-pose-blanket-squish-main.png", "robot-pose-blanket-squish-companion.png",
            "robot-pose-blanket-tuck-main.png", "robot-pose-blanket-tuck-companion.png",
            "robot-pose-blanket-dance-main.png", "robot-pose-blanket-dance-companion.png",
            "robot-rig-sheet.png", "robot-rig-poses-sheet.png",
            "dream-sheep-v2.png", "drift-off-logo.png", "drift-off.ico",
            "sleepy-robot.png", "sleepy-robot-v2.png", "moonlit-bedroom.png",
        )
        for name in removed:
            self.assertNotIn(name, bundled)
            self.assertFalse((ASSET_ROOT / name).exists(), name)
        self.assertIn("assets\\drift-off-v2.ico;assets", build_script)
        self.assertIn("assets\\night-bedroom.png;assets", build_script)
        self.assertIn("assets\\moonlit-bedroom-square.png;assets", build_script)
        self.assertIn('--icon "assets\\drift-off-v2.ico"', build_script)

    def test_invalid_json_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "presets.json"
            path.write_text("not-json", encoding="utf-8")
            self.assertEqual(load_custom_presets(path), {})

    def test_failed_preset_removal_preserves_memory(self):
        fake_app = SimpleNamespace(
            selected_preset=SimpleNamespace(get=lambda: "Movie night"),
            custom_presets={"Movie night": 150},
            session_presets={},
            preset_path=Path("presets.json"),
        )
        with mock.patch.object(app, "save_custom_presets", side_effect=OSError("disk full")), mock.patch.object(app.messagebox, "showerror"):
            app.SleepTimerApp.remove_selected_preset(fake_app)
        self.assertEqual(fake_app.custom_presets, {"Movie night": 150})


class AudioTests(unittest.TestCase):
    def test_audio_file_is_valid_wave(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tone.wav"
            create_gentle_sound(path, duration_seconds=0.05)
            with wave.open(str(path), "rb") as audio:
                self.assertEqual(audio.getnchannels(), 1)
                self.assertEqual(audio.getsampwidth(), 2)
                self.assertGreater(audio.getnframes(), 0)
                samples = array("h", audio.readframes(audio.getnframes()))
                self.assertGreater(max(abs(value) for value in samples), 100)
                self.assertLess(max(abs(value) for value in samples), 1000)

    def test_failed_audio_generation_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tone.wav"
            path.write_bytes(b"known-good")
            with mock.patch.object(app.wave, "open", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    create_gentle_sound(path, duration_seconds=0.01)
            self.assertEqual(path.read_bytes(), b"known-good")
            self.assertFalse(path.with_suffix(".tmp").exists())


class ShutdownTests(unittest.TestCase):
    def test_shutdown_is_unattended_and_forced(self):
        completed = mock.Mock(returncode=0, stderr="", stdout="")
        system32 = Path(r"C:\Windows\System32")
        with mock.patch.object(app.os, "name", "nt"), mock.patch.object(app, "windows_system_directory", return_value=system32), mock.patch.object(app.subprocess, "run", return_value=completed) as run:
            ok, _detail = app.request_windows_shutdown()
        self.assertTrue(ok)
        self.assertEqual(run.call_args.args[0], [str(system32 / "shutdown.exe"), "/s", "/f", "/t", "0"])
        self.assertEqual(run.call_args.kwargs["errors"], "replace")

    def test_shutdown_is_rejected_outside_windows_without_spawning(self):
        with mock.patch.object(app.os, "name", "posix"), mock.patch.object(app.subprocess, "run") as run:
            ok, detail = app.request_windows_shutdown()
        self.assertFalse(ok)
        self.assertIn("only on Windows", detail)
        run.assert_not_called()

    def test_shutdown_failure_prefers_process_error_detail(self):
        completed = mock.Mock(returncode=5, stderr="Access is denied.\n", stdout="ignored")
        with (
            mock.patch.object(app.os, "name", "nt"),
            mock.patch.object(app, "windows_system_directory", return_value=Path(r"C:\Windows\System32")),
            mock.patch.object(app.subprocess, "run", return_value=completed),
        ):
            ok, detail = app.request_windows_shutdown()
        self.assertFalse(ok)
        self.assertEqual(detail, "Access is denied.")

    def test_shutdown_spawn_error_is_returned_to_the_ui(self):
        with (
            mock.patch.object(app.os, "name", "nt"),
            mock.patch.object(app, "windows_system_directory", return_value=Path(r"C:\Windows\System32")),
            mock.patch.object(app.subprocess, "run", side_effect=OSError("missing executable")),
        ):
            ok, detail = app.request_windows_shutdown()
        self.assertFalse(ok)
        self.assertEqual(detail, "missing executable")


if __name__ == "__main__":
    unittest.main()
