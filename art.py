"""Original vector artwork for the five panels."""

import math
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QCheckBox, QFrame

paths = {
    "music": "M9 18V6l11-3v12 M9 9l11-3 M9 18a3.5 2.8 0 1 1-7 0 3.5 2.8 0 0 1 7 0 M20 15a3.5 2.8 0 1 1-7 0 3.5 2.8 0 0 1 7 0",
    "monitor": "M4 4h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V6q0-2 2-2 M12 17v4 M8 21h8",
    "light": "M9 18h6c0-4 4-4 4-9a7 7 0 0 0-14 0c0 5 4 5 4 9Z M10 21h4 M12 17v-6l-2-2m2 2 2-2",
    "sun": "M3 17h18M6 20h12 M6.5 14a5.6 5.6 0 0 1 11 0 M12 2v5m-2-2 2 2 2-2 M4 7l2 2 M18 9l2-2 M2 13h1 M21 13h1",
    "gear": "M9.5 4 10 2h4l.5 2 2.5 1.4 2-.6 2 3.5-1.6 1.6v4.2l1.6 1.6-2 3.5-2-.6-2.5 1.4-.5 2h-4l-.5-2L7 18.6l-2 .6-2-3.5 1.6-1.6V9.9L3 8.3l2-3.5 2 .6Z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
    "bt": "M6 6l12 12-6 4V2l6 4L6 18",
    "power": "M12 2v9 M6 5a9 9 0 1 0 12 0",
    "restore": "M3 5v6h6 M3 11a9 9 0 1 1 3 8 M12 7v5l3 2",
    "delay": "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 6v6l4 2",
    "wave": "M2 11v2 M6 7v10 M10 3v18 M14 8v8 M18 5v14 M22 10v4",
    "sliders": "M3 6h5m4 0h9 M12 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M3 12h11m4 0h3 M18 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M3 18h3m4 0h11 M10 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    "play": "M6 4 Q6 2 8 3L20 11Q21 12 20 13L8 21Q6 22 6 20Z",
    "stop": "M5 5H19V19H5Z",
    "arrow": "M9 6l6 6-6 6",
    "down": "M6 9l6 6 6-6",
    "audio": "M3 10v5h4l6 5V4L7 10Z M16 9q3 3 0 6 M19 6q6 6 0 12",
    "pin": "M12 22S4 14 4 9a8 8 0 1 1 16 0C20 14 12 22 12 22Z M15 9a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
    "check": "M4 12l5 5L20 6",
    "exit": "M12 3H4v18h8 M9 12h12m-5-5 5 5-5 5",
    "screen": "M2 9V4h5m10 0h5v5m0 6v5h-5M7 20H2v-5M8 8h8v8H8Z",
    "palette": "M12 3a9 9 0 0 0 0 18c4 0-1-6 4-6h2c6 0 3-12-6-12Z M7 10h.3M10 7h.3M15 8h.3M7 14h.3",
    "strip": "M3 7h18v10H3z M7 11v2 M12 11v2 M17 11v2",
}


@lru_cache(maxsize=80)
def icon(name, color="#b2b6cc", size=22):
    fill = color if name in ("play", "stop") else "none"
    svg = f'<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="{paths[name]}" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="{fill}"/></svg>'
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def gradient(x, y, w, h, colors):
    g = QLinearGradient(x, y, w, h)
    for i, c in enumerate(colors):
        g.setColorAt(i / (len(colors) - 1), QColor(c))
    return g


def logo(n):
    p = QPixmap(n, n)
    p.fill(Qt.transparent)
    q = QPainter(p)
    q.setRenderHint(QPainter.Antialiasing)
    q.scale(n / 100, n / 100)
    q.setPen(Qt.NoPen)
    q.setBrush(gradient(10, 0, 95, 95, ["#56e5ff", "#7370fd", "#cc58fb", "#ff8286"]))
    q.drawRoundedRect(QRectF(2, 2, 96, 96), 28, 28)
    q.setBrush(QColor("white"))
    for i, h in enumerate((22, 48, 68, 40, 20)):
        q.drawRoundedRect(QRectF(17 + i * 14, 50 - h / 2, 9, h), 4.4, 4.4)
    q.end()
    return p


class Toggle(QCheckBox):
    def __init__(self, checked):
        super().__init__()
        self.setChecked(checked)
        self.setFixedSize(44, 26)
        self.setCursor(Qt.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, e):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            q.setOpacity(0.45)
        q.setPen(QColor("#d2cfff") if self.hasFocus() else Qt.NoPen)
        q.setBrush(QColor("#7768ff" if self.isChecked() else "#454858"))
        q.drawRoundedRect(QRectF(1, 1, 42, 24), 12, 12)
        q.setBrush(QColor("#ffffff"))
        q.setPen(Qt.NoPen)
        q.drawEllipse(QRectF(22 if self.isChecked() else 4, 4, 18, 18))
        q.end()


@lru_cache(maxsize=1)
def wave_mesh():
    # Shared control points for the music illustration. Keep only the two
    # phases and the vertical scale dependent on the live audio meter.
    x = np.arange(-8, 553, 8)
    a = x / 540
    k = np.linspace(0, 1, 36)[:, None]
    amp = (
        16 + 64 * np.exp(-(((a - 0.53) * 4.2) ** 2)) + 31 * np.exp(-(((a - 0.88) * 9) ** 2))
    ) * np.clip(a * 3.4, 0, 1)
    return x.tolist(), amp, 15 * a + 2.9 * k, 26 * a + 5 * k, 0.39 * (k - 0.5) * np.sin(10 * a)


class Art(QFrame):
    def __init__(self, mode=0):
        super().__init__()
        self.mode = mode
        self.colors = ["#ff5035", "#794dff", "#2877ff"]
        self.phase = 0
        self.strength = 0.6
        self.cache_key = None
        self.setMinimumHeight(184 if mode <= 1 else 144)

    def paintEvent(self, e):
        w, h = self.width(), self.height()
        ratio = min(self.devicePixelRatioF(), 2400 / max(w, 1))
        key = (w, h, ratio, tuple(self.colors), self.phase, self.strength)
        if self.cache_key != key:
            if self.cache_key is None or self.cache_key[:3] != key[:3]:
                self.canvas = QPixmap(math.ceil(w * ratio), math.ceil(h * ratio))
                self.canvas.setDevicePixelRatio(ratio)
            self.canvas.fill(Qt.transparent)
            self.draw()
            self.cache_key = key
        q = QPainter(self)
        q.drawPixmap(0, 0, self.canvas)
        q.end()

    def draw(self):
        q = QPainter(self.canvas)
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(Qt.NoPen)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 20, 20)
        q.setClipPath(path)
        w, h = self.width(), self.height()
        q.fillRect(self.rect(), gradient(0, 0, w, h, ["#23233b", "#1f1e36", "#191931"]))
        q.translate(w * 0.38, 0)
        q.scale(w * 0.62 / 540, h / 200)

        def glow(x, y, r, c):
            g = QRadialGradient(x, y, r)
            g.setColorAt(0, QColor(c))
            g.setColorAt(1, QColor(0, 0, 0, 0))
            q.setPen(Qt.NoPen)
            q.setBrush(g)
            q.drawEllipse(QPointF(x, y), r, r)

        if self.mode == 0:
            glow(210, 85, 249, "#925c32ee")
            glow(359, 124, 213, "#8aaa1bba")
            glow(493, 82, 147, "#852060ea")
            inks = [
                "#2c254b",
                "#635fff",
                "#5addff",
                "#8e77ff",
                "#ff75da",
                "#fa669b",
                "#ae58ff",
                "#4797ff",
            ]
            g = gradient(0, 0, 550, 0, inks)
            x, amp, carrier, overtone, offset = wave_mesh()
            mesh = 101 + amp * (0.64 + 0.52 * self.strength) * (
                0.79 * np.sin(carrier + self.phase)
                + 0.31 * np.sin(overtone - self.phase * 0.52)
                + offset
            )
            thin = QPen(QBrush(g), 1)
            thin.setCosmetic(True)
            edge = QPen(QBrush(g), 1.8)
            q.setBrush(Qt.NoBrush)
            for i, points in enumerate(mesh.tolist()):
                line = QPainterPath()
                line.moveTo(x[0], points[0])
                for xx, yy in zip(x[1:], points[1:]):
                    line.lineTo(xx, yy)
                q.setPen(edge if i in (0, len(mesh) - 1) else thin)
                q.setOpacity(0.68 if i % 7 else 0.88)
                q.drawPath(line)
            q.setOpacity(1)
        elif self.mode == 1:
            glow(248, 90, 191, "#c725adec")
            glow(383, 64, 198, "#aaab39ff")
            q.setBrush(QColor("#151624"))
            q.drawRoundedRect(QRectF(151, 22, 302, 150), 10, 10)
            q.fillRect(
                QRectF(158, 29, 288, 136),
                gradient(172, 36, 361, 162, ["#2058e9", "#48daff", "#8845eb", "#f253b2"]),
            )
            for j in range(4):
                p = QPainterPath()
                p.moveTo(158, 165)
                for i in range(289):
                    p.lineTo(
                        158 + i,
                        104 + 12 * j + 11 * math.sin(0.037 * i + 1.35 * j) + 6 * math.sin(0.07 * i),
                    )
                p.lineTo(446, 165)
                q.fillPath(p, QColor(["#905cea", "#472a9e", "#282466", "#11143e"][j]))
            q.fillRect(QRectF(288, 172, 28, 10), QColor("#8185af"))
            q.fillRect(QRectF(243, 182, 118, 3), QColor("#adb1dd"))
        elif self.mode == 2:
            for i, c in enumerate(self.colors):
                glow(85 + 425 * i / (max(1, len(self.colors) - 1)), 100, 149, "#94" + c[1:])
            g = gradient(50, 0, 495, 0, self.colors if len(self.colors) > 1 else self.colors * 2)
            p = QPainterPath()
            p.moveTo(0, 168)
            p.cubicTo(170, 25, 280, 247, 553, 31)
            q.setBrush(Qt.NoBrush)
            for width, opacity in [(73, 0.13), (43, 0.18), (22, 0.48), (12, 1), (3, 0.62)]:
                q.setOpacity(opacity)
                q.setPen(QPen(QBrush(g) if width > 3 else QColor("white"), width))
                q.drawPath(p)
            q.setOpacity(1)
        else:
            q.fillRect(
                QRectF(0, 0, 540, 200),
                gradient(0, 0, 0, 190, ["#51438e", "#e36a8d", "#ff9b66", "#3a2b6b"]),
            )
            glow(333, 121, 147, "#fff57c30")
            q.setBrush(QColor("#fff2ae"))
            q.drawEllipse(QPointF(333, 128), 48, 48)
            for j in range(4):
                p = QPainterPath()
                p.moveTo(0, 200)
                for x in range(0, 551, 5):
                    y = (
                        116
                        + j * 18
                        + math.sin(x * 0.02 + j * 0.95 + 1) * 18
                        + math.sin(x / 21 + j * 5) * 9
                        + math.sin(x / 6 + 4 * j) * 2
                    )
                    p.lineTo(x, y)
                p.lineTo(555, 200)
                q.fillPath(p, QColor(["#b45574", "#7d3e6b", "#472c5d", "#251f48"][j]))
        q.fillRect(QRectF(-150, 0, 350, 200), gradient(0, 0, 188, 0, ["#201f37", "#00201f37"]))
        q.end()
