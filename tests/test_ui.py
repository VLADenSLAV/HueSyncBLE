"""App logic with simulated GATT. These tests never access a physical strip."""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QPushButton
from test_hue import START, Lamp

import ui


class Gui(unittest.TestCase):
    def test_buttons_and_worker(self):
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)

        def wait_for(f):
            deadline = time.monotonic() + 4
            while not f() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            self.assertTrue(f())

        with (
            tempfile.TemporaryDirectory() as d,
            patch("device.Hue", Lamp),
            patch("wasapi.discover", return_value=[]),
            patch("system.ROOT", Path(d)),
            patch("system.CONFIG", Path(d) / "settings.json"),
            patch("system.autorun", return_value=False),
        ):
            ui.system.CONFIG.write_text('{"address":"02:00:00:00:00:01","format_version":12}')
            w = ui.Window(app, lambda: False)
            w.show()
            try:
                for i, b in enumerate(w.nav):
                    b.click()
                    app.processEvents()
                    self.assertEqual(w.pages.currentIndex(), i)
                    self.assertFalse(w.grab().isNull())
                w.nav[0].click()
                w.music_levels.button(3).click()
                self.assertEqual(w.cfg["intensity"], 3)
                gal = ui.Gallery(w, "music")
                gal.show()
                app.processEvents()
                self.assertEqual(gal.count.text(), "54")
                gal.search.setText("нет_такой_сцены")
                self.assertFalse(gal.use.isEnabled())
                gal.search.setText("Токи")
                self.assertEqual(gal.choice.name, "Tokyo")
                gal.favorite.click()
                gal.search.clear()
                gal.starred.click()
                self.assertEqual(gal.count.text(), "1")
                self.assertEqual(gal.choice.name, "Tokyo")
                gal.as_bands.click()
                gal.reject()
                with patch("ui.Gallery", return_value=gal), patch.object(gal, "exec", return_value=1):
                    w.music_gallery.click()
                self.assertEqual(w.cfg["music_style"], 5)
                self.assertEqual(w.cfg["music_preset"], "Tokyo")
                self.assertEqual(w.cfg["favorites"], ["Tokyo"])
                self.assertFalse(w.bus.io.calls)
                self.assertEqual(w.cfg["dusk_style"], 0)
                self.assertTrue(w.fullswitch.isChecked())
                w.fullswitch.click()
                self.assertFalse(w.cfg["whole"])
                w.fullswitch.click()
                w.music_choice.setCurrentIndex(3)
                with patch("ui.QColorDialog.getColor", return_value=QColor("#21c62d")):
                    next(btn for btn in w.findChildren(QPushButton) if btn.text() == "Средние").click()
                self.assertEqual(w.cfg["band_colors"][1], "#21c62d")
                w.music_choice.setCurrentIndex(0)
                w.nav[3].click()
                w.geo.permission = True
                w.geo.deadline = time.monotonic() + 3
                w.geo.op = SimpleNamespace(status=1, get_results=lambda: 2)
                w.geo.poll()
                self.assertFalse(w.cfg["locate"])
                self.assertTrue(w.geo_button.isEnabled())
                w.geo_attempt = "2026-03-19"
                point = SimpleNamespace(position=SimpleNamespace(latitude=22.12445, longitude=44.789))
                pos = SimpleNamespace(coordinate=SimpleNamespace(point=point, accuracy=177.1))
                w.geo.op = SimpleNamespace(status=1, get_results=lambda: 1)
                w.geo.device = SimpleNamespace(
                    get_geoposition_async_with_age_and_timeout=lambda *args: SimpleNamespace(
                        status=1, get_results=lambda: pos
                    )
                )
                w.geo.poll()
                w.geo.poll()
                self.assertTrue(w.cfg["locate"])
                self.assertEqual(w.cfg["lon"], 44.789)
                self.assertEqual(w.cfg["fix_date"], w.geo_attempt)
                w.city.setCurrentText("Москва")
                w.sun_switch.click()
                self.assertTrue(w.cfg["sun"])
                self.assertFalse(w.cfg["locate"])
                w.morning.click()
                self.assertTrue(w.cfg["dawn"])
                w.rise_shift.setValue(20)
                self.assertEqual(w.cfg["dawn_offset"], 20)
                w.morning.click()
                w.fade.setCurrentIndex(6)
                self.assertEqual(w.cfg["fade"], 30)
                w.change_level.click()
                self.assertTrue(w.dusk_level.isEnabled())
                self.assertAlmostEqual(w.cfg["lat"], 55.7558)
                w.shift.setValue(-15)
                self.assertEqual(w.cfg["offset"], -15)
                w.sun_switch.click()
                w.dusk_choice.setCurrentIndex(2)
                self.assertEqual(w.cfg["dusk_style"], 2)
                w.bt.click()
                wait_for(lambda: not w.current)
                self.assertTrue(w.online)
                w.nav[2].click()
                w.power.click()
                wait_for(lambda: not w.current)
                self.assertEqual(w.state["power"], 1)
                w.brightness.setValue(45)
                w.apply_brightness()
                wait_for(lambda: not w.current)
                self.assertEqual(w.state["level"], 114)
                w.ask = lambda *args: True
                w.applysolid.click()
                wait_for(lambda: not w.current)
                self.assertNotEqual(w.state["color"], START["color"])
                w.undo.click()
                wait_for(lambda: not w.current)
                self.assertEqual(w.state["color"], START["color"])
                w.bt.click()
                wait_for(lambda: not w.current)
                self.assertFalse(w.online)
            finally:
                w.quit()
                wait_for(lambda: getattr(w, "done", False))
