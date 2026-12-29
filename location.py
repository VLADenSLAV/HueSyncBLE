"""One asynchronous Windows fix on the foreground thread, no IP lookup."""

import time
from datetime import timedelta

from PySide6.QtCore import QObject, QTimer, Signal


class Location(QObject):
    ready = Signal(float, float, int)
    problem = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.op = self.device = None

    def begin(self, interactive=True):
        if self.op is not None:
            return
        try:
            from winrt.windows.devices.geolocation import Geolocator

            self.device = Geolocator()
            self.permission = interactive
            if interactive:
                self.op = Geolocator.request_access_async()
            else:
                self.query()
            self.deadline = time.monotonic() + 50
            self.timer.start(250)
        except Exception:
            self.fail()

    def query(self):
        self.permission = False
        self.op = self.device.get_geoposition_async_with_age_and_timeout(
            timedelta(minutes=20), timedelta(seconds=30)
        )

    def poll(self):
        try:
            if time.monotonic() > self.deadline:
                self.fail()
                return
            if int(self.op.status) == 0:
                return
            result = self.op.get_results()
            if self.permission:
                if int(result) != 1:
                    self.fail()
                    return
                self.query()
                return
            coord = result.coordinate
            position = coord.point.position
            lat, lon = round(position.latitude, 4), round(position.longitude, 4)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError()
            accuracy = round(coord.accuracy)
            self.close()
            self.ready.emit(lat, lon, accuracy)
        except Exception:
            self.fail()

    def close(self):
        self.timer.stop()
        try:
            if self.op is not None and int(self.op.status) == 0:
                self.op.cancel()
        except Exception:
            pass
        self.op = self.device = None

    def fail(self):
        self.close()
        self.problem.emit(
            "Windows не передала координаты. Проверьте доступ к местоположению для классических приложений или выберите город вручную."
        )
