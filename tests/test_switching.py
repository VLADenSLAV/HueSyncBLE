"""Reproduce the recorded changes, slow confirmations and rapid mode changes."""

import asyncio
import os
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication
from scene import parse_tlv
from test_hue import START, Lamp

import device
import ui


class Delayed(Lamp):
    verify = device.Hue.verify

    def __init__(self):
        super().__init__()
        self.val.update(power=1, level=69)
        self.reads = 0

    async def read(self):
        self.reads += 1
        await asyncio.sleep(0.008)
        return await super().read()


class Capture:
    def __init__(self, *args):
        self.bands = (0, 0, 0)

    async def start(self):
        pass

    def close(self):
        pass


async def sync(io, source, cfg, stop, display):
    while not stop.is_set():
        await asyncio.sleep(0.003)


class Switching(unittest.TestCase):
    def wait(self, test):
        end = time.monotonic() + 5
        while not test() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.002)
        self.assertTrue(test())

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for name, value in (
            ("device.Hue", Delayed),
            ("wasapi.discover", lambda: []),
            ("system.ROOT", root),
            ("system.CONFIG", root / "preferences.json"),
            ("system.autorun", lambda: False),
            ("media.Capture", Capture),
            ("media.music", sync),
            ("media.screen", sync),
        ):
            stack.enter_context(patch(name, value))
        ui.system.CONFIG.write_text('{"address":"02:00:00:00:00:01","format_version":12}')
        self.w = w = ui.Window(self.app, lambda: False)
        self.addCleanup(self.close)
        w.show()
        w.page(2)
        w.ask = lambda *a: True
        self.io = w.bus.io
        self.slider = w.brightness
        w.bt.click()
        self.wait(lambda: not w.current)
        self.assertTrue(w.online)
        self.assertEqual(self.slider.value(), 27)
        self.io.reads = 0

    def close(self):
        self.w.quit()
        self.wait(lambda: getattr(self.w, "done", False))
        self.w.bus.worker.join(1)
        self.assertFalse(self.w.bus.worker.is_alive())
        self.w.hide()
        self.w.deleteLater()

    def mouse(self, kind, x):
        s = self.slider
        pos = QPointF(x * s.width(), s.height() / 2)
        event = QMouseEvent(
            kind,
            pos,
            s.mapToGlobal(pos),
            Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton,
            Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton,
            Qt.NoModifier,
        )
        QApplication.sendEvent(s, event)

    def test_video(self):
        seen = []
        self.slider.valueChanged.connect(seen.append)
        values = [37, 67, 29, 18, 7]
        for n in values:
            self.slider.setValue(n)
            self.assertTrue(self.slider.isEnabled())
            self.assertTrue(self.w.lightpower.isEnabled())
            self.assertTrue(self.w.light_gallery.isEnabled())
            self.wait(lambda: not self.w.current)
            self.assertEqual(self.w.state["level"], round(n * 2.54))
        self.assertEqual(seen, values)
        self.assertEqual(self.io.reads, 5)
        for (_, data, fast), v in zip(self.io.calls, values, strict=True):
            self.assertFalse(fast)
            self.assertEqual(parse_tlv(data), {2: bytes([round(v * 2.54)]), 5: bytes(2)})
        self.w.lightpower.click()
        self.wait(lambda: not self.w.current)
        self.assertEqual(self.io.val, dict(START, level=18))

    def test_late_confirmation_never_rewinds_slider(self):
        old = self.io.val.copy()
        read = self.io.read
        seen = []
        self.slider.valueChanged.connect(seen.append)
        first = True

        async def late():
            nonlocal first
            if first:
                first = False
                return old
            return await read()

        with patch.object(self.io, "read", late):
            self.slider.setValue(67)
            self.wait(lambda: not first)
            self.slider.setValue(18)
            self.wait(lambda: not self.w.current)
        self.assertEqual(seen, [67, 18])
        self.assertEqual(self.io.val, dict(START, level=46, power=1))
        self.assertEqual(len(self.io.calls), 2)

    def test_same_scene_keeps_undo(self):
        self.w.submit("preset", ("Tokyo", False))
        self.wait(lambda: not self.w.current)
        writes = len(self.io.calls)
        self.w.submit("preset", ("Tokyo", False))
        self.wait(lambda: not self.w.current)
        self.assertEqual(len(self.io.calls), writes)
        self.assertEqual(self.w.bus.mem.goal(True), dict(START, power=1, level=69))

    def test_click_and_drag(self):
        self.mouse(QEvent.MouseButtonPress, 0.79)
        self.assertAlmostEqual(self.slider.value(), 79, delta=2)
        self.assertTrue(self.slider.isSliderDown())
        self.wait(lambda: bool(self.io.calls))
        for i in range(90, 5, -1):
            self.mouse(QEvent.MouseMove, i / 100)
        self.mouse(QEvent.MouseButtonRelease, 0)
        self.assertFalse(self.slider.isSliderDown())
        self.assertEqual(self.slider.value(), 1)
        self.w.page(1)
        self.wait(lambda: not self.w.current)
        self.assertEqual(self.io.val, dict(START, level=3, power=1))
        self.assertEqual(len(self.io.calls), 2)
        self.w.page(2)
        self.mouse(QEvent.MouseButtonPress, 1)
        self.mouse(QEvent.MouseButtonRelease, 1)
        self.wait(lambda: not self.w.current)
        self.assertEqual(self.io.val["level"], 254)

    def test_drag_power_then_scene(self):
        w = self.w
        self.slider.setValue(67)
        self.wait(lambda: bool(self.io.calls))
        self.slider.setValue(25)
        w.power.click()
        self.slider.setValue(7)
        w.applysolid.click()
        self.assertIsNotNone(w.next_action)
        self.wait(lambda: not w.current)
        self.assertNotEqual(self.io.val["color"], START["color"])
        self.assertEqual(w.bus.mem.goal(True), dict(START, level=18))
        w.undo.click()
        self.wait(lambda: not w.current)
        self.assertEqual(self.io.val, dict(START, level=18))
        self.assertFalse(w.bus.mem.file.exists())

    def test_rapid_power(self):
        w = self.w
        w.power.click()
        w.lightpower.click()
        self.wait(lambda: not w.current)
        self.assertEqual(self.io.val["power"], 1)
        self.assertEqual([x[1] for x in self.io.calls], [bytes([0]), bytes([1])])

    def test_disconnect_drops_pending(self):
        w = self.w
        with self.assertLogs(level="ERROR"):
            self.slider.setValue(65)
            self.wait(lambda: bool(self.io.calls))
            self.slider.setValue(90)
            w.power.click()
            w.submit("preset", ("Tokyo", True))
            self.io.up = False
            self.wait(lambda: not w.current)
        self.assertFalse(w.edits)
        self.assertIsNone(w.next_action)
        self.assertFalse(w.online)
        w.bt.click()
        self.wait(lambda: not w.current)
        self.assertEqual(self.slider.value(), 65)
        self.assertEqual(len(self.io.calls), 1)
        self.assertEqual(self.io.val["color"], START["color"])

    def test_manual_exit(self):
        self.slider.setValue(67)
        self.slider.setValue(8)
        self.w.lightpower.click()
        self.w.quit()
        self.wait(lambda: getattr(self.w, "done", False))
        self.assertEqual(self.io.val, dict(START, level=20, power=0))

    def test_switch_and_restore(self):
        w = self.w
        self.slider.setValue(24)
        w.page(0)
        w.running[0].click()
        self.wait(lambda: w.current == "music" and w.active_at)
        self.assertTrue(w.bus.mem.file.exists())
        baseline = dict(START, level=61, power=1)
        self.assertEqual(w.bus.mem.goal(), baseline)
        w.page(1)
        w.running[1].click()
        self.wait(lambda: w.current == "screen" and w.active_at)
        self.assertEqual(w.bus.mem.goal(), baseline)
        w.show_gui()
        w.page(0)
        w.running[0].click()
        self.wait(lambda: w.current == "music" and w.active_at)
        self.assertEqual(w.bus.mem.goal(), baseline)
        w.page(1)
        w.running[1].click()
        w.cancel()
        self.wait(lambda: not w.current)
        self.assertEqual(self.io.val, baseline)
        self.assertFalse(w.bus.mem.file.exists())

    def test_no_switch_after_failed_restore(self):
        w = self.w
        w.page(0)
        w.running[0].click()
        self.wait(lambda: bool(w.active_at))
        w.page(1)
        with (
            patch.object(w.bus.mem, "restore", side_effect=RuntimeError("test recovery")),
            self.assertLogs(level="ERROR"),
        ):
            w.running[1].click()
            self.wait(lambda: not w.current)
        self.assertTrue(w.bus.mem.file.exists())
        self.assertIsNone(w.next_action)
        self.assertFalse(w.online)
        self.assertTrue(w.rescue.isVisible())
        self.assertFalse(w.running[1].isEnabled())
        w.rescue.click()
        self.wait(lambda: not w.current)
        self.assertEqual(self.io.val, dict(START, level=69, power=1))
        self.assertFalse(w.bus.mem.file.exists())
