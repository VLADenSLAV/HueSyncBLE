"""Use the music engine's kick forecast and gap detector on the meter's single WASAPI stream."""

from collections import Counter

import media
from spectrum import Spectrum


class Rhythm:
    def __init__(self, now):
        self.origin = now
        self.spectrum = Spectrum()
        self.beat = media.tracker()
        self.pulses = Counter()
        self.until = -1.0
        self.kind = ""
        self.bump = 0.0
        self.bands = (0.0, 0.0, 0.0)
        self.bpm = 0
        self.deadline = None

    def shape(self, rows, now, value, cfg, audible):
        """One short increase in target length per accepted attack, never a separate BLE write."""
        t = (now - self.origin) * 1000
        beat = self.beat
        beat.direct_only = not cfg["predict"]
        beat.accents_mode = cfg["accents"]
        if not beat.accents_mode:
            beat.accent_at = None
        lead = cfg["lead"] if cfg["predict"] else 0
        beat.comparison.requested = beat.comparison.leads[0] = lead
        while rows:
            try:
                row = rows.popleft()
            except IndexError:
                break
            stamp = row["ms"] - self.origin * 1000
            if stamp < 0 or t - stamp > 110:
                continue
            if row.get("gap") or (beat.latest >= 0 and stamp - beat.latest > 250):
                beat.reset_gap(stamp)
                self.spectrum = Spectrum()
                self.until = -1
            self.spectrum.update(row, stamp, 60 + cfg["gain"] * 5)
            beat.observe(row, stamp)
        tick = beat.decide(t)
        self.bands = self.spectrum.bands if t - self.spectrum.last < 200 else (0.0, 0.0, 0.0)
        self.bpm = round(60000 / beat.period) if beat.period and beat.ready() else 0
        self.deadline = None
        if not audible or t - beat.live > 110 or t - beat.latest > 110:
            self.until = -1
            return value
        action = tick["action"]
        if action in ("up", "hit", "boost") and cfg["predict"]:
            # Before lock direct hits may strengthen the level. QuickRhythm
            # suppresses the matching direct hit after a predicted rise.
            self.kind = "forecast" if action == "up" else "kick"
            self.bump = 0.38 if action == "up" else 0.21
            self.until = t + 130
            self.pulses[self.kind] += 1
        elif action == "accent" and cfg["accents"]:
            self.kind = "accent"
            self.bump = 0.10 + 0.14 * beat.strength
            self.until = t + 135
            self.pulses[self.kind] += 1
        if cfg["predict"] and not beat.pulse_on and (beat.ready() or beat.tempo.repeat_at is not None):
            due = beat.due()
            if t < due < t + 180:
                self.deadline = self.origin + due / 1000
        if t >= self.until or not cfg["accents" if self.kind == "accent" else "predict"]:
            self.until = -1
            return value
        # The meter retains its overall level and the configured gain. Both
        # orientations still obey the step limit, transition and rate caps.
        return min(1.0, value + self.bump * 2 ** (cfg["gain"] / 6) * min(1.0, (self.until - t) / 55))

    def reserve(self, now, interval):
        # Do not let an ordinary write occupy a short radio slot just before a
        # predicted attack. Slow profiles continue to track the live envelope.
        return self.deadline is not None and 0 < self.deadline - now < min(interval, 0.170)
