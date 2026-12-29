"""The level meter shares its start/stop lifecycle and audio endpoint with Music."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QFrame, QSizePolicy, QSlider, QWidget

import i18n
import zone_motion as motion
import zone_plan as plan
from ui import QColorDialog, box, button, card, combo, label, row, rule, toggle


class StripPreview(QWidget):
    """Logical occupied slots in the last submitted frame, with no optical simulation."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(50)
        self.cells = ()
        self.setAccessibleName(i18n.text("Рисунок индикатора"))

    def draw(self, pic, palette):
        shades = plan.shades(palette)
        cells = tuple(shades[k] for k in pic.pattern)
        if cells != self.cells:
            self.cells = cells
            self.update()

    def paintEvent(self, event):
        if not self.cells:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        dx = (self.width() - 12) / len(self.cells)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#0c0e18"))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 12, 12)
        for i, col in enumerate(self.cells):
            c = QColor(col)
            fill = QLinearGradient(0, 7, 0, 43)
            fill.setColorAt(0, c.lighter(124))
            fill.setColorAt(0.55, c)
            fill.setColorAt(1, c.darker(114))
            painter.setBrush(fill)
            painter.setPen(QPen(QColor(255, 255, 255, 36), 1))
            painter.drawRoundedRect(QRectF(8 + i * dx, 8, dx - 4, 34), 5, 5)
        painter.end()


class ZonePanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.w = window
        self.setObjectName("page")
        self.bindings = {}
        self.setting = False
        self.live = False
        l = box(self, 0, 14)
        hero = QFrame()
        hero.setStyleSheet(
            "QFrame#meterhero{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #302948,stop:0.6 #21243b,stop:1 #192b3a);border:1px solid #393754;border-radius:17px}"
        )
        hero.setObjectName("meterhero")
        l.addWidget(hero)
        c = box(hero, 19, 10)
        head = row(c)
        desc = box(gap=4)
        head.addLayout(desc, 1)
        label(desc, "Индикатор уровня", "hero")
        self.readout = label(desc, "", "sub", True)
        self.run_btn = button(head, "  Начать синхронизацию", lambda: window.start(0), "action", "play")
        self.preview = StripPreview()
        c.addWidget(self.preview)
        foot = row(c)
        self.caption = label(foot, "", "small", True, 1)
        self.counter = label(foot, "", "num")
        top = row(l, 14)
        left = card(top, "Движение", "wave", 1)
        self.side = window_choice(
            left, ["От края", "От центра"], lambda n: self.edit(layout=(plan.EDGE, plan.CENTER)[n])
        )
        self.reverse = toggle(left, "Развернуть ленту", False, lambda v: self.edit(reverse=v))
        self.select(left, "Шкала", "fine", [(True, "16 позиций"), (False, "9 точек")])
        self.profile_box = combo(left, list(motion.PROFILES) + ["Свои настройки"])
        self.profile_box.setAccessibleName(i18n.text("Профиль движения"))
        self.profile_box.setToolTip(i18n.text("Выбор профиля заменит параметры шага и переходов"))
        self.profile_box.model().item(len(motion.PROFILES)).setEnabled(False)
        self.profile_box.currentTextChanged.connect(
            lambda text: self.choose_profile(i18n.original(text))
        )
        self.hint = label(left, "", "small", True)
        left.addStretch()
        right = card(top, "Реакция на звук", "sliders", 1)
        self.slider(right, "Яркость", "level", 1, 50, 1, " %")
        self.slider(right, "Чувствительность", "gain", -6, 6, 1, "")
        self.slider(right, "Удержание пика", "hold", 0, 160, 10, " мс")
        right.addStretch()
        rhythm_row = row(l, 14)
        rhythm = card(rhythm_row, "Ритм", "wave", 1)
        self.predict = toggle(
            rhythm,
            "Прогноз ударов",
            False,
            lambda v: self.edit(predict=v),
            "При устойчивом темпе шкала начинает расти до следующего удара.",
        )
        self.slider(rhythm, "Опережение", "lead", 0, 260, 1, " мс")
        rule(rhythm)
        self.accents = toggle(
            rhythm,
            "Акценты в паузах",
            False,
            lambda v: self.edit(accents=v),
            "Если бочка пропала, шкала подчёркивает изменения громкости и спектра.",
        )
        self.bands = label(rhythm, "Низкие    ·    Средние    ·    Высокие", "small", True)
        self.tempo = label(rhythm, "", "small", True)
        rhythm.addStretch()
        p = card(rhythm_row, "Цвета шкалы", "palette", 1)
        self.paint_buttons = []
        for n, title in enumerate(["Низкий", "Средний", "Пик", "Фон"]):
            if n % 2 == 0:
                r = row(p, 8)
            sw = button(r, title, lambda i=n: self.pick(i))
            sw.setAccessibleName(i18n.text("Цвет · " + title))
            sw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.paint_buttons.append(sw)
        button(
            row(p), "Сбросить цвета", lambda: self.edit(palette=list(plan.DEFAULT_PALETTE)), "flat"
        ).setToolTip(i18n.text("Вернуть цвета индикатора"))
        label(p, "Нажмите на цвет для замены. Яркость общая для всей шкалы.", "small", True)
        p.addStretch()
        fine = row(l, 14)
        tuning = card(fine, "Точная настройка", "gear", 1)
        self.select(
            tuning, "Шаг на сторону", "step", [(0, "Авто")] + [(v, "До " + str(v)) for v in range(1, 5)]
        )
        self.soft = toggle(
            tuning,
            "Мягкая граница",
            False,
            lambda v: self.edit(soft=v),
            "Промежуточный оттенок затрагивает крайние точки",
        )
        self.slider(tuning, "Переход при росте", "rise", 0, 400, 100, " мс")
        self.slider(tuning, "Переход при спаде", "fall", 0, 400, 100, " мс")
        tuning.addStretch()
        timing = card(fine, "Частота обновления", "delay", 1)
        self.slider(timing, "Интервал от края", "edge_ms", 125, 500, 5, " мс")
        self.slider(timing, "Интервал от центра", "center_ms", 125, 500, 5, " мс")
        self.frequency = label(timing, "", "small", True)
        rule(timing)
        self.select(
            timing,
            "Стоп в тишине",
            "quiet",
            [(0, "Никогда"), (25, "25 с"), (90, "90 с"), (300, "5 мин")],
        )
        timing.addStretch()
        src = card(l, "Источник звука", "audio")
        srcrow = row(src)
        self.out = combo(srcrow, ["По умолчанию в Windows"])
        self.out.currentIndexChanged.connect(lambda _: window.pick_audio(self.out))
        self.rescan = button(srcrow, "Обновить", lambda: window.bus.post("outputs"))
        window.guard.extend([self.out, self.rescan])
        label(
            src,
            "Звук Windows через WASAPI. Остановка возвращает исходную сцену. Размер физических групп зависит от ленты.",
            "small",
            True,
        )
        r = row(l)
        label(r, "Изменения сохраняются автоматически.", "small", True, 1)
        button(r, "Сбросить настройки индикатора", self.reset, "flat")
        self.refresh()

    @property
    def cfg(self):
        return self.w.cfg["zones"]

    def select(self, parent, title, key, choices):
        r = row(parent)
        label(r, title, "sub")
        c = combo(r, [t for v, t in choices])
        c.setAccessibleName(i18n.text(title))
        values = [v for v, t in choices]
        self.bindings[key] = (c, values, None)
        c.currentIndexChanged.connect(lambda n: self.edit(**{key: values[n]}))

    def slider(self, parent, title, key, lo, hi, by, unit):
        r = row(parent)
        label(r, title, "sub", True, 1)
        num = label(r, "", "num")
        s = QSlider(Qt.Horizontal)
        s.setRange(0, (hi - lo) // by)
        s.setPageStep(max(1, (hi - lo) // (by * 10)))
        s.setAccessibleName(i18n.text(title))
        parent.addWidget(s)
        self.bindings[key] = (s, range(lo, hi + 1, by), (num, unit))
        s.valueChanged.connect(lambda n: self.edit(**{key: lo + n * by}))

    def choose_profile(self, name):
        if not self.setting and name in motion.PROFILES:
            self.edit(**dict(zip(motion.PROFILE_KEYS, motion.PROFILES[name])))

    def edit(self, **changes):
        if self.setting:
            return
        # The BLE worker observes exactly one settings revision per loop.
        self.w.set("zones", motion.normalized({**self.cfg, **changes}))
        self.refresh()

    def pick(self, index):
        palette = self.cfg["palette"].copy()
        col = QColorDialog.getColor(QColor(palette[index]), self, i18n.text("Цвет индикатора"))
        if not col.isValid():
            return
        if not col.rgb() & 0xFFFFFF:
            self.w.note("Чёрный недоступен. Все участки имеют общую яркость.", True)
            return
        palette[index] = col.name()
        self.edit(palette=palette)

    def reset(self):
        self.edit(**motion.DEFAULTS)

    def refresh(self):
        self.setting = True
        cfg = self.cfg
        try:
            for key, (c, values, num) in self.bindings.items():
                index = values.index(cfg[key])
                if num is None:
                    c.setCurrentIndex(index)
                else:
                    c.setValue(index)
                    value = cfg[key]
                    num[0].setText(
                        i18n.text(("+" if key == "gain" and value > 0 else "") + str(value) + num[1])
                    )
            center = cfg["layout"] == plan.CENTER
            self.side[int(center)].setChecked(True)
            self.reverse.setEnabled(not center)
            self.reverse.setChecked(cfg["reverse"] and not center)
            self.soft.setChecked(cfg["soft"])
            self.predict.setChecked(cfg["predict"])
            self.accents.setChecked(cfg["accents"])
            self.bindings["lead"][0].setEnabled(cfg["predict"])
            self.profile_box.setCurrentText(i18n.text(motion.profile(cfg)))
            message = {
                1: "Одно деление за команду.",
                2: "До двух делений на резких пиках.",
                0: "Шаг меняется по уровню звука.",
            }.get(cfg["step"], f"До {cfg['step']} делений за команду.")
            self.hint.setText(
                i18n.text(
                    message
                    + (" Цвет края тоже меняется." if cfg["soft"] else " Цвета внутри шкалы постоянны.")
                )
            )
            interval = cfg["center_ms" if center else "edge_ms"]
            rate = f"{1000 / max(interval, min(cfg['rise'], cfg['fall'])):.1f}".replace(
                ".0", ""
            ).replace(".", ",")
            self.frequency.setText(i18n.text(f"До {rate} команд/с. Длинные переходы снижают частоту."))
            for sw, code in zip(self.paint_buttons, cfg["palette"]):
                col = QColor(code)
                fg = "#10141e" if col.lightnessF() > 0.67 or col.greenF() > 0.68 else "white"
                style = f"QPushButton{{color:{fg};background:{code};border:1px solid rgba(255,255,255,60);padding:10px 4px}} QPushButton:hover{{border:2px solid white}}"
                if sw.toolTip() != code.upper():
                    sw.setToolTip(i18n.text(code.upper()))
                    sw.setStyleSheet(style)
            if not self.live:
                self.standby()
        finally:
            self.setting = False

    def standby(self):
        self.live = False
        cfg = self.cfg
        self.bands.setText(i18n.text("Низкие    ·    Средние    ·    Высокие"))
        self.tempo.setText(
            i18n.text(
                "Опережение действует при устойчивом ритме." if cfg["predict"] else "Прогноз выключен."
            )
        )
        layout = cfg["layout"]
        n = plan.count(layout, cfg["fine"])
        pic = plan.picture(
            layout,
            n - 1,
            cfg["reverse"] and layout == plan.EDGE,
            plan.SEGMENTS,
            cfg["rise"],
            cfg["fine"],
            cfg["soft"],
            tuple(cfg["palette"]),
            motion.brightness(cfg),
        )
        self.preview.draw(pic, tuple(cfg["palette"]))
        self.readout.setText(i18n.text(f"{plan.NAMES[layout]}   ·   {motion.profile(cfg)}"))
        self.caption.setText(
            i18n.text("Предпросмотр   ·   " + str(len(pic.pattern)) + " расчётных позиций")
        )
        self.counter.setText(i18n.text(f"{cfg['rise']} мс ↑    {cfg['fall']} мс ↓"))

    def show_live(self, frame, elapsed, count, rhythm=None):
        self.live = True
        if rhythm:
            bands, bpm = rhythm
            self.bands.setText(
                i18n.text(
                    "   ·   ".join(f"{n} {round(k * 100)}" for n, k in zip(("НЧ", "СЧ", "ВЧ"), bands))
                )
            )
            self.tempo.setText(i18n.text(f"Прогноз  ·  {bpm} BPM" if bpm else "По уровню звука"))
        pic, value, palette = frame
        self.preview.draw(pic, palette)
        self.readout.setText(
            i18n.text(
                f"{plan.NAMES[pic.layout]}   ·   {motion.profile(self.cfg)}   ·   {elapsed // 60:02}:{elapsed % 60:02}"
            )
        )
        self.caption.setText(
            i18n.text(
                f"Сигнал {round(value * 100)} %   ·   Заполнено {len(pic.pattern) - pic.pattern.count('.')} из {len(pic.pattern)}"
            )
        )
        self.counter.setText(i18n.text(f"Команд {count}"))


def window_choice(parent, items, callback):
    from PySide6.QtWidgets import QButtonGroup

    group = QButtonGroup(parent)
    r = row(parent, 6)
    for i, txt in enumerate(items):
        b = button(r, txt, lambda: None, "segment")
        b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        b.setCheckable(True)
        group.addButton(b, i)
    group.idClicked.connect(callback)
    return group.buttons()
