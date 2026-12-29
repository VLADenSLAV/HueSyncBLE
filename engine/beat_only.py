"""Extra acquisition and pulse checks for mode 10. Time is in milliseconds."""

from statistics import median

import numpy as np
from tempo import MAX_PERIOD, MIN_PERIOD, Tempo, bounded, fit

# Trial periods are only a search grid. Refit their supported onsets at full precision.
PERIODS = np.arange(int(MIN_PERIOD), int(MAX_PERIOD) + 2, dtype=float)[:, None]


def limits(ceiling):
    if not 13 <= ceiling <= 127:
        raise ValueError("unexpected ceiling")
    low = round(0.14 * ceiling)
    return low, round(0.84 * ceiling) - low


def consensus(times):
    """Find a recurring line in a mixture of bass hits and subdivisions.

    The newest hit needs to belong to the line. Each earlier hit is allowed to
    vote for at most one position per candidate. The detector separates bass
    candidates by at least 140 ms, wider than twice the fitting tolerance.
    """
    if len(times) < 7 or times[-1] - times[0] < 2050:
        return None
    t = times[-1]
    delta = np.asarray(times) - t
    index = np.rint(delta / PERIODS)
    err = np.abs(delta - index * PERIODS)
    votes = np.maximum(0.0, 1 - (err / 42) ** 2).sum(axis=1)
    # Reject ambiguous periods, including equally plausible half-time fits.
    idx = int(votes.argmax())
    p = float(PERIODS[idx, 0])
    rival = votes[np.abs(PERIODS[:, 0] - p) > 0.035 * p].max()
    if votes[idx] < 5.2 or votes[idx] < 1.18 * rival:
        return None
    data = [(int(i), ts) for i, ts, e in zip(index[idx], times, err[idx]) if e <= 40]
    if len(data) < 7 or len(data) < 0.44 * len(times):
        return None
    period, phase = fit(data)
    if not MIN_PERIOD - 2 <= period <= MAX_PERIOD + 2:
        return None
    period = bounded(period)
    phase = median(ts - i * period for i, ts in data)
    residual = [abs(ts - i * period - phase) for i, ts in data]
    if median(residual) > 14 or max(residual) > 37 or abs(phase - t) > 24:
        return None
    if len(data) < 0.51 * (1 - data[0][0]) or data[-2][0] < -2 or sum(i >= -5 for i, _ in data) < 3:
        return None
    half_hits = sum(abs((ts - phase) % period - period / 2) < 42 for ts in times)
    if half_hits > 0.75 * len(data):
        return None
    return period, phase, data


class PulseTempo(Tempo):
    """Accept an extra syncopated candidate only after a fresh confirming attack."""

    def __init__(self):
        super().__init__()
        self.candidate = None
        self.validated = 0

    def clear(self):
        super().clear()
        self.candidate = None
        self.validated = 0

    def confirm(self, error):
        # Test the fit on new onsets, before incorporating each into the fit.
        if abs(error) <= 35:
            self.validated += 1

    def search(self, t, *, early=False):
        result = super().search(t, early=early)
        if result:
            return result
        match = consensus([ts for ts in self.longer if t - ts <= 8300])
        if not match:
            return None
        period, phase, data = match
        old = self.candidate
        self.candidate = (period, phase)
        if old is None:
            return None
        prev, zero = old
        n = round((phase - zero) / prev)
        if not (1 <= n <= 3 and abs(phase - zero - n * prev) <= 25 and abs(period - prev) < 0.009 * period):
            return None
        self.method = "consensus"
        self.confirmed.extend(data)
        even = sum(i % 2 == 0 for i, _ in data)
        return period, phase, 2 if even * 2 >= len(data) else 1

    def permission(self, now, beat, period):
        """Check evidence available *before* committing a predicted rise."""
        if self.validated < (3 if self.method == "consensus" else 2):
            return "hold"
        recent = set()
        for _, onset in self.confirmed:
            if 0 <= now - onset <= period * 6.6:
                distance = round((beat - onset) / period)
                if abs(beat - distance * period - onset) <= 46:
                    recent.add(distance)
        if len(recent) < 3 or now - self.confirmed[-1][1] > 2.08 * period:
            return "hold"
        # Also examine the rejected hits. A fit supported by a few accidental
        # inliers should not survive a dense cluster at different phases.
        if (
            len(self.challenge) >= 5
            and self.challenge[-1] - self.challenge[0] < (len(self.challenge) - 1) * 0.86 * period
        ):
            offsets = [abs((beat - ts + period / 2) % period - period / 2) for ts in self.challenge]
            close = min(35, 0.080 * period)
            if sum(x <= close for x in offsets) < 0.35 * len(offsets) or sum(
                min(x, period / 2 - x) <= close for x in offsets
            ) < 0.60 * len(offsets):
                return "hold"
        # Strong evidence for the opposite half. Skip this rise and move the
        # next one to the supported side without compressing a lit pulse.
        if all(i % 2 for i in recent):
            return "swap"
        # Do not let a solitary new kick restart a prediction several
        # seconds after the last cluster. Allow stable half-time patterns.
        if sum(now - ts <= 4.25 * period for _, ts in self.confirmed) < 2:
            return "hold"
        return "rise"
