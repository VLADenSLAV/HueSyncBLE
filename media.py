"""Only RAM is used for screen pixels and WASAPI packets."""

import asyncio
import collections
import threading
import time

import analyzer
import numpy as np
import wasapi
from listening import Tail
from quick import FastTempo, QuickRhythm

from colors import clip, field, grad, paint, pair, palette
from spectrum import Spectrum

clock = time.perf_counter


class Capture:
    def __init__(self, source, cfg):
        self.source = source
        self.cfg = cfg
        self.queue = collections.deque(maxlen=12)
        self.bands = (0.0, 0.0, 0.0)
        self.halt = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self.run, name="Loopback", daemon=True)

    def run(self):
        try:
            outs = wasapi.discover()
            out = next((o for o in outs if (o.key == self.source if self.source else o.default)), None)
            if not out:
                raise RuntimeError("Выберите доступный аудиовыход в настройках.")
            with wasapi.loopback(out.key) as stream:
                a = analyzer.Analyzer(stream.fmt)
                prior = None
                self.ready.set()
                while not self.halt.is_set():
                    packet = stream.poll()
                    if not packet:
                        self.halt.wait(0.001)
                        continue
                    ns, n, flags, _, payload, *_ = packet
                    if prior and (ns - prior > 250_000_000 or flags & wasapi.DISCONTINUITY):
                        a.reset()
                        self.queue.clear()
                    prior = ns
                    a.kick.sensitivity = self.cfg["sensitivity"]
                    for row in a.push(analyzer.decode(stream.fmt, payload, n), ns / 1e6):
                        self.queue.append(row)
        except Exception as err:
            self.error = err
            self.ready.set()

    async def start(self):
        self.thread.start()
        if not await asyncio.to_thread(self.ready.wait, 7):
            raise TimeoutError("Нет ответа аудиоустройства")
        if self.error:
            raise self.error

    def close(self):
        self.halt.set()
        if self.thread.ident:
            self.thread.join(1)


def tracker():
    c = QuickRhythm(122, 1e13, auto=True, adaptive=True, focused=True, every=True)
    c.tempo = FastTempo()
    c.fast = True
    c.separation = 335
    c.support, c.hits, c.tempo.history, c.grid.events = Tail(), Tail(), Tail(), Tail()
    c.startup = False
    c.value = c.low
    c.previous_send = -1000
    return c


def music_level(c, tick, cfg):
    top = round(cfg["cap"] * 2.54)
    v = clip((tick["value"] - c.low) / c.limit, 0, 1)
    if cfg["intensity"] == 3:
        return max(1, round(top * (0.055 + 0.945 * v)))
    strength = (0.44, 0.73, 1.0)[cfg["intensity"]]
    return max(1, round(top * (0.14 + 0.70 * (1 - strength + strength * v))))


async def music(io, cap, cfg, stop, display):
    c = tracker()
    spectrum = Spectrum()
    lastcolor = b""
    lasttone = -1000.0
    pending_pulse = False
    start = clock()
    last = start - 0.150
    checked = start
    previous = None
    peak = -100
    hits = 0
    while not stop.is_set():
        io.check()
        if cap.error:
            raise cap.error
        now = clock()
        t = (now - start) * 1000
        c.accents_mode = cfg["soft"]
        if not c.accents_mode:
            c.accent_at = None
        c.direct_only = not cfg["predict"]
        c.comparison.requested = c.comparison.leads[0] = cfg["lead"] if cfg["predict"] else 0
        while cap.queue:
            try:
                r = cap.queue.popleft()
            except IndexError:
                break
            stamp = r["ms"] - start * 1000
            if stamp < 0 or t - stamp > 110:
                continue
            if stamp - c.latest > 300 and c.latest > 0:
                c.reset_gap(t)
            peak = r["peak"]
            spectrum.update(r, stamp, cfg["sensitivity"])
            c.observe(r, stamp)
        if t - c.latest > 180:
            peak = -100
        tick = c.decide(t)
        attack = tick["action"] in ("up", "hit", "boost")
        if attack:
            pending_pulse = True
        if not c.pulse_on:
            pending_pulse = False
        goal = spectrum.mix(music_level(c, tick, cfg), cfg, t, c.pulse_on)
        # Build XY packets only on iterations that can actually transmit one.
        can_write = now - last >= 0.130
        tone = spectrum.colour(cfg, t) if can_write and t - lasttone >= 480 else b""
        if tone == lastcolor:
            tone = b""
        changing = previous is None or abs(goal - previous) >= (3 if cfg.get("whole") else 1)
        # A predicted attack takes precedence over a cosmetic change.
        reserve = c.ready() and not c.pulse_on and 0 < c.due() - t < 132 and tick["action"] != "down"
        if (
            (changing or tone or pending_pulse or (tick["action"] == "down" and goal != previous))
            and can_write
            and not reserve
        ):
            if pending_pulse:
                hits += 1
            ms = (
                0
                if pending_pulse
                else (
                    100
                    if tick["action"] == "down" or not cfg.get("whole")
                    else (300, 200, 200, 100)[cfg["intensity"]]
                )
            )
            # The first colour is verified before using unacknowledged writes.
            first_tone = bool(tone and not lastcolor)
            await io.send("scene", paint(tone, goal, ms), not first_tone)
            if tone:
                if not lastcolor:
                    await io.verify(power=1, color=tone.hex())
                lastcolor, lasttone = tone, t
            previous, last = goal, now
            pending_pulse = False
        level = previous if previous is not None else goal
        if hasattr(cap, "bands"):
            cap.bands = spectrum.bands if t - spectrum.last < 200 else (0.0, 0.0, 0.0)
        if (
            now - checked > 24
            and not c.pulse_on
            and now - last > 0.115
            and (not c.ready() or c.due() - t > 120)
        ):
            state = await io.read()
            if not state["power"]:
                raise RuntimeError("Во время синхронизации питание отключено")
            checked = clock()
        display(level, round(60000 / c.period) if c.period and c.anchor is not None else 0, peak, hits)
        await asyncio.sleep(0.004)


def zones(image):
    """Five broad bands with black bars and dim backgrounds downweighted."""
    a = np.asarray(image, dtype=np.float32) / 255
    parts = np.array_split(a, 5, axis=1)
    colors = []
    for p in parts:
        weights = (0.005 + p.max(axis=2) ** 1.6)[:, :, None]
        colors.append((p * weights).sum(axis=(0, 1)) / weights.sum())
    luma = a @ np.array([0.2126, 0.7152, 0.0722])
    return np.array(colors), float(np.percentile(luma, 72) * 0.6 + luma.mean() * 0.4)


def render(colors, light, mode, cfg):
    def hexcolor(c):
        return "#" + "".join("%02x" % round(255 * float(x)) for x in c)

    if cfg["reverse"]:
        colors = colors[::-1]
    data = b""
    if light > 0.015:
        if mode == 1:
            data = field(4, pair(hexcolor(colors.mean(axis=0))))
        if mode == 2:
            data = grad(palette([hexcolor(c) for c in colors]))
    scaled = clip(light * 1.65 * 2 ** ((cfg["screen_gain"] - 50) / 55), 0, 1)
    k = (0.36, 0.68, 1.0, 1.0)[cfg["screen_intensity"]]
    level = max(1, round(cfg["screen_cap"] * 2.54 * (0.10 + 0.85 * (k * scaled + (1 - k) * 0.55))))
    if cfg["screen_intensity"] == 3:
        level = max(1, round(cfg["screen_cap"] * 2.54 * (0.04 + 0.96 * scaled)))
    return data, level


async def screen(io, frames, cfg, stop, display):
    prev = colors = lastdata = None
    light = 0.0
    checked = clock()
    start = clock()
    due = 0
    i = 0
    mode = cfg["style"]
    while not stop.is_set():
        io.check()
        now = clock()
        if frames and now >= due:
            ts, pixels = frames[-1]
            if ts < start or now - ts > 2:
                if now - max(start, ts) > 4:
                    raise RuntimeError("Захват экрана прерван")
            else:
                if pixels is None:
                    raise RuntimeError("Монитор недоступен для захвата")
                new, l = zones(pixels)
                alpha = (0.32, 0.54, 0.78, 1.0)[cfg["screen_intensity"]]
                colors = new if colors is None else alpha * new + (1 - alpha) * colors
                light = l if prev is None else alpha * l + (1 - alpha) * light
                data, level = render(colors, light, mode, cfg)
                if data != lastdata or prev is None or abs(level - prev) >= 3:
                    await io.send("scene", paint(data, level, 200 if alpha < 0.4 else 100), True)
                    i += 1
                    if data and lastdata is None:
                        await io.verify(color=data.hex())
                    lastdata = data or lastdata
                    prev = level
                display(level, 0, -100, i)
                due = clock() + (0.24 if mode == 2 else 0.18)
        if now - checked > 25:
            s = await io.read()
            if not s["power"]:
                raise RuntimeError("Лента выключена")
            checked = clock()
        if not frames and now - start > 5:
            raise RuntimeError("Не поступают кадры")
        await asyncio.sleep(0.035)
