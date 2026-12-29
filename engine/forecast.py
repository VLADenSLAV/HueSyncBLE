"""Causal second estimate for the automatic listening mode. Times are milliseconds."""

from collections import deque
from statistics import median

from tempo import bounded


class Predictor:
    """Compare two forecasts against later onsets. Neither depends on BLE feedback."""

    def __init__(self):
        self.hint = None
        self.reset()

    def reset(self):
        self.trials = deque(maxlen=6)
        self.votes = deque(maxlen=16)
        self.use_fit = False
        self.shift = 0.0
        self.alternative = None

    def remember(self, t, period, beat, points):
        if len(points) >= 6 and points[-1][1] - points[0][1] > 4 * period:
            self.hint = (t + min(7000, 13 * period), period, beat)

    def reacquire(self, t, tracker):
        """A previous period can shorten the search, never start a pulse by itself."""
        if self.hint is None:
            return None
        expiry, period, phase = self.hint
        if t > expiry:
            self.hint = None
            return None
        selected = {}
        window = [s for s in tracker.recent if t - s <= period * 7.3]
        for s in window:
            n = round((s - phase) / period)
            if abs(s - phase - n * period) <= 38:
                selected[n] = s
        if len(selected) < 4 or len(selected) * 2 < len(window):
            return None
        points = sorted(selected.items())
        last, onset = points[-1]
        if onset != t or points[-1][0] - points[-2][0] > 2:
            return None
        offsets = [s - phase - n * period for n, s in points]
        if max(offsets) - min(offsets) > 37:
            return None
        tracker.method = "resume"
        tracker.confirmed.extend((n - last, s) for n, s in points)
        same = sum((last - n) % 2 == 0 for n, s in points)
        return period, phase + last * period + median(offsets), 2 if 2 * same >= len(points) else 1

    def score(self, t, kick):
        while self.trials and t > self.trials[0][0] + 65:
            self.trials.popleft()
        if not kick or not self.trials or t < self.trials[0][0] - 65:
            return
        _, base, alt = self.trials.popleft()
        # Positive difference favours the robust line. Restrict outlier influence.
        self.votes.append(max(-20, min(20, abs(t - base) - abs(t - alt))))
        if len(self.votes) >= 6:
            advantage = sum(self.votes) / len(self.votes)
            if advantage > 1.5:
                self.use_fit = True
            elif advantage < -1.5:
                self.use_fit = False

    def update(self, beat, period, points):
        """Robust slope from pairs at least four beats apart, bounded extrapolation."""
        self.alternative = None
        if len(points) >= 6:
            slopes = [(b - a) / (j - i) for i, a in points for j, b in points if j - i >= 4]
            if slopes:
                p = bounded(median(slopes))
                n, t = points[-1]
                target = n + round((beat - t) / period)
                alt = median(a + (target - i) * p for i, a in points)
                if abs(p - period) < 0.02 * period and abs(alt - beat) <= 36:
                    self.alternative = alt
        goal = self.alternative - beat if self.use_fit and self.alternative is not None else 0
        self.shift += max(-8, min(8, goal - self.shift))

    def predict(self, beat):
        if self.alternative is not None:
            self.trials.append(((beat + self.alternative) / 2, beat, self.alternative))
        return beat + self.shift
