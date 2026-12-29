"""Hue Zones 1.2.4 integrated with the app's single BLE worker and recovery file."""

import asyncio
import logging
import re
from time import perf_counter as clock

import strip
from observations import uuid_text
from scene import parse_tlv

import zone_audio as audio
import zone_motion as motion
import zone_plan as plan
from zone_beat import Rhythm


class Stopped(Exception):
    pass


def profile_fields(services):
    light = [s for s in services if uuid_text(s.uuid) == strip.HUE_SERVICE]
    if len(light) != 1 or any(
        uuid_text(s.uuid) == "ae58ce09-0000-4e57-9038-782ba6192bf7" for s in services
    ):
        raise RuntimeError("Неоднозначный профиль ленты. Индикатор недоступен.")
    fields = {}
    for key in ("0001", "A001", "A007", "A003", "A004"):
        uid = strip.HUE_SERVICE.replace("-0000-", "-" + key.lower() + "-")
        found = [c for c in light[0].characteristics if uuid_text(c.uuid) == uid]
        if len(found) != 1 or "read" not in found[0].properties:
            raise RuntimeError("Нет подтверждения профиля индикатора · " + key)
        fields[key] = found[0]
    fields["fw"] = strip.single_field(services, strip.DEVICE_INFO, uuid_text("2a28"))
    return fields


def check_profile(data, mtu):
    caps = parse_tlv(data["0001"])
    mask = int.from_bytes(caps.get(8, b"")[:4], "little")
    window = data["A007"]
    if (
        mtu < 47
        or not caps.get(3, b"")
        or not caps[3][0] & 8
        or not mask & 1
        or data["fw"].rstrip(b"\0") != b"1.163.5"
        or window not in (b"\x48", b"\x48\0")
        or len(data["A001"]) not in (1, 2)
        or not any(data["A001"])
        or any(data[k] not in (b"\0", b"\1") for k in ("A003", "A004"))
    ):
        raise RuntimeError(
            "Для индикатора нужен проверенный профиль LCX004 1.163.5 с градиентом и MTU от 47."
        )
    return int.from_bytes(data["A001"], "little"), mask


class Session:
    def __init__(self, owner):
        self.owner = owner
        self.io = owner.io
        self.phase = owner.phase.emit
        self.cap = audio.Capture(owner.cfg["output"] or None)
        self.fast = False
        self.fine = False
        self.soft = False
        self.instant = False
        self.count = 0
        self.checked = 0
        self.wrote = False

    @property
    def settings(self):
        return self.owner.cfg["zones"]

    def check(self):
        if self.owner.stop.is_set():
            raise Stopped
        self.io.check()
        self.cap.check()

    async def preflight(self):
        self.phase("Проверяю поддержку индикатора…")
        io = self.io
        fields = profile_fields(list(io.client.services))
        read = {}
        for _ in range(2):
            for key, field in fields.items():
                self.check()
                value = await strip.fresh_read(io.client, io.drop, field)
                if read.setdefault(key, value) != value:
                    raise RuntimeError("Изменились параметры ленты. Индикатор не запущен.")
        self.pixels, self.mask = check_profile(read, io.client.mtu_size)
        self.fast = io.fast and io.fields["scene"].max_write_without_response_size >= 44
        logging.info(
            "Индикатор · LCX004 · пиксели %d · маска %d · MTU %d",
            self.pixels,
            self.mask,
            io.client.mtu_size,
        )

    async def wait_sound(self):
        self.phase("Открываю аудиовыход индикатора…")
        self.cap.start()
        start = clock()
        while not self.cap.ready.is_set():
            self.check()
            if clock() - start >= 8:
                raise RuntimeError("Нет ответа аудиовыхода.")
            await asyncio.sleep(0.035)
        self.check()
        await self.preflight()
        self.phase("Ожидаю звук Windows. Включите музыку…")
        start = clock()
        while True:
            self.check()
            if self.cap.seen >= 0.15 and clock() - self.cap.last_music < 0.16:
                return
            if clock() - start >= 45:
                raise RuntimeError(
                    "Звук не появился за 45 с. Проверьте выбранный выход. Свет не менялся."
                )
            await asyncio.sleep(0.025)

    async def snapshot(self):
        io = self.io
        self.check()
        prev = await io.read()
        tags = parse_tlv(bytes.fromhex(prev["color"]))
        if 7 in tags and not self.mask & (1 << (tags[7][1] // 2)):
            raise RuntimeError("Лента не подтверждает режим исходного градиента.")
        for key, field in (("power", "power"), ("brightness", "level")):
            self.check()
            if await strip.fresh_read(io.client, io.drop, io.fields[key]) != bytes([prev[field]]):
                raise RuntimeError("Состояние ленты изменилось. Повторите запуск.")
        if await io.read() != prev:
            raise RuntimeError("Выберите статичную сцену перед запуском индикатора.")
        self.check()
        return prev

    async def send(self, pic, fast):
        self.check()
        if len(pic.command) != 44 or not self.mask & (1 << (pic.mode // 2)):
            raise RuntimeError("Неподдерживаемый рисунок индикатора")
        self.wrote = True
        await self.io.send("scene", pic.command, fast=fast)

    async def confirm(self, pic, delay):
        for wait in (delay, 0.17, 0.28):
            await asyncio.sleep(wait)
            self.check()
            actual = await self.io.read()
            if not actual["power"]:
                raise RuntimeError("Лента выключена во время работы индикатора.")
            if actual == pic.state():
                self.checked += 1
                return True
        logging.warning("Индикатор · цель %s · получено %s", pic.state(), actual)
        return False

    async def probe(self, pic, fast=False):
        try:
            await self.send(pic, fast)
        except Exception as exc:
            if not re.search(r"Protocol Error 0x(?:06|0[Dd]|13):", str(exc)) and getattr(
                exc, "error_code", None
            ) not in (6, 13, 19):
                raise
            self.check()
            logging.warning("Индикатор · отклонён пробный рисунок %s", pic.pattern)
            return False
        return await self.confirm(pic, pic.fade / 1000 + 0.10)

    async def pilot(self, prev):
        self.phase("Проверяю палитру и границы шкалы…")
        io = self.io
        cfg = self.settings
        level = motion.brightness(cfg)
        if not prev["power"]:
            if prev["level"] > level:
                await io.brightness(level)
            self.check()
            await io.power(True)
            await asyncio.sleep(0.30)
        self.check()
        layout = cfg["layout"]
        reverse = cfg["reverse"] and layout == plan.EDGE

        def frame(bars, fine=False, fade=100, soft=False, side=layout, flip=reverse):
            return plan.picture(side, bars, flip, style, fade, fine, soft, tuple(cfg["palette"]), level)

        for style in (plan.SEGMENTS, plan.SMOOTH):
            if self.mask & (1 << (style // 2)) and await self.probe(frame(1)):
                break
        else:
            raise RuntimeError("Лента не подтвердила палитру индикатора.")
        self.fast = self.fast and await self.probe(frame(2), True)
        self.fine = self.pixels == 16 and style == plan.SEGMENTS
        if self.fine:
            # Verify all window sizes and shifts, including the mirrored ones,
            # before allowing live changes of direction or scale.
            for n, flip in [(5, False), (6, False), (7, False), (8, False), (8, True), (6, True)]:
                if not await self.probe(frame(n, True, side=plan.EDGE, flip=flip)):
                    self.fine = False
                    break
        use_fine = self.fine and cfg["fine"]
        self.soft = await self.probe(frame(3, use_fine, 0, True))
        first = frame(3, use_fine, 0)
        self.instant = await self.probe(first)
        if not self.instant:
            self.soft = False
            first = frame(2, use_fine)
            if not await self.probe(first):
                raise RuntimeError("Не удалось подтвердить начальный рисунок.")
        logging.info(
            "Индикатор · быстрый %s · шкала 16 %s · переход 0 %s · кромка %s",
            self.fast,
            self.fine,
            self.instant,
            self.soft,
        )
        return first

    def status(self, cfg):
        notes = []
        if not self.fine and cfg["fine"]:
            notes.append("шкала 9")
        if not self.instant and not min(cfg["rise"], cfg["fall"]):
            notes.append("переход от 100 мс")
        if cfg["soft"] and not self.soft:
            notes.append("без мягкой кромки")
        if not self.fast:
            notes.append("запись с ответом")
        self.phase("Индикатор активен" + (" · " + ", ".join(notes) if notes else ""))

    async def stream(self, first):
        move = motion.Motion(first, instant=self.instant, soft=self.soft)
        last_check = clock()
        rhythm = Rhythm(last_check)
        self.pulses = rhythm.pulses
        last_cfg = None
        last_ui = 0
        pending = False
        self.phase("Музыка активна")
        while True:
            self.check()
            now = clock()
            cfg = self.settings
            edited = cfg is not last_cfg
            if edited:
                self.cap.sensitivity = 60 + cfg["gain"] * 5
                self.status(cfg)
                logging.info("Индикатор · %s · %s", motion.profile(cfg), cfg)
                last_cfg = cfg
            silent = now - self.cap.last_music
            if cfg["quiet"] and silent >= cfg["quiet"]:
                return "Пауза в звуке. Исходный свет восстановлен."
            frame = self.cap.latest
            value = audio.intensity(frame, now, cfg["gain"])
            value = rhythm.shape(self.cap.rows, now, value, cfg, silent < 0.16)
            pic = move.choice(now, value, silent < 0.36, cfg, self.fine)
            if pic != move.last and not edited and silent < 0.16 and pic.layout == move.last.layout:
                spacing = cfg["edge_ms" if pic.layout == plan.EDGE else "center_ms"] / 1000
                if rhythm.reserve(
                    now, max(spacing, pic.fade / 1000, 1 / (plan.RATE if self.fast else 6))
                ):
                    pic = move.last
            sent = pic != move.last
            if sent:
                pending |= (pic.layout, pic.reverse, pic.fine) != (
                    move.last.layout,
                    move.last.reverse,
                    move.last.fine,
                )
                stamp = clock()
                await self.send(pic, self.fast)
                move.commit(pic, stamp, cfg, self.fast)
                self.count += 1
            if sent or now - last_ui >= 0.06:
                self.owner.zone_frame = (pic, value, tuple(cfg["palette"]))
                self.owner.zone_rhythm = (rhythm.bands, rhythm.bpm)
                self.owner.display(pic.level, rhythm.bpm, frame.peak, self.count)
                last_ui = now
            age = clock() - last_check
            if ((pending and age >= 1) or age >= 10) and (
                (clock() >= move.fade_end and (sent or now >= move.due)) or age >= 11
            ):
                if not await self.confirm(pic, max(0.02, move.fade_end - clock() + 0.02)):
                    if not self.fast:
                        raise RuntimeError("Лента перестала подтверждать рисунок.")
                    self.fast = False
                    self.status(cfg)
                    stamp = clock()
                    await self.send(pic, False)
                    move.commit(pic, stamp, cfg, False)
                    if not await self.confirm(pic, pic.fade / 1000 + 0.06):
                        raise RuntimeError("Повторная проверка индикатора не прошла.")
                pending = False
                last_check = clock()
            # No backlog. After a delayed read use a fresh sample immediately.
            due = min(now + 0.012, move.due) if now < move.due else now + 0.012
            if rhythm.deadline is not None:
                due = min(due, rhythm.deadline)
            await asyncio.sleep(max(0, due - clock()))

    async def run(self):
        dirty = False
        message = "Запуск отменён"
        try:
            await self.wait_sound()
            prev = await self.snapshot()
            self.owner.changed.emit(prev)
            self.owner.mem.save(prev)
            dirty = True
            self.check()
            first = await self.pilot(prev)
            message = await self.stream(first)
        except Stopped:
            message = "Индикатор остановлен. Исходный свет восстановлен." if dirty else "Запуск отменён"
        finally:
            self.owner.zone_frame = None
            self.owner.zone_rhythm = None
            logging.info("Ритм индикатора · %s", dict(getattr(self, "pulses", {})))
            try:
                self.cap.close()
            except Exception:
                logging.exception("Ошибка завершения захвата звука")
            logging.info(
                "Индикатор · команд %d · проверок %d · звук %s", self.count, self.checked, self.cap.info
            )
            if dirty:
                if self.wrote:
                    await asyncio.sleep(0.42)
                await self.owner.finish_stream()
                if self.owner.departure:
                    message = "Синхронизация остановлена."
        return message
