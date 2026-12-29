"""Serialized BLE operations on a dedicated MTA event loop."""

import asyncio
import collections
import logging
import queue
import threading

import strip
import wasapi
from PySide6.QtCore import QObject, Signal
from scene import parse_tlv

import device
import media
import zone_session
from colors import custom, lum, match, paint
from presets import CATALOG
from twilight import evening, power_at


class Controller(QObject):
    phase = Signal(str)
    finished = Signal(str, bool, str)
    changed = Signal(object)
    connected = Signal(bool)
    outputs = Signal(object)
    scanned = Signal(object, str)
    closing = Signal()

    def __init__(self, root, cfg):
        super().__init__()
        self.cfg = cfg
        self.io = device.Hue()
        self.mem = device.Memory(root)
        self.bind(cfg.get("address", ""))
        self.frames = collections.deque(maxlen=1)
        self.capture = None
        self.zone_frame = None
        self.zone_rhythm = None
        self.stats = (0, 0, -100, 0)
        self.jobs = queue.SimpleQueue()
        self.worker_loop = None
        self.departure = None
        self.exit_error = False
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.loop, name="Hue BLE", daemon=True)

    def bind(self, address):
        if getattr(self, "worker_loop", None) and self.io.online:
            raise RuntimeError("Сначала отключите устройство")
        self.mem.bind(address)
        self.io.address = self.mem.address
        self.io.model = ""
        self.io.caps = None

    def ensure_mode(self, key, arg):
        cfg = self.cfg
        io = self.io
        if key == "screen":
            io.require("brightness")
            if cfg["style"]:
                io.require("gradient" if cfg["style"] == 2 else "xy")
        if key == "music":
            io.require("brightness")
            if cfg.get("music_view"):
                io.require("gradient")
            elif cfg.get("music_style") in (3, 5):
                io.require("xy")
            else:
                io.check_color(self.tone(cfg, "music"))
        if key == "sun":
            cfg = arg or cfg
            if cfg.get("adjust_dusk") or cfg.get("fade"):
                io.require("brightness")
            io.check_color(self.tone(cfg, "dusk"))

    def tone(self, cfg, group):
        if (group, cfg.get(group + "_style")) in (("music", 4), ("dusk", 3)):
            return self.preset_color(CATALOG[cfg[group + "_preset"]])
        return custom(cfg, group)

    def preset_color(self, preset):
        if self.io.caps is not None and "gradient" not in self.io.caps:
            return preset.tone(2)
        return preset.scene()

    def loop(self):
        try:
            asyncio.run(self.main())
        finally:
            self.worker_loop = None

    def post(self, key, arg=None):
        """Allow submissions even before the MTA thread has started."""
        self.jobs.put((key, arg))
        loop = self.worker_loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self.ready.set)

    def display(self, *stats):
        self.stats = stats

    async def main(self):
        self.ready = asyncio.Event()
        self.worker_loop = asyncio.get_running_loop()
        while True:
            self.ready.clear()
            try:
                key, arg = self.jobs.get_nowait()
            except queue.Empty:
                if self.io.client and not self.io.online:
                    await self.io.close()
                    self.connected.emit(False)
                try:
                    async with asyncio.timeout(0.75 if self.io.client else None):
                        await self.ready.wait()
                except TimeoutError:
                    pass
                continue
            if key == "quit":
                await self.shutdown()
                self.closing.emit()
                return
            if key == "scan":
                try:
                    self.scanned.emit(await strip.scan(), "")
                except Exception:
                    logging.exception("Bluetooth scan")
                    self.scanned.emit([], "Ошибка поиска. Проверьте Bluetooth в Windows.")
                continue
            if key == "outputs":
                try:
                    self.outputs.emit(wasapi.discover())
                except Exception:
                    logging.warning("Аудиоустройства недоступны", exc_info=True)
                continue
            try:
                message = await self.action(key, arg)
                success = True
            except Exception as exc:
                success = False
                logging.exception("Ошибка в режиме %s", key)
                message = str(exc).strip() or (
                    "Истекло время ожидания Bluetooth"
                    if isinstance(exc, TimeoutError)
                    else type(exc).__name__
                )
                if self.mem.file.exists():
                    message += " Снимок сохранён. Нажмите «Восстановить»."
                if not (
                    key == "music"
                    and isinstance(exc, device.Mismatch)
                    and self.io.online
                    and not self.mem.file.exists()
                ):
                    await self.io.close()
            self.frames.clear()
            self.stats = (0, 0, -100, 0)
            self.connected.emit(self.io.online)
            self.finished.emit(key, success, message)

    async def shutdown(self):
        try:
            if self.departure == "off":
                # Never reconnect to another device during shutdown.
                self.io.check()
                await self.io.power(False)
        except Exception:
            self.exit_error = True
            logging.exception("Could not verify power-off before exit")
        finally:
            await self.io.close()

    async def finish_stream(self):
        if self.departure in {"keep", "off"} and self.io.online:
            # Leave the last frame in place. Keep the pre-sync scene available
            # through Restore scene without leaving a pending recovery lock.
            self.mem.file.replace(self.mem.manual)
        else:
            await self.restore()

    async def connect(self):
        if not self.io.online:
            self.phase.emit("Проверяю устройство Hue…")
            await self.io.open()
            self.connected.emit(True)

    async def restore(self, manual=False):
        self.phase.emit("Возвращаю исходный свет…")
        for attempt in range(2):
            try:
                await self.connect()
                with device.checking("Возврат света"):
                    self.changed.emit(await self.mem.restore(self.io, manual))
                return
            except Exception:
                if attempt or self.io.online:
                    raise
                await self.io.close()
                await asyncio.sleep(1)

    async def action(self, key, arg):
        io = self.io
        if key == "disconnect":
            await io.close()
            return "Соединение закрыто"
        if key == "restore":
            await self.restore(not self.mem.file.exists())
            return "Состояние восстановлено и проверено"
        if self.mem.file.exists() and key != "connect":
            raise RuntimeError("Сначала завершите восстановление.")
        # Both controls carry absolute targets on an already verified connection.
        # Never replay a stale edit on a new connection, or echo a pre-write read.
        if key == "brightness":
            io.check()
            await io.send("scene", paint(b"", arg, 0))
            self.changed.emit(await io.verify(level=arg))
            return "Яркость подтверждена"
        if key == "power":
            if type(arg) is not bool:
                raise ValueError("Укажите состояние питания")
            io.check()
            self.changed.emit(await io.power(arg))
            return "Лента включена" if arg else "Лента выключена"
        was_online = io.online
        await self.connect()
        prev = await io.read()
        self.changed.emit(prev)
        if key == "connect":
            return "Устройство подключено"
        if self.stop.is_set():
            return "Отменено"
        self.ensure_mode(key, arg)
        if key in ("music", "screen"):
            return await self.sync(key, prev)
        if key in ("sun", "dawn"):
            try:
                if key == "dawn":
                    if prev["power"]:
                        self.changed.emit(await io.power(False))
                        return "Лента выключена на восходе"
                    return "На восходе лента уже была выключена"
                return await evening(self, prev, arg or self.cfg)
            finally:
                if not was_online:
                    await io.close()
        if key in ("colour", "preset"):
            target = None
            if key == "preset":
                name, with_level = arg
                scene = CATALOG[name]
                data = self.preset_color(scene)
                if with_level:
                    target = scene.level
            else:
                data = arg
            io.check_color(data)
            if target is not None:
                io.require("brightness")
            goal = dict(color=data.hex(), power=1, level=target if target is not None else prev["level"])
            if device.matches(prev, goal):
                return "Этот свет уже установлен"
            self.mem.save(prev)
            try:
                if not prev["power"]:
                    await power_at(io, prev["level"], min(target or prev["level"], prev["level"]))
                elif target is not None and target < prev["level"]:
                    await io.brightness(target)
                with device.checking("Сцена «" + name + "»" if key == "preset" else "Ручной цвет"):
                    level = min(prev["level"], goal["level"])
                    state = await io.apply_tone(data, prev["color"], level, self.stop)
                    goal["color"] = state["color"]
                if target is not None and target > prev["level"]:
                    state = await io.brightness(target)
                self.changed.emit(state if device.matches(state, goal) else await io.verify(**goal))
                self.mem.save(prev, True)
                self.mem.file.unlink(missing_ok=True)
            except Exception:
                await self.restore()
                raise
            return (
                f"Сцена «{name}» применена" if key == "preset" else "Цвет подтверждён"
            ) + ". Можно вернуть предыдущую сцену."
        raise ValueError("Неизвестный режим")

    async def music_base(self, prev, base):
        """A wake-up can finish after the power flag changes. Check before streaming."""
        io = self.io
        original = prev["color"]
        if not prev["power"]:
            self.phase.emit("Включаю ленту…")
            with device.checking("Включение перед музыкой"):
                await io.power(True)
                if self.stop.is_set():
                    return
                await asyncio.sleep(0.30)
                await io.verify(power=1, color=original)
        if self.stop.is_set():
            return
        self.phase.emit("Проверяю стартовую яркость…")
        expected = dict(power=1, level=base, color=original)
        with device.checking("Стартовая яркость"):
            await io.send("scene", paint(b"", base, 100))
            try:
                await io.verify(**expected)
            except device.Mismatch as exc:
                # Only a missing level is eligible for the independent dimmer.
                # Never resend power or a colour as part of this retry.
                if exc.different != {"level"} or self.stop.is_set():
                    raise
                current = await io.read()
                if device.matches(current, expected) or self.stop.is_set():
                    return
                if not device.matches(current, dict(power=1, color=original)):
                    raise device.Mismatch(expected, current) from exc
                logging.warning(
                    "music · уровень %d вместо %d, повтор через 0003", current["level"], base
                )
                self.phase.emit("Повторяю через отдельный регулятор яркости…")
                await io.send("brightness", lum(base)[2:])
                await io.verify(**expected)

    async def music_session(self, cap, prev):
        cfg = self.cfg
        io = self.io
        base = round(cfg["cap"] * 2.54 * 0.25)
        style = cfg.get("music_style", 0)
        original = prev["color"]
        logging.info(
            "music · запуск · цвет %d · сцена %s · уровень %d · до старта %s",
            style,
            cfg.get("music_preset") if style in (4, 5) else "—",
            base,
            prev,
        )
        await self.music_base(prev, base)
        if self.stop.is_set():
            return
        tone = self.tone(cfg, "music")
        changing = style and not (tone and match(tone.hex(), original))
        active = False
        try:
            if changing and 7 in parse_tlv(bytes.fromhex(original)):
                self.phase.emit("Проверяю запись исходной палитры…")
                with device.checking("Исходный градиент"):
                    await io.send("scene", paint(bytes.fromhex(original)))
                    await io.verify(power=1, level=base, color=original)
            if self.stop.is_set():
                return
            if changing and tone:
                self.phase.emit("Проверяю выбранную сцену…")
                with device.checking("Цвет для музыки"):
                    confirmed = await io.apply_tone(tone, original, base, self.stop)
                    logging.info(
                        "music · цвет подтверждён · цель %s · ответ %s", tone.hex(), confirmed["color"]
                    )
            if self.stop.is_set():
                return
            active = True
            self.phase.emit("Музыка активна")
            with device.checking("Первый цвет по частотам"):
                await media.music(io, cap, cfg, self.stop, self.display)
        except device.Mismatch as exc:
            # A requested colour can be unsupported. Require a verified original
            # palette before continuing. Never modify the saved style.
            if self.stop.is_set():
                return
            if not changing or exc.different != {"color"} or not exc.state["power"]:
                raise
            with device.checking("Проверка исходной сцены"):
                current = await io.read()
                if not current["power"]:
                    raise device.Mismatch({"power": 1}, current)
                # The first frequency-dependent colour may include a new level.
                level = current["level"] if active else base
                if not match(current["color"], original):
                    if self.stop.is_set():
                        return
                    self.phase.emit("Возвращаю исходную палитру для светомузыки…")
                    await io.colour(bytes.fromhex(original))
                await io.verify(power=1, level=level, color=original)
            if self.stop.is_set():
                return
            logging.warning("music · %s · исходная сцена сохранена, только яркость", exc)
            if not active:
                self.phase.emit("Музыка активна")
            self.phase.emit("Цвет не подтверждён. Сохранена исходная палитра, меняется только яркость.")
            levels = collections.ChainMap({"music_style": 0}, cfg)
            await media.music(io, cap, levels, self.stop, self.display)

    async def sync(self, key, prev):
        if key == "music" and self.cfg.get("music_view") == 1:
            return await zone_session.Session(self).run()
        cap = None
        cfg = self.cfg
        io = self.io
        dirty = False
        try:
            if key == "music":
                self.phase.emit("Подключаю аудиовыход…")
                cap = media.Capture(cfg["output"], cfg)
                await cap.start()
                self.capture = cap
                if not self.stop.is_set():
                    # The audio endpoint may take several seconds to open.
                    prev = await io.read()
                    self.changed.emit(prev)
            if self.stop.is_set():
                return "Запуск отменён"
            self.mem.save(prev)
            dirty = True
            if cap:
                await self.music_session(cap, prev)
            else:
                if not prev["power"]:
                    await io.power(True)
                if cfg["style"] and 7 in parse_tlv(bytes.fromhex(prev["color"])):
                    self.phase.emit("Проверяю запись исходной палитры…")
                    await io.colour(bytes.fromhex(prev["color"]))
                if self.stop.is_set():
                    return "Запуск отменён"
                base = round(cfg["screen_cap"] * 2.54 * 0.25)
                await io.send("scene", paint(b"", base, 200))
                await io.verify(level=base, color=prev["color"])
                if not self.stop.is_set():
                    self.phase.emit("Экран активен")
                    await media.screen(io, self.frames, cfg, self.stop, self.display)
        finally:
            try:
                if cap:
                    self.capture = None
                    cap.close()
            finally:
                if dirty:
                    await self.finish_stream()
        if self.departure:
            return "Синхронизация остановлена."
        return "Синхронизация завершена. Исходный свет восстановлен."
