"""Lighting at full or half tempo. All timestamps here are relative milliseconds."""

from collections import deque
from math import ceil
from statistics import median

import beat_only
import pacing
from beat_support import BeatSupport
from forecast import Predictor
from listening import MAX_LEAD, MIN_LEAD
from tempo import MAX_PERIOD, Tempo

BPM = 140
PERIOD = 60000 / BPM
DEFAULT_LEAD = 700
LEADS = (DEFAULT_LEAD,)
LEAD_STEP = 50
COMPARISON_LEADS = (300, 360, 420)  # Relative to predicted onset, not measured optical latency.
BACKGROUND_MS = 370.0
GATE = -70.0
MAX_SUPPORT_MS = 5500.0
TOLERANCE = 35.0
MAX_LATE = 55.0
MIN_SEND = 205.0


class SoundLevel:
    """Short relative level for quiet lighting during acquisition. No synthetic beat."""

    weights = tuple(
        {
            "sub": 0.5,
            "fast_bass": 1.5,
            "bass": 0.75,
            "mid": 0.75,
            "upper": 0.5,
            "high": 0.75,
            "rms": 0.5,
            "peak": 0.5,
        }.items()
    )

    def __init__(self, extended=True):
        self.history = deque(maxlen=150)
        self.flux = deque(maxlen=65)
        self.flux40 = deque(maxlen=65)
        self.extended = extended

    @classmethod
    def increase(cls, row, earlier):
        score = 0.0
        for name, w in cls.weights:
            a, b = row.get(name), earlier.get(name)
            if a is not None and b is not None:
                score += w * max(0, min(10, a - b))
        return score

    def push(self, row, t):
        """Return a single supporting time scale per window. No lookahead."""
        self.history.append((t, row))
        self.flux.append(self.increase(row, self.history[-2][1]) if len(self.history) > 1 else 0)
        if self.extended:
            # Compare endpoints over two hops. A single rise split across
            # adjacent frames should not count twice. Do not bridge a gap.
            valid = len(self.history) > 2 and 26 < t - self.history[-3][0] < 54
            self.flux40.append(self.increase(row, self.history[-3][1]) if valid else 0)
        if len(self.flux) < 20 or row["rms"] <= -52:
            return 0
        if self.flux[-1] >= max(16, 3.2 * median(self.flux)):
            return 20
        if self.extended and self.flux40[-1] >= max(20, 3.2 * median(self.flux40)):
            return 40
        return 0

    def level(self, t):
        # Adapt to changing PC volume. Smooth the recent 120 ms and give the
        # peak less weight than the RMS and the bass. Flat input stays flat.
        rows = [(ts, r) for ts, r in self.history if t - ts <= 3000 and r["rms"] > GATE]
        recent = [r for ts, r in rows if t - ts <= 125]
        if len(rows) < 12 or not recent:
            return 0.0
        strength = 0.0
        for key, w, floor in (("fast_bass", 0.42, 3.8), ("rms", 0.4, 2.4), ("peak", 0.18, 3.5)):
            values = sorted(r[key] for _, r in rows)
            a = values[len(values) // 10]
            b = values[-1 - len(values) // 10]
            mean = sum(r[key] for r in recent) / len(recent)
            strength += w * min(1.0, max(0.0, (mean - a) / max(floor, b - a)))
        return min(1.0, max(0.0, (strength - 0.18) / 0.61))


class Comparison:
    """Divide the remaining rises across the selected leads. Keep each up/down pair together."""

    def __init__(self, end_ms, compare=False):
        self.leads = list(COMPARISON_LEADS if compare else LEADS)
        self.manual = not compare
        self.requested = self.leads[0]
        self.step = LEAD_STEP
        self.bounds = (MIN_LEAD, MAX_LEAD)
        self.base = DEFAULT_LEAD
        self.last_key = -1e6
        self.changes = []
        self.end_ms = end_ms
        self.index = 0
        self.rises = 0

    @property
    def lead(self):
        return self.leads[self.index]

    def request(self, direction, t):
        if not self.manual or direction not in (-1, 1, "reset"):
            return
        # Coalesce key repeats. Calibration never issues its own BLE writes.
        repeat = t - self.last_key < 320
        self.last_key = t
        if repeat:
            return
        value = (
            self.base
            if direction == "reset"
            else min(self.bounds[1], max(self.bounds[0], self.requested + direction * self.step))
        )
        if self.requested == value:
            print(f"  Уже выбрано {value} мс.", flush=True)
            return
        earlier = value > self.requested
        self.requested = value
        self.changes.append(
            {
                "ms": round(t, 3),
                "requested_ms": value,
                "direction": "earlier" if earlier else "later",
            }
        )
        print(
            f"  Запрошено {value} мс · "
            + ("раньше" if earlier else "позже")
            + " · изменение с ближайших полных циклов",
            flush=True,
        )

    def prepare(self, beat):
        # Called at a trough or on re-lock. Only a previous rise may advance
        # the test. Recalculate the budget if the music lost its pulse.
        if self.manual:
            if self.lead != self.requested and beat < self.end_ms:
                if not self.rises:
                    if not self.index:
                        self.leads[0] = self.requested
                    return
                change = max(-self.step, min(self.step, self.requested - self.lead))
                self.leads.append(self.lead + change)
                self.index += 1
                self.rises = 0
            return
        blocks_left = len(self.leads) - self.index
        if not self.rises or blocks_left == 1 or beat >= self.end_ms:
            return
        remaining = ceil((self.end_ms - beat) / (2 * PERIOD))
        quota = max(1, (self.rises + remaining) // blocks_left)
        if self.rises >= quota:
            self.index += 1
            self.rises = 0


class Rhythm:
    """Follow a local beat grid without counting off-grid attacks or replaying old beats."""

    def __init__(
        self,
        ceiling,
        duration_ms=60000.0,
        compare=False,
        *,
        auto=False,
        adaptive=False,
        focused=False,
        every=False,
    ):
        if compare and auto:
            raise ValueError("fixed comparison cannot follow tempo")
        self.predictor = Predictor() if adaptive and auto else None
        self.grid = BeatSupport() if auto else None
        self.tempo = Tempo() if auto else None
        self.focused = focused
        if every and not focused:
            raise ValueError("every beat needs the focused tracker")
        self.every = every
        self.release_at = None
        self.min_send = 130.0 if every else MIN_SEND
        self.withheld = self.swaps = 0
        if focused:
            if not (auto and adaptive):
                raise ValueError("beat mode requires automatic tracking")
            self.tempo = beat_only.PulseTempo()
        self.period = PERIOD if not auto else None
        self.duration_ms = duration_ms
        self.comparison = Comparison(duration_ms, compare)
        self.low, self.limit = (beat_only.limits if focused else pacing.brightness_limits)(ceiling)
        self.high = self.low + self.limit
        self.value = ceiling
        self.previous_send = 0.0
        self.latest = self.live = -1e6
        self.recent = deque(maxlen=18)
        self.number = 0
        self.missed = 0
        self.sound = SoundLevel(extended=not compare)
        self.pulse_on = False
        self.startup = True
        self.next_background = 0.0
        self.background_range = 0 if focused else round(self.limit * 0.68)
        self.evidence = deque(maxlen=4)
        self.support = []
        self.hits = []
        self.reset()

    def reset(self, reason=None, t=None):
        if reason and getattr(self, "fast", False) and self.anchor is not None and t >= 0:
            self.last_loss = reason
            self.losses[reason] = self.losses.get(reason, 0) + 1
        if self.predictor:
            self.predictor.reset()
        if self.tempo:
            self.period = None
            self.tempo.clear()
            self.grid.reset()
        self.recent.clear()
        self.evidence.clear()
        self.assist = -1e9
        self.anchor = self.next_beat = None
        self.rise = True

    def expire(self, t):
        # Missing audio packets must expire a clock immediately. With fresh
        # packets, allow a quiet tail of up to one beat in tempo mode.
        quiet_ms = (self.period or MAX_PERIOD) + 60 if self.tempo else 160
        cause = None
        if t - self.latest > 160:
            cause = "gap"
        elif t - self.live > quiet_ms:
            cause = "quiet"
        elif self.anchor is not None:
            if t - self.anchor > MAX_SUPPORT_MS:
                cause = "no_bass"
            elif (
                t - max(self.anchor, self.assist) > 2.5 * self.period
                and (self.grid is None or t > self.grid.until)
                and not (getattr(self, "fast", False) and self.tempo.keep(t, self.period))
            ):
                cause = "weak"
        if cause:
            if self.predictor:
                if t - self.latest > 160 or t - self.live > quiet_ms:
                    self.predictor.hint = None
                elif self.anchor is not None:
                    self.predictor.remember(t, self.period, self.next_beat, self.tempo.confirmed)
            if self.tempo and self.anchor is not None:
                self.tempo.log(t, self.number, self.period, "lost")
            self.reset(cause, t)

    def observe(self, row, t):
        self.expire(t)
        if t - self.latest > 160:
            self.sound = SoundLevel(extended=self.sound.extended)
        strong = self.sound.push(row, t)
        self.latest = t
        if row["rms"] <= GATE:
            return False
        self.live = t
        kick = row["kick"] and row["fast_bass"] >= -45
        if self.anchor is not None and kick and self.tempo:
            if self.predictor:
                self.predictor.score(t, True)
            prior = self.tempo.replacement(t, self.period, self.next_beat)
            if prior:
                self.tempo.log(t, self.number, self.period, "lost")
                self.reset("change", t)
                self.tempo.recent.extend(prior)
                if self.predictor:
                    self.predictor.hint = None
        if self.anchor is not None:
            err = (t - self.next_beat + self.period / 2) % self.period - self.period / 2
            if self.grid and row["rms"] > -52:
                self.grid.observe(
                    t,
                    self.number,
                    self.period,
                    err,
                    self.anchor,
                    kick,
                    row.get("snap", False),
                    strong,
                    self.sound,
                )
            # Several strong, on-grid multiband rises may sustain an existing
            # grid during sparse kicks. They never start, move or rephase it.
            if (
                strong
                and -38 <= err <= 55
                and (not self.evidence or t - self.evidence[-1] > self.period / 2)
            ):
                self.evidence.append(t)
                self.hits.append(
                    {
                        "ms": round(t, 3),
                        "lock": self.number,
                        "delta_ms": round(err, 3),
                        "window_ms": strong,
                    }
                )
                if len(self.evidence) >= 3 and t - self.evidence[-3] < 3.25 * self.period:
                    self.assist = t
                    if t - self.anchor > 2 * self.period:
                        self.support.append(self.hits[-1].copy())
            if not kick or abs(err) > 50 or t - self.anchor < self.period / 2:
                return False
            # A spurious subdivision will not change the odd/even choice.
            if self.tempo:
                if self.focused:
                    self.tempo.confirm(err)
                self.period = self.tempo.refine(t, self.period)
                self.tempo.log(t, self.number, self.period, "track")
            self.next_beat += max(-7.0, min(7.0, err * 0.25))
            self.anchor = t
            if self.predictor:
                self.predictor.update(self.next_beat, self.period, self.tempo.confirmed)
            return True

        if not kick:
            return False
        if self.tempo:
            match = self.tempo.search(t, early=self.predictor is not None)
            if not match and self.predictor:
                match = self.predictor.reacquire(t, self.tempo)
            if not match:
                return False
            if self.predictor:
                self.predictor.hint = None
            self.period, phase, lead_beats = match
            self.number += 1
            self.anchor = t
            self.tempo.log(t, self.number, self.period, "found")
            self.next_beat = phase + lead_beats * self.period
            self.comparison.prepare(self.next_beat)
            # At the fast end the lead can exceed two beats. Move past
            # unavailable transitions without reversing the chosen parity.
            self.rise = True
            earliest = max(t + 75, self.previous_send + MIN_SEND + 15)
            while self.next_beat - self.comparison.lead < earliest:
                self.next_beat += self.period
                self.rise = not self.rise
            if self.predictor:
                self.predictor.update(self.next_beat, self.period, self.tempo.confirmed)
            return True

        # Fixed tempo only. Require three distinct beats in five positions.
        self.recent.append(t)
        offsets = {}
        for previous in self.recent:
            n = round((t - previous) / self.period)
            residual = previous + n * self.period - t
            if 0 <= n <= 4 and abs(residual) <= TOLERANCE:
                offsets[n] = residual
        if len(offsets) < 3 or max(offsets.values()) - min(offsets.values()) > TOLERANCE:
            return False
        if self.startup:
            return False
        self.number += 1
        self.anchor = t
        # Choose the more strongly supported half of the grid. In particular
        # a kick every *two* beats should light those beats, not the gaps.
        even = sum(n % 2 == 0 for n in offsets)
        lead_beats = 2 if 2 * even > len(offsets) else 1
        self.next_beat = t + median(offsets.values()) + lead_beats * self.period
        # A long lead may already put the first send in the past.
        # Move to the following trough, then rise on the SAME beat parity.
        # If a background write was just made, use the next trough as a
        # transition, then start on the same parity. Never squeeze two calls.
        self.comparison.prepare(self.next_beat)
        self.rise = self.next_beat - self.comparison.lead >= max(
            t + 60 if self.comparison.lead > self.period else t - MAX_LATE,
            self.previous_send + MIN_SEND + 15,
        )
        if not self.rise:
            self.next_beat += self.period
        return True

    def due(self):
        if self.every and self.pulse_on:
            return self.release_at
        if self.next_beat is not None:
            deadline = (
                self.next_beat - self.comparison.lead + (self.predictor.shift if self.predictor else 0)
            )
            return max(deadline, self.previous_send + self.min_send) if self.every else deadline
        earliest = self.previous_send + MIN_SEND
        if self.startup or self.pulse_on:
            return earliest
        return max(earliest, self.next_background)

    def decide(self, t):
        """Return at most one action. A late deadline is dropped, never shifted."""
        self.expire(t)
        due = self.due()
        beat = self.next_beat
        action = "hold"
        correction = 0
        error = None
        part = self.comparison.index + 1 if beat is not None else 0
        lead = self.comparison.lead if part else None
        if self.every and self.pulse_on and t >= due:
            # A release is not a beat. Never feed it into the phase estimator,
            # even if the beat grid moved or was lost while the write was pending.
            self.value = self.low
            self.pulse_on = False
            self.release_at = None
            self.previous_send = t
            action = "down"
            if self.next_beat is not None:
                self.comparison.prepare(self.next_beat)
        elif beat is not None and t >= due:
            while self.due() <= t:
                part = self.comparison.index + 1
                lead = self.comparison.lead
                late = t - self.due()
                up = self.every or self.rise
                beat = self.next_beat
                if self.predictor:
                    correction = self.predictor.shift
                    beat = self.predictor.predict(beat)
                if self.every:
                    late = t - (beat - lead)
                    if getattr(self, "fast", False):
                        # The first few prediction deadlines can be limited by
                        # the preceding direct pulse rather than the full lead.
                        late = max(t - beat, t - max(beat - lead, self.next_rise()))
                self.rise = not up
                self.next_beat += self.period
                if self.predictor:
                    self.predictor.update(self.next_beat, self.period, self.tempo.confirmed)
                if not up:
                    self.comparison.prepare(self.next_beat)
                if beat >= self.duration_ms:
                    continue
                # With a long lead a lock can start on a trough immediately
                # after a background write. When already dim there is nothing
                # to send, even if a real write would be too close in time.
                if not up and self.value == self.low:
                    continue
                if (
                    late > MAX_LATE
                    or t - self.previous_send < self.min_send - 1e-6
                    or t - self.latest > 100
                ):
                    self.missed += 1
                    continue
                # Prompt downbeats may be predicted with no kick on the previous
                # subdivision. Soften only prolonged gaps in actual kick anchors.
                goal = self.low
                if up:
                    if self.focused:
                        permit = (
                            "hold"
                            if getattr(self, "fast", False) and t - self.live > 100
                            else self.tempo.permission(t, beat, self.period)
                        )
                        if permit != "rise":
                            self.withheld += 1
                            if permit == "swap" and not self.every and not self.pulse_on:
                                self.rise = True
                                self.swaps += 1
                            continue
                    goal = self.high
                    if self.comparison.manual and not self.focused:
                        age = t - self.anchor
                        factor = 0.35 if age >= 2200 else 0.65 if age >= 1300 else 1.0
                        goal = self.low + max(1, round(self.limit * factor))
                    if self.pulse_on:
                        # If a late downstroke was dropped, never intensify a
                        # held peak with an extra write on the following beat.
                        continue
                    if goal <= self.value:
                        # An acquisition can follow a louder background sample.
                        # Never label a downward transition as an upstroke.
                        goal = self.high

                if goal != self.value:
                    self.pulse_on = up
                    self.value = goal
                    self.previous_send = t
                    if up:
                        self.comparison.rises += 1
                        if self.every:
                            self.release_at = max(t + self.min_send, beat - lead + self.period * 0.46)
                    action = "up" if up else "down"
                    error = round(late, 3)
        elif beat is None and t >= due:
            if self.startup or self.pulse_on:
                self.value = max(self.low, self.value - self.limit)
                self.previous_send = t
                self.pulse_on = False
                action = "settle" if self.startup else "release"
                self.startup = self.value > self.low
            elif not self.focused:
                mix = self.sound.level(t) if t - self.live < 100 else 0
                goal = self.low + round(self.background_range * mix)
                if abs(goal - self.value) >= max(1, round(self.limit * 0.08)) or (
                    mix == 0 and self.value != self.low
                ):
                    action = "background"
                    self.value = goal
                    self.previous_send = t
            self.next_background = t + BACKGROUND_MS
        return {
            **({"correction_ms": round(correction, 3)} if self.predictor else {}),
            "value": self.value,
            "action": action,
            "lock": self.number if self.anchor is not None else 0,
            "part": part,
            "lead_ms": lead,
            "anchor_age_ms": round(t - self.anchor, 3) if self.anchor is not None else None,
            "soft": action == "up" and self.value < self.high,
            "beat_ms": round(beat, 3) if error is not None else None,
            "late_ms": error,
        }
