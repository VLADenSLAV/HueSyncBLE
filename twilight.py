"""Smooth evening brightness with verified endpoints and a cancellable clock."""

import asyncio
import math
import time

from scene import parse_tlv

from colors import clip, custom, paint


def ramp_level(first, last, elapsed, duration):
    if duration <= 0 or elapsed >= duration:
        return last
    x = clip(elapsed / duration, 0, 1)
    return round(first + (last - first) * x)


async def power_at(io, current, target):
    """Prepare a new starting level and avoid an initial bright flash where possible."""
    if current != target:
        await io.send("scene", paint(b"", target, 0))
        try:
            await io.verify(level=target)
        except RuntimeError:
            if (await io.read())["power"]:
                raise
            await io.power(True)
            await io.brightness(target)
            return
    await io.power(True)


async def evening(controller, prev, options, clock=time.monotonic, pause=asyncio.sleep):
    io = controller.io
    colour = getattr(controller, "tone", custom)(options, "dusk")
    fade = options.get("fade", 0) * 60
    target = round(options.get("dusk_level", 45) * 2.54) if options.get("adjust_dusk") else prev["level"]
    if prev["power"] and not colour and target == prev["level"]:
        return "На закате лента уже была включена"
    if not fade and not colour and target == prev["level"]:
        controller.changed.emit(await io.power(True))
        return "Лента включена на закате"
    # Never leave a half-applied scene as the only copy of the user's old state.
    controller.mem.save(prev)
    try:
        first = prev["level"] if prev["power"] else min(2, target)
        level = first if fade else target
        if not prev["power"]:
            await power_at(io, prev["level"], level)
        elif not fade and target != prev["level"]:
            await io.brightness(target)
        if colour:
            if 7 in parse_tlv(bytes.fromhex(prev["color"])):
                await io.colour(bytes.fromhex(prev["color"]))
            await io.colour(colour)
        expected = colour.hex() if colour else prev["color"]
        s = await io.verify(power=1, level=level, color=expected)
        controller.changed.emit(s)
        if fade and target != first:
            start = clock()
            check = start
            report = -1
            while not controller.stop.is_set():
                io.check()
                elapsed = clock() - start
                new = ramp_level(first, target, elapsed, fade)
                remain = math.ceil(max(0, fade - elapsed) / 60)
                if remain != report:
                    controller.phase.emit(
                        f"Вечерний свет  ·  {round(level / 2.54)} %  ·  осталось {remain} мин"
                    )
                    report = remain
                if clock() - check >= 25:
                    state = await io.read()
                    if not state["power"] or abs(state["level"] - level) > 2:
                        controller.changed.emit(state)
                        controller.mem.file.unlink(missing_ok=True)
                        return "Плавный переход прерван внешней командой"
                    check = clock()
                if new != level:
                    await io.send("scene", paint(b"", new, 400))
                    level = new
                    controller.changed.emit(dict(s, level=new))
                if elapsed >= fade:
                    break
                await pause(min(0.5, fade - elapsed))
            controller.changed.emit(await io.verify(power=1, level=level, color=expected))
        controller.mem.save(prev, True)
        controller.mem.file.unlink(missing_ok=True)
        return (
            "Переход остановлен на текущей яркости"
            if controller.stop.is_set()
            else "Вечерний свет включён"
        )
    except Exception:
        await controller.restore()
        raise
