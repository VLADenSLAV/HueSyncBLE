"""Frame-based FFT and onset features. The caller only receives level estimates."""

import math
from collections import deque
from time import perf_counter_ns

import numpy as np

EDGES = (20, 60, 250, 2000, 6000, 16000)
BANDS = ("sub", "bass", "mid", "upper", "high")
HOP_MS = 20
FLOOR = -100.0
GATE = -70.0


def decode(fmt, payload, n):
    if payload is None:
        return np.zeros((n, fmt.channels), dtype=np.float32)
    if len(payload) != n * fmt.block:
        raise ValueError("Длина пакета не совпала с форматом")
    if fmt.encoding == "Float":
        a = np.frombuffer(payload, dtype="<f4" if fmt.bits == 32 else "<f8")
        if not np.isfinite(a).all() or np.max(np.abs(a)) > 64:
            raise ValueError("Некорректные данные Float")
        a = a.astype(np.float32, copy=False)
    elif fmt.bits == 24:
        u = np.frombuffer(payload, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        a = u[:, 0] | u[:, 1] << 8 | u[:, 2] << 16
        a = ((a ^ 8388608) - 8388608).astype(np.float32) / 8388608.0
    elif fmt.bits == 8:
        a = (np.frombuffer(payload, dtype=np.uint8).astype(np.float32) - 128) / 128
    else:
        a = np.frombuffer(payload, dtype="<i2" if fmt.bits == 16 else "<i4").astype(np.float32) / (
            2.0 ** (fmt.bits - 1)
        )
    return a.reshape(-1, fmt.channels)


def db(power):
    return round(max(FLOOR, 10 * math.log10(max(float(power), 1e-10))), 2)


def envelope(old, new):
    return old + (new - old) * np.where(new > old, 0.64, 0.17)


class Accents:
    """Adaptive energy rise plus positive spectral flux. These are transient candidates only."""

    def __init__(self):
        self.history = deque(maxlen=50)
        self.last = -100
        self.step = 0
        self.prior = None

    def detect(self, mag):
        self.step += 1
        power = float(mag @ mag)
        flux = 0.0 if self.prior is None else float(np.linalg.norm(np.maximum(0, mag - self.prior)))
        self.prior = mag
        onset = False
        if len(self.history) >= 4 and self.step - self.last >= 7 and power > 1e-6:
            h = np.array(self.history)
            levels = h[:, 0]
            prev = float(np.mean(levels[-3:]))
            baseline = float(np.mean(levels))
            diffs = h[:, 1]
            thresh = max(0.0007, float(np.mean(diffs) + 1.4 * np.std(diffs)))
            gain = 2 ** ((getattr(self, "sensitivity", 50) - 50) / 65)
            if power > max((1 + 0.6 / gain) * prev, (1 + 0.15 / gain) * baseline) and flux > thresh / gain:
                onset = True
                self.last = self.step
        self.history.append((power, flux))
        return onset


class Analyzer:
    def __init__(self, fmt):
        self.fmt = fmt
        self.hop = round(fmt.rate * HOP_MS / 1000)
        self.n = 2 ** round(math.log2(fmt.rate * 0.09))
        self.win = np.hanning(self.n).astype(np.float32)[:, None]
        self.scale = 2 / (self.n * float(np.sum(self.win**2)))
        self.short = np.hanning(2 * self.hop).astype(np.float32)[:, None]
        self.sscale = 2 / (len(self.short) * float(np.sum(self.short**2)))
        fast = np.fft.rfftfreq(len(self.short), 1 / fmt.rate)
        self.lo = (fast >= 35) & (fast < 160)
        self.hi = (fast >= 1800) & (fast < 11000)
        freq = np.fft.rfftfreq(self.n, 1 / fmt.rate)
        valid = (freq >= 20) & (freq < 16000)
        self.valid = valid
        self.groups = np.searchsorted(EDGES, freq[valid], side="right") - 1
        self.available = [bool(np.any(self.groups == i)) for i in range(5)]
        self.top = min(16000, fmt.rate // 2)
        edges = np.geomspace(20, self.top, 33)
        self.spans = np.searchsorted(edges, freq[valid], side="right") - 1
        # Merge empty display bands at the low-frequency end of the FFT.
        self.sidx = np.unique(self.spans)
        self.record = np.zeros((self.n, fmt.channels), np.float32)
        self.pending = np.empty((self.hop, fmt.channels), np.float32)
        self.reset()

    def reset(self):
        self.record.fill(0)
        self.fill = 0
        self.used = 0
        self.kick = Accents()
        self.snap = Accents()
        self.smooth = np.zeros(5)
        self.fast_bass = FLOOR
        self.bars = np.zeros(len(self.sidx))

    @staticmethod
    def fft_power(x, win, scale):
        # Keep channels separate through FFT. Phase-inverted stereo still carries energy.
        windowed = (x - x.mean(axis=0)) * win
        bins = np.fft.rfft(windowed, axis=0)
        return np.mean(np.abs(bins) ** 2, axis=1) * scale

    def push(self, samples, end_ms):
        out = []
        start = perf_counter_ns()
        i = 0
        while i < len(samples):
            size = min(self.hop - self.fill, len(samples) - i)
            self.pending[self.fill : self.fill + size] = samples[i : i + size]
            self.fill += size
            i += size
            if self.fill < self.hop:
                break
            self.fill = 0
            self.record[: -self.hop] = self.record[self.hop :]
            self.record[-self.hop :] = self.pending
            self.used = min(self.used + self.hop, self.n)
            stamp = end_ms - 1000 * (len(samples) - i) / self.fmt.rate
            row = self.measure(max(0, stamp))
            now = perf_counter_ns()
            row["fft_step_ms"] = round((now - start) / 1e6, 4)
            out.append(row)
            start = now
        return out

    def measure(self, stamp):
        p = self.fft_power(self.record, self.win, self.scale)[self.valid]
        power = np.bincount(self.groups, weights=p, minlength=5)
        spec = np.bincount(self.spans, weights=p, minlength=32)[self.sidx]
        self.smooth = envelope(self.smooth, power)
        self.bars = envelope(self.bars, spec)
        quick = self.fft_power(self.record[-len(self.short) :], self.short, self.sscale)
        self.fast_bass = db(quick[self.lo].sum())
        kick = self.kick.detect(np.sqrt(quick[self.lo]))
        snap = self.snap.detect(np.sqrt(quick[self.hi]))
        pk = float(np.max(np.abs(self.pending)))
        rms = db(np.mean(self.pending**2, dtype=np.float64))
        return dict(
            ms=round(stamp, 3),
            rms=rms,
            peak=db(pk * pk),
            fast_bass=self.fast_bass,
            **{name: db(power[i]) if self.available[i] else None for i, name in enumerate(BANDS)},
            kick=kick,
            snap=snap,
            warm=self.used < self.n,
        )

    def spectrum(self):
        return [db(q) for q in self.bars]
