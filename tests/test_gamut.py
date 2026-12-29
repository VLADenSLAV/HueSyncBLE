"""Reproduce the two LCX004 colour readbacks that triggered the 1.4.1 fallback."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
from scene import parse_tlv
from test_hue import START
from test_music_start import Capture, Response

import colors
import media
import service
import system
from presets import CATALOG
from spectrum import Spectrum

# Independent expected bytes. Each tuple contains the former command, what the
# lamp returned, and the single colour in use before starting the session.
OBSERVED = {
    "Golden Pond": (
        "0713500000007f4a88ce6a904acb8c52fc7e6bcc7909022800",
        "0713500000007f4a88976a8c06db8729fc7b666c7909022800",
        "0404e4a37454",
    ),
    "Chinatown": (
        "071350000000329f5aa86e5cda1d5b751b655f0c7f09022800",
        "0713500000000e9f5da86e5cda1d5b751b6530ac7b09022800",
        "0404e5a37354",
    ),
}


def unmodified(item):
    return colors.grad(b"\x50\0\0\0" + b"".join(colors.pack(*p) for p in item.points))


class Gamut(unittest.TestCase):
    def test_device_bytes(self):
        for name, (old, actual, _) in OBSERVED.items():
            with self.subTest(scene=name):
                item = CATALOG[name]
                self.assertEqual(unmodified(item).hex(), old)
                self.assertEqual(item.scene().hex(), actual)
                # The normalisation applies only to newly generated targets.
                self.assertFalse(colors.match(old, actual))
                self.assertFalse(colors.palette_rounding(old, actual))

    def test_closest_edge_and_corner(self):
        self.assertEqual(colors.gamut_c(0.33, 0.33), (0.33, 0.33))
        for a, b in zip(colors.GAMUT_C, colors.GAMUT_C[1:] + colors.GAMUT_C[:1]):
            x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            px, py = colors.gamut_c(x + 0.02 * (b[1] - a[1]), y - 0.02 * (b[0] - a[0]))
            self.assertAlmostEqual(x, px)
            self.assertAlmostEqual(y, py)
        red = colors.gamut_c(0.698, 0.2984)
        self.assertAlmostEqual(red[0], 0.6915)
        self.assertAlmostEqual(red[1], 0.3083)

    def test_catalogue(self):
        changed = []
        total = 0
        for item in CATALOG.values():
            if item.mired:
                continue
            before = parse_tlv(unmodified(item))
            after = parse_tlv(item.scene())
            self.assertEqual(before[9], after[9])
            self.assertEqual(before[7][:4], after[7][:4])
            if before != after:
                changed.append(item.name)
            for i in range(4, 19, 3):
                raw, value = before[7][i : i + 3], after[7][i : i + 3]
                total += raw != value
                self.assertEqual(colors.gradient_point(*colors.unpack(value)), value)
        self.assertEqual((len(changed), total), (16, 30))
        self.assertNotIn("Nebula", changed)

    def test_blue_and_frequency_colours(self):
        cfg = dict(system.DEFAULTS, music_style=1, music_color="#0000ff")
        self.assertEqual(colors.custom(cfg, "music").hex(), "04044d27560f")
        cfg.update(music_style=2, music_palette=["#0000ff"] * 5)
        gradient = colors.custom(cfg, "music")
        self.assertEqual(parse_tlv(gradient)[7].hex(), "50000000" + "583312" * 5)
        image = np.array([[0, 0, 1]] * 5)
        self.assertEqual(media.render(image, 0.1, 2, cfg)[0], gradient)
        meter = Spectrum()
        meter.focus, meter.bands, meter.last = 0, (1.0, 0.0, 0.0), 99
        cfg.update(music_style=3, band_colors=["#0000ff"] * 3)
        self.assertEqual(meter.colour(cfg, 100).hex(), "04044d27560f")
        cfg.update(music_style=5, music_preset="Chinatown")
        self.assertEqual(meter.colour(cfg, 100)[2:], colors.solid_xy(0.6915, 0.3083))


class Replay(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cfg = dict(system.DEFAULTS, music_style=4)
        self.c = service.Controller(Path(directory.name), self.cfg)
        self.io = self.c.io = Response()
        self.messages = []
        self.c.phase.connect(self.messages.append)
        self.enterContext(patch("asyncio.sleep", new=AsyncMock()))

    async def test_real_colour_replies_stay_active(self):
        for name, (_, actual, original) in OBSERVED.items():
            with self.subTest(scene=name):
                self.cfg["music_preset"] = name
                saved = dict(power=0, level=36, color=original)
                self.io.val = saved.copy()
                self.io.attempts.clear()
                self.io.calls.clear()
                self.messages.clear()
                cap = Capture()
                entered = []

                async def stream(io, audio, cfg, stop, display):
                    self.assertEqual(self.c.mem.goal(), saved)
                    entered.append((cfg["music_style"], io.val.copy()))
                    # Several rhythm commands must leave the entire palette intact.
                    for level in (91, 23, 118, 45):
                        await io.send("scene", colors.paint(b"", level, 0), True)
                        self.assertEqual(io.val["color"], actual)

                # Force the recorded reply even if the request regresses.
                send = self.io.send

                async def lamp(key, data, fast=False):
                    await send(key, data, fast)
                    if key == "scene" and 7 in parse_tlv(data):
                        self.io.val["color"] = actual

                with (
                    patch.object(self.io, "send", lamp),
                    patch("media.Capture", return_value=cap),
                    patch("media.music", stream),
                ):
                    await self.c.action("music", None)
                self.assertEqual(entered, [(4, dict(power=1, level=32, color=actual))])
                self.assertFalse(any("только яркость" in msg for msg in self.messages))
                requests = [d for k, d, _ in self.io.calls if k == "scene" and 7 in parse_tlv(d)]
                self.assertEqual(requests, [colors.paint(bytes.fromhex(actual))])
                self.assertTrue(cap.closed)
                self.assertEqual(self.io.val, saved)
                self.assertFalse(self.c.mem.file.exists())

    async def test_manual_and_evening(self):
        for name, (_, actual, _) in OBSERVED.items():
            for mode in ("preset", "sun"):
                with self.subTest(scene=name, mode=mode):
                    arg = (
                        (name, False)
                        if mode == "preset"
                        else dict(self.cfg, dusk_style=3, dusk_preset=name)
                    )
                    await self.c.action(mode, arg)
                    self.assertEqual(self.io.val["color"], actual)
                    await self.c.action("restore", None)
                    self.assertEqual(self.io.val, START)

    async def test_recovery_keeps_raw_gradient(self):
        before, after, _ = OBSERVED["Golden Pond"]
        goal = dict(START, color=before)
        self.c.mem.save(goal)
        self.io.val = dict(START, color=after)
        await self.c.action("restore", None)
        self.assertEqual(self.io.val, goal)
        self.assertEqual(self.io.calls, [("scene", colors.paint(bytes.fromhex(before)), False)])
