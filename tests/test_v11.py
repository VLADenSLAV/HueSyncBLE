"""Regression cases for daylight, music, and the 1.0 -> 1.1 migration."""

import json
import tempfile
import unittest
from collections import deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import analyzer
import numpy as np
from scene import parse_tlv
from test_hue import START, Lamp

import colors
import presets
import service
import solar
import system
import twilight
from spectrum import Spectrum


class Settings(unittest.TestCase):
    def test_once(self):
        old = dict(
            cap=11,
            address="02:00:00:00:00:01",
            lead=200,
            soft=True,
            output="demo",
            city="Москва",
            sun=True,
            lat=55.75,
            lon=37.6,
            solid="#255555",
        )
        with tempfile.TemporaryDirectory() as d, patch("system.CONFIG", Path(d) / "config.json"):
            system.CONFIG.write_text(json.dumps(old))
            c = system.load_config()
            self.assertTrue(system.RECOMMENDED.items() <= c.items())
            for key in ("city", "lat", "lon", "sun", "solid", "output"):
                self.assertEqual(c[key], old[key])
            self.assertFalse(c["dawn"] or c["locate"])
            c.update(lead=80, whole=False, band_colors=["#000abc"] * 3, dusk_palette=["bad"])
            system.CONFIG.write_text(json.dumps(c))
            new = system.load_config()
            self.assertEqual(new["lead"], 80)
            self.assertFalse(new["whole"])
            self.assertEqual(new["band_colors"], c["band_colors"])
            self.assertEqual(new["dusk_palette"], system.DEFAULTS["dusk_palette"])

    def test_dawn_schedule(self):
        zone = timezone(timedelta(hours=3))
        day = date(2026, 6, 21)
        cfg = dict(sun=False, dawn=True, dawn_offset=15, city="Москва", lat=55.7558, lon=37.6173)
        rise = solar.sunrise(day, cfg["lat"], cfg["lon"], zone)
        self.assertLess(abs((rise - datetime(2026, 6, 21, 3, 45, tzinfo=zone)).total_seconds()), 180)
        fire = rise + timedelta(minutes=15)
        self.assertEqual(solar.countdown(fire, rise), "00:15:00")
        self.assertIsNone(solar.pending_event(cfg, rise, zone))
        self.assertEqual(solar.pending_event(cfg, fire, zone), (fire, "dawn", day.isoformat()))
        self.assertIsNone(solar.pending_event(dict(cfg, lastdawn=day.isoformat()), fire, zone))
        self.assertIsNone(solar.pending_event(cfg, fire + timedelta(minutes=90), zone))
        self.assertIsNone(solar.pending_event(dict(cfg, dawn_enabled=fire.timestamp() + 1), fire, zone))
        self.assertIsNone(solar.sunrise(day, 69.65, 18.96, zone))
        self.assertIsNone(solar.sunrise(date(2026, 12, 21), 69.65, 18.96, zone))
        z = timezone(timedelta(hours=14))
        self.assertEqual(day, solar.sunrise(day, 1.8, -157.4, z).astimezone(z).date())

    def test_midnight_and_overlap(self):
        z = timezone(timedelta(hours=3))
        c = dict(city="Test", lat=63.0, lon=36.0, sun=True, dawn=True, offset=120, dawn_offset=-120)
        d = date(2026, 6, 21)
        after = solar.sunset(d, c["lat"], c["lon"], z) + timedelta(minutes=120)
        before = solar.sunrise(d + timedelta(days=1), c["lat"], c["lon"], z) - timedelta(minutes=120)
        now = max(after, before) + timedelta(seconds=5)
        self.assertGreater(now.astimezone(z).date(), d)
        self.assertLess(abs((after - before).total_seconds()), 90 * 60)
        at, key, day = solar.pending_event(c, now, z)
        self.assertEqual(at, max(after, before))
        c["lastday" if key == "sun" else "lastdawn"] = day
        self.assertIsNone(solar.pending_event(c, now, z))


def rows(freq):
    fmt = SimpleNamespace(rate=48000, channels=1)
    a = analyzer.Analyzer(fmt)
    val = np.sin(np.arange(48000) * 2 * np.pi * freq / 48000) * np.repeat(
        [0.018, 0.34, 0.018, 0.34], 12000
    )
    return a.push(val.astype(np.float32)[:, None], 1000)


class Mixer(unittest.TestCase):
    def test_spectrum_fft(self):
        cfg = dict(system.DEFAULTS, music_style=3)
        for i, hz in enumerate((90, 660, 6000)):
            s = Spectrum()
            ls = []
            for row in rows(hz):
                s.update(row, row["ms"], 60)
                ls.append(s.mix(18, cfg, row["ms"], False))
            self.assertGreater(max(ls[14:24]) - min(ls[5:11]), 20)
            self.assertEqual(s.focus, i)
            self.assertEqual(s.colour(cfg, 1000), colors.field(4, colors.pair(cfg["band_colors"][i])))
            self.assertEqual(s.colour(system.DEFAULTS, 1000), b"")
            self.assertEqual(s.mix(18, dict(cfg, whole=False), 1000, False), 18)
            self.assertEqual(s.mix(110, cfg, 1000, True), 110)
            self.assertEqual(s.mix(18, cfg, 1220, False), 18)
            self.assertEqual(s.colour(cfg, 1220), b"")


class Integration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = dict(system.DEFAULTS)
        self.ctrl = service.Controller(Path(tmp.name), self.cfg)
        self.io = self.ctrl.io = Lamp()
        self.t = 0.0

    async def sleep(self, delay):
        self.t += delay

    async def fade(self):
        return await twilight.evening(self.ctrl, START, self.cfg, lambda: self.t, self.sleep)

    async def test_dusk_and_dawn(self):
        for style, minutes in [(0, 5), (1, 30), (2, 0)]:
            self.t = 0.0
            self.io.val = START.copy()
            self.io.up = True
            self.cfg.update(dusk_style=style, fade=minutes, adjust_dusk=True, dusk_level=60)
            await self.fade()
            self.assertEqual(self.t, minutes * 60)
            self.assertEqual(self.io.val["power"], 1)
            self.assertEqual(self.io.val["level"], 152)
            self.assertEqual(
                self.io.val["color"], colors.custom(self.cfg, "dusk").hex() or START["color"]
            )
            self.assertFalse(self.ctrl.mem.file.exists())
            await self.ctrl.action("dawn", None)
            self.assertEqual(self.io.val["power"], 0)
            await self.ctrl.action("restore", None)
            self.assertEqual(self.io.val, START)

    async def test_dusk_failure(self):
        self.cfg.update(dusk_style=1, fade=5)
        with patch.object(self.io, "colour", side_effect=RuntimeError("scene blocked")):
            with self.assertRaises(RuntimeError):
                await self.fade()
        self.assertEqual(self.io.val, START)
        self.assertFalse(self.ctrl.mem.file.exists())

    async def test_dusk_stop(self):
        self.cfg["fade"] = 30

        async def cancel(dt):
            self.t += dt
            if self.t > 180:
                self.ctrl.stop.set()

        await twilight.evening(self.ctrl, START, self.cfg, lambda: self.t, cancel)
        self.assertTrue(2 < self.io.val["level"] < START["level"])
        self.assertEqual(self.io.val["color"], START["color"])
        self.assertFalse(self.ctrl.mem.file.exists())

    async def test_music_restores(self):
        for style in range(6):
            self.cfg["music_style"] = style
            self.ctrl.stop.clear()
            self.io.calls.clear()
            seq = deque(rows(660) + [dict(r, ms=r["ms"] + 1000) for r in rows(6000)])
            stop = self.ctrl.stop

            class Capture:
                error = None
                queue = deque()

                async def start(self):
                    pass

                def close(self):
                    pass

            cap = Capture()
            self.t = 0.0

            async def advance(dt):
                self.t += dt
                while seq and seq[0]["ms"] <= self.t * 1000:
                    cap.queue.append(seq.popleft())
                if self.t >= 2.0:
                    stop.set()

            with (
                patch("media.Capture", return_value=cap),
                patch("media.clock", lambda: self.t),
                patch("media.asyncio.sleep", advance),
            ):
                await self.ctrl.action("music", None)
            self.assertEqual(self.io.val, START)
            self.assertFalse(self.ctrl.mem.file.exists())
            fast = [parse_tlv(d) for k, d, f in self.io.calls if f]
            self.assertGreater(len(fast), 5)
            self.assertLessEqual(len(fast), 16)
            self.assertTrue(all(1 <= x[2][0] <= 127 for x in fast))
            if style in (3, 5):
                changes = [
                    (parse_tlv(d), f) for k, d, f in self.io.calls if k == "scene" and 4 in parse_tlv(d)
                ]
                self.assertFalse(changes[0][1])
                self.assertTrue(all(f for _, f in changes[1:]))
                tones = [x[4] for x, _ in changes]
            if style == 5:
                for band in [1, 2]:
                    self.assertIn(presets.chosen(self.cfg, "music").band(band)[2:], tones)
            elif style == 3:
                for color in self.cfg["band_colors"][1:]:
                    self.assertIn(colors.pair(color), tones)
            else:
                self.assertTrue(all(set(x) == {2, 5} for x in fast))
            if not style:
                self.assertTrue(
                    all(set(parse_tlv(d)) == {2, 5} for k, d, _ in self.io.calls if k == "scene")
                )
