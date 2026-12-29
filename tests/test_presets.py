"""Preset catalogue fidelity, brightness bounds and recovery with a simulated LCX004."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scene import parse_tlv
from test_hue import START, Lamp

import colors
import media
import service
import system
from presets import CATALOG


class CatalogChecks(unittest.TestCase):
    def test_numeric(self):
        self.assertEqual(len(CATALOG), 54)
        self.assertEqual(sum(bool(x.mired) for x in CATALOG.values()), 9)
        self.assertEqual(sum(x.category == "Музыка" for x in CATALOG.values()), 5)
        for name, item in CATALOG.items():
            data = item.scene()
            fields = parse_tlv(data)
            self.assertEqual(colors.color_fields(fields), data)
            self.assertEqual(colors.custom(dict(music_style=4, music_preset=name), "music"), data)
            self.assertEqual(colors.custom(dict(dusk_style=3, dusk_preset=name), "dusk"), data)
            self.assertEqual(len(item.swatches), len(item.points))
            self.assertLessEqual(len(colors.paint(data, 121)), 32)
            if item.mired:
                self.assertEqual(set(fields), {4})
            else:
                self.assertEqual(set(fields), {7, 9})
                for k, point in enumerate(item.points):
                    raw = colors.unpack(colors.pack(*point))
                    self.assertLess(max(abs(a - b) for a, b in zip(raw, point)), 0.00011)
                    read = colors.unpack(fields[7][4 + 3 * k : 7 + 3 * k])
                    mapped = colors.gamut_c(*raw)
                    self.assertLess(max(abs(a - b) for a, b in zip(read, mapped)), 0.00011)
                    if raw == mapped:
                        self.assertEqual(read, raw)
                for k in range(3):
                    self.assertEqual(item.band(k), item.tone(k * 2))
        self.assertEqual(CATALOG["Tokyo"].points[0], (0.1453, 0.1629))
        self.assertEqual(CATALOG["Arctic Aurora"].points[-1], (0.2004, 0.2469))
        self.assertEqual(CATALOG["Savannah Sunset"].level, 205)

    def test_intensities(self):
        c = media.tracker()
        for limit in [10, 33, 50]:
            peaks = []
            for n in range(4):
                opts = dict(system.DEFAULTS, cap=limit, intensity=n, screen_intensity=n, screen_cap=limit)
                low, high = [media.music_level(c, dict(value=v), opts) for v in (c.low, c.low + c.limit)]
                self.assertLess(low, high)
                self.assertLessEqual(high, round(limit * 2.54))
                peaks.append(high - low)
                for lum in (0.0, 0.4, 1.0):
                    _, val = media.render(None, lum, 0, opts)
                    self.assertTrue(1 <= val <= round(limit * 2.54))
            self.assertEqual(peaks, sorted(set(peaks)))

    def test_config_preservation(self):
        with tempfile.TemporaryDirectory() as d, patch("system.CONFIG", Path(d) / "settings.json"):
            system.CONFIG.write_text(
                json.dumps(
                    dict(
                        format_version=11,
                        cap=44,
                        sensitivity=71,
                        lead=125,
                        whole=False,
                        music_style=2,
                        dusk_style=1,
                        city="Минск",
                    )
                )
            )
            c = system.load_config()
            self.assertEqual(
                (
                    c["cap"],
                    c["lead"],
                    c["sensitivity"],
                    c["city"],
                    c["music_style"],
                    c["dusk_style"],
                    c["whole"],
                ),
                (44, 125, 71, "Минск", 2, 1, False),
            )
            c.update(
                intensity=3,
                music_preset="Tokyo",
                music_style=5,
                dusk_preset="???",
                dusk_style=3,
                favorites=["Tokyo", "Tokyo", "?", False, []],
            )
            system.CONFIG.write_text(json.dumps(c))
            new = system.load_config()
            self.assertEqual(new["intensity"], 3)
            self.assertEqual(new["dusk_style"], 0)
            self.assertEqual(new["music_style"], 5)
            self.assertEqual(new["favorites"], ["Tokyo"])


class SimulatedBLE(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.c = service.Controller(Path(d.name), dict(system.DEFAULTS))
        self.io = self.c.io = Lamp()

    async def test_apply_every_scene(self):
        for name, scene in CATALOG.items():
            for level in (True, False):
                with self.subTest(scene=name, level=level):
                    await self.c.action("preset", (name, level))
                    self.assertEqual(
                        self.io.val,
                        dict(
                            power=1,
                            color=scene.scene().hex(),
                            level=scene.level if scene.level and level else START["level"],
                        ),
                    )
                    self.assertFalse(self.c.mem.file.exists())
                    await self.c.action("restore", None)
                    self.assertEqual(self.io.val, START)

    async def test_nightlight(self):
        await self.c.action("preset", ("Nightlight", True))
        self.assertEqual(self.io.calls[0], ("scene", colors.paint(b"", 1, 0), False))
        self.assertEqual(self.io.calls[1], ("power", b"\x01", False))
        await self.c.action("restore", None)
        self.assertEqual(self.io.val, START)

    async def test_error_after_scene(self):
        original = self.io.brightness

        async def fail(value):
            if value == 254:
                raise RuntimeError("no response")
            return await original(value)

        with patch.object(self.io, "brightness", fail):
            with self.assertRaises(RuntimeError):
                await self.c.action("preset", ("Read", True))
        self.assertEqual(self.io.val, START)
        self.assertFalse(self.c.mem.file.exists())

    async def test_evening_keeps_own_brightness(self):
        await self.c.action(
            "sun",
            dict(
                system.DEFAULTS, dusk_preset="Arctic Aurora", dusk_style=3, dusk_level=30, adjust_dusk=True
            ),
        )
        self.assertEqual(self.io.val, dict(power=1, level=76, color=CATALOG["Arctic Aurora"].scene().hex()))
        await self.c.action("restore", None)
        self.assertEqual(self.io.val, START)
