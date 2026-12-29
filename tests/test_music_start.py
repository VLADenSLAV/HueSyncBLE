"""Simulate the LCX004's delayed, ignored and rounded colour readbacks."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from scene import parse_tlv
from test_hue import START, Lamp

import colors
import device
import service
import system
import ui
from presets import CATALOG


class Capture:
    def __init__(self):
        self.closed = False

    async def start(self):
        pass

    def close(self):
        self.closed = True


def rounded(data, delta):
    tags = parse_tlv(data)
    pal = tags[7]
    n = int.from_bytes(pal[4:7], "little")
    return colors.grad(pal[:4] + (n + delta).to_bytes(3, "little") + pal[7:], tags[9])


class Response(Lamp):
    verify = device.Hue.verify

    def __init__(self):
        super().__init__()
        self.drop = 0
        self.round = 0
        self.refuse = False
        self.delay = 0
        self.misses = 0
        self.other = None
        self.attempts = []
        self.loaded = None
        self.skipbase = False

    async def read(self):
        if self.loaded is not None:
            if self.misses > 0:
                self.misses -= 1
            else:
                self.val["color"] = self.loaded
                self.loaded = None
        return await super().read()

    async def send(self, key, data, fast=False):
        if key == "xy":
            self.attempts.append((key, data, fast))
            self.val["color"] = colors.field(4, data).hex()
            return
        if key == "scene":
            tags = parse_tlv(data)
            if set(tags) == {2, 5} and self.skipbase:
                self.skipbase = False
                return
            if 7 in tags or 4 in tags:
                value = colors.color_fields(tags)
                if value.hex() == START["color"]:
                    if self.refuse and self.val["color"] != START["color"]:
                        return
                else:
                    self.attempts.append((key, data, fast))
                    if self.drop:
                        self.drop -= 1
                        return
                    if self.other:
                        self.val["color"] = self.other
                        return
                    if self.round:
                        self.val["color"] = rounded(value, self.round).hex()
                        return
                    if self.delay:
                        self.misses = self.delay
                        self.loaded = value.hex()
                        return
        await super().send(key, data, fast)


class Start(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cfg = dict(system.DEFAULTS, music_style=4, music_preset="Tokyo")
        self.c = service.Controller(Path(directory.name), self.cfg)
        self.io = self.c.io = Response()
        self.sessions = []
        self.cap = Capture()
        self.enterContext(patch("media.Capture", return_value=self.cap))
        self.enterContext(patch("asyncio.sleep", new=AsyncMock()))
        self.enterContext(patch("media.music", self.stream))
        self.notes = []
        self.c.phase.connect(self.notes.append)

    async def stream(self, io, cap, cfg, stop, display):
        self.assertEqual(self.c.mem.goal(), START)
        self.sessions.append((cfg["music_style"], io.val.copy()))

    async def music(self):
        await self.c.action("music", None)
        self.assertTrue(self.cap.closed)
        self.assertFalse(self.c.mem.file.exists())
        self.assertEqual(self.io.val, START)

    async def test_delayed_colour(self):
        self.io.delay = 3
        await self.music()
        self.assertEqual(len(self.io.attempts), 1)
        self.assertEqual(self.sessions[0][1]["color"], CATALOG["Tokyo"].scene().hex())

    async def test_gradient_retry_once(self):
        self.io.drop = 1
        await self.music()
        self.assertEqual(len(self.io.attempts), 2)
        self.assertEqual([parse_tlv(d)[5] for _, d, _ in self.io.attempts], [b"\1\0", b"\0\0"])
        self.assertEqual(self.sessions[0][0], 4)

    async def test_xy_retry_on_separate_characteristic(self):
        self.io.drop = 1
        self.cfg["music_style"] = 1
        await self.music()
        self.assertEqual([k for k, _, _ in self.io.attempts], ["scene", "xy"])
        self.assertEqual(self.sessions[0][1]["color"], colors.custom(self.cfg, "music").hex())

    async def test_rounded_gradient(self):
        self.io.round = 2
        await self.music()
        self.assertEqual(len(self.io.attempts), 1)
        self.assertEqual(self.sessions[0][0], 4)
        actual = self.sessions[0][1]["color"]
        self.assertFalse(colors.match(actual, CATALOG["Tokyo"].scene().hex()))
        self.assertTrue(colors.palette_rounding(actual, CATALOG["Tokyo"].scene().hex()))

    async def test_rejection_keeps_original(self):
        self.io.drop = 10
        await self.music()
        self.assertEqual(len(self.io.attempts), 2)
        self.assertEqual(self.sessions, [(0, dict(START, power=1, level=32))])
        self.assertEqual(self.cfg["music_style"], 4)
        self.assertTrue(any("только яркость" in msg for msg in self.notes))

    async def test_incorrect_colour_rolls_back_before_play(self):
        self.io.other = CATALOG["Nebula"].scene().hex()
        await self.music()
        self.assertEqual(len(self.io.attempts), 1)
        self.assertEqual(self.sessions, [(0, dict(START, power=1, level=32))])

    async def test_no_confirmation_no_stream(self):
        self.io.other = CATALOG["Nebula"].scene().hex()
        self.io.refuse = True
        with self.assertRaises(RuntimeError):
            await self.c.action("music", None)
        self.assertEqual(self.c.mem.goal(), START)
        self.assertFalse(self.sessions)
        self.assertTrue(self.cap.closed)
        self.io.refuse = False
        await self.c.action("restore", None)
        self.assertEqual(self.io.val, START)

    async def test_no_false_success_for_manual_preset(self):
        self.io.drop = 10
        with self.assertRaisesRegex(device.Mismatch, "Сцена «Tokyo»"):
            await self.c.action("preset", ("Tokyo", True))
        self.assertFalse(self.c.mem.manual.exists())
        self.assertEqual(self.io.val, START)
        self.assertFalse(self.c.mem.file.exists())

    async def test_manual_rounded_and_undo(self):
        self.io.round = 1
        await self.c.action("preset", ("Tokyo", True))
        self.assertTrue(colors.palette_rounding(self.io.val["color"], CATALOG["Tokyo"].scene().hex()))
        await self.c.action("restore", None)
        self.assertEqual(self.io.val, START)

    async def test_initial_brightness_retry(self):
        self.cfg["music_style"] = 0
        self.io.skipbase = True
        await self.music()
        self.assertEqual([d for k, d, _ in self.io.calls if k == "brightness"], [bytes([32]), bytes([122])])
        self.assertFalse(self.io.attempts)
        self.assertEqual(self.sessions[0][1], dict(START, power=1, level=32))

    async def test_band_fallback_after_first_frame(self):
        self.cfg["music_style"] = 5

        async def first(io, cap, cfg, stop, display):
            if cfg["music_style"] == 5:
                raise device.Mismatch(
                    dict(color=colors.field(4, colors.pair("#965211")).hex()), io.val.copy()
                )
            await self.stream(io, cap, cfg, stop, display)

        with patch("media.music", first):
            await self.music()
        self.assertEqual(self.sessions[0][0], 0)
        self.assertEqual(self.notes.count("Музыка активна"), 1)

    async def test_snapshot_after_audio_start(self):
        baseline = dict(START, power=1, level=44)

        async def ready():
            self.io.val.update(baseline)

        self.cap.start = ready

        async def stream(*args):
            self.assertEqual(self.c.mem.goal(), baseline)

        with patch("media.music", stream):
            await self.c.action("music", None)
        self.assertEqual(self.io.val, baseline)

    async def test_same_palette_needs_no_write(self):
        # The device snapshot contains raw XY coordinates. RGB previews are lossy.
        original = dict(START, color=CATALOG["Tokyo"].scene().hex())
        self.io.val.update(original)

        async def stream(io, cap, cfg, stop, display):
            self.assertEqual(self.c.mem.goal(), original)
            self.assertEqual(io.val["color"], original["color"])
            self.sessions.append((cfg["music_style"], io.val.copy()))

        with patch("media.music", stream):
            await self.c.action("music", None)
        self.assertEqual(self.io.val, original)
        self.assertEqual(len(self.sessions), 1)
        self.assertTrue(all(set(parse_tlv(d)) == {2, 5} for k, d, _ in self.io.calls if k == "scene"))

    async def test_cancel_during_readback(self):
        self.io.drop = 1
        read = self.io.read

        async def request_stop():
            if self.io.attempts:
                self.c.stop.set()
            return await read()

        with patch.object(self.io, "read", request_stop):
            await self.music()
        self.assertFalse(self.sessions)
        self.assertEqual(len(self.io.attempts), 1)

    async def test_connection_error_does_not_start_brightness_only(self):
        with patch.object(self.io, "apply_tone", side_effect=ConnectionError("BLE")):
            with self.assertRaises(ConnectionError):
                await self.c.action("music", None)
        self.assertFalse(self.sessions)
        self.assertTrue(self.cap.closed)
        self.assertEqual(self.io.val, START)

    async def test_capture_cleanup_error_still_restores_light(self):
        with patch.object(self.cap, "close", side_effect=RuntimeError("capture close")):
            with self.assertRaisesRegex(RuntimeError, "capture close"):
                await self.c.action("music", None)
        self.assertEqual(self.io.val, START)
        self.assertFalse(self.c.mem.file.exists())

    def test_strict_palette_structure(self):
        raw = CATALOG["Tokyo"].scene()
        for candidate in (
            raw[:-1] + b"\1",
            raw[:-2] + b"\x20\0",
            rounded(raw, 3),
            CATALOG["Nebula"].scene(),
        ):
            self.assertFalse(colors.palette_rounding(candidate.hex(), raw.hex()))

    def test_journal_with_spaces(self):
        root = Path(self.c.mem.file).parent / "Example User" / "HueSyncBLE"
        root.mkdir(parents=True)
        (root / "hue.log").write_text("ok")
        with patch("system.ROOT", root), patch("ui.subprocess.Popen") as popen:
            ui.Window.open_file(SimpleNamespace(), "hue.log")
            args = popen.call_args.args[0]
            self.assertEqual(len(args), 2)
            self.assertTrue(args[0].endswith("notepad.exe"))
            self.assertEqual(args[1], str(root / "hue.log"))
