import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
from scene import parse_tlv

import colors
import device
import media
import service
import solar

RAW = bytes.fromhex("01010002017a040457a9a553071350000000673e63d33c6b72ab69ace32656730e090228000a0100")
START = colors.snapshot(RAW)


class Lamp(device.Hue):
    def __init__(self):
        self.val = START.copy()
        self.calls = []
        self.up = True

    @property
    def online(self):
        return self.up

    async def open(self):
        self.up = True

    async def close(self):
        self.up = False

    async def read(self):
        self.check()
        return self.val.copy()

    async def send(self, key, data, fast=False):
        self.check()
        self.calls.append((key, data, fast))
        if key == "scene":
            tags = parse_tlv(data)
            if 2 in tags:
                self.val["level"] = tags[2][0]
            if {3, 4, 7} & set(tags):
                self.val["color"] = colors.color_fields(tags).hex()
        else:
            self.val["power" if key == "power" else "level"] = data[0]

    async def verify(self, **kw):
        if not kw.items() <= self.val.items():
            raise RuntimeError("Mismatch")
        return self.val.copy()


class Core(unittest.TestCase):
    def test_protocol(self):
        self.assertEqual(START["level"], 122)
        self.assertEqual(START["power"], 0)
        self.assertEqual(colors.grad(colors.ORIGINAL).hex(), START["color"])
        self.assertEqual(colors.paint(b"", 102, 0).hex(), "02016605020000")
        self.assertEqual(colors.paint(b"", 17, 100).hex(), "02011105020100")
        self.assertEqual(colors.decode_palette(colors.ORIGINAL), colors.DEFAULT)
        for i in range(4, 19, 3):
            val = colors.ORIGINAL[i : i + 3]
            self.assertEqual(colors.pack(*colors.unpack(val)), val)
        with self.assertRaises(ValueError):
            colors.snapshot(RAW[:-1])
        with self.assertRaises(ValueError):
            colors.snapshot(RAW[:-1] + b"\x01")
        with self.assertRaises(ValueError):
            colors.paint(bytes.fromhex("010101"))

    def test_sun(self):
        zone = timezone(timedelta(hours=3))
        sun = solar.sunset(date(2026, 6, 21), 55.7558, 37.6173, zone)
        self.assertLess(abs((sun - datetime(2026, 6, 21, 21, 18, tzinfo=zone)).total_seconds()), 240)
        cfg = dict(sun=True, city="Москва", lat=55.7558, lon=37.6173, offset=-20)
        self.assertFalse(solar.pending(cfg, sun - timedelta(minutes=21), zone))
        self.assertEqual(solar.pending(cfg, sun, zone), "2026-06-21")
        self.assertFalse(solar.pending(cfg, sun + timedelta(minutes=70), zone))
        self.assertFalse(solar.pending(dict(cfg, lastday="2026-06-21"), sun, zone))
        self.assertFalse(solar.pending(dict(cfg, enabled_at=sun.timestamp()), sun, zone))
        self.assertIsNone(solar.sunset(date(2026, 6, 21), 69.65, 18.96, zone))
        for lat, lon, tz in [(40.7, -74, -4), (-33, 151, 10), (1.8, -157.4, 14)]:
            z = timezone(timedelta(hours=tz))
            day = date(2026, 5, 7)
            self.assertEqual(day, solar.sunset(day, lat, lon, z).astimezone(z).date())

    def test_zones(self):
        im = np.zeros((48, 100, 3), np.uint8)
        im[:, :50, 0] = 255
        im[:, 50:, 2] = 255
        c, l = media.zones(im)
        cfg = dict(reverse=False, screen_intensity=1, screen_gain=50, screen_cap=48)
        for mode, tags in enumerate([set(), {4}, {7, 9}]):
            data, level = media.render(c, l, mode, cfg)
            self.assertEqual(set(parse_tlv(data)), tags)
            self.assertLessEqual(level, 122)
        rev, _ = media.render(c, l, 2, dict(cfg, reverse=True))
        self.assertEqual(data[6:9], rev[18:21])

    def test_kick_inside_soft_accent(self):
        for direct in (True, False):
            c = media.tracker()
            c.direct_only = direct
            c.accents_mode = True
            events = []
            for t in range(0, 3000, 4):
                if t % 20 == 0:
                    level = -19 if t >= 2000 else -30
                    kick = t in (2200, 2600)
                    c.observe(
                        dict(
                            peak=level + 6,
                            rms=level,
                            kick=kick,
                            fast_bass=-19 if kick else -60,
                            mid=level - 2,
                            high=level - 8,
                            snap=False,
                        ),
                        t,
                    )
                tick = c.decide(t)
                if tick["action"] not in ("hold", "down"):
                    events.append((t, tick["action"]))
            self.assertEqual(events, [(2040, "accent"), (2200, "boost"), (2600, "hit")])


class Effects(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctrl = service.Controller(
            Path(self.tmp.name),
            dict(screen_cap=48, style=2, screen_intensity=1, screen_gain=50, reverse=False),
        )
        self.lamp = self.ctrl.io = Lamp()

    async def test_sunset_power_only(self):
        await self.ctrl.action("sun", None)
        self.assertEqual(self.lamp.calls, [("power", b"\x01", False)])
        await self.ctrl.action("sun", None)
        self.assertEqual(len(self.lamp.calls), 1)

    async def test_manual_and_undo(self):
        await self.ctrl.action("colour", colors.field(4, colors.pair("#ff0000")))
        self.assertNotEqual(START, self.lamp.val)
        await self.ctrl.action("restore", None)
        self.assertEqual(START, self.lamp.val)

    async def test_reconnect_restore(self):
        async def disconnect(io, *_):
            await io.colour(colors.field(4, colors.pair("#25adef")))
            io.up = False
            raise ConnectionError("interrupt")

        with patch("media.screen", disconnect):
            with self.assertRaises(ConnectionError):
                await self.ctrl.action("screen", None)
        self.assertEqual(self.lamp.val, START)
        self.assertFalse(self.ctrl.mem.file.exists())

    async def test_manual_recovery(self):
        self.ctrl.mem.save(START)
        self.lamp.val["level"] = 12
        with self.assertRaises(RuntimeError):
            await self.ctrl.action("sun", None)
        self.assertTrue(self.ctrl.mem.file.exists())
        await self.ctrl.action("restore", None)
        self.assertEqual(self.lamp.val, START)

    async def test_screen_live(self):
        loop = asyncio.get_running_loop()
        for j in range(9):
            loop.call_later(
                0.04 * j,
                lambda: self.ctrl.frames.append((media.clock(), np.full((48, 100, 3), 160, np.uint8))),
            )
        loop.call_later(0.38, self.ctrl.stop.set)
        await self.ctrl.action("screen", None)
        self.assertTrue(any(7 in parse_tlv(data) for k, data, f in self.lamp.calls if f))
        self.assertEqual(self.lamp.val, START)
        self.assertFalse(self.ctrl.mem.file.exists())

    async def test_guard(self):
        self.ctrl.mem.save(START)
        self.ctrl.mem.file.write_text('{"address":"other"}')
        with self.assertRaises(ValueError):
            await self.ctrl.action("restore", None)
        self.assertFalse(self.lamp.calls)
