"""Public build contracts with a simulated BLE adapter, GATT profiles and Windows Run key."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import strip
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from test_hue import RAW, START, Lamp

import colors
import device
import service
import system
import ui

A = "02:00:00:00:00:01"
B = "02:00:00:00:00:02"


class Peripheral:
    def __init__(
        self,
        model="LWB000",
        maker=b"Signify Netherlands B.V.",
        dim=True,
        xy=False,
        ct=False,
        combined=False,
    ):
        self.address = A
        self.is_connected = False
        self.writes = []
        self.mtu_size = 60
        self.values = {strip.MODEL: model.encode(), strip.MAKER: maker, strip.POWER: b"\1"}
        if dim:
            self.values[strip.BRIGHTNESS] = bytes([122])
        if xy:
            self.values[strip.XY] = colors.pair("#a586f3")
        if ct:
            self.values[strip.TEMP] = (300).to_bytes(2, "little")
        if combined:
            self.values[strip.COMBINED] = RAW
        self.services = [
            Obj(
                uuid=strip.DEVICE_INFO,
                characteristics=[Obj(uuid=u, properties=["read"]) for u in (strip.MODEL, strip.MAKER)],
            ),
            Obj(
                uuid=strip.HUE_SERVICE,
                characteristics=[
                    Obj(uuid=u, properties=["read", "write"]) for u in list(self.values)[2:]
                ],
            ),
        ]

    async def connect(self):
        self.is_connected = True

    async def disconnect(self):
        self.is_connected = False

    async def read_gatt_char(self, c, use_cached):
        assert not use_cached
        return self.values[c.uuid]

    async def write_gatt_char(self, c, data, response):
        self.writes.append((c.uuid, data, response))
        self.values[c.uuid] = data


async def attach(c, paired=True, addr=A):
    io = device.Hue()
    io.address = addr
    scanner = Obj(find_device_by_address=AsyncMock(return_value=Obj(address=addr, details=None)))
    ble = Obj(BleakClient=Mock(return_value=c), BleakScanner=scanner)
    with (
        patch.dict(sys.modules, bleak=ble),
        patch("strip.windows_info", AsyncMock(return_value=Obj(pairing=Obj(is_paired=paired)))),
    ):
        await io.open()
    return io


class Profiles(unittest.IsolatedAsyncioTestCase):
    def test_scanner_filters_and_deduplicates(self):
        def ad(address, name, rssi, services=()):
            return Obj(address=address, name=""), Obj(
                local_name=name, rssi=rssi, service_uuids=[], service_data=dict.fromkeys(services)
            )

        self.assertEqual(
            strip.candidates(
                [
                    ad(A, "Desk", -70, ["fe0f"]),
                    ad(A, "Desk", -65),
                    ad(B, "Hue bulb", -37),
                    ad("02:00:00:00:00:03", "TV", -20),
                ]
            ),
            [("Hue bulb", B, -37), ("Desk", A, -65)],
        )
        with self.assertRaises(ValueError):
            strip.address_of("")

    async def test_unpaired_wrong_device_and_ambiguous_service(self):
        dup = Peripheral()
        dup.services.append(dup.services[-1])
        not_hue = Peripheral()
        not_hue.services[-1].uuid = strip.DEVICE_INFO
        for c, opts in [
            (Peripheral(), {"paired": False}),
            (Peripheral(), {"addr": B}),
            (Peripheral(maker=b"Other"), {}),
            (not_hue, {}),
            (dup, {}),
        ]:
            with self.assertRaises(strip.ProbeError):
                await attach(c, **opts)
            self.assertFalse(c.writes)
            self.assertFalse(c.is_connected)

    async def test_white_bulb_direct_dim_no_gradient(self):
        c = Peripheral()
        io = await attach(c)
        self.assertEqual(io.caps, {"power", "brightness"})
        self.assertEqual(await io.read(), dict(power=1, level=122, color=""))
        self.assertFalse(c.writes)
        for tone in [colors.grad(colors.ORIGINAL), colors.field(4, colors.pair("#ffff88"))]:
            with self.assertRaises((ValueError, RuntimeError)):
                await io.send("scene", colors.paint(tone, 128))
        self.assertFalse(c.writes)
        await io.send("scene", colors.paint(b"", 65), True)
        self.assertEqual(c.writes, [(strip.BRIGHTNESS, b"A", True)])

    async def test_on_off_only(self):
        c = Peripheral(dim=False)
        io = await attach(c)
        self.assertEqual(io.caps, {"power"})
        self.assertEqual((await io.power(False))["power"], 0)
        with self.assertRaises(RuntimeError):
            await io.brightness(120)
        self.assertEqual(len(c.writes), 1)

    async def test_tunable_white(self):
        c = Peripheral("LTW001", ct=True)
        io = await attach(c)
        tone = colors.field(3, (400).to_bytes(2, "little"))
        await io.colour(tone)
        self.assertEqual(c.writes[0][0], strip.TEMP)

    async def test_color_bulb_and_verified_restore(self):
        c = Peripheral("LCA001", xy=True, ct=True, combined=True)
        c.services[-1].characteristics[1].properties = ["read", "write-without-response"]
        io = await attach(c)
        self.assertEqual(io.caps, {"power", "brightness", "xy"})
        first = await io.read()
        with tempfile.TemporaryDirectory() as d:
            mem = device.Memory(d)
            mem.bind(A)
            mem.save(first)
            await io.send("scene", colors.paint(colors.field(4, colors.pair("#ff8888")), 99))
            self.assertEqual([x[0] for x in c.writes], [strip.BRIGHTNESS, strip.XY])
            self.assertFalse(c.writes[0][2])
            self.assertEqual(await mem.restore(io), first)
            self.assertFalse(mem.file.exists())

    async def test_unknown_gradient_is_dim_only(self):
        io = await attach(Peripheral("LCX999", xy=True, combined=True))
        self.assertEqual(io.caps, {"power", "brightness"})

    async def test_lcx004_scene(self):
        io = await attach(Peripheral("LCX004", xy=True, combined=True))
        self.assertIn("gradient", io.caps)
        self.assertEqual(await io.read(), START)

    async def test_per_device_recovery_and_preflight(self):
        with tempfile.TemporaryDirectory() as d:
            bus = service.Controller(d, dict(address=A, music_view=1))
            io = bus.io = await attach(Peripheral())
            with self.assertRaises(RuntimeError):
                await bus.action("music", None)
            self.assertFalse(io.client.writes)
            bus.mem.save(await io.read())
            file = bus.mem.file
            bus.mem.bind(B)
            self.assertFalse(bus.mem.file.exists())
            bus.mem.file.write_bytes(file.read_bytes())
            with self.assertRaises(ValueError):
                bus.mem.goal()
            with self.assertRaises(ValueError):
                await bus.mem.restore(io)
            self.assertFalse(io.client.writes)

    async def test_shutdown_sync_keep_and_off(self):
        with tempfile.TemporaryDirectory() as d:
            for choice in ("off", "keep"):
                bus = service.Controller(d, dict(address=A))
                bus.io = Lamp()
                bus.io.address = A
                bus.mem.save(START)
                bus.io.val.update(power=1, level=55)
                bus.departure = choice
                await bus.finish_stream()
                await bus.shutdown()
                self.assertEqual(bus.io.val["power"], int(choice == "keep"))
                self.assertEqual(bus.io.val["level"], 55)
                self.assertEqual(len(bus.io.calls), int(choice == "off"))
                self.assertEqual(bus.mem.goal(True), START)
                self.assertFalse(bus.mem.file.exists())
                self.assertFalse(bus.io.online)

    async def test_exit_failure_not_silent(self):
        with tempfile.TemporaryDirectory() as d:
            bus = service.Controller(d, {})
            bus.departure = "off"
            with self.assertLogs(level="ERROR"):
                await bus.shutdown()
            self.assertTrue(bus.exit_error)


class Desktop(unittest.TestCase):
    def test_startup_current_user(self):
        k = {}
        reg = Obj(HKEY_CURRENT_USER=1, REG_SZ=1)
        reg.OpenKey = reg.CreateKey = lambda hive, path: nullcontext(k)
        reg.QueryValueEx = lambda h, n: (h[n], 1) if n in h else ("", 1)
        reg.SetValueEx = lambda h, n, _, kind, v: h.update({n: v})
        reg.DeleteValue = lambda h, n: h.pop(n)
        exe = r"C:\Program Files\Hue Sync BLE.exe"
        with patch.dict(sys.modules, winreg=reg), patch.dict(os.environ, HUESYNC_EXE=exe):
            self.assertFalse(system.autorun())
            system.autorun(True)
            self.assertEqual(list(k.values()), ['"' + exe + '" --tray'])
            self.assertTrue(system.autorun())
            system.autorun(False)
            self.assertFalse(system.autorun())

    def test_unbound_schedule_off(self):
        with tempfile.TemporaryDirectory() as d, patch("system.CONFIG", Path(d) / "config.json"):
            system.CONFIG.write_text(json.dumps({"sun": True, "dawn": True, "address": "bad"}))
            cfg = system.load_config()
            self.assertFalse(cfg["address"] or cfg["sun"] or cfg["dawn"])

    def test_language_and_exit_buttons(self):
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        with (
            tempfile.TemporaryDirectory() as d,
            patch("system.ROOT", Path(d)),
            patch("system.CONFIG", Path(d) / "prefs.json"),
            patch("wasapi.discover", return_value=[]),
            patch("system.autorun", return_value=False),
            patch("i18n.english", True),
        ):
            w = ui.Window(app, lambda: False)
            try:
                w.show()
                self.assertEqual(w.title.text(), "Music")
                w.city.setCurrentText("Berlin")
                self.assertEqual(w.cfg["city"], "Берлин")
                w.indicator.profile_box.setCurrentText("Smooth")
                self.assertEqual(w.indicator.cfg["center_ms"], 280)
                w.select_target(A, "Desk")
                w.bus.io.caps = {"power", "brightness"}
                w.bus.io.model = "LWB000"
                w.online = True
                w.refresh()
                self.assertFalse(w.applygrad.isEnabled() or w.music_views.button(1).isEnabled())
                for label, choice in [
                    ("Cancel", None),
                    ("Leave as is", "keep"),
                    ("Turn light off", "off"),
                ]:

                    def click():
                        box = app.activeModalWidget()
                        match = next((x for x in box.buttons() if x.text() == label), None)
                        match.click() if match else box.reject()

                    QTimer.singleShot(40, click)
                    with patch.object(w, "quit") as quit_method:
                        w.exitbtn.click()
                        self.assertEqual(w.bus.departure, choice)
                        self.assertEqual(quit_method.called, bool(choice))
                w.online = False
                w.sun_switch.setChecked(True)
                w.select_target(B, "New")
                self.assertFalse(w.cfg["sun"])
                self.assertTrue(w.music_views.button(1).isEnabled())
            finally:
                w.bus.departure = None
                w.quit()
                w.bus.worker.join(3)
                app.processEvents()
                w.deleteLater()
