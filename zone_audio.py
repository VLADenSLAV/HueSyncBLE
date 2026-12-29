"""Loopback level estimation. Audio never leaves the capture thread."""

import math
import threading
from collections import deque
from dataclasses import dataclass

import analyzer
import wasapi


class SoundError(RuntimeError):
    pass


def measure(fmt, payload, frames):
    """Measure power across channels without cancelling anti-phase stereo."""
    if payload is None:
        return -100.0, -100.0
    if len(payload) != fmt.block * frames or frames <= 0:
        raise SoundError("Неполный аудиопакет Windows")
    if fmt.encoding == "Float":
        values = memoryview(payload).cast("f" if fmt.bits == 32 else "d")
        scale = 1.0
    elif fmt.bits == 24:
        values = [
            int.from_bytes(payload[i : i + 3], "little", signed=True) for i in range(0, len(payload), 3)
        ]
        scale = 1.0 / 8388608
    elif fmt.bits == 8:
        values = [n - 128 for n in payload]
        scale = 1.0 / 128
    else:
        values = memoryview(payload).cast("h" if fmt.bits == 16 else "i")
        scale = 2.0 ** (1 - fmt.bits)
    power = math.sumprod(values, values) * scale * scale / len(values)
    peak = max(abs(min(values)), abs(max(values))) * scale
    if not math.isfinite(power) or peak > 64:
        raise SoundError("Некорректный уровень звука Windows")
    return 10 * math.log10(max(1.0e-10, power)), 20 * math.log10(max(1.0e-5, peak))


def bound(v):
    return min(1.0, max(0.0, v))


@dataclass(frozen=True)
class Sample:
    stamp: float = -1e9
    rms: float = -100.0
    peak: float = -100.0
    level: float = 0.0
    audible: bool = False


class Envelope:
    """Track recent dynamics of the whole mix, with a fast upward edge."""

    def __init__(self):
        self.history = deque(maxlen=240)
        self.last = -1e9
        self.last_music = -1e9
        self.collect = -1e9
        self.value = 0.0
        self.avg = None
        self.low = -32.0
        self.high = -13.0

    def update(self, t, rms, peak):
        if t - self.last > 0.3:
            self.value = 0.0
        dt = min(0.05, max(0.001, t - self.last))
        self.last = t
        audible = rms > -68 and peak > -60
        if not audible:
            self.value = max(0, self.value - dt * 4.8)
            return Sample(t, rms, peak, self.value, False)
        if t - self.last_music > 1.5:
            self.history.clear()
            self.avg = None
        self.last_music = t
        # A peak helps short accents; rms dominates sustained material.
        energy = rms + 0.24 * min(15.0, max(0.0, peak - rms))
        if self.avg is None:
            self.avg = energy
            self.low, self.high = energy - 5.0, energy + 5.0
        if t - self.collect >= 0.019:
            self.history.append(energy)
            self.collect = t
            if len(self.history) >= 12:
                arr = sorted(self.history)
                low, high = arr[round(0.12 * (len(arr) - 1))], arr[round(0.94 * (len(arr) - 1))]
                center = (low + high) * 0.5
                span = max(6.0, high - low)
                self.low, self.high = center - 0.5 * span, center + 0.5 * span
        accent = bound((energy - self.avg) / 7.0)
        self.avg += (energy - self.avg) * (1.0 - math.exp(-dt / 0.24))
        body = bound(0.12 + 0.74 * (energy - self.low) / (self.high - self.low))
        target = bound((body + 0.18 * accent) * bound((rms + 68) / 21.0))
        # Rise within one audio block, release over approximately two BLE periods.
        self.value = max(target, self.value - 3.75 * dt)
        return Sample(t, rms, peak, self.value, True)


class Capture:
    def __init__(self, source=None):
        self.source = source
        self.halt = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.latest = Sample()
        self.rows = deque(maxlen=12)
        self.sensitivity = 60
        self.last_music = -1e9
        self.seen = 0
        self.info = dict(packets=0, stale=0, breaks=0)
        self.worker = threading.Thread(target=self._run, name="Zones WASAPI", daemon=True)

    def start(self):
        self.worker.start()

    def close(self):
        self.halt.set()
        if self.worker.is_alive():
            self.worker.join(timeout=1.5)

    def check(self):
        if self.error:
            raise self.error
        if self.ready.is_set() and not self.worker.is_alive():
            raise SoundError("Захват звука завершился")

    def _run(self):
        try:
            outputs = wasapi.discover()
            out = next(
                (x for x in outputs if (x.key == self.source if self.source else x.default)), None
            )
            if out is None:
                raise SoundError(
                    "Аудиовыход недоступен. Проверьте источник звука в разделе «Индикатор»."
                )
            self.name = out.name
            with wasapi.loopback(out.key) as stream:
                fmt = stream.fmt
                env = Envelope()
                fft = analyzer.Analyzer(fmt)
                prior = None
                reset = False
                self.info.update(format=fmt.label, **stream.info)
                self.ready.set()
                while not self.halt.is_set():
                    packet = stream.poll()
                    if not packet:
                        self.halt.wait(0.002)
                        continue
                    ns, n, flags, pos, payload, native, _ = packet
                    self.info["packets"] += 1
                    if flags & wasapi.DISCONTINUITY:
                        self.info["breaks"] += 1
                        env.value = 0.0
                    if native and pos and not flags & wasapi.BAD_TIME:
                        age = (native - pos * 100) * 1.0e-9 - n / fmt.rate
                        if age > 0.14:
                            self.info["stale"] += 1
                            continue
                    if flags & wasapi.DISCONTINUITY or (prior is not None and ns - prior > 250_000_000):
                        fft.reset()
                        self.rows.clear()
                        reset = True
                    prior = ns
                    fft.kick.sensitivity = self.sensitivity
                    for row in fft.push(analyzer.decode(fmt, payload, n), ns / 1e6):
                        row["gap"] = reset
                        self.rows.append(row)
                        reset = False
                    frame = env.update(ns / 1.0e9, *measure(fmt, payload, n))
                    self.latest = frame
                    if frame.audible:
                        self.last_music = frame.stamp
                        self.seen += min(0.05, n / fmt.rate)
        except (SoundError, wasapi.AudioError) as exc:
            self.error = SoundError(str(exc))
        except Exception as exc:
            self.error = SoundError("Ошибка WASAPI · " + type(exc).__name__)
        finally:
            self.ready.set()


def intensity(frame, now, gain):
    age = max(0.0, now - frame.stamp)
    if age > 0.33:
        return 0.0
    return bound((frame.level - max(0.0, age - 0.04) * 3.75) * 2.0 ** (gain / 6.0))
