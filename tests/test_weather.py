"""Network-independent tests. All web data here is simulated."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from PySide6.QtWidgets import QApplication

import solar
import sunlight
import system
import ui
import weather

ZONE = timezone(timedelta(hours=3))
NOW = datetime(2026, 6, 21, 12, tzinfo=UTC)
LAT, LON = solar.CITIES["Мариуполь"]


def config(provider="meteo"):
    return dict(
        system.DEFAULTS,
        sun_source=provider,
        sun_url="https://example.org/{date}/?x={lat}&y={lon}",
        city="Мариуполь",
        lat=LAT,
        lon=LON,
        sun=True,
        offset=-15,
        dawn=True,
        dawn_offset=7,
    )


def sample(now, zone, lat=LAT, lon=LON):
    d = now.astimezone(zone).date()
    a = solar.sunrise(d, lat, lon, zone) + timedelta(seconds=113)
    b = solar.sunset(d, lat, lon, zone) - timedelta(seconds=73)
    return a, b


class Services(unittest.TestCase):
    def test_city_day_and_summer_time(self):
        self.assertEqual(set(solar.CITIES), set(solar.CITY_ZONES))
        for name in solar.CITIES:
            self.assertIsNotNone(solar.city_zone({"city": name}))
        zone = solar.city_zone({"city": "Берлин"})
        self.assertEqual(NOW.astimezone(zone).utcoffset(), timedelta(hours=2))
        self.assertEqual(NOW.replace(month=1).astimezone(zone).utcoffset(), timedelta(hours=1))
        self.assertIsNone(solar.city_zone({"city": "Свои координаты", "place_zone": "bad/zone"}))
        c = dict(config(), _zone=zone, lat=52.52, lon=13.40)
        # Today's date is already the 22nd in the selected city.
        now = NOW.replace(hour=23)
        self.assertEqual(list(solar.schedule(c, now))[1][0], "2026-06-22")

    def test_distance(self):
        for deg in (0, 90, 180, 270):
            y, x = solar.destination(LAT, LON, 60, deg)
            self.assertAlmostEqual(((y - LAT) ** 2 + ((x - LON) * 0.68) ** 2) ** 0.5, 0.54, delta=0.01)
        self.assertAlmostEqual(solar.destination(LAT, LON, 60, 0)[0], 47.635, delta=0.002)

    def test_lookup(self):
        entry = dict(name="Место", country="Страна", admin1="Область", latitude=LAT, longitude=LON)
        broken = dict(entry, latitude=99)
        with patch("weather.download", return_value=json.dumps(dict(results=[broken, entry]))) as get:
            self.assertEqual(weather.search("Место"), [("Место, Область, Страна", LAT, LON)])
            self.assertIn("geocoding-api.open-meteo.com", get.call_args.args[0])
            self.assertNotIn(str(LAT), get.call_args.args[0])

    def test_sources(self):
        a, b = sample(NOW, ZONE)
        for provider, data in (
            (
                "meteo",
                dict(
                    daily=dict(sunrise=[int(a.timestamp())], sunset=[int(b.timestamp())]),
                    current=dict(temperature_2m=28.2, cloud_cover=47),
                ),
            ),
            (
                "norway",
                dict(
                    properties=dict(
                        sunrise=dict(time=a.astimezone(ZONE).isoformat()),
                        sunset=dict(time=b.isoformat()),
                    )
                ),
            ),
            ("sunset", dict(results=dict(sunrise=a.isoformat(), sunset=b.isoformat()))),
            (
                "custom",
                dict(
                    sunrise=a.astimezone(ZONE).strftime("%H:%M:%S"),
                    sunset=b.astimezone(ZONE).strftime("%H:%M:%S"),
                ),
            ),
            ("custom", dict(sys=dict(sunrise=a.timestamp(), sunset=b.timestamp()))),
        ):
            cfg = config(provider)
            with (
                self.subTest(source=provider),
                patch("weather.download", return_value=json.dumps(data)) as get,
            ):
                saved = weather.load(cfg, NOW, ZONE)
                self.assertEqual(
                    saved["days"]["2026-06-21"], {"dawn": int(a.timestamp()), "sun": int(b.timestamp())}
                )
                if provider == "custom" and "sunrise" in data:
                    self.assertEqual(saved["days"]["2026-06-22"]["sun"], int(b.timestamp()) + 86400)
                    self.assertIn("2026-06-22", get.call_args_list[1].args[0])
                if provider == "meteo":
                    self.assertEqual(saved["weather"]["cloud_cover"], 47)
                url = get.call_args_list[0].args[0]
                self.assertIn(f"{LAT:.3f}", url)
                self.assertNotIn(f"{LAT:.4f}", url)
                if provider == "custom":
                    self.assertEqual(url, "https://example.org/2026-06-21/?x=47.095&y=37.541")
                if provider == "norway":
                    self.assertIn("offset=%2B03%3A00", url)

    def test_online_schedule(self):
        cfg = config()
        a, b = sample(NOW, ZONE)
        with patch(
            "weather.download",
            return_value=json.dumps(dict(sunrise=a.isoformat(), sunset=b.isoformat())),
        ):
            cache = weather.load(cfg, NOW, ZONE)
        use = dict(cfg, _online=weather.available(cache, cfg, NOW, ZONE))
        for kind, at in (("sun", b - timedelta(minutes=15)), ("dawn", a + timedelta(minutes=7))):
            self.assertIsNone(solar.pending_event(use, at - timedelta(seconds=1), ZONE))
            self.assertEqual(solar.pending_event(use, at, ZONE), (at, kind, "2026-06-21"))
            self.assertIsNone(
                solar.pending_event(dict(use, lastday="2026-06-21", lastdawn="2026-06-21"), at, ZONE)
            )
        self.assertEqual(
            list(solar.schedule(use, NOW, ZONE))[2], list(solar.schedule(cfg, NOW, ZONE))[2]
        )
        for bad in (
            dict(cfg, lat=LAT + 0.02),
            dict(cfg, sun_source="custom"),
            dict(cfg, city=""),
            dict(cfg, sun_source="local"),
        ):
            self.assertFalse(weather.available(cache, bad, NOW, ZONE))
        self.assertFalse(weather.available(cache, cfg, NOW + timedelta(hours=37), ZONE))
        self.assertFalse(weather.available(dict(cache, days="broken"), cfg, NOW, ZONE))

    def test_web_page(self):
        html = "<script>Восход 08:15</script><div>Восход солнца: <b>04:48</b></div> <span>Закат</span> 20:33"
        rows, _ = weather.parse(html, NOW.date(), ZONE, True)
        a, b = rows[0]
        self.assertEqual((a.hour, a.minute, b.hour, b.minute), (1, 48, 17, 33))
        self.assertEqual(weather.page_pair("Схід сонця 6:10 Захід сонця 22:30"), ["6:10", "22:30"])
        self.assertEqual(weather.instant("8:15 PM", NOW.date(), ZONE).hour, 17)
        with self.assertRaises(weather.Problem):
            weather.page_pair(html + "<p>Восход 04:47</p>")
        with self.assertRaises(weather.Problem):
            weather.page_pair("<script>sunrise 04:20 sunset 18:20</script>")

    def test_reject_wrong_times(self):
        a, b = sample(NOW, ZONE)
        for shift in (-1440, -30, 60, 1440):
            data = dict(sunrise=(a + timedelta(minutes=shift)).isoformat(), sunset=b.isoformat())
            with (
                patch("weather.download", return_value=json.dumps(data)),
                self.assertRaises(weather.Problem),
            ):
                weather.load(config(), NOW, ZONE)
        polar = dict(config(), lat=69.65, lon=18.96)
        with (
            patch(
                "weather.download",
                return_value=json.dumps(dict(sunrise=a.isoformat(), sunset=b.isoformat())),
            ),
            self.assertRaises(weather.Problem),
        ):
            weather.load(polar, NOW, ZONE)

    def test_url(self):
        for u in (
            "http://weather.com",
            "file:///tmp/bad",
            "https://user:pass@example.com",
            "https://localhost/",
            "https://127.0.0.1/",
            "https://test.com:654/",
            "https://test.com/{unknown}",
            "https://example.org/?api_key=xyz",
        ):
            with self.subTest(url=u), self.assertRaises(weather.Problem):
                weather.template(u)
        with (
            patch("weather.socket.getaddrinfo", return_value=[(0, 0, 0, "", ("192.168.3.2", 443))]),
            self.assertRaises(weather.Problem),
        ):
            weather.download("https://example.com", custom=True)

    def test_local_upgrade(self):
        with tempfile.TemporaryDirectory() as d, patch("system.CONFIG", Path(d) / "prefs.json"):
            system.CONFIG.write_text(
                json.dumps(
                    dict(
                        city="Москва",
                        address="02:00:00:00:00:01",
                        format_version=12,
                        lat=55.75,
                        lon=37.62,
                        cap=29,
                        sun=True,
                        offset=15,
                    )
                )
            )
            cfg = system.load_config()
            self.assertEqual(
                (cfg["city"], cfg["sun_source"], cfg["cap"], cfg["offset"]), ("Москва", "local", 29, 15)
            )
            self.assertTrue(cfg["sun"])


class Panel(unittest.TestCase):
    def wait(self, test):
        end = time.monotonic() + 4
        while not test() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(test())

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.app.setQuitOnLastWindowClosed(False)
        s = ExitStack()
        self.addCleanup(s.close)
        root = Path(s.enter_context(tempfile.TemporaryDirectory()))
        for name, value in (
            ("system.ROOT", root),
            ("system.CONFIG", root / "prefs.json"),
            ("system.autorun", lambda: False),
            ("wasapi.discover", lambda: []),
        ):
            s.enter_context(patch(name, value))
        self.web = s.enter_context(
            patch("weather.download", side_effect=AssertionError("unexpected network"))
        )
        ui.system.CONFIG.write_text('{"address":"02:00:00:00:00:01","format_version":12}')
        self.w = w = ui.Window(self.app, lambda: False)
        self.addCleanup(self.close)
        w.show()
        w.sun_timer.stop()
        w.page(3)
        w.city.setCurrentText("Мариуполь")
        w.ask = lambda *args: True
        self.s = w.source
        self.app.processEvents()

    def close(self):
        self.w.quit()
        self.wait(lambda: getattr(self.w, "done", False))
        self.w.hide()
        self.w.deleteLater()

    def test_places(self):
        d = sunlight.Places(self.w)
        d.show()
        d.mode.setCurrentIndex(1)
        self.assertFalse(d.use.isEnabled())
        d.direction.setCurrentIndex(1)
        self.w.use_place(*d.choice)
        self.assertIn("60 км", self.w.cfg["place_label"])
        self.assertIn("Мариуполь", self.w.locinfo.text())
        self.assertTrue(self.w.coordline.isVisible())
        self.web.assert_not_called()
        d.mode.setCurrentIndex(0)
        with patch("weather.search", return_value=[("Волноваха", *solar.CITIES["Волноваха"])]):
            d.text.setText("Волноваха")
            d.find.click()
            self.wait(lambda: d.use.isEnabled())
            self.w.use_place(*d.choice)
        self.assertEqual(self.w.cfg["lat"], solar.CITIES["Волноваха"][0])
        self.assertFalse(self.w.cfg["locate"])
        self.w.save()
        self.assertEqual(system.load_config()["place_label"], "Волноваха")
        d.reject()
        d.deleteLater()

    def test_offline_consent_and_retry(self):
        self.s.refresh()
        self.web.assert_not_called()
        self.w.ask = lambda *a: False
        self.s.source.setCurrentIndex(1)
        self.assertEqual(self.s.draft(), "local")
        self.assertEqual(self.w.cfg["sun_source"], "local")
        self.web.assert_not_called()
        self.w.ask = lambda *a: True
        self.web.side_effect = TimeoutError
        self.s.source.setCurrentIndex(1)
        self.wait(lambda: self.s.job.mailbox is None)
        self.assertIn("местный расчёт", self.s.report.text())
        self.assertIn("Расчёт на ПК", self.w.evening_info.text())
        self.s.refresh()
        self.assertEqual(self.web.call_count, 1)
        self.assertNotIn("_online", self.s.calendar(datetime.now(UTC)))
        self.s.source.setCurrentIndex(0)
        self.s.refresh()
        self.assertEqual(self.web.call_count, 1)

    def test_custom_source_and_cache(self):
        now = datetime.now(UTC)
        zone = solar.city_zone(self.w.cfg)
        a, b = sample(now, zone)
        self.web.side_effect = None
        self.web.return_value = json.dumps(dict(sunrise=a.isoformat(), sunset=b.isoformat()))
        self.s.source.setCurrentIndex(4)
        self.s.url.setText("https://example.org/sun")
        self.s.url.editingFinished.emit()
        self.wait(lambda: self.w.cfg["sun_source"] == "custom" and self.s.job.mailbox is None)
        self.assertTrue(self.s.path.is_file())
        self.assertIn("example.org", self.s.report.text())
        self.assertIn(b.astimezone(zone).strftime("%H:%M"), self.w.sunwhen.text())
        self.assertEqual(b.astimezone(zone).strftime("%H:%M"), self.w.evening_at.text())
        self.s.refresh()
        self.assertEqual(self.web.call_count, 1)
        self.web.side_effect = TimeoutError
        self.s.apply.click()
        self.wait(lambda: self.s.job.mailbox is None)
        self.assertIn("Сохранено", self.s.report.text())
        self.assertIn("_online", self.s.calendar(datetime.now(UTC)))
        self.w.city.setCurrentText("Берлин")
        self.assertNotIn("_online", self.s.calendar(datetime.now(UTC)))
        self.assertEqual("—", self.w.morning_at.text())
        self.wait(lambda: not self.s.debounce.isActive() and self.s.job.mailbox is None)
        self.assertIn("местный расчёт", self.s.report.text())
        self.assertEqual(self.web.call_count, 3)

    def test_late_answer_discarded(self):
        active = threading.Event()
        end = threading.Event()

        def slow(*args, **kw):
            active.set()
            end.wait(3)
            return "{}"

        self.web.side_effect = slow
        self.s.source.setCurrentIndex(1)
        self.wait(active.is_set)
        self.w.city.setCurrentText("Берлин")
        end.set()
        self.assertIsNone(self.s.job.mailbox)
        self.assertFalse(self.s.path.exists())
        self.assertNotIn("_online", self.s.calendar(datetime.now(UTC)))

    def test_auto_selection_and_times_independent_of_actions(self):
        w, s = self.w, self.s
        now = datetime.now(UTC)

        def pair(city):
            zone = solar.city_zone({"city": city})
            a, b = sample(now, zone, *solar.CITIES[city])
            self.web.side_effect = None
            self.web.return_value = json.dumps(dict(sunrise=a.isoformat(), sunset=b.isoformat()))
            return a.astimezone(zone), b.astimezone(zone)

        a, b = pair("Мариуполь")
        s.source.setCurrentIndex(1)
        self.wait(lambda: s.job.mailbox is None)
        self.assertEqual(
            (w.morning_at.text(), w.evening_at.text()), (a.strftime("%H:%M"), b.strftime("%H:%M"))
        )
        self.assertFalse(w.sun_switch.isChecked() or w.morning.isChecked())
        self.assertIn("Open-Meteo", w.morning_info.text())
        self.assertNotIn("Пример", w.morning_action.text())
        s.source.setCurrentIndex(2)
        self.assertNotIn("Open-Meteo", s.report.text())
        self.wait(lambda: s.job.mailbox is None)
        self.assertIn("MET Norway", w.evening_info.text())
        a, b = pair("Берлин")
        w.city.setCurrentText("Москва")
        w.city.setCurrentText("Берлин")
        self.assertNotIn("Мариуполь", s.report.text())
        self.wait(lambda: not s.debounce.isActive() and s.job.mailbox is None)
        self.assertIn("Берлин", s.report.text())
        self.assertIn("lat=52.520", self.web.call_args.args[0])
        self.assertEqual(self.web.call_count, 5)
        self.assertEqual(
            (w.morning_at.text(), w.evening_at.text()), (a.strftime("%H:%M"), b.strftime("%H:%M"))
        )
        w.rise_shift.setValue(-17)
        w.shift.setValue(30)
        self.assertEqual(w.evening_at.text(), b.strftime("%H:%M"))
        self.assertEqual(w.morning_at.text(), a.strftime("%H:%M"))
        now = datetime.now(UTC)
        for key, raw, delta in (("sun", b, 30), ("dawn", a, -17)):
            series = list(solar.schedule(s.calendar(now), now, kind=key))
            self.assertIn((raw.date().isoformat(), raw, raw + timedelta(minutes=delta)), series)
        self.assertEqual(self.web.call_count, 5)

    def test_site_before_city_and_saved_zone(self):
        w, s = self.w, self.s
        w.city.setCurrentIndex(0)
        s.source.setCurrentIndex(1)
        self.assertEqual(w.cfg["sun_source"], "meteo")
        self.web.assert_not_called()
        self.web.side_effect = TimeoutError
        w.use_place("Берлин", 52.52, 13.4, "Europe/Berlin")
        self.wait(lambda: self.web.call_count == 1 and s.job.mailbox is None)
        w.save()
        self.assertEqual(solar.city_zone(system.load_config()).key, "Europe/Berlin")
        w.coords[0].setValue(50.0)
        self.assertIsNone(solar.city_zone(w.cfg))
        s.source.setCurrentIndex(0)
        self.assertFalse(s.debounce.isActive())

    def test_schedule_waits_for_current_location(self):
        self.w.sun_switch.click()
        self.s.source.setCurrentIndex(1)
        with patch("solar.pending_event") as schedule:
            self.w.check_sun()
            schedule.assert_not_called()
        self.s.source.setCurrentIndex(0)
        self.assertIn("Расчёт на ПК", self.w.evening_info.text())
