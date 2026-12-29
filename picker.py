"""Nonblocking BLE discovery. A user must explicitly choose a row or type an address."""

import os

import strip
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem

import i18n


class Picker(QDialog):
    def __init__(self, w):
        from ui import box, button, label, row

        super().__init__(w)
        self.bus = w.bus
        self.setObjectName("root")
        self.setWindowTitle(i18n.text("Philips Hue · Bluetooth"))
        self.resize(620, 487)
        layout = box(self, 22, 12)
        label(layout, "Выберите лампу или ленту", "heading")
        label(
            layout,
            "Сначала выполните сопряжение в Windows. Если светильник занят, закройте Hue на телефоне. Для поиска можно включить Make discoverable в Hue.",
            "sub",
            True,
        )
        buttons = row(layout)
        self.again = button(buttons, "Искать снова", self.scan, "", "bt")
        button(buttons, "Bluetooth в Windows", self.settings)
        buttons.addStretch()
        self.items = QListWidget()
        self.items.setStyleSheet(
            "QListWidget{background:#161722;color:#eeeefc;border:1px solid #39394c;border-radius:10px;padding:5px} QListWidget::item{padding:10px;} QListWidget::item:selected{background:#483f86;border-radius:7px;}"
        )
        layout.addWidget(self.items, 1)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(i18n.text("Или введите адрес Bluetooth · XX:XX:XX:XX:XX:XX"))
        self.edit.setMaxLength(17)
        layout.addWidget(self.edit)
        self.info = label(layout, "", "sub", True)
        action = row(layout)
        action.addStretch()
        button(action, "Отмена", self.reject)
        self.ok = button(action, "Выбрать и подключить", self.accept, "action", "bt")
        self.ok.setDefault(True)
        self.edit.textChanged.connect(self.validate)
        self.items.currentItemChanged.connect(self.selected)
        self.items.itemDoubleClicked.connect(lambda _: self.accept())
        self.bus.scanned.connect(self.result)
        self.scan()

    def settings(self):
        try:
            os.startfile("ms-settings:bluetooth")
        except (AttributeError, OSError):
            self.info.setText(i18n.text("Откройте настройки Bluetooth в Windows."))

    def scan(self):
        self.items.clear()
        self.edit.clear()
        self.again.setEnabled(False)
        self.ok.setEnabled(False)
        self.info.setText(i18n.text("Ищу устройства Hue рядом…"))
        self.bus.post("scan")

    def result(self, rows, error):
        self.again.setEnabled(True)
        for name, address, rssi in rows:
            item = QListWidgetItem(f"{name}     ·     {address}     ·     {rssi} dBm")
            item.setData(Qt.UserRole, (address, name))
            self.items.addItem(item)
        self.info.setText(
            i18n.text(
                error
                or (
                    "Выберите устройство по имени и адресу."
                    if rows
                    else "Устройства Hue не найдены. Проверьте питание и повторите поиск."
                )
            )
        )
        self.validate()

    def selected(self, item):
        if item:
            self.edit.setText(item.data(Qt.UserRole)[0])

    def validate(self, *args):
        try:
            addr = strip.address_of(self.edit.text())
        except ValueError:
            self.ok.setEnabled(False)
            return
        current = self.items.currentItem()
        data = current.data(Qt.UserRole) if current else None
        self.choice = (addr, data[1] if data and data[0] == addr else "Philips Hue")
        self.ok.setEnabled(True)

    def accept(self):
        if self.ok.isEnabled():
            super().accept()
