"""Local preset browser. Browsing, filtering and starring never access Bluetooth."""

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import i18n
from art import Toggle
from presets import CATALOG, chosen


def ramp(item, r):
    grad = QLinearGradient(r.left(), r.top(), r.right(), r.top())
    cs = item.swatches
    if len(cs) == 1:
        col = QColor(cs[0])
        grad.setColorAt(0, col.darker(165))
        grad.setColorAt(0.75, col)
        grad.setColorAt(1, col)
    else:
        for i, col in enumerate(cs):
            grad.setColorAt(i / 4, QColor(col))
    return grad


def swatch(item):
    img = QPixmap(120, 48)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    rect = QRectF(img.rect())
    p.setBrush(ramp(item, rect))
    p.drawRoundedRect(rect, 11, 11)
    p.end()
    return QIcon(img)


class Tile(QPushButton):
    def __init__(self, item, gallery):
        super().__init__()
        self.item = item
        self.gallery = gallery
        self.setFixedHeight(112)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(142)
        self.setAutoDefault(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(i18n.text(item.name if i18n.english else item.ru + " / " + item.name))
        self.setToolTip(i18n.text(item.name + "   ·   " + item.description))
        self.clicked.connect(lambda: gallery.pick(item))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        active = self.item == self.gallery.choice
        p.setPen(
            QPen(
                QColor("#c1b6ff" if active else "#77729c" if self.hasFocus() else "#323448"),
                2 if active else 1,
            )
        )
        p.setBrush(QColor("#332f53" if active else "#292c40" if self.underMouse() else "#1c1e2b"))
        p.drawRoundedRect(r, 14, 14)
        band = r.adjusted(8, 8, -8, -57)
        p.setPen(Qt.NoPen)
        p.setBrush(ramp(self.item, band))
        p.drawRoundedRect(band, 8, 8)
        f = QFont(self.font())
        for pos, txt, size, bold, col in (
            (77, self.item.name if i18n.english else self.item.ru, 14, True, "#fafaff"),
            (
                97,
                i18n.text(self.item.category) if i18n.english else self.item.name,
                12,
                False,
                "#bbbcd3",
            ),
        ):
            f.setPixelSize(size)
            f.setBold(bold)
            p.setFont(f)
            p.setPen(QColor(col))
            p.drawText(14, pos, p.fontMetrics().elidedText(txt, Qt.ElideRight, self.width() - 31))
        if self.item.name in self.gallery.favs:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#bc181829"))
            p.drawEllipse(self.width() - 40, 14, 25, 25)
            f.setPixelSize(16)
            p.setFont(f)
            p.setPen(QColor("#ffdd87"))
            p.drawText(QRectF(self.width() - 40, 14, 25, 25), Qt.AlignCenter, "★")
        p.end()


def tag(text, kind=""):
    l = QLabel(i18n.text(text))
    l.setObjectName(kind)
    return l


def click(caption):
    b = QPushButton(i18n.text(caption))
    b.setAutoDefault(False)
    b.setCursor(Qt.PointingHandCursor)
    return b


def normalized(text):
    return "".join(ch for ch in text.casefold().replace("ё", "е") if ch.isalnum())


class Gallery(QDialog):
    def __init__(self, parent, group):
        super().__init__(parent)
        self.setWindowTitle(i18n.text("Сцены Hue"))
        self.setObjectName("root")
        self.setStyleSheet(
            "QDialog#root{background:#101119} QLineEdit{background:#232534;border:1px solid #383a51;border-radius:10px;padding:9px 12px;color:#fafaff} QLineEdit:focus{border-color:#b9aaff}"
        )
        self.setMinimumSize(685, 450)
        self.resize(min(890, parent.width() - 34), min(732, parent.height() - 35))
        self.group = group
        self.favs = list(parent.cfg["favorites"])
        self.choice = chosen(parent.cfg, group)
        self.tiles = {n: Tile(item, self) for n, item in CATALOG.items()}
        main = QVBoxLayout(self)
        main.setContentsMargins(23, 18, 23, 20)
        main.setSpacing(13)
        top = QHBoxLayout()
        main.addLayout(top)
        top.addWidget(tag("Сцены Hue", "hero"))
        self.count = tag("", "tag")
        top.addWidget(self.count)
        top.addStretch()
        top.addWidget(tag(dict(light="Освещение", music="Музыка", dusk="Вечерний свет")[group], "sub"))
        bar = QHBoxLayout()
        main.addLayout(bar)
        self.search = QLineEdit()
        self.search.setPlaceholderText(i18n.text("Поиск по названию на русском или английском"))
        self.search.setClearButtonEnabled(True)
        bar.addWidget(self.search, 1)
        self.category = QComboBox()
        self.category.setMinimumWidth(168)
        self.category.addItems(
            i18n.items(
                [
                    "Все коллекции",
                    "Музыка",
                    "Hue Sync",
                    "Природа",
                    "Города",
                    "Космос",
                    "Закаты и вода",
                    "Белый свет",
                ]
            )
        )
        bar.addWidget(self.category)
        self.starred = click("★  Избранное")
        self.starred.setObjectName("segment")
        self.starred.setCheckable(True)
        bar.addWidget(self.starred)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        wrap = QWidget()
        wrap.setObjectName("page")
        self.grid = QGridLayout(wrap)
        self.grid.setAlignment(Qt.AlignTop)
        self.grid.setContentsMargins(0, 2, 7, 3)
        self.grid.setSpacing(10)
        for i in range(3):
            self.grid.setColumnStretch(i, 1)
        self.scroll.setWidget(wrap)
        main.addWidget(self.scroll, 1)
        self.empty = tag("", "sub")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setMinimumHeight(98)
        row = QHBoxLayout()
        main.addLayout(row)
        self.favorite = click("☆")
        self.favorite.setFixedWidth(48)
        self.favorite.setStyleSheet("font-size:20px;padding:6px;color:#ffdd87")
        row.addWidget(self.favorite)
        self.selection = tag("", "heading")
        row.addWidget(self.selection, 1)
        self.kind = tag("", "small")
        row.addWidget(self.kind)
        self.with_level = Toggle(parent.cfg["light_scene_level"])
        self.as_bands = Toggle(parent.cfg["music_style"] == 5)
        bottom = QHBoxLayout()
        main.addLayout(bottom)
        self.mode = tag("", "sub")
        if group != "dusk":
            bottom.addWidget(self.with_level if group == "light" else self.as_bands)
        bottom.addWidget(self.mode, 1)
        self.mode.setWordWrap(True)
        self.back = click("Отмена")
        self.use = click(
            dict(music="Выбрать для музыки", light="Применить к ленте", dusk="Выбрать для заката")[group]
        )
        self.use.setObjectName("action")
        self.use.setDefault(False)
        bottom.addWidget(self.back)
        bottom.addWidget(self.use)
        self.back.clicked.connect(self.reject)
        self.use.clicked.connect(self.accept)
        self.favorite.clicked.connect(self.star)
        self.starred.toggled.connect(self.populate)
        self.category.currentIndexChanged.connect(self.populate)
        self.search.textChanged.connect(self.populate)
        self.as_bands.toggled.connect(lambda _: self.explain())
        self.populate(initial=True)
        QTimer.singleShot(0, self.scroll_selected)

    def scroll_selected(self):
        if self.choice:
            self.scroll.ensureWidgetVisible(self.tiles[self.choice.name], 0, 8)

    def populate(self, unused=None, initial=False):
        while self.grid.count():
            self.grid.takeAt(0).widget().hide()
        group = i18n.original(self.category.currentText())
        text = normalized(self.search.text())
        visible = []
        order = list(CATALOG.values())
        if self.group == "music":
            order.sort(key=lambda i: i.category != "Музыка")
        for item in order:
            if self.starred.isChecked() and item.name not in self.favs:
                continue
            if self.category.currentIndex() and item.category != group:
                continue
            if text and text not in normalized(item.name + " " + item.ru + " " + item.category):
                continue
            index = len(visible)
            visible.append(item)
            tile = self.tiles[item.name]
            self.grid.addWidget(tile, index // 3, index % 3)
            tile.show()
        self.count.setText(i18n.text(str(len(visible))))
        if not visible:
            self.empty.setText(
                i18n.text(
                    "Здесь пока нет сцен. Нажми ☆ у выбранной сцены."
                    if self.starred.isChecked() and not self.favs
                    else "Ничего не найдено. Измени запрос или коллекцию."
                )
            )
            self.grid.addWidget(self.empty, 0, 0, 1, 3)
            self.empty.show()
        self.pick(self.choice if self.choice in visible else visible[0] if visible else None)
        if not initial:
            self.scroll.verticalScrollBar().setValue(0)

    def pick(self, item):
        last = self.choice
        self.choice = item
        if last:
            self.tiles[last.name].update()
        if item:
            self.tiles[item.name].update()
        self.explain()

    def explain(self):
        item = self.choice
        self.use.setEnabled(item is not None)
        self.favorite.setEnabled(item is not None)
        self.selection.setText(i18n.text(item.name if item else "Выбери сцену"))
        self.kind.setText(i18n.text(item.description if item else ""))
        saved = item and item.name in self.favs
        self.favorite.setText(i18n.text("★" if saved else "☆"))
        hint = "Убрать из избранного" if saved else "Добавить в избранное"
        self.favorite.setToolTip(i18n.text(hint))
        self.favorite.setAccessibleName(i18n.text(hint))
        if self.group == "music":
            self.as_bands.setEnabled(bool(item and not item.mired))
            self.as_bands.setAccessibleName(i18n.text("Цвет по частотам"))
            info = (
                "Белый свет в ритме музыки"
                if item and item.mired
                else (
                    "Цвет по частотам  ·  низкие, средние, высокие"
                    if self.as_bands.isChecked()
                    else "Цвет по частотам выключен. Пульсирует весь градиент."
                )
            )
        elif self.group == "light":
            self.with_level.setEnabled(bool(item and item.level))
            self.with_level.setAccessibleName(i18n.text("Яркость сцены"))
            info = (
                f"Яркость сцены  ·  {max(1, round(item.level / 2.54))} %"
                if item and item.level
                else "Яркость ленты сохранится"
            )
        else:
            info = "Яркость и переход задаются в разделе «Солнце»."
        self.mode.setText(i18n.text(info if item else ""))

    def star(self):
        if not self.choice:
            return
        key = self.choice.name
        if key in self.favs:
            self.favs.remove(key)
        else:
            self.favs.append(key)
        if self.starred.isChecked():
            self.populate()
        else:
            self.pick(self.choice)
