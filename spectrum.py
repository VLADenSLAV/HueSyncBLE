"""Broadband musical contours run alongside the existing kick predictor."""

from collections import deque

from colors import clip, field, pair
from presets import chosen


def dbsum(*levels):
    # Compare energy, not arithmetic means of decibels.
    import math

    return 10 * math.log10(max(1.0e-10, sum(10 ** (v / 10) for v in levels if v is not None)))


class Spectrum:
    def __init__(self):
        self.baseline = None
        self.envelope = 0.0
        self.last = -1000
        self.focus = None
        self.pending = None
        self.run = 0
        self.changed = -1000.0
        self.levels = deque(maxlen=150)
        self.bands = (0.0, 0.0, 0.0)

    def update(self, r, t, sensitivity):
        if t - self.last > 300:
            self.__init__()
        self.last = t
        rms = r["rms"]
        if rms <= -67:
            self.envelope *= 0.76
            self.bands = (0.0, 0.0, 0.0)
            self.pending = None
            self.run = 0
            return
        raw = (
            dbsum(r.get("sub"), r.get("bass")),
            r["mid"] if r.get("mid") is not None else -100.0,
            dbsum(r.get("upper"), r.get("high")),
        )
        # Mild high-frequency compensation. Gain and thresholds remain local to the track.
        bands = [raw[0], raw[1] + 3, raw[2] + 7]
        vals = bands + [rms]
        if self.baseline is None:
            self.baseline = vals.copy()
        changes = [max(0.0, x - max(-58.0, y)) for x, y in zip(vals, self.baseline)]
        self.baseline = [y + 0.046 * (x - y) for x, y in zip(vals, self.baseline)]
        self.levels.append(rms)
        ordered = sorted(self.levels)
        high = ordered[int(0.93 * (len(ordered) - 1))]
        low = ordered[int(0.1 * (len(ordered) - 1))]
        center = (high + low) * 0.5
        span = max(8.0, high - low)
        scale = 2 ** ((sensitivity - 55) / 53)
        activity = clip((rms + 64) / 25, 0, 1)
        level = clip(0.43 + 0.83 * (rms - center) / span, 0, 1)
        detail = max(min(1.0, v / 12) * clip((b + 55) / 26, 0, 1) for v, b in zip(changes, bands))
        attack = min(1.0, max(changes[-1] / 9, detail, 0.72 if r.get("snap") else 0))
        target = clip(activity * (0.59 * level + 0.41 * attack) * scale, 0, 1)
        self.envelope += (target - self.envelope) * (0.60 if target > self.envelope else 0.142)
        # Requiring three successive windows prevents isolated transients from switching hue.
        weights = [v + 0.5 * min(12, a) for v, a in zip(bands, changes)]
        self.bands = tuple(clip((v + 62) / 50, 0.0, 1.0) for v in bands)
        win = max(range(3), key=weights.__getitem__)
        if self.focus is not None and weights[win] < weights[self.focus] + 2:
            win = self.focus
        self.run = self.run + 1 if win == self.pending else 1
        self.pending = win
        if self.run >= 3 and win != self.focus and t - self.changed >= 500 and max(bands) > -57:
            self.focus = win
            self.changed = t

    def colour(self, cfg, t):
        if (
            cfg.get("music_style") in (3, 5)
            and self.focus is not None
            and t - self.last < 180
            and any(self.bands)
        ):
            if cfg["music_style"] == 5:
                return chosen(cfg, "music").band(self.focus)
            return field(4, pair(cfg["band_colors"][self.focus]))
        return b""

    def mix(self, level, cfg, t, beat):
        if beat or not cfg.get("whole") or t - self.last >= 200:
            return level
        ceiling = round(cfg["cap"] * 2.54)
        if cfg["intensity"] == 3:
            return max(level, round(ceiling * (0.055 + 0.66 * self.envelope)))
        intensity = (0.44, 0.73, 1.0)[cfg["intensity"]]
        base = 0.14 + 0.7 * (1 - intensity)
        # Leave headroom for the predicted/direct kick even when the spectrum is full.
        return max(level, round(ceiling * (base + 0.53 * intensity * self.envelope)))
