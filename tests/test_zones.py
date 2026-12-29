"""Regression tests for the embedded LCX004 music indicator. No BLE or audio hardware."""

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from collections import deque
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication
from scene import parse_tlv
from test_hue import START, Lamp

import colors
import service
import system
import ui
import zone_audio as audio
import zone_motion as motion
import zone_plan as plan
import zone_session as zones
from zone_beat import Rhythm


class Meter(unittest.TestCase):
    def test_preset_settings_round_trip(self):
        for name, profile in motion.PROFILES.items():
            settings = dict(zip(motion.PROFILE_KEYS, profile))
            self.assertEqual(motion.profile(motion.normalized(settings)), name)
        for key, values in motion.BOUNDS.items():
            for n in values:
                self.assertEqual(motion.normalized({key: n})[key], n)
        bad = dict(
            quiet=True, gain=12, step=-1, layout="other", rise=65, edge_ms=10, palette=["#000000"] * 4
        )
        self.assertEqual(motion.normalized(bad), motion.DEFAULTS)
        self.assertEqual(motion.normalized(None), motion.DEFAULTS)
        with tempfile.TemporaryDirectory() as d, patch("system.CONFIG", Path(d) / "settings.json"):
            cfg = dict(system.DEFAULTS)
            del cfg["music_view"], cfg["zones"]
            cfg["lead"] = 220
            system.CONFIG.write_text(json.dumps(cfg))
            loaded = system.load_config()
            self.assertEqual(loaded["zones"], motion.DEFAULTS)
            self.assertEqual((loaded["music_view"], loaded["lead"]), (0, 220))

    def test_all_layouts_and_custom_shades(self):
        for layout, reverse in (("center", False), ("edge", False), ("edge", True)):
            for fine in [False, True]:
                for soft in [False, True]:
                    for i in range(plan.count(layout, fine) + 1):
                        for palette in (
                            plan.DEFAULT_PALETTE,
                            ("#ccbbaa", "#00ff99", "#14258c", "#010101"),
                        ):
                            pic = plan.picture(layout, i, reverse, 6, 0, fine, soft, palette, 92)
                            tags = parse_tlv(pic.command)
                            self.assertEqual(set(tags), {2, 5, 7, 9})
                            self.assertEqual(len(pic.command), 44)
                            self.assertEqual(len(colors.decode_palette(tags[7])), 9)
                            self.assertEqual(colors.validate(pic.state()), pic.state())
                            self.assertEqual(len(pic.pattern), 16 if fine else 9)
                            if layout == "center":
                                self.assertEqual(pic.pattern, pic.pattern[::-1])
        for bad in (b"\x90\x06\0\0", b"\x90\x08\0\0" + bytes(27), b"\xa0\x06\0\0" + bytes(30)):
            with self.assertRaises(ValueError):
                colors.decode_palette(bad)

    def test_single_step_rate_and_fallback(self):
        for layout in ("edge", "center"):
            c = motion.normalized(dict(layout=layout))
            m = motion.Motion(plan.picture(layout, 3, False, 6, 0, True))
            up = m.choice(1, 1, True, c)
            self.assertEqual((up.bars, up.fade), (4, 0))
            self.assertEqual(
                sum(a != b for a, b in zip(up.pattern, m.last.pattern)), 1 if layout == "edge" else 2
            )
            m.commit(up, 1, c, True)
            self.assertIs(m.choice(1.124, 0, False, c), up)
            down = m.choice(1.125, 0, False, c)
            self.assertEqual((down.bars, down.fade), (3, 100))
            m.commit(down, 1.125, c, False)
            self.assertGreaterEqual(m.due - 1.125, 0.166)
            m = motion.Motion(down, instant=False, soft=False)
            limited = m.choice(2, 1, True, dict(c, soft=True), False)
            self.assertFalse(limited.fine or limited.softened)
            self.assertEqual(limited.fade, 100)

    def test_gain_and_stale_audio(self):
        frame = audio.Sample(10, -10, -3, 0.5, True)
        self.assertEqual(audio.intensity(frame, 10.01, 6), 1)
        self.assertEqual(audio.intensity(frame, 10.01, -6), 0.25)
        self.assertEqual(audio.intensity(frame, 10.4, 6), 0)


class MeterRhythm(unittest.TestCase):
    @staticmethod
    def rows(ms, kick, accent):
        db = -12 if kick or accent else -35
        row = dict(
            ms=ms,
            sub=db - 8,
            bass=db - 3,
            mid=db,
            upper=db - 1,
            high=db - 4,
            fast_bass=db,
            rms=db,
            peak=db + 4,
            kick=kick,
            snap=accent,
        )
        return deque([row] if ms % 20 == 0 else [])

    def test_forecast_lead_and_step_limits(self):
        for lead in (23, 140, 260):
            cfg = motion.normalized(dict(lead=lead))
            r = Rhythm(0)
            move = motion.Motion(plan.picture("edge", 3, False, 6, 0, True))
            writes = []
            rises = []
            for ms in range(0, 8001):
                t = ms / 1000
                attack = ms > 0 and ms % 500 == 0
                before = r.pulses["forecast"]
                value = r.shape(self.rows(ms, attack, False), t, 0.3, cfg, True)
                if r.pulses["forecast"] != before:
                    self.assertGreater(value, 0.5)
                    rises.append(ms)
                pic = move.choice(t, value, True, cfg)
                if pic != move.last and not r.reserve(t, 0.125):
                    jump = pic.bars - move.last.bars
                    self.assertLessEqual(abs(jump), 1)
                    if writes:
                        self.assertGreaterEqual(ms - writes[-1][0], 125)
                    writes.append((ms, jump))
                    move.commit(pic, t, cfg, True)
            self.assertEqual(r.bpm, 120)
            self.assertTrue(all(b > 0 for b in r.bands))
            self.assertGreater(len(rises), 5)
            for ms in rises[-4:]:
                self.assertLessEqual(abs((ms + lead) % 500), 1)
                self.assertIn((ms, 1), writes)
            off = dict(cfg, predict=False, accents=False)
            self.assertEqual(r.shape(deque(), 8.01, 0.31, off, True), 0.31)
            self.assertIsNone(r.deadline)
            self.assertEqual(r.shape(deque(), 9, 0, cfg, False), 0)
            self.assertEqual(r.bands, (0.0, 0.0, 0.0))

    def test_accents_without_prediction_and_no_synthetic_pulse_in_silence(self):
        for on in (True, False):
            cfg = motion.normalized({"predict": False, "accents": on})
            r = Rhythm(0)
            levels = []
            for ms in range(0, 3000, 10):
                value = r.shape(self.rows(ms, False, ms == 2000), ms / 1000, 0.37, cfg, True)
                levels.append(value)
            self.assertEqual(max(levels[:200]), 0.37)
            self.assertEqual(max(levels) > 0.37, on)
            self.assertEqual(r.pulses["accent"], int(on))
            self.assertEqual(r.pulses["forecast"], 0)
            self.assertEqual(r.shape(deque(), 3.4, 0, cfg, False), 0)


class FakeCapture:
    def __init__(self):
        self.rows = []
        self.ready = threading.Event()
        self.closed = False
        self.seen = 1
        self.info = {}
        self.gap = 0

    @property
    def latest(self):
        return audio.Sample(zones.clock() - self.gap, -10, -3, 0.93, True)

    @property
    def last_music(self):
        return self.latest.stamp

    def start(self):
        self.ready.set()

    def check(self):
        assert not self.closed

    def close(self):
        self.closed = True


async def preflight(session):
    session.pixels, session.mask, session.fast = 16, 15, True


async def snapshot(session):
    return await session.io.read()


class Sessions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctl = service.Controller(Path(tmp.name), deepcopy(system.DEFAULTS))
        self.ctl.cfg["music_view"] = 1
        self.io = self.ctl.io = Lamp()
        self.cap = FakeCapture()
        self.t = 0

        async def tick(dt):
            self.t += max(0.001, dt)
            if self.t > 70:
                raise TimeoutError("test watchdog")

        for p in (
            patch.object(zones, "clock", lambda: self.t),
            patch.object(audio, "Capture", return_value=self.cap),
            patch.object(zones.Session, "preflight", preflight),
            patch.object(zones.Session, "snapshot", snapshot),
            patch.object(asyncio, "sleep", tick),
        ):
            self.enterContext(p)

    async def test_live_direction_and_restore(self):
        views = set()

        def display(*stats):
            self.assertTrue(self.ctl.mem.file.exists())
            pic, value, palette = self.ctl.zone_frame
            views.add(pic.layout)
            if pic.layout == "center" and pic.level == 76:
                self.ctl.stop.set()
            elif stats[-1] == 2:
                self.ctl.cfg["zones"] = dict(
                    self.ctl.cfg["zones"], layout="center", level=30, palette=["#ff1122"] * 4
                )

        self.ctl.display = display
        await self.ctl.action("music", None)
        self.assertEqual(views, {"edge", "center"})
        self.assertEqual(self.io.val, START)
        self.assertTrue(any(fast for key, data, fast in self.io.calls))
        self.assertTrue(self.cap.closed)
        self.assertIsNone(self.ctl.zone_frame)
        self.assertFalse(self.ctl.mem.file.exists())

    async def test_audio_timeout_before_any_write(self):
        self.cap.seen = 0
        with self.assertRaisesRegex(RuntimeError, "Звук"):
            await self.ctl.action("music", None)
        self.assertFalse(self.io.calls)
        self.assertFalse(self.ctl.mem.file.exists())
        self.assertTrue(self.cap.closed)

    async def test_silence_auto_stop(self):
        self.io.val["power"] = 1
        self.ctl.display = lambda *args: setattr(self.cap, "gap", 26)
        text = await self.ctl.action("music", None)
        self.assertIn("Пауза", text)
        self.assertEqual(self.io.val, dict(START, power=1))

    async def test_stream_error_restores_and_failed_recovery_is_retained(self):
        def error(*args):
            raise RuntimeError("signal lost")

        self.ctl.display = error
        with self.assertRaisesRegex(RuntimeError, "signal lost"):
            await self.ctl.action("music", None)
        self.assertEqual(self.io.val, START)
        self.cap = FakeCapture()
        with (
            patch.object(audio, "Capture", return_value=self.cap),
            patch.object(self.io, "colour", side_effect=RuntimeError("busy")),
        ):
            with self.assertRaisesRegex(RuntimeError, "вернуть цвет"):
                await self.ctl.action("music", None)
        self.assertEqual(self.ctl.mem.goal(), START)
        await self.ctl.action("restore", None)
        self.assertEqual(self.io.val, START)
        self.assertFalse(self.ctl.mem.file.exists())


class Controls(unittest.TestCase):
    def test_widget_edits_and_stop(self):
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)

        def until(test):
            end = time.monotonic() + 5
            while not test() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            self.assertTrue(test())

        with (
            tempfile.TemporaryDirectory() as d,
            patch("device.Hue", Lamp),
            patch("wasapi.discover", return_value=[]),
            patch("system.ROOT", Path(d)),
            patch("system.CONFIG", Path(d) / "settings.json"),
            patch("system.autorun", return_value=False),
            patch.object(audio, "Capture", return_value=FakeCapture()),
            patch.object(zones.Session, "preflight", preflight),
            patch.object(zones.Session, "snapshot", snapshot),
        ):
            ui.system.CONFIG.write_text('{"address":"02:00:00:00:00:01","format_version":12}')
            w = ui.Window(app, lambda: False)
            w.show()
            try:
                w.ask = lambda *args: True
                w.resize(870, 550)
                w.music_views.button(1).click()
                z = w.indicator
                self.assertTrue(z.isVisible() and not w.classic.isVisible())
                classic = tuple(w.cfg[k] for k in ("lead", "predict", "soft"))
                lead = z.bindings["lead"][0]
                self.assertEqual(
                    (z.predict.isChecked(), lead.value(), z.accents.isChecked()), (True, 23, True)
                )
                z.predict.click()
                self.assertFalse(lead.isEnabled())
                z.predict.click()
                lead.setValue(111)
                z.accents.click()
                self.assertEqual(z.cfg["lead"], 111)
                self.assertFalse(z.cfg["accents"])
                self.assertEqual(classic, tuple(w.cfg[k] for k in ("lead", "predict", "soft")))
                z.side[1].click()
                self.assertFalse(z.reverse.isEnabled())
                self.assertEqual(z.cfg["layout"], "center")
                z.profile_box.setCurrentText("Плавно")
                self.assertEqual(z.cfg["center_ms"], 280)
                z.bindings["gain"][0].setValue(9)
                self.assertEqual(z.cfg["gain"], 3)
                z.bindings["rise"][0].setValue(1)
                self.assertEqual(z.profile_box.currentText(), "Свои настройки")
                with patch("ui.QColorDialog.getColor", return_value=QColor("#ccbc11")):
                    z.paint_buttons[2].click()
                w.save()
                self.assertEqual(system.load_config()["zones"], z.cfg)
                self.assertEqual(z.cfg["palette"][2], "#ccbc11")
                self.assertFalse(w.bus.io.calls)
                z.reset()
                self.assertEqual(z.cfg, motion.DEFAULTS)
                z.run_btn.click()
                until(lambda: z.live)
                self.assertFalse(w.music_views.button(0).isEnabled())
                self.assertTrue(z.profile_box.isEnabled())
                self.assertFalse(z.out.isEnabled())
                self.assertTrue(z.predict.isEnabled() and z.accents.isEnabled() and lead.isEnabled())
                lead.setValue(260)
                z.accents.click()
                self.assertEqual((z.cfg["accents"], z.cfg["lead"]), (False, 260))
                z.side[1].click()
                until(lambda: w.bus.zone_frame and w.bus.zone_frame[0].layout == "center")
                bar = w.pages.widget(0).verticalScrollBar()
                bar.setValue(bar.maximum())
                until(w.stopbutton.isVisible)
                w.stopbutton.click()
                until(lambda: not w.current)
                self.assertEqual(w.bus.io.val, START)
                w.music_views.button(0).click()
                self.assertTrue(w.classic.isVisible())
                self.assertEqual(w.cfg["music_view"], 0)
                self.assertFalse(z.live)
            finally:
                w.quit()
                until(lambda: getattr(w, "done", False))
