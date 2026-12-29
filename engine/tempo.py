"""Estimate a beat interval from recent bass attacks. No lookahead, no default tempo."""

from collections import deque
from itertools import pairwise
from statistics import median

import numpy as np

MIN_BPM, MAX_BPM = 90, 175
MIN_PERIOD, MAX_PERIOD = 60000 / MAX_BPM, 60000 / MIN_BPM
HISTORY_MS = 8500
MIN_HITS = 6


def fit(points):
    """Least squares fit for (beat index, time in ms), with distinct indices."""
    n = len(points)
    x = sum(i for i, t in points) / n
    y = sum(t for i, t in points) / n
    p = sum((i - x) * (t - y) for i, t in points) / sum((i - x) ** 2 for i, t in points)
    return p, y - x * p


def bounded(period):
    return min(MAX_PERIOD, max(MIN_PERIOD, period))


def acquire(times):
    """Fit recent suffixes to whole beats. Also test a kick on alternate beats."""
    if len(times) < MIN_HITS:
        return None
    t = times[-1]
    best = None
    for start in range(len(times) - MIN_HITS, -1, -1):
        age = t - times[start]
        if age > HISTORY_MS:
            break
        # A regular run can start after unrelated intro notes or a tempo change.
        for span in range(max(5, int(age / MAX_PERIOD)), min(24, int(age / MIN_PERIOD) + 1) + 1):
            trial = age / span
            if not MIN_PERIOD - 6 <= trial <= MAX_PERIOD + 6:
                continue
            slots = {}
            for ts in times[start:]:
                index = round((ts - t) / trial)
                resid = ts - t - index * trial
                if abs(resid) <= 35 and abs(resid) < abs(slots.get(index, (99,))[0]):
                    slots[index] = (resid, ts)
            n = len(slots)
            if n < MIN_HITS or n < (len(times) - start) * 0.70:
                continue
            points = [(idx, val[1]) for idx, val in sorted(slots.items())]
            gaps = [b[0] - a[0] for a, b in pairwise(points)]
            # Reject candidates driven by subdivisions, triplets or isolated pairs.
            if max(gaps) > 3 or (n < 0.67 * (span + 1) and gaps.count(2) < 0.75 * (n - 1)):
                continue
            if gaps[-5:] not in ([1] * 5, [2] * 5) and (n < 9 or gaps[-1] > 2):
                continue
            p, origin = fit(points)
            errors = [abs(ts - origin - i * p) for i, ts in points]
            mse = sum(e * e for e in errors) / n
            if mse > 10**2 or max(errors) > 21 or not MIN_PERIOD - 3 <= p <= MAX_PERIOD + 3:
                continue
            score = (n - mse / 30, -mse, -span)
            if best is None or score > best[0]:
                best = (score, bounded(p), origin, points)
    return best[1:] if best else None


# Secondary acquisition for a syncopated part with many intervening
# attacks. Only consulted if the ordinary, stricter fit did not succeed.
FREQUENCIES = np.arange(MIN_BPM, MAX_BPM + 0.125, 0.25) * (2j * np.pi / 60000)


def subdivision_fit(times, *, preview=False):
    if len(times) < (15 if preview else 18) or times[-1] - times[0] < (6000 if preview else 9500):
        return None
    t = times[-1]
    phasors = np.exp(FREQUENCIES[:, None] * (np.asarray(times) - t))
    eighths = (phasors * phasors).mean(axis=1)
    strength = np.abs(eighths)
    idx = int(strength.argmax())
    # Strong subdivision coherence and a distinct peak outside +/- 4 BPM.
    # Require evidence for the full beat as well, so straight eighths
    # without a stronger side cannot select an arbitrary parity.
    rival = strength[np.abs(np.arange(len(strength)) - idx) > 16].max()
    if strength[idx] < 0.60 or strength[idx] < 1.25 * rival or abs(phasors[idx].mean()) < 0.23:
        return None
    p = float(2 * np.pi / FREQUENCIES[idx].imag)
    origin = t + float(np.angle(eighths[idx])) * p / (4 * np.pi)
    # A new lock must coincide with the better supported side, not with
    # the eighth in between. Require a consistent phase in both halves.
    near = min(65, 0.14 * p)
    whole, half = {}, set()
    for ts in times:
        n = round((ts - origin) / p)
        dev = ts - origin - n * p
        if abs(dev) <= near:
            if n not in whole or abs(dev) < abs(whole[n] - origin - n * p):
                whole[n] = ts
        elif p / 2 - abs(dev) <= near:
            half.add(round((ts - origin) / p - 0.5))
    points = sorted(whole.items())
    if (
        len(points) < (9 if preview else 10)
        or len(points) < 1.2 * len(half)
        or len(half) < 3
        or whole.get(0) != t
        or t - points[0][1] < (5100 if preview else 7000)
        or sum(t - ts < 3000 for i, ts in points) < 3
    ):
        return None
    # Use the median full-beat phase, since the offbeats can be swung.
    phase = median(ts - i * p for i, ts in points)
    err = [abs(ts - i * p - phase) for i, ts in points]
    if median(err) > 22 or abs(phase - t) > 38:
        return None
    return p, phase, points


class Tempo:
    """Track only confirmed kicks after acquisition. Never infer speed from BLE."""

    def __init__(self):
        self.recent = deque(maxlen=24)
        self.longer = deque(maxlen=48)
        self.method = "direct"
        self.preview = None
        self.confirmed = deque(maxlen=20)
        self.history = []
        self.challenge = deque(maxlen=7)

    def clear(self):
        self.recent.clear()
        self.longer.clear()
        self.confirmed.clear()
        self.challenge.clear()
        self.preview = None

    def early_candidate(self, times):
        # A shorter history on syncopated tracks needs two compatible estimates
        # on different full beats, including agreement on absolute phase.
        candidate = subdivision_fit(times, preview=True)
        if not candidate:
            return None
        p, phase, points = candidate
        prior = self.preview
        self.preview = (p, phase)
        if prior is not None:
            previous, origin = prior
            n = round((phase - origin) / previous)
            if 1 <= n <= 3 and abs(origin + n * previous - phase) <= 23 and abs(p - previous) < 0.005 * p:
                return candidate
        return None

    def search(self, t, *, early=False):
        self.recent.append(t)
        self.longer.append(t)
        while t - self.longer[0] > 12000:
            self.longer.popleft()
        result = acquire(list(self.recent))
        self.method = "direct"
        if not result:
            result = subdivision_fit(list(self.longer))
            if not result and early:
                result = self.early_candidate(list(self.longer))
            if not result:
                return None
            self.method = "subdivision"
        period, origin, points = result
        self.confirmed.extend(points)
        # Prefer the better supported parity. Break a tie with the first hit.
        even = sum(i % 2 == 0 for i, _ in points)
        same = 2 * even > len(points) or (2 * even == len(points) and points[0][0] % 2 == 0)
        return period, origin, 2 if same else 1

    def replacement(self, t, period, beat):
        # A faster track may still confirm the old grid every few beats.
        # Require seven straight attacks, clearly off the old grid, before
        # giving up that lock. Never switch on one extra accent.
        self.challenge.append(t)
        if len(self.challenge) < self.challenge.maxlen:
            return None
        seq = list(self.challenge)
        off = sum(abs((v - beat + period / 2) % period - period / 2) > 50 for v in seq)
        if off < 4:
            return None
        match = acquire(seq)
        if not match or len(match[2]) != len(seq) or abs(match[0] - period) < period * 0.04:
            return None
        return seq[:-1]

    def refine(self, t, period):
        i, last = self.confirmed[-1]
        steps = max(1, round((t - last) / period))
        self.confirmed.append((i + steps, t))
        while self.confirmed and self.confirmed[0][1] < t - HISTORY_MS:
            self.confirmed.popleft()
        if len(self.confirmed) < MIN_HITS:
            return period
        p, origin = fit(self.confirmed)
        if abs(p - period) > 0.035 * period:
            return period
        if median(abs(origin + i * p - ts) for i, ts in self.confirmed) > 18:
            return period
        # Bounded drift correction. Short-term phase belongs to Rhythm.
        return bounded(period + max(-1.25, min(1.25, (p - period) * 0.55)))

    def log(self, t, lock, period, event):
        self.history.append(
            {
                "ms": round(t, 3),
                "lock": lock,
                "event": event,
                "bpm": round(60000 / period, 2),
                "period_ms": round(period, 3),
                "hits": len(self.confirmed),
                "method": self.method,
            }
        )
