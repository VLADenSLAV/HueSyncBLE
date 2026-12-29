"""One BLE owner. Only the selected, paired Hue light may receive writes."""

import asyncio
import json
import logging
import os
from contextlib import contextmanager
from pathlib import Path

import strip
from scene import parse_tlv, xy_pair

from colors import (
    color_fields,
    lum,
    match,
    paint,
    palette_rounding,
    snapshot,
    validate,
)


def matches(state, fields):
    return all(match(state[k], v) if k == "color" else state[k] == v for k, v in fields.items())


class Mismatch(RuntimeError):
    """Every read succeeded, but at least one requested field did not settle."""

    def __init__(self, fields, state):
        self.state = state
        self.fields = fields
        self.different = {key for key, value in fields.items() if not matches(state, {key: value})}
        parts = []
        if "power" in self.different:
            parts.append("лента осталась выключена" if fields["power"] else "лента осталась включена")
        if "level" in self.different:
            parts.append(f"яркость {state['level']}/254 вместо {fields['level']}/254")
        if "color" in self.different:
            parts.append("не совпал градиент" if fields["color"].startswith("07") else "не совпал цвет")
        self.step = ""
        super().__init__(", ".join(parts) + ".")

    def __str__(self):
        return (self.step + " · " if self.step else "Проверка ленты · ") + super().__str__()


@contextmanager
def checking(step):
    try:
        yield
    except Mismatch as exc:
        if not exc.step:
            exc.step = step
            logging.warning("BLE %s | цель %s | получено %s", step, exc.fields, exc.state)
        raise


def store(file, obj):
    tmp = file.with_suffix(".new")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, file)


class Hue:
    address = ""
    model = ""
    caps = None
    fast = False
    client = None
    fields = None

    @property
    def online(self):
        return bool(self.client and self.fields and not self.drop.is_set() and self.client.is_connected)

    async def close(self):
        c, self.client = self.client, None
        self.fields = None
        if c:
            try:
                await asyncio.wait_for(c.disconnect(), 8)
            except Exception:
                logging.warning("Ошибка отключения", exc_info=True)

    async def open(self):
        if self.online:
            return
        from bleak import BleakClient, BleakScanner

        await self.close()
        link = {}
        dev = await strip.locate(BleakScanner, self.address, 15, link)
        opts = {"use_cached_services": False}
        addr = strip.address_type(dev)
        if addr:
            opts["address_type"] = addr
        self.drop = ev = asyncio.Event()
        c = self.client = BleakClient(
            dev, timeout=35, pair=False, winrt=opts, disconnected_callback=lambda _: ev.set()
        )
        try:
            await asyncio.wait_for(c.connect(), 40)
            fields = await strip.identify(c, ev, link, self.address)
            self.model = link["model"] or "Hue BLE"
            self.fields = fields
            self.caps = {"power"}
            if "brightness" in fields:
                try:
                    raw_level = await self.raw("brightness")
                    if len(raw_level) == 1 and 1 <= raw_level[0] <= 254:
                        self.caps.add("brightness")
                except Exception:
                    self.check()
                    logging.warning("Brightness unavailable", exc_info=True)
            # Only the known gradient model may use compound writes.
            if (
                self.model == "LCX004"
                and link["manufacturer"]
                and "brightness" in self.caps
                and {"scene", "brightness", "xy"} <= fields.keys()
                and "write" in fields["scene"].properties
            ):
                self.caps.update({"xy", "gradient"})
                self.fast = "write-without-response" in fields["scene"].properties
                try:
                    await self.read()
                except (ValueError, OSError, TimeoutError):
                    self.check()
                    self.fast = False
                    self.caps.difference_update({"xy", "gradient"})
                    logging.warning("Unrecognized combined scene, using dimmer only")
            else:
                self.fast = False
                # New gradient products may expose XY while a segmented scene is
                # active. Do not flatten a palette we cannot restore.
                gradient_id = strip.HUE_SERVICE.replace("-0000-", "-a007-")
                segmented = self.model.startswith("LCX") or any(
                    strip.uuid_text(ch.uuid) == gradient_id
                    for svc in c.services
                    for ch in svc.characteristics
                )
                if not segmented:
                    for key, tag in (("xy", 4), ("temp", 3)):
                        if key in fields:
                            try:
                                raw = await self.raw(key)
                                color_fields({tag: raw})
                            except Exception:
                                self.check()
                                continue
                            self.caps.add(key)
                            break
            await self.read()
        except BaseException:
            await self.close()
            raise

    def check(self):
        if not self.online:
            raise ConnectionError("Соединение с лентой потеряно")

    async def raw(self, key):
        return await strip.fresh_read(self.client, self.drop, self.fields[key])

    def require(self, *features):
        if self.caps is not None and not set(features) <= self.caps:
            raise RuntimeError(
                "Режим недоступен для этого устройства. Проверьте возможности в настройках."
            )

    def check_color(self, data):
        if data:
            self.require({3: "temp", 4: "xy", 7: "gradient"}[data[0]])

    async def read(self):
        self.check()
        if "gradient" in self.caps:
            return snapshot(await self.raw("scene"))
        power = await self.raw("power")
        level = await self.raw("brightness") if "brightness" in self.caps else bytes([254])
        if power not in (bytes([0]), bytes([1])) or len(level) != 1:
            raise ValueError("Нет состояния питания и яркости")
        color = b""
        for key, tag in (("xy", 4), ("temp", 3)):
            if key in self.caps:
                color = color_fields({tag: await self.raw(key)})
        return validate(dict(power=power[0], level=level[0], color=color.hex()))

    async def send(self, key, data, fast=False):
        self.check()
        if key not in ("power", "brightness", "scene", "xy", "temp"):
            raise ValueError("Характеристика")
        if key == "scene":
            tags = parse_tlv(data)
            if not tags or set(tags) - {2, 3, 4, 5, 7, 9}:
                raise ValueError("Поле управления")
            if self.caps is not None and "gradient" not in self.caps:
                if set(tags) - {2, 3, 4, 5} or not set(tags) & {2, 3, 4} or {3, 4} <= set(tags):
                    raise ValueError("Поле управления")
                commands = [
                    (k, tags[t]) for t, k in ((2, "brightness"), (3, "temp"), (4, "xy")) if t in tags
                ]
                for k, v in commands:
                    self.require(k)
                    if k == "brightness":
                        if len(v) != 1:
                            raise ValueError("Значение")
                        lum(v[0])
                    else:
                        color_fields({4 if k == "xy" else 3: v})
                for k, v in commands:
                    await self.send(k, v)
                return
            if len(data) > self.client.mtu_size - 3:
                raise RuntimeError("Слишком малый MTU для передачи градиента")
        elif key == "temp":
            color_fields({3: data})
        elif key == "xy":
            xy_pair(data.hex())
        elif len(data) != 1 or (key == "power" and data[0] > 1):
            raise ValueError("Значение")
        if key != "scene":
            self.require(key)
        if key == "brightness":
            lum(data[0])
        if fast and key != "scene":
            raise ValueError("Быстрый режим")
        await asyncio.wait_for(
            self.client.write_gatt_char(
                self.fields[key],
                data,
                response="write" in self.fields[key].properties and not (fast and self.fast),
            ),
            4,
        )
        self.check()

    async def verify(self, **fields):
        delays = (
            (0.09, 0.12, 0.30, 0.55)
            if len(fields) == 1 and "color" not in fields
            else (0.16, 0.32, 0.55)
        )
        # An acknowledged BLE write can still be in the firmware's transition.
        # Only a mismatch costs extra time. Never use cached attribute values.
        for attempt, wait in enumerate((*delays, 0.65), 1):
            await asyncio.sleep(wait)
            s = await self.read()
            if matches(s, fields):
                if attempt > 1:
                    logging.info("BLE подтверждено чтением %d · %s", attempt, sorted(fields))
                return s
        raise Mismatch(fields, s)

    async def power(self, on):
        await self.send("power", bytes([int(on)]))
        return await self.verify(power=int(on))

    async def brightness(self, value):
        await self.send("brightness", lum(value)[2:])
        return await self.verify(level=value)

    async def colour(self, data):
        await self.send("scene", paint(data))
        return await self.verify(color=data.hex())

    async def apply_tone(self, data, original, level, stop):
        """Apply a fixed user selection. Retry once only if the previous scene remains."""
        target = data.hex()
        fields = dict(power=1, level=level, color=target)
        for attempt in range(2):
            if not attempt:
                await self.send("scene", paint(data))
            elif data[0] == 4:
                await self.send("xy", parse_tlv(data)[4])
            else:
                await self.send("scene", paint(data, ms=0))
            try:
                return await self.verify(**fields)
            except Mismatch as exc:
                if exc.different != {"color"} or stop.is_set():
                    raise
                current = await self.read()
                if matches(current, fields):
                    return current
                if not matches(current, dict(power=1, level=level)):
                    raise Mismatch(fields, current) from exc
                observed = current["color"]
                logging.warning("Сцена · попытка %d · цель %s · ответ %s", attempt + 1, target, observed)
                if (
                    observed == exc.state["color"]
                    and observed != original
                    and palette_rounding(observed, target)
                ):
                    logging.info("Подтверждена округлённая палитра")
                    return current
                if attempt or not match(observed, original) or stop.is_set():
                    raise Mismatch(fields, current) from exc
                logging.info(
                    "Исходный цвет не изменился. Один повтор %s",
                    "XY" if data[0] == 4 else "без перехода",
                )


class Memory:
    def __init__(self, root):
        self.root = Path(root)
        self.bind("")

    def bind(self, address):
        self.address = strip.address_of(address) if address else ""
        suffix = "-" + self.address.replace(":", "") if address else ""
        self.file = self.root / ("restore" + suffix + ".json")
        self.manual = self.root / ("manual" + suffix + ".json")

    def save(self, s, manual=False):
        store(self.manual if manual else self.file, dict(address=self.address, state=validate(s)))

    def goal(self, manual=False):
        blob = json.loads((self.manual if manual else self.file).read_text(encoding="utf-8"))
        if blob["address"] != self.address:
            raise ValueError("Снимок другой ленты")
        return validate(blob["state"])

    async def restore(self, device, manual=False):
        if getattr(device, "address", "") != self.address:
            raise ValueError("Снимок другой ленты")
        goal = self.goal(manual)
        current = await device.read()
        # Live LCX004 runs restored brightness before switching the strip off.
        problem = None
        if bool(goal["color"]) != bool(current["color"]) or (
            device.caps is not None
            and "gradient" not in device.caps
            and goal["color"][:2] != current["color"][:2]
        ):
            raise ValueError("Повреждён снимок")
        if not match(current["color"], goal["color"]):
            try:
                current = await device.colour(bytes.fromhex(goal["color"]))
            except Exception as exc:
                problem = exc
        if current["level"] != goal["level"]:
            current = await device.brightness(goal["level"])
        if current["power"] != goal["power"]:
            current = await device.power(goal["power"])
        try:
            # A stream may still have an unacknowledged frame in flight. Always
            # sample again after it settles before deleting the recovery file.
            state = current if manual and matches(current, goal) else await device.verify(**goal)
        except Exception as exc:
            if problem:
                raise RuntimeError("Не удалось вернуть цвет. Выберите исходную сцену в Hue.") from exc
            raise
        (self.manual if manual else self.file).unlink(missing_ok=True)
        return state
