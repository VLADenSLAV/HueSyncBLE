"""Extra timing evidence for an existing automatic lock. Never sets phase, BPM or light level."""

from collections import deque
from statistics import median


class BeatSupport:
    def __init__(self):
        self.events = []
        self.recent = deque(maxlen=8)
        self.reset()

    def reset(self):
        self.recent.clear()
        self.until = -1e9

    def observe(self, t, lock, period, delta, anchor, kick, snap, strong, sound):
        # delta is the signed distance to the nearest full beat. A transient
        # on the intervening eighth note may have a small swing delay.
        half = abs(delta) > period * 0.25
        residual = delta
        if half:
            residual -= period / 2 if delta > 0 else -period / 2
        if not -min(45, period * 0.11) <= residual <= min(70 if half else 55, period * 0.15):
            return
        if self.recent and t - self.recent[-1][0] < period * 0.28:
            return

        # Quieter full beats can help if both analysis windows show a local
        # increase. Weak subdivisions and isolated spectral changes cannot.
        if strong:
            kind = "flux"
        elif kick:
            kind = "bass"
        elif snap:
            kind = "snap"
        elif (
            not half
            and len(sound.flux) >= 20
            and sound.flux[-1] >= max(10, 2.4 * median(sound.flux))
            and sound.flux40[-1] >= max(14, 2.4 * median(sound.flux40))
        ):
            kind = "rise"
        else:
            return
        self.recent.append((t, half, kind))
        recent = [item for item in self.recent if t - item[0] <= period * 4]
        # Three distinct positions with at least one full beat and two
        # substantial transients. Light still softens based on the real kick.
        enough = (
            len(recent) >= 3
            and not all(item[1] for item in recent)
            and sum(item[2] != "rise" for item in recent) >= 2
        )
        if enough:
            self.until = min(anchor + 3800, t + 2.5 * period)
        self.events.append(
            dict(
                ms=round(t, 3),
                lock=lock,
                position="half" if half else "beat",
                source=kind,
                delta_ms=round(residual, 3),
                qualified=enough,
            )
        )
