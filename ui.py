import logging
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QStyle,
    QStyleOptionSlider,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

import colors
import device
import i18n
import presets
import solar
import system
from art import Art, Toggle, icon, logo
from gallery import Gallery, swatch
from picker import Picker
from service import Controller

CSS = """
QWidget{color:#f3f4ff;font-size:14px}
QWidget#root,QScrollArea,QStackedWidget,QWidget#page{background:#101119;border:0}
QFrame#bar{background:#171822;border-right:1px solid #232535}
QFrame#box{background:#1c1e2b;border:1px solid #272938;border-radius:17px}
QFrame#rule{background:#303242;max-height:1px;min-height:1px}
QLabel{background:transparent}
QLabel#brand{font-size:18px;font-weight:700}
QLabel#title{font-size:29px;font-weight:700}
QLabel#hero{font-size:23px;font-weight:650}
QLabel#heading{font-size:16px;font-weight:600}
QLabel#small{color:#9fa4bc;font-size:13px}
QLabel#sub{color:#b8bcd1;font-size:14px}
QLabel#kicker{color:#888da8;font-size:11px;letter-spacing:1px;font-weight:700}
QLabel#solarTime{font-size:27px;font-weight:650;color:#edeaff}
QLabel#num{font-size:14px;font-weight:600;color:#b2acff}
QLabel#tag{background:#322d5b;color:#bdbaff;border-radius:5px;font-size:11px;font-weight:700;padding:3px 6px}
QLabel#alert{color:#ffc0a3;font-size:13px}
QPushButton{background:#303346;color:#eef0ff;border-radius:11px;border:1px solid transparent;padding:9px 14px;font-weight:550}
QPushButton:hover{background:#3c4058}
QPushButton:pressed{background:#25263b}
QPushButton:focus,QComboBox:focus,QDoubleSpinBox:focus,QLineEdit:focus{border:1px solid #a6a4fb}
QPushButton:disabled{color:#7b8099;background:#272a38}
QPushButton#nav{background:transparent;text-align:left;font-size:15px;color:#b5b9cb;padding:12px 12px}
QPushButton#nav:hover{background:#232433}
QPushButton#nav:checked{background:#342e60;color:#dedbff;font-weight:600}
QPushButton#action{font-size:15px;background:#7763fa;color:white;font-weight:600;border-radius:13px;padding:12px 20px}
QPushButton#action:hover{background:#8b77ff}
QPushButton#action:disabled{background:#39374c;color:#9995b6}
QPushButton#stop{font-size:15px;background:#a73b58;color:white;font-weight:600;border-radius:13px;padding:12px 20px}
QPushButton#stop:hover{background:#c34964}
QPushButton#ble{border-radius:17px;background:#242636;padding:7px 14px;font-size:13px}
QPushButton#ble:checked{color:#83ebce;background:#1a3735}
QPushButton#flat{background:transparent;color:#bbbbf8;padding:5px 8px}
QPushButton#flat:hover{background:#303044}
QPushButton#segment{padding:9px 6px;font-size:13px;color:#b4b9d1;background:#272a3b}
QPushButton#segment:checked{background:#413978;color:#e6e2ff;border-color:#7467d9}
QPushButton#segment:hover{border-color:#747197}
QSlider{height:21px;background:transparent}
QSlider::groove:horizontal{height:5px;background:#3a3b50;border-radius:2px}
QSlider::sub-page:horizontal{background:#8d7cff;border-radius:2px}
QSlider::handle:horizontal{width:17px;height:17px;margin:-6px -1px;background:#eeedff;border-radius:8px}
QSlider::handle:horizontal:hover{background:#b9acff}
QSlider::handle:horizontal:disabled{background:#75748a}
QComboBox,QDoubleSpinBox,QLineEdit{border:1px solid #34374b;border-radius:9px;padding:8px 12px;color:#eeedff;background:#262838;min-height:20px}
QDialog#places{background:#171822}
QDialog#places QStackedWidget{background:transparent}
QComboBox::drop-down{border:none;width:27px}
QComboBox::down-arrow{image:url(%ARROW%);width:15px;height:15px}
QComboBox QAbstractItemView,QMenu{background:#282a3c;selection-background-color:#514989;color:white;border:1px solid #454963;padding:5px}
QMenu::item{padding:7px 14px}
QMenu::item:selected{background:#514989}
QToolTip{color:white;background:#33344c;border:1px solid #555676;padding:6px}
QScrollBar:vertical{width:7px;background:#151620}
QScrollBar::handle:vertical{background:#393b50;border-radius:3px;min-height:30px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px}
QMessageBox,QColorDialog{background:#212230}
"""


def box(parent=None, pad=0, gap=10, h=False):
    l = (QHBoxLayout if h else QVBoxLayout)(parent)
    l.setContentsMargins(pad, pad, pad, pad)
    l.setSpacing(gap)
    return l


def row(parent, gap=10):
    r = box(gap=gap, h=True)
    parent.addLayout(r)
    return r


def label(parent, text, kind="", wrap=False, stretch=0):
    w = QLabel(i18n.text(text))
    w.setObjectName(kind)
    w.setTextFormat(Qt.PlainText)
    if wrap:
        w.setWordWrap(True)
    parent.addWidget(w, stretch)
    return w


def button(parent, text, cb, kind="", name=None):
    b = QPushButton(i18n.text(text))
    b.setObjectName(kind)
    b.setCursor(Qt.PointingHandCursor)
    if name:
        b.setIcon(icon(name, "#fff", 18))
        b.setIconSize(QSize(18, 18))
    b.clicked.connect(lambda _checked=False: cb())
    parent.addWidget(b)
    return b


def rule(parent):
    r = QFrame()
    r.setObjectName("rule")
    parent.addWidget(r)


def card(parent, title, ic, stretch=0):
    f = QFrame()
    f.setObjectName("box")
    parent.addWidget(f, stretch)
    l = box(f, 20, 12)
    a = row(l, 9)
    label(a, "").setPixmap(icon(ic, "#a79aff").pixmap(21, 21))
    label(a, title, "heading")
    a.addStretch()
    return l


def combo(parent, items):
    c = QComboBox()
    c.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    c.addItems(i18n.items(items))
    c.setMaxVisibleItems(10)
    c.setMinimumWidth(110)
    parent.addWidget(c, 1)
    return c


def toggle(l, txt, value, cb, tip=""):
    r = row(l)
    label(r, txt, "", True, 1)
    b = Toggle(value)
    b.setToolTip(i18n.text(tip))
    b.setAccessibleName(i18n.text(txt))
    r.addWidget(b)
    b.toggled.connect(cb)
    return b


class LightSlider(QSlider):
    """Track clicks select an absolute level. Keep native thumb grabs and keys."""

    jump = False

    def position(self, event):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
        groove = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        x = event.position().toPoint().x()
        self.setSliderPosition(
            QStyle.sliderValueFromPosition(
                self.minimum(),
                self.maximum(),
                x - groove.left() - handle.width() // 2,
                max(1, groove.width() - handle.width()),
                opt.upsideDown,
            )
        )

    def mousePressEvent(self, event):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        handle = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
        if event.button() == Qt.LeftButton and not handle.contains(event.position().toPoint()):
            self.jump = True
            self.setSliderDown(True)
            self.position(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.jump:
            self.position(event)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.jump and event.button() == Qt.LeftButton:
            self.jump = False
            self.position(event)
            self.setSliderDown(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class Window(QWidget):
    def __init__(self, app, wakeup):
        super().__init__()
        self.app = app
        self.wake = wakeup
        self.setObjectName("root")
        self.setWindowTitle(i18n.text(system.NAME))
        self.setWindowIcon(app.windowIcon())
        self.setMinimumSize(868, 530)
        area = app.primaryScreen().availableGeometry()
        self.resize(min(1100, area.width() - 38), min(744, area.height() - 64))
        self.cfg = system.load_config()
        self.bus = Controller(system.ROOT, self.cfg)
        self.current = ""
        self.edits = {}
        self.next_action = None
        self.online = False
        self.quitting = False
        self.state = None
        self.active_at = 0
        self.outstanding = ""
        self.scheduled = ""
        self.retry_at = 0
        self.names_on_screen = []
        self.choosing = False
        self.nav = []
        self.running = []
        self.heros = []
        self.metrics = []
        self.guard = []
        self.preset_edits = {}
        self.delayed = QTimer(self)
        self.delayed.setSingleShot(True)
        self.delayed.timeout.connect(self.save)
        main = box(self, 0, 0, True)
        side = QFrame()
        side.setObjectName("bar")
        side.setFixedWidth(212)
        main.addWidget(side)
        bar = box(side, 16, 8)
        bar.addSpacing(11)
        cap = row(bar, 8)
        label(cap, "").setPixmap(logo(80).scaled(35, 35, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        label(cap, "Hue Sync", "brand")
        label(cap, "BLE", "tag")
        cap.addStretch()
        bar.addSpacing(30)
        self.names = ["Музыка", "Экран", "Освещение", "Солнце", "Настройки"]
        self.icons = ["music", "monitor", "light", "sun", "gear"]
        for i, title in enumerate(self.names):
            if i in (0, 2):
                if i:
                    bar.addSpacing(16)
                label(bar, "   " + ("СИНХРОНИЗАЦИЯ" if not i else "УПРАВЛЕНИЕ"), "kicker")
                bar.addSpacing(1)
            if i == 4:
                bar.addStretch()
                rule(bar)
                bar.addSpacing(2)
            b = button(bar, "   " + title, lambda j=i: self.page(j), "nav")
            b.setCheckable(True)
            b.setIconSize(QSize(20, 20))
            self.nav.append(b)
        self.exitbtn = button(bar, "   Выйти", self.request_exit, "nav", "exit")
        self.exitbtn.setIcon(icon("exit"))
        right = box(gap=13)
        right.setContentsMargins(28, 19, 28, 14)
        main.addLayout(right, 1)
        head = row(right)
        self.title = label(head, "Музыка", "title")
        head.addStretch()
        self.langbtn = button(head, "RU" if i18n.english else "EN", self.change_language, "ble")
        self.langbtn.setToolTip(i18n.text("English / Русский"))
        self.power = button(head, "", self.toggle_power, "ble", "power")
        self.power.setFixedSize(36, 36)
        self.power.setStyleSheet("padding:0px")
        self.power.setToolTip(i18n.text("Включить или выключить свет"))
        self.bt = button(head, "  Подключить свет", self.link, "ble", "bt")
        self.bt.setCheckable(True)
        self.pages = QStackedWidget()
        right.addWidget(self.pages, 1)
        for setup in (
            self.music_page,
            lambda l: self.sync_page(l, 1),
            self.light_page,
            self.sun_page,
            self.preferences,
        ):
            scr = QScrollArea()
            scr.setWidgetResizable(True)
            scr.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            body = QWidget()
            body.setObjectName("page")
            l = box(body, 0, 16)
            l.setContentsMargins(0, 4, 3, 4)
            setup(l)
            l.addStretch()
            scr.setWidget(body)
            self.pages.addWidget(scr)
        rule(right)
        bar2 = row(right)
        self.live_dot = label(bar2, "●", "small")
        self.status = label(bar2, "Нет подключения", "small", True, 1)
        self.rescue = button(bar2, "Восстановить", lambda: self.submit("restore"), "", "restore")
        self.stopbutton = button(bar2, "Остановить", self.cancel, "stop", "stop")
        self.pages.widget(0).verticalScrollBar().valueChanged.connect(self.footer_stop)
        self.feedback = label(bar2, "Bluetooth LE", "small")
        self.bus.connected.connect(self.connection)
        self.bus.phase.connect(self.phase)
        self.bus.finished.connect(self.finish)
        self.bus.changed.connect(self.update_state)
        self.bus.outputs.connect(self.set_outputs)
        self.bus.closing.connect(self.end_app)
        self.tray = QSystemTrayIcon(app.windowIcon(), self)
        self.tray.setToolTip(i18n.text(system.NAME))
        self.tray.activated.connect(self.tray_click)
        menu = QMenu(self)
        menu.addAction(i18n.text("Открыть Hue Sync BLE"), self.show_gui)
        self.tray_stop = menu.addAction(i18n.text("Остановить и вернуть свет"), self.cancel)
        menu.addSeparator()
        menu.addAction(i18n.text("Выйти"), self.request_exit)
        self.tray.setContextMenu(menu)
        self.tray.show()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(250)
        self.sun_timer = QTimer(self)
        self.sun_timer.timeout.connect(self.check_sun)
        self.sun_timer.start(5000)
        app.screenAdded.connect(self.monitors)
        app.screenRemoved.connect(self.monitors)
        self.esc = QShortcut(QKeySequence("Esc"), self)
        self.esc.activated.connect(self.cancel)
        self.page(0)
        self.refresh()
        if self.bus.mem.file.exists():
            self.note("Есть незавершённый возврат света. Нажмите «Восстановить».", True)
        self.bus.worker.start()
        self.bus.post("outputs")
        if "--self-check" in sys.argv:
            self.sun_timer.stop()
        else:
            QTimer.singleShot(1500, self.check_sun)

    def save(self):
        if "--self-check" in sys.argv:
            return
        try:
            device.store(system.CONFIG, self.cfg)
        except Exception as e:
            self.note("Ошибка сохранения настроек. " + str(e), True)

    def set(self, k, v):
        self.cfg[k] = v
        self.delayed.start(350)

    def page(self, i):
        if getattr(self, "selected", None) == i:
            self.nav[i].setChecked(True)
            return
        self.title.setText(i18n.text(self.names[i]))
        self.pages.setCurrentIndex(i)
        for j, w in enumerate(self.nav):
            if not hasattr(self, "selected") or j in (self.selected, i):
                w.setChecked(i == j)
                w.setIcon(icon(self.icons[j], "#bfb6ff" if j == i else "#a8acc1"))
        self.selected = i
        if i == 3:
            self.sun_preview()
        self.footer_stop()

    def footer_stop(self):
        # Keep a way to stop and restore while tuning below the fold.
        sync = self.current in ("music", "screen")
        other = sync and self.pages.currentIndex() != ("music", "screen").index(self.current)
        scrolled = self.current == "music" and self.pages.widget(0).verticalScrollBar().value() > 75
        self.stopbutton.setVisible(
            self.current == "sun" or (sync and (bool(self.next_action) or other or scrolled))
        )

    def slider(self, l, title, k, lo, hi, unit=" %", start=None):
        r = row(l)
        label(r, title, "sub")
        r.addStretch()
        v = label(r, "", "num")
        s = QSlider(Qt.Horizontal) if k else LightSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setAccessibleName(i18n.text(title))
        s.setValue(self.cfg[k] if k else start)
        l.addWidget(s)

        def change(n):
            v.setText(i18n.text(("+" if lo < 0 and n > 0 else "") + str(n) + unit))
            if k:
                self.set(k, n)

        s.valueChanged.connect(change)
        change(s.value())
        return s

    def segments(self, l, key, items):
        g = QButtonGroup(self)
        r = row(l, 6)
        for i, txt in enumerate(items):
            b = button(r, txt, lambda: None, "segment")
            b.setCheckable(True)
            g.addButton(b, i)
            b.setChecked(i == self.cfg[key])
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        g.idClicked.connect(lambda i: self.set(key, i))
        return g

    def hero(self, l, i):
        a = Art(i)
        l.addWidget(a)
        self.heros.append(a)
        v = box(a, 24, 8)
        v.addStretch()
        return v

    def music_page(self, l):
        from zone_panel import ZonePanel

        self.music_views = self.segments(l, "music_view", ["Светомузыка", "Индикатор"])
        self.classic = QWidget()
        self.classic.setObjectName("page")
        self.sync_page(box(self.classic, 0, 16), 0)
        l.addWidget(self.classic)
        self.indicator = ZonePanel(self)
        l.addWidget(self.indicator)
        self.music_views.idClicked.connect(self.reveal_music)
        self.reveal_music(self.cfg["music_view"])

    def reveal_music(self, index):
        self.classic.setVisible(index == 0)
        self.indicator.setVisible(index == 1)
        if hasattr(self, "stopbutton"):
            self.pages.widget(0).verticalScrollBar().setValue(0)
            self.refresh()

    def pick_audio(self, source):
        value = source.currentData() or ""
        self.set("output", value)
        for c in (self.out, self.indicator.out):
            if c is not source:
                c.blockSignals(True)
                c.setCurrentIndex(c.findData(value))
                c.blockSignals(False)

    def sync_page(self, l, i):
        v = self.hero(l, i)
        self.names_on_screen.append(label(v, "Philips Hue", "hero"))
        self.metrics.append(
            label(v, "Системный звук  ·  WASAPI" if not i else "Захват монитора  ·  Windows", "sub")
        )
        v.addSpacing(6)
        r = row(v)
        b = button(r, "  Начать синхронизацию", lambda: self.start(i), "action", "play")
        self.running.append(b)
        if not i:
            self.music_gallery = button(r, " Сцены Hue", lambda: self.browse("music"), "", "palette")
            self.guard.append(self.music_gallery)
        r.addStretch()
        v.addStretch()
        section = row(l, 15)
        left = card(section, "Интенсивность", "sliders", 1)
        intensities = self.segments(
            left, "screen_intensity" if i else "intensity", ["Мягко", "Норма", "Ярко", "Ультра"]
        )
        for j, title in enumerate(
            [
                "Subtle  ·  мягкая реакция",
                "Normal  ·  умеренная реакция",
                "Intense  ·  яркая реакция",
                "Ultra  ·  максимальный контраст в пределах заданной яркости",
            ]
        ):
            intensities.button(j).setToolTip(i18n.text(title))
            intensities.button(j).setAccessibleName(i18n.text(title))
            intensities.button(j).setMinimumWidth(38)
            intensities.button(j).setStyleSheet("padding:9px 2px")
        if not i:
            self.music_levels = intensities
        self.slider(left, "Предел яркости", "screen_cap" if i else "cap", 10, 65 if i else 50)
        self.slider(left, "Чувствительность", "screen_gain" if i else "sensitivity", 0, 100)
        left.addStretch()
        if not i:
            self.fullswitch = toggle(
                left,
                "Весь спектр",
                self.cfg["whole"],
                lambda v: self.set("whole", v),
                "Низкие, средние и высокие частоты влияют на яркость. Выключи для режима бочки.",
            )
            right = card(section, "Ритм", "wave", 1)
            pred = toggle(
                right,
                "Прогноз ударов",
                self.cfg["predict"],
                lambda v: self.set("predict", v),
                "Прогноз включается при устойчивом темпе",
            )
            lead = self.slider(right, "Опережение", "lead", 0, 260, " мс")
            lead.setSingleStep(5)
            lead.setEnabled(pred.isChecked())
            pred.toggled.connect(lead.setEnabled)
            rule(right)
            toggle(
                right,
                "Акценты в паузах",
                self.cfg["soft"],
                lambda v: self.set("soft", v),
                "Реакция на громкость при редкой бочке",
            )
            self.band_readout = label(right, "Низкие    ·    Средние    ·    Высокие", "small", True)
            right.addStretch()
            footer = row(l, 15)
            src = card(footer, "Источник звука", "audio", 1)
            r = row(src)
            self.out = combo(r, ["По умолчанию в Windows"])
            self.out.currentIndexChanged.connect(lambda _: self.pick_audio(self.out))
            self.rescan = button(r, "Обновить", lambda: self.bus.post("outputs"))
            self.guard.extend([self.out, self.rescan])
            label(src, "Звук с выбранного выхода Windows. Микрофон не используется.", "small", True)
            src.addStretch()
            shade = card(footer, "Цвет под музыку", "palette", 1)
            self.scene_editor(shade, "music")
            shade.addStretch()
        else:
            right = card(section, "Цвет света", "palette", 1)
            self.screen_mode = style = combo(
                right, ["Только яркость", "Один цвет с экрана", "Градиент из пяти зон"]
            )
            style.setCurrentIndex(self.cfg["style"])
            style.currentIndexChanged.connect(lambda j: self.set("style", j))
            desc = label(right, "", "small", True)
            rev = toggle(
                right, "Поменять стороны", self.cfg["reverse"], lambda v: self.set("reverse", v)
            )

            def explain(j):
                desc.setText(
                    i18n.text(
                        [
                            "Сохраняет сцену и меняет яркость вслед за изображением.",
                            "Вся лента принимает средний цвет кадра.",
                            "Пять полос изображения задают опорные цвета. Экспериментально.",
                        ][j]
                    )
                )
                rev.setEnabled(j == 2)

            style.currentIndexChanged.connect(explain)
            explain(style.currentIndex())
            self.guard.append(style)
            right.addStretch()
            source = card(l, "Монитор", "monitor")
            r = row(source)
            self.monitor = combo(r, [])
            self.monitors()
            self.monitor.currentIndexChanged.connect(
                lambda _: self.set("monitor", self.monitor.currentData() or "")
            )
            self.guard.append(self.monitor)
            label(
                source,
                "На время захвата окно свернётся. Защищённое видео может давать чёрный кадр.",
                "small",
                True,
            )

    def monitors(self, *args):
        c = self.monitor
        c.blockSignals(True)
        c.clear()
        for i, s in enumerate(self.app.screens()):
            c.addItem(
                i18n.text(f"{i + 1}   {s.name()}   ·   {s.size().width()} × {s.size().height()}"),
                s.name(),
            )
        c.setCurrentIndex(max(0, c.findData(self.cfg["monitor"])))
        c.blockSignals(False)

    def set_outputs(self, outs):
        for c in (self.out, self.indicator.out):
            c.blockSignals(True)
            c.clear()
            c.addItem(i18n.text("По умолчанию в Windows"), "")
            for o in outs:
                c.addItem(i18n.text(o.name + ("  ·  основной" if o.default else "")), o.key)
            idx = c.findData(self.cfg["output"])
            if idx < 0:
                c.addItem(i18n.text("Выбранный выход недоступен"), self.cfg["output"])
                idx = c.count() - 1
            c.setCurrentIndex(idx)
            c.blockSignals(False)

    def light_page(self, l):
        v = self.hero(l, 2)
        label(v, "Освещение", "hero")
        self.detail = label(v, "Подключите устройство для чтения состояния", "sub")
        v.addStretch()
        r = row(v)
        self.lightpower = button(r, "Питание", self.toggle_power, "", "power")
        self.light_gallery = button(r, " Сцены Hue", lambda: self.browse("light"), "", "palette")
        self.undo = button(r, "Вернуть сцену", lambda: self.submit("restore"), "", "restore")
        r.addStretch()
        v.addStretch()
        b = card(l, "Яркость", "light")
        self.brightness = self.slider(b, "Уровень света", None, 1, 100, start=48)
        self.refreshing = False
        self.brightness.valueChanged.connect(self.apply_brightness)
        self.brightness.setToolTip(i18n.text("Нажмите в любой точке шкалы или потяните ползунок"))
        r = row(l, 16)
        solid = card(r, "Один цвет", "palette", 1)
        self.solid_card = solid.parentWidget()
        self.solid = button(solid, "Выбрать цвет", lambda: self.pick(-1))
        solid.addStretch()
        self.applysolid = button(solid, "Применить цвет", lambda: self.apply_color(0))
        gr = card(r, "Градиент   ·   β", "strip", 1)
        self.gradient_card = gr.parentWidget()
        slots = row(gr, 6)
        self.swatches = [button(slots, str(j + 1), lambda i=j: self.pick(i)) for j in range(5)]
        for b in self.swatches:
            b.setMinimumWidth(32)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        gr.addStretch()
        self.applygrad = button(gr, "Применить градиент", lambda: self.apply_color(1))
        self.repaint_colors()
        self.white_box = QFrame()
        l.addWidget(self.white_box)
        white = card(box(self.white_box), "Белый свет", "light")
        self.kelvin = self.slider(white, "Цветовая температура", None, 2000, 6500, " K", start=3000)
        button(white, "Применить температуру", self.set_white)
        r = row(l)
        self.red_caption = label(r, "Палитра LCX004", "sub", True, 1)
        self.original = button(r, "Красно-синий градиент", lambda: self.apply_color(2), "", "strip")

    def apply_brightness(self):
        if not self.refreshing and self.pages.currentIndex() == 2:
            self.edit("brightness", round(self.brightness.value() * 2.54))

    def toggle_power(self):
        if self.state is not None:
            self.edit("power", not self.edits.get("power", self.state["power"]))

    def edit(self, key, value):
        if (
            self.quitting
            or not self.online
            or self.state is None
            or self.next_action
            or (self.current and not self.edits)
        ):
            return
        if self.edits.get(key) == value:
            return
        self.edits[key] = value
        if not self.current:
            self.bus.stop.clear()
            self.send_edit()
            self.note("Применяю настройки света…")
        self.show_light()

    def send_edit(self):
        # One outstanding GATT write. Values changed during readback replace the
        # pending target, with priority for the other control on long drags.
        self.current = next(iter(self.edits))
        self.bus.post(self.current, self.edits[self.current])

    def pick(self, i):
        c = self.cfg["solid"] if i < 0 else self.cfg["palette"][i]
        v = QColorDialog.getColor(
            QColor(c), self, i18n.text("Выберите цвет"), QColorDialog.DontUseNativeDialog
        )
        if v.isValid():
            if i < 0:
                self.set("solid", v.name())
            else:
                self.cfg["palette"][i] = v.name()
            self.save()
            self.repaint_colors()

    def repaint_colors(self):
        for b, c in zip(self.swatches + [self.solid], self.cfg["palette"] + [self.cfg["solid"]]):
            col = QColor(c)
            ink = "#141525" if col.lightness() > 155 or col.green() > 154 else "white"
            b.setStyleSheet(
                f"QPushButton{{padding:10px 3px;background:{c};color:{ink};border:1px solid #55ffffff}} QPushButton:hover{{border:2px solid white}}"
            )
            b.setToolTip(i18n.text(c.upper()))
        self.heros[2].colors = self.cfg["palette"]
        self.heros[2].update()

    def apply_color(self, kind):
        if not self.ask(
            "Изменить сцену?",
            "Свет включится с выбранным цветом. Снимок предыдущей сцены сохранится. Запись и возврат градиента экспериментальны. При ошибке выберите сохранённую сцену в Hue.",
        ):
            return
        data = (
            colors.field(4, colors.pair(self.cfg["solid"]))
            if kind == 0
            else colors.grad(colors.palette(self.cfg["palette"]) if kind == 1 else colors.ORIGINAL)
        )
        self.submit("colour", data)

    def browse(self, group):
        if self.quitting:
            return
        dialog = Gallery(self, group)
        accepted = dialog.exec()
        if self.cfg["favorites"] != dialog.favs:
            self.set("favorites", dialog.favs.copy())
        item = dialog.choice
        bands = dialog.as_bands.isChecked() and item and not item.mired
        level = dialog.with_level.isChecked()
        dialog.deleteLater()
        if not accepted or item is None or self.quitting:
            return
        if group == "light":
            if (self.current and not self.edits) or self.bus.mem.file.exists():
                return
            details = (
                f"Яркость сцены {max(1, round(item.level / 2.54))} %."
                if level and item.level
                else "Яркость сохранится."
            )
            if not self.ask(
                "Применить «" + item.name + "»?",
                "Свет включится. "
                + details
                + " Предыдущий свет можно вернуть кнопкой «Вернуть сцену». Запись градиента экспериментальна. Сохрани исходную сцену в Hue.",
            ):
                return
            self.set("light_preset", item.name)
            self.set("light_scene_level", level)
            self.submit("preset", (item.name, level))
            return
        if group == "music" and self.current in ("music", "screen"):
            return
        if group == "dusk" and (
            self.current == "sun" or self.cfg["sun"] and not self.confirm_evening(3)
        ):
            return
        style = (5 if bands else 4) if group == "music" else 3
        self.set(group + "_preset", item.name)
        self.set(group + "_style", style)
        modes, recalc = self.preset_edits[group]
        modes.blockSignals(True)
        modes.setCurrentIndex(style)
        modes.blockSignals(False)
        recalc()
        self.note(
            f"Для музыки выбрана сцена «{item.name}»"
            if group == "music"
            else f"Для заката выбрана сцена «{item.name}»"
        )

    def scene_editor(self, layout, group):
        music = group == "music"
        options = ["Сохранить текущий свет", "Свой цвет", "Свой градиент • 5 точек"]
        if music:
            options.extend(["Цвет по частотам", "Сцена Hue", "Сцена Hue по частотам"])
        else:
            options.append("Сцена Hue")
        modes = combo(layout, options)
        key = group + "_style"
        modes.setCurrentIndex(self.cfg[key])
        panel = QWidget()
        swatches = row(box(panel), 7)
        layout.addWidget(panel)
        browse = button(layout, "Сцены Hue", lambda: self.browse(group), "", "palette")
        browse.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        info = label(layout, "", "small", True)
        buttons = []

        def recalc():
            index = modes.currentIndex()
            active = index >= (4 if music else 3)
            item = presets.chosen(self.cfg, group)
            if music:
                modes.model().item(5).setEnabled(not bool(item.mired))
            browse.setIcon(swatch(item) if active else icon("palette", "#c7beff", 18))
            browse.setIconSize(QSize(43, 18) if active else QSize(18, 18))
            browse.setText(i18n.text("  " + item.name if active else "  Сцены Hue"))
            browse.setToolTip(i18n.text("Выбрать сцену Hue"))
            if music:
                self.music_gallery.setText(i18n.text(" " + item.name if active else " Сцены Hue"))
                self.music_gallery.setIcon(swatch(item) if active else icon("palette", "#c7beff", 18))
                self.music_gallery.setIconSize(QSize(40, 18) if active else QSize(18, 18))
                self.music_gallery.setToolTip(i18n.text("Выбрать сцену Hue"))
            if active:
                panel.hide()
                if music and index == 5 and not item.mired:
                    info.setText(i18n.text("Цвет сцены меняется по низким, средним и высоким частотам."))
                elif music:
                    info.setText(i18n.text("Пульсирует яркость выбранной сцены."))
                else:
                    info.setText(i18n.text("Сцена применяется при включении на закате."))
                return
            palette = (
                group + "_palette" if index == 2 else ("band_colors" if index == 3 else group + "_color")
            )
            values = self.cfg[palette]
            if isinstance(values, str):
                values = [values]
            for i, b in enumerate(buttons):
                b.setVisible(i < len(values))
                if i >= len(values):
                    continue
                v = values[i]
                col = QColor(v)
                ink = (
                    "#0e1020"
                    if col.red() * 0.299 + col.green() * 0.587 + col.blue() * 0.114 > 150
                    else "#fff"
                )
                b.setStyleSheet(
                    f"QPushButton{{background:{v};color:{ink};padding:10px 4px;border:1px solid #55ffffff}} QPushButton:hover{{border:2px solid white}}"
                )
                b.setToolTip(i18n.text(v.upper()))
                b.setText(
                    (
                        i18n.text(
                            ["Низкие", "Средние", "Высокие"][i]
                            if index == 3
                            else str(i + 1)
                            if index == 2
                            else "Выбрать цвет   " + v.upper()
                        )
                    )
                )
            panel.setVisible(index != 0)
            info.setText(
                i18n.text(
                    [
                        "Яркость меняется без смены палитры."
                        if music
                        else "Сохранится цвет или градиент, который выбран на ленте.",
                        "Нажми на образец, чтобы назначить цвет.",
                        "Выбери оттенок каждой точки. Запись градиента экспериментальна.",
                        "При смене ведущего диапазона лента принимает назначенный ему цвет.",
                    ][index]
                )
            )

        def pick(i):
            index = modes.currentIndex()
            color_key = (
                group + "_palette" if index == 2 else ("band_colors" if index == 3 else group + "_color")
            )
            old = self.cfg[color_key]
            shade = QColorDialog.getColor(
                QColor(old[i] if isinstance(old, list) else old),
                self,
                i18n.text("Цвет света"),
                QColorDialog.DontUseNativeDialog,
            )
            if shade.isValid():
                if shade.name() == "#000000":
                    self.note(
                        "Чёрный цвет соответствует выключенной ленте. Выбери другой оттенок.", True
                    )
                    return
                if isinstance(old, list):
                    new = old.copy()
                    new[i] = shade.name()
                else:
                    new = shade.name()
                self.set(color_key, new)
                recalc()

        for i in range(5):
            b = button(swatches, str(i + 1), lambda i=i: pick(i))
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            buttons.append(b)

        def select(n):
            if not music and n and self.cfg["sun"] and not self.confirm_evening(n):
                modes.blockSignals(True)
                modes.setCurrentIndex(self.cfg[key])
                modes.blockSignals(False)
                return
            self.set(key, n)
            recalc()

        self.preset_edits[group] = (modes, recalc)
        modes.currentIndexChanged.connect(select)
        recalc()
        if music:
            self.guard.extend([modes, panel, browse])
            self.music_choice = modes
        else:
            self.dusk_choice = modes

    def confirm_evening(self, style):
        if not style:
            return True
        return self.ask(
            "Применять сцену на закате?",
            "Автоматика будет менять цвет ленты. Запись градиента и его возврат экспериментальны. Сохраните исходную сцену в Hue.",
        )

    def sun_page(self, l):
        from location import Location
        from sunlight import Source

        self.geo = Location(self)
        self.geo.ready.connect(self.got_position)
        self.geo.problem.connect(self.geo_error)
        self.geo_attempt = ""
        self.sun_count = None
        v = self.hero(l, 3)
        self.sunwhen = label(v, "", "hero")
        self.nextsun = label(v, "", "sub")
        self.nextaction = label(v, "", "sub")
        v.addStretch()
        place = card(l, "Местоположение", "pin")
        r = row(place)
        self.city = combo(r, ["Выберите город", "Свои координаты"] + sorted(solar.CITIES))
        self.city.setCurrentText(i18n.text(self.cfg["city"] or "Выберите город"))
        self.find_place = button(r, "Найти место", self.pick_place, "", "pin")
        self.geo_button = button(r, "Через Windows", lambda: self.find_position(True), "", "pin")
        self.geo_button.setToolTip(i18n.text("Определить в Windows и обновлять раз в день"))
        self.coordline = QWidget()
        coords = box(self.coordline, 0, 10, True)
        place.addWidget(self.coordline)
        self.coords = []
        for key, name, span in [("lat", "Широта", 90), ("lon", "Долгота", 180)]:
            label(coords, name, "small")
            spin = QDoubleSpinBox()
            spin.setDecimals(4)
            spin.setRange(-span, span)
            spin.setValue(self.cfg[key])
            spin.setMinimumWidth(115)
            spin.setButtonSymbols(QDoubleSpinBox.NoButtons)
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda n, k=key: self.coordinates(k, n))
            coords.addWidget(spin, 1)
            self.coords.append(spin)
        self.coordline.setVisible(self.city.currentIndex() == 1)
        self.auto_location = toggle(
            place,
            "Обновлять координаты через Windows ежедневно",
            self.cfg["locate"],
            self.toggle_location,
        )
        self.locinfo = label(place, self.place_info(), "small", True)
        self.city.currentIndexChanged.connect(self.location)
        self.source = Source(self, l)
        line = row(l, 16)
        evening = card(line, "Закат", "sun", 1)
        self.evening_at = label(evening, "", "solarTime")
        self.evening_info = label(evening, "", "small", True)
        self.sun_switch = toggle(
            evening, "Включать свет", self.cfg["sun"], lambda v: self.sun_update("sun", v)
        )
        self.shift = self.slider(evening, "Сдвиг", "offset", -120, 120, " мин")
        self.shift.valueChanged.connect(lambda n: self.sun_update("offset", n))
        self.evening_action = label(evening, "", "num", True)
        evening.addStretch()
        morning = card(line, "Восход", "power", 1)
        self.morning_at = label(morning, "", "solarTime")
        self.morning_info = label(morning, "", "small", True)
        self.morning = toggle(
            morning, "Выключать свет", self.cfg["dawn"], lambda v: self.sun_update("dawn", v)
        )
        self.rise_shift = self.slider(morning, "Сдвиг", "dawn_offset", -120, 120, " мин")
        self.rise_shift.valueChanged.connect(lambda n: self.sun_update("dawn_offset", n))
        self.morning_action = label(morning, "", "num", True)
        morning.addStretch()
        for widget in (self.sun_switch, self.morning):
            widget.setEnabled(bool(self.cfg["city"]))
        label(
            l,
            "Сверху указано время в выбранном городе. Время под сдвигом и расписание ленты — по часам Windows.",
            "small",
            True,
        )
        lower = card(l, "Вечерний свет", "palette")
        self.dusk_card = lower.parentWidget()
        self.change_level = toggle(
            lower,
            "Задать яркость на закате",
            self.cfg["adjust_dusk"],
            lambda v: self.set("adjust_dusk", v),
        )
        self.dusk_level = self.slider(lower, "Целевая яркость", "dusk_level", 1, 100)
        self.dusk_level.setEnabled(self.cfg["adjust_dusk"])
        self.change_level.toggled.connect(self.dusk_level.setEnabled)
        r = row(lower)
        label(r, "Плавное включение", "sub")
        self.fade = combo(r, ["Сразу"] + [f"{n} минут" for n in range(5, 31, 5)])
        self.fade.setCurrentIndex(self.cfg["fade"] // 5)
        self.fade.currentIndexChanged.connect(lambda v: self.set("fade", v * 5))
        self.scene_editor(lower, "dusk")
        label(
            l,
            "Оставь программу в трее. После сна она выполнит действие в пределах 90 минут. Закат пропускается во время синхронизации, а запланированное выключение на восходе остановит её.",
            "small",
            True,
        )

    def place_info(self):
        prefix = self.cfg["place_label"] if self.cfg["city"] == "Свои координаты" else ""
        if self.cfg["locate"]:
            prefix = "Координаты Windows"
        zone = datetime.now().astimezone().strftime("%z")
        suffix = f"Время Windows  ·  UTC{zone[:3]}:{zone[3:]}"
        return (
            prefix + "  ·  " + suffix
            if prefix
            else suffix + "  ·  «Найти место» — поиск по названию или расстоянию."
        )

    def pick_place(self):
        from sunlight import Places

        dialog = Places(self)
        ok = dialog.exec()
        choice = dialog.choice
        dialog.job.close()
        dialog.deleteLater()
        if ok and choice and not self.quitting:
            self.use_place(*choice)

    def use_place(self, name, lat, lon, zone=""):
        self.geo.close()
        self.geo_button.setEnabled(True)
        self.geo_mark(False)
        self.city.blockSignals(True)
        self.city.setCurrentIndex(1)
        self.city.blockSignals(False)
        self.coordline.show()
        for k, spin, n in zip(("lat", "lon"), self.coords, (lat, lon)):
            spin.blockSignals(True)
            spin.setValue(n)
            spin.blockSignals(False)
            self.cfg[k] = float(n)
        self.cfg["place_label"] = name
        self.cfg["place_zone"] = zone
        self.sun_switch.setEnabled(self.current != "sun")
        self.morning.setEnabled(True)
        self.sun_update("city", "Свои координаты")
        self.locinfo.setText(i18n.text(self.place_info()))

    def toggle_location(self, on):
        if on:
            self.find_position(True)
        else:
            self.geo.close()
            self.set("locate", False)
            self.geo_button.setEnabled(True)
            self.locinfo.setText(i18n.text("Автообновление выключено. Оставлены последние координаты."))

    def geo_mark(self, active):
        self.auto_location.blockSignals(True)
        self.auto_location.setChecked(active)
        self.auto_location.blockSignals(False)
        self.set("locate", active)

    def find_position(self, interactive):
        if self.geo.op is not None:
            return
        if interactive and not self.ask(
            "Запросить местоположение у Windows?",
            "Координаты сохранятся на этом ПК для расчёта солнца и будут обновляться раз в день. Автообновление можно отключить. Служба Windows может использовать интернет.",
        ):
            self.geo_mark(self.cfg["locate"])
            return
        self.geo_attempt = datetime.now().date().isoformat()
        self.geo_button.setEnabled(False)
        self.locinfo.setText(i18n.text("Ожидаю координаты от Windows…"))
        self.geo.begin(interactive)

    def geo_error(self, msg):
        self.geo_button.setEnabled(True)
        self.locinfo.setText(i18n.text(msg))
        self.geo_mark(self.cfg["locate"])

    def got_position(self, lat, lon, accuracy):
        self.geo_button.setEnabled(True)
        self.city.blockSignals(True)
        self.city.setCurrentIndex(1)
        self.city.blockSignals(False)
        self.coordline.show()
        for k, w, v in zip(("lat", "lon"), self.coords, (lat, lon)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
            self.cfg[k] = v
        if not self.cfg["locate"]:
            self.cfg["enabled_at"] = self.cfg["dawn_enabled"] = time.time()
        self.cfg["city"] = "Свои координаты"
        self.cfg["place_label"] = ""
        self.cfg["place_zone"] = ""
        self.cfg["fix_date"] = self.geo_attempt
        self.source.location_changed()
        self.geo_mark(True)
        self.locinfo.setText(
            i18n.text(f"Координаты Windows  ·  точность около {accuracy} м  ·  время местное")
        )
        self.sun_switch.setEnabled(True)
        self.morning.setEnabled(True)
        self.sun_preview()

    def coordinates(self, k, v):
        self.geo.close()
        self.geo_button.setEnabled(True)
        self.geo_mark(False)
        self.cfg["place_label"] = ""
        self.cfg["place_zone"] = ""
        self.locinfo.setText(i18n.text("Свои координаты  ·  время по часовому поясу Windows"))
        self.sun_update(k, float(v))

    def location(self, i):
        self.geo.close()
        self.geo_button.setEnabled(True)
        self.geo_mark(False)
        self.cfg["place_label"] = ""
        self.cfg["place_zone"] = ""
        self.locinfo.setText(i18n.text(self.place_info()))
        name = i18n.original(self.city.currentText()) if i else ""
        self.coordline.setVisible(i == 1)
        if name in solar.CITIES:
            for k, spin, n in zip(("lat", "lon"), self.coords, solar.CITIES[name]):
                spin.blockSignals(True)
                spin.setValue(n)
                spin.blockSignals(False)
                self.cfg[k] = float(n)
        self.sun_switch.setEnabled(bool(name))
        self.morning.setEnabled(bool(name))
        if not name:
            self.sun_switch.setChecked(False)
            self.morning.setChecked(False)
        self.sun_update("city", name)

    def sun_update(self, k, value):
        if k in ("sun", "dawn") and value and not self.cfg["address"]:
            control = self.sun_switch if k == "sun" else self.morning
            control.setChecked(False)
            self.note("Сначала выберите устройство в настройках.", True)
            return
        if k == "sun" and value and not self.confirm_evening(self.cfg["dusk_style"]):
            self.sun_switch.setChecked(False)
            return
        self.cfg[k] = value
        if k in ("city", "lat", "lon"):
            self.source.location_changed()
        if k not in ("dawn", "dawn_offset"):
            self.set("enabled_at", time.time())
        if k not in ("sun", "offset"):
            self.set("dawn_enabled", time.time())
        self.retry_at = 0
        self.sun_preview()

    def sun_preview(self):
        now = datetime.now(UTC)
        c = self.source.calendar(now)
        zone = c["_zone"]
        self.source.status()
        self.sun_count = None
        cards = (
            ("sun", self.evening_at, self.evening_info, self.evening_action),
            ("dawn", self.morning_at, self.morning_info, self.morning_action),
        )
        if not c["city"] or self.source.waiting(c, now):
            message = "Получаю время…" if c["city"] else "Выберите город или координаты"
            self.sunwhen.setText(i18n.text("Восход и закат"))
            self.nextsun.setText(i18n.text(message))
            self.nextaction.setText(
                i18n.text("Обновляю расписание…" if c["sun"] or c["dawn"] else "Расписание выключено")
            )
            for _, value, info, action in cards:
                value.setText(i18n.text("—"))
                info.setText(i18n.text(message))
                action.setText(i18n.text(""))
            return
        local_day = now.astimezone(zone).date()
        today = local_day.isoformat()
        online = c.get("_online", {})
        provider = self.source.display_name()
        values = {}
        # The large times are today's astronomical events, independent of
        # automation, offsets or whether the corresponding action already ran.
        for kind, value, info, action in cards:
            items = list(solar.schedule(c, now, kind=kind))
            event = next((x for d, x, _ in items if d == today), None)
            if kind == "sun":
                self.sun_count = next((x for d, x, _ in items if x > now), None)
            values[kind] = event.astimezone(zone).strftime("%H:%M") if event else "—"
            value.setText(i18n.text(values[kind]))
            origin = provider if today in online else "Расчёт на ПК"
            caption = f"Сегодня, {local_day:%d.%m}  ·  {origin}"
            if not event:
                caption = "Сегодня события нет"
            elif event.astimezone(zone).utcoffset() != event.astimezone().utcoffset():
                caption += event.astimezone().strftime("\nПо Windows  ·  %d.%m  %H:%M")
            info.setText(i18n.text(caption))
            record = c["lastday" if kind == "sun" else "lastdawn"]
            upcoming = next(((d, at) for d, _, at in items if at > now and d > record), None)
            if not upcoming:
                action.setText(i18n.text("Нет ближайшего события"))
                continue
            day, at = upcoming
            label = "Включение" if kind == "sun" else "Выключение"
            if not c[kind]:
                label = "Со сдвигом" if c["offset" if kind == "sun" else "dawn_offset"] else "Ближайшее"
            target = f"{label}  ·  {at.astimezone():%d.%m  %H:%M}"
            if c["sun_source"] != "local" and day not in online:
                target += "  ·  расчёт на ПК"
            action.setText(i18n.text(target))
        self.sunwhen.setText(i18n.text(f"Восход {values['dawn']}    Закат {values['sun']}"))
        self.show_count()
        event = min((e for e in solar.events(c, now) if e[0] > now), default=None)
        if event:
            text = "Включение" if event[1] == "sun" else "Выключение"
            self.nextaction.setText(
                i18n.text(text + "  ·  " + event[0].astimezone().strftime("%d.%m   %H:%M"))
            )
        else:
            self.nextaction.setText(
                i18n.text("Нет ближайших действий" if c["sun"] or c["dawn"] else "Расписание выключено")
            )

    def show_count(self):
        self.nextsun.setText(
            i18n.text(
                "До заката  ·  " + solar.countdown(self.sun_count, datetime.now(UTC))
                if self.sun_count
                else "В ближайшие дни заката нет"
            )
        )

    def check_sun(self):
        if self.quitting:
            return
        today = datetime.now().date().isoformat()
        if (
            self.cfg["locate"]
            and today not in (self.cfg["fix_date"], self.geo_attempt)
            and self.current != "sun"
        ):
            self.find_position(False)
        if self.geo.op is None:
            self.source.refresh()
        if self.pages.currentIndex() == 3 and self.isVisible() and not self.isMinimized():
            self.sun_preview()
        now = datetime.now(UTC)
        calendar = self.source.calendar(now)
        if self.geo.op is not None or self.source.waiting(calendar, now):
            return
        item = solar.pending_event(calendar, now)
        if not item:
            return
        at, key, day = item
        if self.current in ("music", "screen", "sun"):
            if key == "dawn":
                if not self.bus.stop.is_set():
                    self.cancel()
            elif self.current in ("music", "screen") and self.active_at:
                self.cfg["lastday"] = day
                self.save()
                logging.info("Закат пропущен во время синхронизации")
            return
        if self.current or self.bus.mem.file.exists() or time.monotonic() < self.retry_at:
            return
        if self.choosing or getattr(self, "prompt_open", False) or not self.cfg["address"]:
            return
        self.scheduled = day
        self.submit(key, dict(self.cfg))

    def change_language(self):
        if self.current or self.quitting or self.next_action or self.edits:
            return
        if self.ask("Сменить язык?", "Окно откроется заново. Соединение Bluetooth будет закрыто."):
            self.set("language", "ru" if i18n.english else "en")
            self.reload_ui = True
            self.quit()

    def set_white(self):
        value = round(1e6 / self.kelvin.value())
        self.submit("colour", bytes([3, 2]) + value.to_bytes(2, "little"))

    def choose_device(self):
        if self.choosing or self.current or self.online or self.quitting:
            return
        self.choosing = True
        dialog = Picker(self)
        try:
            if dialog.exec() and not self.quitting and not self.current:
                address, name = dialog.choice
                self.select_target(address, name)
            else:
                return
        finally:
            dialog.deleteLater()
            self.choosing = False
        self.submit("connect")

    def select_target(self, address, name):
        if self.current or self.online or self.edits or self.next_action or self.quitting:
            raise RuntimeError("Сначала отключите устройство")
        if address != self.cfg["address"]:
            self.sun_switch.setChecked(False)
            self.morning.setChecked(False)
            self.cfg.update(sun=False, dawn=False)
            self.retry_at = 0
        self.bus.bind(address)
        self.state = None
        self.cfg.update(address=address, device_name=name)
        self.save()
        self.refresh()

    def forget(self):
        self.select_target("", "")
        self.note("Устройство больше не выбрано")

    def preferences(self, l):
        langs = card(l, "Language / Русский", "gear")
        langrow = row(langs)
        self.language = button(langrow, "Русский" if i18n.english else "English", self.change_language)
        langrow.addStretch()
        a = card(l, "Windows", "gear")
        try:
            auto = system.autorun()
        except Exception:
            auto = False
        self.auto = toggle(a, "Запускать при входе в Windows", auto, self.switch_auto)
        label(a, "При автозапуске окно скрыто в трее. Оставьте EXE по текущему пути.", "small", True)
        rule(a)
        toggle(a, "Сворачивать в трей при закрытии", self.cfg["tray"], lambda v: self.set("tray", v))
        label(
            a,
            "При выходе с подключённым устройством можно выключить свет или оставить как есть.",
            "small",
            True,
        )
        b = card(l, "Bluetooth", "bt")
        self.device_label = label(b, "", "heading", True)
        self.profile_label = label(b, "", "sub", True)
        controls = row(b)
        self.choosebtn = button(controls, "Выбрать устройство", self.choose_device, "", "bt")
        self.forgetbtn = button(controls, "Забыть выбор", self.forget)
        controls.addStretch()
        label(
            b,
            "Сопряжение выполняется в Windows. Чтобы сменить устройство, сначала нажмите «Подключено».",
            "small",
            True,
        )
        self.checkbtn = button(b, "Подключить и проверить", lambda: self.submit("connect"))
        c = card(l, "Hue Sync BLE   ·   1.6.0", "strip")
        label(
            c,
            "Независимое приложение для Windows x64. Звук и кадры обрабатываются локально и не записываются. Изменения яркости могут вызвать дискомфорт при светочувствительности.",
            "small",
            True,
        )
        r = row(c)
        button(r, "Открыть hue.log", lambda: self.open_file("hue.log"))
        button(r, "Папка журнала", lambda: self.open_file("folder"))
        button(r, "Инструкция", lambda: self.open_file("README.txt"))
        r.addStretch()

    def open_file(self, kind):
        root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        try:
            if kind == "folder":
                subprocess.Popen([str(root / "explorer.exe"), str(system.ROOT)])
                return
            path = (
                system.ROOT / "hue.log" if kind == "hue.log" else Path(__file__).with_name("README.txt")
            )
            if not path.is_file():
                self.note("Файл ещё не создан. " + str(path), True)
                return
            subprocess.Popen([str(root / "System32" / "notepad.exe"), str(path)])
        except OSError:
            self.note("Не удалось открыть файл. Папка журнала — " + str(system.ROOT), True)

    def switch_auto(self, v):
        try:
            system.autorun(v)
        except Exception as exc:
            self.auto.blockSignals(True)
            self.auto.setChecked(not v)
            self.auto.blockSignals(False)
            self.note("Автозапуск не изменён. " + str(exc), True)
        else:
            self.note("Автозапуск включён" if v else "Автозапуск отключён")

    def ask(self, title, msg):
        q = QMessageBox(self)
        q.setWindowTitle(i18n.text(system.NAME))
        q.setTextFormat(Qt.PlainText)
        q.setText(i18n.text(title))
        q.setInformativeText(i18n.text(msg))
        ok = q.addButton(i18n.text("Продолжить"), QMessageBox.AcceptRole)
        back = q.addButton(i18n.text("Отмена"), QMessageBox.RejectRole)
        q.setDefaultButton(back)
        q.exec()
        return q.clickedButton() == ok

    def start(self, i):
        target = ("music", "screen")[i]
        if self.current == target:
            return self.cancel()
        switching = self.current in ("music", "screen")
        if self.next_action or (self.current and not self.edits and not switching):
            return
        if not self.cfg["address"]:
            self.choose_device()
            return
        if not self.cfg["warned"]:
            if not self.ask(
                "Начать синхронизацию?",
                "Свет будет пульсировать. При светочувствительности не включайте этот режим. Чтобы остановить и вернуть свет, нажмите Esc или кнопку остановки.",
            ):
                return
            self.set("warned", True)
        if (
            i
            and self.cfg["style"]
            and not self.ask(
                "Разрешить смену цвета?",
                "Будет изменяться сцена. Возврат градиента через Bluetooth экспериментален. Держите сцену под рукой в Hue. Для сохранения палитры есть режим «Только яркость».",
            )
        ):
            return
        if (
            not i
            and (self.cfg["music_style"] or self.cfg["music_view"])
            and not self.ask(
                "Разрешить смену цвета?",
                "После остановки программа попробует вернуть исходный свет. Запись градиента и его возврат ещё проверяются. Сохраните сцену в Hue.",
            )
        ):
            return
        # A modal colour prompt processes Qt events. Do not start a second
        # session if the first one stopped or failed while it was open.
        if self.quitting or (switching and (not self.active_at or self.bus.stop.is_set())):
            return
        if i:
            self.bus.frames.clear()
            self.capture_name = self.monitor.currentData()
        if switching:
            self.next_action = (target, None)
            self.bus.stop.set()
            self.note("Возвращаю свет перед сменой режима…")
            self.refresh()
        else:
            self.submit(target)

    def submit(self, key, arg=None):
        if self.choosing:
            return
        if not self.cfg["address"] and key not in ("disconnect", "sun", "dawn"):
            self.choose_device()
            return
        if self.edits and not self.next_action and not self.quitting:
            self.next_action = (key, arg)
            self.note("Завершаю настройку света…")
            self.refresh()
            return
        if self.current or self.quitting:
            return
        self.bus.stop.clear()
        self.current = key
        self.active_at = 0
        self.note("Выполняю команду…")
        self.refresh()
        self.bus.post(key, arg)

    def cancel(self):
        if self.next_action and self.next_action[0] in ("music", "screen"):
            self.next_action = None
            self.note("Смена режима отменена")
            self.refresh()
        if self.current == "sun":
            self.bus.stop.set()
            self.note("Останавливаю плавное включение…")
            self.refresh()
        if self.current in ("music", "screen"):
            self.bus.stop.set()
            self.note("Остановка и возврат света…")
            self.refresh()

    def link(self):
        self.bt.setChecked(self.online)
        self.submit("disconnect" if self.online else "connect")

    def connection(self, v):
        if v == self.online:
            return
        if self.online and not v and not self.current:
            self.note("Связь прервана. Можно подключиться повторно.", True)
        self.online = v
        self.refresh()

    def update_state(self, state):
        self.state = state
        if not self.edits:
            self.show_light()

    def show_light(self):
        enabled = self.online and self.state is not None
        on = enabled and self.edits.get("power", self.state["power"])
        self.power.setIcon(icon("power", "#72efc7" if on else "#a8adc2"))
        self.lightpower.setText(i18n.text(" Выключить" if on else " Включить"))
        if enabled:
            level = self.edits.get("brightness", self.state["level"])
            self.refreshing = True
            try:
                self.brightness.setValue(max(1, round(level / 2.54)))
            finally:
                self.refreshing = False
            kind = (
                {7: "Градиент", 4: "Цвет", 3: "Белый свет"}[bytes.fromhex(self.state["color"])[0]]
                if self.state["color"]
                else "Свет"
            )
            self.detail.setText(
                i18n.text(
                    ("Включена" if on else "Выключена")
                    + "  ·  "
                    + kind
                    + "  ·  "
                    + str(self.brightness.value())
                    + " %"
                    + ("  ·  применяю…" if self.edits else "")
                )
            )
        else:
            self.detail.setText(i18n.text("Подключите устройство для чтения состояния"))

    def refresh(self):
        busy = bool(self.next_action or (self.current and not self.edits))
        sync = self.current in ("music", "screen")
        switching = bool(self.next_action and self.next_action[0] in ("music", "screen"))
        pending = self.bus.mem.file.exists() and not busy
        self.rescue.setVisible(pending)
        self.bt.setChecked(self.online)
        self.bt.setEnabled(not busy)
        self.bt.setText(i18n.text("  Подключено" if self.online else "  Подключить свет"))
        self.bt.setToolTip(
            i18n.text("Отключить Bluetooth-соединение" if self.online else "Подключить устройство")
        )
        self.bt.setIcon(icon("bt", "#81e3c7" if self.online else "#b5aeff", 18))
        enabled = self.online and self.state is not None
        self.show_light()
        for b in [self.lightpower, self.power, self.brightness]:
            b.setEnabled(bool(enabled) and not busy and not pending)
        self.undo.setEnabled(not busy and (self.bus.mem.manual.exists() or pending))
        self.checkbtn.setEnabled(not busy)
        for b in (self.applysolid, self.applygrad, self.original, self.light_gallery):
            b.setEnabled(not busy and not pending)
        for w in self.guard:
            w.setEnabled(not sync and not switching)
        locked = self.current == "music" or switching or bool(self.next_action)
        for tab in self.music_views.buttons():
            tab.setEnabled(not locked)
            tab.setToolTip(i18n.text("Сначала остановите синхронизацию" if locked else ""))
        for j, b in ((0, self.running[0]), (1, self.running[1]), (0, self.indicator.run_btn)):
            act = self.current == ("music", "screen")[j]
            role = "stop" if act else "action"
            title = ("  Перейти к музыке", "  Перейти к экрану")[j] if sync else "  Начать синхронизацию"
            if b is self.indicator.run_btn:
                title = "  Перейти к индикатору" if sync else "  Запустить индикатор"
            b.setText(i18n.text("  Остановить" if act else title))
            if b.objectName() != role:
                b.setIcon(icon("stop" if act else "play", "#fff", 18))
                b.setObjectName(role)
                b.style().unpolish(b)
                b.style().polish(b)
            b.setEnabled(
                (not busy and not pending)
                or (sync and (act or bool(self.active_at)) and not self.bus.stop.is_set())
            )
        self.show_profile(busy, pending)
        fading = self.current == "sun"
        cancel_label = "Отменить смену режима"
        self.tray_stop.setText(
            i18n.text(
                cancel_label
                if switching
                else "Остановить переход"
                if fading
                else "Остановить и вернуть свет"
            )
        )
        self.tray_stop.setEnabled(switching or (sync or fading) and not self.bus.stop.is_set())
        self.stopbutton.setText(
            i18n.text(cancel_label if switching else "Остановить переход" if fading else "Остановить")
        )
        self.dusk_card.setEnabled(not fading)
        self.sun_switch.setEnabled(bool(self.cfg["city"]) and not fading)
        self.shift.setEnabled(not fading)
        self.stopbutton.setEnabled(switching or not self.bus.stop.is_set())
        self.footer_stop()
        self.feedback.setVisible(not sync)
        self.live_dot.setStyleSheet("color:" + ("#54dcb9" if self.online else "#767d95"))

    def show_profile(self, busy, pending):
        io = self.bus.io
        name = self.cfg["device_name"] or "Philips Hue"
        for widget in self.names_on_screen:
            widget.setText(name[:32])
        self.feedback.setText(i18n.text((io.model + "  ·  BLE") if io.model else "Bluetooth LE"))
        self.device_label.setText(
            i18n.text(
                name + "   ·   " + self.cfg["address"]
                if self.cfg["address"]
                else "Устройство не выбрано"
            )
        )
        can_change = not (self.online or self.current or busy or self.edits)
        self.choosebtn.setEnabled(can_change)
        self.forgetbtn.setEnabled(can_change and bool(self.cfg["address"]))
        self.choosebtn.setToolTip(i18n.text("Сначала отключите устройство" if self.online else ""))
        self.langbtn.setEnabled(not self.current and not busy)
        self.language.setEnabled(self.langbtn.isEnabled())
        caps = io.caps
        self.white_box.setVisible(bool(caps and "temp" in caps))
        self.white_box.setEnabled(not busy and not pending)
        gradient = caps is None or "gradient" in caps
        xy = caps is None or "xy" in caps
        self.solid_card.setVisible(xy)
        self.gradient_card.setVisible(gradient)
        self.red_caption.setVisible(gradient)
        self.original.setVisible(gradient)
        for selector in (self.screen_mode, self.music_choice, self.dusk_choice):
            for i in range(1, selector.count()):
                allowed = gradient if i == 2 else xy
                selector.model().item(i).setEnabled(allowed)
            if not selector.model().item(selector.currentIndex()).isEnabled() and not busy:
                selector.setCurrentIndex(0)
        self.morning.setEnabled(bool(self.cfg["city"]) and self.current != "sun")
        if caps is None:
            self.profile_label.setText(
                i18n.text("После подключения здесь появятся возможности устройства.")
            )
            return
        features = ["Питание", "Яркость", "Цвет", "Белый свет", "Градиент"]
        names = [
            n for k, n in zip(("power", "brightness", "xy", "temp", "gradient"), features) if k in caps
        ]
        self.profile_label.setText(
            i18n.text(io.model + "   ·   " + "   ·   ".join(names))
            + (i18n.text("   ·   Один оттенок из сцены") if xy and not gradient else "")
        )
        if not gradient:
            self.applygrad.setEnabled(False)
            self.music_views.button(1).setEnabled(False)
            self.music_views.button(1).setToolTip(
                i18n.text("Индикатор доступен только на совместимой градиентной ленте.")
            )
            self.indicator.run_btn.setEnabled(False)
            if self.cfg["music_view"] and not busy:
                self.music_views.button(0).click()
        if not xy:
            for b in (self.applysolid, self.light_gallery, self.music_gallery):
                b.setEnabled(False)
        if "brightness" not in caps:
            for b in [self.brightness, *self.running]:
                b.setEnabled(False)

    def note(self, text, error=False):
        self.status.setStyleSheet("color:" + ("#ffb29e" if error else "#aeb3cb"))
        self.status.setText(i18n.text(text)[:195])
        self.status.setToolTip(i18n.text(text))
        if (self.isHidden() or self.isMinimized()) and error:
            self.tray.showMessage(system.NAME, i18n.text(text[:180]))

    def phase(self, text):
        if text in ("Музыка активна", "Экран активен"):
            self.active_at = time.monotonic()
            self.timer.setInterval(60 if self.current == "music" and self.cfg["music_view"] else 100)
            self.refresh()
            if self.current == "screen":
                self.showMinimized()
        self.note(text)

    def finish(self, key, success, msg):
        self.current = ""
        self.active_at = 0
        if self.edits:
            after = self.next_action
            if success and self.online:
                desired = self.edits.pop(key)
                if self.state["level" if key == "brightness" else "power"] != desired:
                    self.edits[key] = desired
                if "power" in self.edits and self.edits["power"] == self.state["power"]:
                    self.edits.pop("power")
                if self.edits:
                    self.send_edit()
                    return
                self.next_action = None
                if self.quitting:
                    self.bus.post("quit")
                    return
                if after:
                    self.submit(*after)
                    return
                self.show_light()
                self.note(msg)
                return
            self.edits.clear()
            self.next_action = None
            if self.quitting:
                self.bus.post("quit")
                return
        if key in ("sun", "dawn"):
            if success:
                self.cfg["lastday" if key == "sun" else "lastdawn"] = self.scheduled
                self.retry_at = 0
                self.save()
                if not self.isVisible():
                    self.tray.showMessage(system.NAME, i18n.text(msg))
            else:
                self.retry_at = time.monotonic() + 180
        logging.info("%s %s %s", key, success, msg)
        if key in ("music", "screen"):
            self.timer.setInterval(250)
            self.indicator.standby()
            self.band_readout.setText(i18n.text("Низкие    ·    Средние    ·    Высокие"))
            self.metrics[0].setText(i18n.text("Системный звук  ·  WASAPI"))
            self.metrics[1].setText(i18n.text("Захват монитора  ·  Windows"))
            if key == "screen" and self.isMinimized() and not self.quitting:
                self.show_gui()
            after, self.next_action = self.next_action, None
            if after and success and not self.quitting and not self.bus.mem.file.exists():
                now = datetime.now(UTC)
                due = solar.pending_event(self.source.calendar(now), now)
                if not due or due[1] != "dawn":
                    self.submit(*after)
                    return
        self.note(msg, not success)
        self.refresh()
        if not self.quitting and "--self-check" not in sys.argv:
            QTimer.singleShot(100, self.check_sun)

    def tick(self):
        if (
            self.pages.currentIndex() == 3
            and self.cfg["city"]
            and self.isVisible()
            and not self.isMinimized()
            and getattr(self, "count_second", None) != int(time.time())
        ):
            self.count_second = int(time.time())
            self.show_count()
        if self.wake() and not self.quitting:
            self.show_gui()
        if not self.active_at or self.bus.stop.is_set():
            return
        elapsed = int(time.monotonic() - self.active_at)
        level, bpm, peak, count = self.bus.stats
        info = f"{elapsed // 60:02d}:{elapsed % 60:02d}   ·   {round(level / 2.54)} %"
        if self.current == "music":
            if self.pages.currentIndex() == 0 and self.isVisible() and not self.isMinimized():
                if self.cfg["music_view"]:
                    frame = self.bus.zone_frame
                    if frame is not None:
                        self.indicator.show_live(frame, elapsed, count, self.bus.zone_rhythm)
                    return
                cap = self.bus.capture
                if cap is not None:
                    self.band_readout.setText(
                        i18n.text(
                            "   ".join(
                                f"{n} {round(k * 100)}" for n, k in zip(("НЧ", "СЧ", "ВЧ"), cap.bands)
                            )
                        )
                    )
                a = self.heros[0]
                a.phase += 0.09
                a.strength = colors.clip((peak + 53) / 47, 0, 1)
                a.update()
                self.metrics[0].setText(
                    i18n.text(info + "   ·   " + (str(bpm) + " BPM" if bpm else "Прямой отклик"))
                )
        if self.current == "screen":
            self.metrics[1].setText(i18n.text(info + f"   ·   {count} команд"))
            if not hasattr(self, "grab_at") or time.monotonic() - self.grab_at >= 0.14:
                self.grab_at = time.monotonic()
                s = next((s for s in self.app.screens() if s.name() == self.capture_name), None)
                px = None
                if s:
                    pm = s.grabWindow(0)
                    if not pm.isNull():
                        im = (
                            pm.toImage()
                            .scaled(100, 48, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                            .convertToFormat(QImage.Format_RGB888)
                        )
                        px = np.frombuffer(im.constBits(), np.uint8).reshape(48, 100, 3).copy()
                self.bus.frames.append((self.grab_at, px))

    def show_gui(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def tray_click(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_gui()

    def end_app(self):
        self.save()
        if self.bus.exit_error:
            QMessageBox.warning(
                None, system.NAME, i18n.text("Не удалось подтвердить выключение. Проверьте свет в Hue.")
            )
        self.done = True
        self.tray.hide()
        self.app.exit(73 if getattr(self, "reload_ui", False) else 0)

    def closeEvent(self, event):
        if getattr(self, "done", False):
            event.accept()
            return
        event.ignore()
        if self.quitting:
            return
        if self.cfg["tray"] and QSystemTrayIcon.isSystemTrayAvailable():
            self.hide()
            self.tray.showMessage(system.NAME, i18n.text("Программа продолжает работать в трее."))
        else:
            self.request_exit()

    def exit_choice(self):
        q = QMessageBox()
        q.setWindowTitle(system.NAME)
        q.setWindowIcon(self.windowIcon())
        q.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        q.setText(i18n.text("Что сделать со светом при выходе?"))
        q.setTextFormat(Qt.PlainText)
        q.setInformativeText(
            (self.cfg["device_name"] or "Philips Hue")
            + "\n"
            + i18n.text(
                "Синхронизация остановится. Кнопка «Оставить как есть» сохранит текущий свет."
                if self.current in ("music", "screen")
                else "Соединение Bluetooth будет закрыто."
            )
        )
        off = q.addButton(i18n.text("Выключить свет"), QMessageBox.DestructiveRole)
        keep = q.addButton(i18n.text("Оставить как есть"), QMessageBox.AcceptRole)
        cancel = q.addButton(i18n.text("Отмена"), QMessageBox.RejectRole)
        q.setDefaultButton(cancel)
        q.setEscapeButton(cancel)
        q.exec()
        return "off" if q.clickedButton() == off else "keep" if q.clickedButton() == keep else None

    def request_exit(self):
        if self.quitting or getattr(self, "prompt_open", False):
            return
        if self.online:
            self.prompt_open = True
            try:
                choice = self.exit_choice()
            finally:
                self.prompt_open = False
            if not choice:
                return
            self.bus.departure = choice
        self.quit()

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.source.close()
        self.geo.close()
        self.save()
        self.sun_timer.stop()
        self.setEnabled(False)
        self.next_action = None
        if self.edits:
            self.note("Завершаю настройку света перед выходом…")
            return
        self.bus.stop.set()
        self.note("Завершаю работу…" if self.bus.departure else "Завершаю работу и возвращаю свет…")
        self.bus.post("quit")


def launch(wakeup):
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(system.NAME)
    app.setWindowIcon(QIcon(logo(256)))
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI" if sys.platform == "win32" else "Open Sans", 10))
    app.setStyleSheet(CSS.replace("%ARROW%", (Path(__file__).parent / "assets/down.svg").as_posix()))
    from PySide6.QtCore import QLocale

    lang = system.load_config()["language"]
    i18n.english = (
        lang == "en" if lang in ("ru", "en") else QLocale.system().name().split("_")[0] != "ru"
    )
    win = Window(app, wakeup)

    def report_error(exc, value, tb):
        logging.error("Ошибка интерфейса", exc_info=(exc, value, tb))
        win.cancel()
        win.note("Ошибка интерфейса. " + str(value), True)

    sys.excepthook = report_error
    if (
        "--tray" not in sys.argv
        or not QSystemTrayIcon.isSystemTrayAvailable()
        or win.bus.mem.file.exists()
    ):
        win.show()
    if "--self-check" in sys.argv:

        def check():
            import bleak
            from winrt.windows.devices.bluetooth import BluetoothLEDevice
            from winrt.windows.devices.geolocation import Geolocator

            assert Geolocator

            import media

            assert bleak.BleakClient and BluetoothLEDevice
            for i in range(5):
                win.page(i)
                app.processEvents()
                assert not win.grab().isNull()
            win.page(0)
            win.music_views.button(1).click()
            app.processEvents()
            assert win.indicator.isVisible() and not win.indicator.grab().isNull()
            assert len(win.indicator.preview.cells) in (9, 16)
            win.music_views.button(0).click()
            gallery = Gallery(win, "music")
            gallery.show()
            app.processEvents()
            assert len(gallery.tiles) == 54 and not gallery.grab().isNull()
            gallery.reject()
            logging.info(
                "Self-check OK, 5 panels, Hue Zones, 54 presets, startup imports, tracker=%s",
                media.tracker().low,
            )
            win.quit()

        def run_check():
            try:
                check()
            except Exception:
                logging.exception("Self-check failed")
                app.exit(2)

        QTimer.singleShot(250, run_check)
    app.aboutToQuit.connect(win.tray.hide)
    code = app.exec()
    if code == 73:
        win.timer.stop()
        win.hide()
        win.deleteLater()
        app.processEvents()
    return code
