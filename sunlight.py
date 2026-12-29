"""Location picker and optional weather time source. All networking stays off the Qt/BLE threads."""

import json
import queue
import threading
import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QLineEdit,
    QStackedWidget,
    QWidget,
)

import device
import i18n
import solar
import system
import weather
from ui import box, button, card, combo, label, row

DIRECTIONS = [
    "Север",
    "Северо-восток",
    "Восток",
    "Юго-восток",
    "Юг",
    "Юго-запад",
    "Запад",
    "Северо-запад",
]


class Request(QObject):
    def __init__(self, parent, done):
        super().__init__(parent)
        self.done = done
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.mailbox = None

    def close(self):
        self.timer.stop()
        self.mailbox = None

    def start(self, fn, *args):
        q = self.mailbox = queue.SimpleQueue()
        self.until = time.monotonic() + 22

        def run():
            try:
                q.put((fn(*args), ""))
            except weather.Problem as exc:
                q.put((None, str(exc)))
            except (TypeError, ValueError, KeyError, AttributeError, IndexError):
                q.put((None, "Сервис вернул данные в неподдерживаемом формате."))
            except Exception:
                q.put((None, "Не удалось получить ответ. Проверьте подключение и адрес."))

        threading.Thread(target=run, name="Sun HTTPS", daemon=True).start()
        self.timer.start(100)

    def poll(self):
        if self.mailbox is None:
            return
        try:
            result = self.mailbox.get_nowait()
        except queue.Empty:
            if time.monotonic() < self.until:
                return
            result = None, "Сервис не ответил вовремя."
        self.close()
        self.done(*result)


class Places(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.setObjectName("places")
        self.setWindowTitle(i18n.text("Уточнить место"))
        self.setMinimumWidth(520)
        self.resize(564, 410)
        self.choice = None
        self.job = Request(self, self.receive)
        v = box(self, 20, 14)
        label(v, "Уточнить место", "hero")
        r = row(v)
        self.mode = combo(r, ["По названию города или посёлка", "По расстоянию и направлению"])
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        self.mode.currentIndexChanged.connect(self.stack.setCurrentIndex)
        self.mode.currentIndexChanged.connect(self.preview)
        search = QWidget()
        self.stack.addWidget(search)
        s = box(search)
        label(
            s,
            "При поиске название отправится в Open-Meteo. Данные населённых пунктов предоставлены GeoNames.",
            "small",
            True,
        )
        r = row(s)
        self.text = QLineEdit()
        self.text.setPlaceholderText(i18n.text("Название населённого пункта"))
        self.text.setMaxLength(100)
        self.text.setClearButtonEnabled(True)
        r.addWidget(self.text, 1)
        self.find = button(r, "Найти", self.lookup)
        self.text.returnPressed.connect(self.lookup)
        self.results = combo(row(s), [])
        self.results.setEnabled(False)
        self.results.currentIndexChanged.connect(self.preview)
        self.text.textChanged.connect(self.reset)
        self.info = label(s, "Выберите результат по области и стране.", "small", True)
        s.addStretch()
        relative = QWidget()
        self.stack.addWidget(relative)
        s = box(relative, 0, 10)
        label(
            s,
            "Укажите направление от выбранного города к вам. Расстояние измеряется по прямой. Расчёт приблизительный, работает без интернета.",
            "small",
            True,
        )
        self.origin = combo(row(s), sorted(solar.CITIES))
        self.origin.setCurrentText(
            i18n.text(w.cfg["city"] if w.cfg["city"] in solar.CITIES else "Мариуполь")
        )
        r = row(s)
        self.distance = QDoubleSpinBox()
        self.distance.setRange(0.1, 1000)
        self.distance.setDecimals(1)
        self.distance.setValue(60)
        self.distance.setSuffix(i18n.text(" км"))
        self.distance.setButtonSymbols(QDoubleSpinBox.NoButtons)
        r.addWidget(self.distance)
        self.direction = combo(r, ["Направление от города"] + DIRECTIONS)
        self.distance.valueChanged.connect(self.preview)
        self.direction.currentIndexChanged.connect(self.preview)
        self.origin.currentIndexChanged.connect(self.preview)
        s.addStretch()
        self.place = label(v, "", "num", True)
        self.place.setMinimumHeight(38)
        r = row(v)
        r.addStretch()
        back = button(r, "Отмена", self.reject)
        self.use = button(r, "Выбрать место", self.accept, "action")
        for b in (self.find, back, self.use):
            b.setAutoDefault(False)
        self.preview()
        self.text.setFocus()

    def reset(self):
        self.job.close()
        self.results.clear()
        self.results.setEnabled(False)
        self.find.setEnabled(True)
        self.info.setText(i18n.text("Выберите результат по области и стране."))
        self.preview()

    def lookup(self):
        if not self.find.isEnabled():
            return
        self.reset()
        self.find.setEnabled(False)
        self.info.setText(i18n.text("Ищу в Open-Meteo…"))
        self.job.start(weather.search, self.text.text())

    def receive(self, places, error):
        self.find.setEnabled(True)
        if error:
            self.info.setText(i18n.text(error))
            return
        for item in places:
            self.results.addItem(item[0], item)
        self.results.setEnabled(True)
        self.info.setText(
            i18n.text("Проверьте область и страну. При совпадении названий откройте список.")
        )
        self.preview()

    def preview(self):
        if self.mode.currentIndex():
            d = self.direction.currentIndex() - 1
            if d < 0:
                self.choice = None
            else:
                city = i18n.original(self.origin.currentText())
                km = self.distance.value()
                point = solar.destination(*solar.CITIES[city], km, d * 45)
                self.choice = (f"Ориентир · {city} · {km:g} км · {DIRECTIONS[d].lower()}", *point)
        else:
            self.choice = self.results.currentData()
        self.use.setEnabled(self.choice is not None)
        if self.choice:
            name, lat, lon = self.choice[:3]
            self.place.setText(i18n.text(f"{name}\n{lat:.4f}°, {lon:.4f}°"))
        else:
            self.place.setText(
                i18n.text("Укажите направление" if self.mode.currentIndex() else "Место пока не выбрано")
            )


class Source(QObject):
    def __init__(self, w, layout):
        super().__init__(w)
        self.w = w
        self.job = Request(self, self.receive)
        self.cfg = w.cfg
        self.path = system.ROOT / "sun-cache.json"
        self.cache = {}
        try:
            if self.path.is_file() and self.path.stat().st_size <= 16384:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self.cache = data
        except (OSError, ValueError):
            pass
        self.error = ""
        self.retry = 0
        self.identity = None
        self.started = ""
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self.refresh)
        self.approved = {self.permission_key(self.cfg["sun_source"], self.cfg["sun_url"])}
        p = card(layout, "Источник восхода и заката", "sun")
        r = row(p)
        self.source = combo(r, list(weather.SOURCES.values()))
        self.source.setCurrentIndex(list(weather.SOURCES).index(self.cfg["sun_source"]))
        self.apply = button(r, "Обновить", self.select, "", "restore")
        self.url = QLineEdit(self.cfg["sun_url"])
        self.url.setMaxLength(2048)
        self.url.setClearButtonEnabled(True)
        self.url.setPlaceholderText(i18n.text("https://…    Можно использовать {lat}, {lon} и {date}"))
        self.url.setAccessibleName(i18n.text("Адрес погодной страницы или API"))
        self.url.editingFinished.connect(self.finish_url)
        p.addWidget(self.url)
        self.help = label(p, "", "small", True)
        self.report = label(p, "", "num", True)
        self.source.currentIndexChanged.connect(self.choose)
        self.url.textChanged.connect(self.describe)
        self.describe()
        self.status()

    def draft(self):
        return list(weather.SOURCES)[self.source.currentIndex()]

    @staticmethod
    def permission_key(name, address):
        return name, address if name == "custom" else ""

    def display_name(self):
        source = self.cfg["sun_source"]
        if source == "custom":
            try:
                return urlsplit(self.cfg["sun_url"]).hostname or "Свой сайт"
            except ValueError:
                return "Свой сайт"
        return {"local": "Расчёт на ПК", "norway": "MET Norway"}.get(source, weather.SOURCES[source])

    def choose(self):
        self.describe()
        if self.draft() == "custom" and not self.url.text().strip():
            self.url.setFocus()
            return
        self.select()

    def finish_url(self):
        if self.draft() == "custom" and self.url.text().strip() and self.dirty():
            # A click on Refresh or the provider list may also end editing.
            QTimer.singleShot(0, self.submit_url)

    def submit_url(self):
        if not self.w.quitting and self.draft() == "custom" and self.dirty() and not self.apply.isDown():
            self.select()

    def dirty(self):
        name = self.draft()
        return name != self.cfg["sun_source"] or (
            name == "custom" and self.cfg["sun_url"] != self.url.text().strip()
        )

    def describe(self):
        name = self.draft()
        self.url.setVisible(name == "custom")
        dirty = self.dirty()
        self.apply.setVisible(name != "local")
        self.apply.setText(i18n.text("  Подключить" if dirty and name == "custom" else "  Обновить"))
        self.apply.setEnabled(dirty or bool(self.cfg["city"] and self.job.mailbox is None))
        desc = {
            "local": "Время рассчитывается по координатам на этом компьютере.",
            "meteo": "Время, температура и облачность обновляются автоматически раз в час.",
            "norway": "Время на сегодня и завтра обновляется каждые 6 часов.",
            "sunset": "Время на сегодня и завтра обновляется каждые 6 часов.",
            "custom": "Публичный HTTPS-адрес без ключей. Подойдёт JSON с sunrise и sunset или страница с одной парой «Восход / Закат».",
        }
        help_text = desc[name]
        if dirty and name == "custom":
            help_text += (
                " Вставьте адрес и нажмите Enter. Пока используется «" + self.display_name() + "»."
            )
        self.help.setText(i18n.text(help_text))

    def revert_choice(self):
        self.source.blockSignals(True)
        self.source.setCurrentIndex(list(weather.SOURCES).index(self.cfg["sun_source"]))
        self.source.blockSignals(False)
        self.url.setText(self.cfg["sun_url"])
        self.describe()
        self.status()

    def select(self):
        name = self.draft()
        url = self.cfg["sun_url"]
        if name == "custom":
            try:
                url = weather.template(self.url.text())
            except weather.Problem as e:
                self.help.setText(i18n.text(str(e)))
                return
        changed = name != self.cfg["sun_source"] or url != self.cfg["sun_url"]
        permission = self.permission_key(name, url)
        if changed and name != "local" and permission not in self.approved:
            host = urlsplit(url).hostname if name == "custom" else weather.HOSTS[name]
            details = (
                "Программа будет регулярно запрашивать указанный адрес. Координаты передаются только при наличии {lat} или {lon} в адресе."
                if name == "custom"
                else "Для обновления времени программа будет отправлять координаты выбранного места, округлённые до 0,001°."
            )
            if not self.w.ask(
                "Использовать " + host + "?",
                details
                + " При смене места сервис получит новые данные. Отключить запросы можно выбором «На компьютере».",
            ):
                self.revert_choice()
                return
            self.approved.add(permission)
        if self.w.quitting:
            return
        if changed:
            self.invalidate()
            self.w.set("sun_source", name)
            self.w.set("sun_url", url)
            self.url.setText(url)
            self.error = ""
            self.cfg["enabled_at"] = self.cfg["dawn_enabled"] = time.time()
        self.describe()
        self.refresh(force=True)
        self.w.sun_preview()

    def invalidate(self):
        # A late result for another location or another site must never be shown.
        self.debounce.stop()
        self.job.close()
        self.identity = None
        self.error = ""
        self.retry = 0
        self.describe()
        self.status()

    def location_changed(self):
        self.invalidate()
        if self.cfg["city"] and self.cfg["sun_source"] != "local":
            # Coalesce consecutive coordinate changes without retaining old results.
            self.debounce.start(300)

    def waiting(self, calendar, now):
        today = now.astimezone(calendar["_zone"]).date().isoformat()
        return (self.job.mailbox is not None or self.debounce.isActive()) and today not in calendar.get(
            "_online", {}
        )

    def close(self):
        self.debounce.stop()
        self.job.close()

    def refresh(self, force=False):
        if self.w.quitting or (self.debounce.isActive() and not force):
            return
        self.debounce.stop()
        now = datetime.now(UTC)
        zone = solar.city_zone(self.cfg)
        tag = weather.fingerprint(self.cfg)
        if self.identity != tag:
            self.invalidate()
            self.identity = tag
        name = self.cfg["sun_source"]
        if name == "local" or not self.cfg["city"]:
            self.status()
            return
        if self.job.mailbox is not None or self.w.quitting:
            return
        if not force:
            if time.monotonic() < self.retry:
                return
            fresh = weather.available(self.cache, self.cfg, now, zone)
            if now.astimezone(zone).date().isoformat() in fresh:
                saved = datetime.fromtimestamp(self.cache["stamp"], UTC)
                if (now - saved).total_seconds() < (
                    3600 if name == "meteo" else 21600
                ) and saved.astimezone(zone).date() == now.astimezone(zone).date():
                    return
        self.error = ""
        self.started = tag
        opts = {k: self.cfg[k] for k in ("sun_source", "sun_url", "lat", "lon", "city", "place_zone")}
        self.job.start(weather.load, opts, now, zone)
        self.describe()
        self.status()

    def receive(self, result, error):
        if self.w.quitting or self.started != weather.fingerprint(self.cfg):
            return
        self.error = error
        self.retry = time.monotonic() + 900 if error else 0
        if result:
            self.cache = result
            try:
                device.store(self.path, self.cache)
            except OSError:
                self.error = "Не удалось сохранить данные на диск."
        self.describe()
        self.w.sun_preview()

    def calendar(self, now):
        zone = solar.city_zone(self.cfg)
        calendar = dict(self.cfg, _zone=zone)
        online = weather.available(self.cache, self.cfg, now, zone)
        if online:
            calendar["_online"] = online
        return calendar

    def status(self):
        now = datetime.now(UTC)
        source = self.cfg["sun_source"]
        if source == "local":
            self.report.hide()
            return
        self.report.show()
        name = self.display_name()
        if not self.cfg["city"]:
            self.report.setText(i18n.text(name + " · Сначала выберите место"))
            return
        calendar = self.calendar(now)
        today = now.astimezone(calendar["_zone"]).date().isoformat()
        active = today in calendar.get("_online", {})
        place = self.cfg["city"]
        if place == "Свои координаты":
            place = self.cfg["place_label"] or f"{self.cfg['lat']:.4f}°, {self.cfg['lon']:.4f}°"
        chunks = [name, place]
        if active:
            saved = datetime.fromtimestamp(self.cache["stamp"])
            chunks.append(("Сохранено " if self.error else "Обновлено ") + saved.strftime("%d.%m %H:%M"))
            weather_now = self.cache.get("weather")
            if source == "meteo" and isinstance(weather_now, dict):
                stamp = weather_now.get("time")
                if type(stamp) in (float, int) and -900 < now.timestamp() - stamp < 7200:
                    temp = weather_now.get("temperature_2m")
                    sky = weather_now.get("cloud_cover")
                    if type(temp) in (float, int) and -100 <= temp <= 70:
                        chunks.append(f"{temp:g} °C")
                    if type(sky) in (float, int) and 0 <= sky <= 100:
                        chunks.append(f"Облачность {sky:.0f} %")
        elif not self.waiting(calendar, now):
            chunks.append("Сейчас работает местный расчёт")
        if self.job.mailbox is not None or self.debounce.isActive():
            chunks.append("Запрашиваю время…")
        elif self.error:
            chunks.append(self.error)
        self.report.setText(i18n.text("  ·  ".join(chunks)))
