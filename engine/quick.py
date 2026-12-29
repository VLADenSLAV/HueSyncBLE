"""Modes 11 and 12. Use recent audio for tempo, never replay old light commands."""

from collections import deque
from statistics import median

import soft
from beat_only import PulseTempo
from rhythm import MAX_LATE, Rhythm
from tempo import MAX_PERIOD, MIN_PERIOD, bounded, fit


class QuickTempo(PulseTempo):
    def search(self, t, *, early=False):
        result = super().search(t, early=early)
        if result or len(self.recent) < 4:
            return result
        # Use just four consecutive attacks only if they form a tight line.
        # The next new hit must confirm it before a predicted pulse.
        pts = list(zip(range(-3, 1), list(self.recent)[-4:]))
        period, phase = fit(pts)
        if not MIN_PERIOD - 3 <= period <= MAX_PERIOD + 3:
            return None
        if max(abs(ts - phase - n * period) for n, ts in pts) > 12:
            return None
        self.confirmed.extend(pts)
        self.method = "early"
        return bounded(period), phase, 1

    def confirm(self, error):
        super().confirm(error)
        if self.method == "early" and self.validated == 1 and abs(error) <= 23:
            self.validated = 2


class FastTempo(QuickTempo):
    """Only anticipate a repeating run. Isolated kicks get direct pulses."""

    def __init__(self):
        super().__init__()
        self.sequence = deque(maxlen=13)
        self.repeat_at = None

    def clear(self):
        super().clear()
        self.sequence.clear()
        self.repeat_at = None

    def repeat(self, t):
        """Require three repetitions of the same non-uniform four-beat pattern.

        Every attack must match. Only forecast the next actual slot. Any
        missing, extra or displaced hit stops the pattern from renewing.
        """
        self.sequence.append(t)
        self.repeat_at = None
        for size in (2, 3, 4):
            if len(self.sequence) < 3 * size + 1:
                break
            stamps = list(self.sequence)[-3 * size - 1 :]
            p = (t - stamps[0]) / 12
            if not MIN_PERIOD - 1 <= p <= MAX_PERIOD + 1:
                continue
            slots = [round(2 * (s - t) / p) for s in stamps]
            gaps = [b - a for a, b in zip(slots, slots[1:])]
            if min(gaps) < 2 or max(gaps) > 5 or len(set(gaps)) == 1 or gaps != gaps[:size] * 3:
                continue
            # Refit absolute phase and period without extrapolating a
            # single noisy interval. Reject inconsistent bars.
            half, phase = fit(list(zip(slots, stamps)))
            errors = [abs(ts - phase - i * half) for i, ts in zip(slots, stamps)]
            if max(errors) > 26 or median(errors) > 13 or abs(t - phase) > 20:
                continue
            whole = [(i // 2, s) for i, s in zip(slots, stamps) if i % 2 == 0]
            period = bounded(2 * half)
            return period, phase, whole, phase + gaps[0] * period / 2
        return None

    def search(self, t, *, early=False):
        pattern = self.repeat(t)
        result = super().search(t, early=early)
        if not pattern:
            return result
        period, phase, points, self.repeat_at = pattern
        self.method = "pattern"
        self.confirmed.clear()
        self.confirmed.extend(points)
        return period, phase, 1

    def replacement(self, t, period, beat):
        pattern = self.repeat(t)
        if pattern and abs(period - pattern[0]) < period * 0.015:
            self.repeat_at = pattern[3]
        return super().replacement(t, period, beat)

    def keep(self, now, period):
        # Remember a proven beat through a short drum break. Permission to
        # *use* it is evaluated independently on each predicted onset.
        if self.sequence and now - self.sequence[-1] < 2.7 * period and self.method == "pattern":
            # A real syncopated kick can be midway between two beats.
            if now - self.confirmed[-1][1] <= 4.25 * period:
                return True
        if self.validated < 3 or len(self.confirmed) < 6:
            return False
        last, onset = self.confirmed[-1]
        if now - onset > min(3800, 8 * period):
            return False
        return (
            sum(
                abs(onset - stamp - (last - i) * period) <= 35
                for i, stamp in self.confirmed
                if last - i <= 12
            )
            >= 6
        )

    def permission(self, now, beat, period):
        result = super().permission(now, beat, period)
        if result != "rise":
            return result
        # Predict only repeated positions, never the gaps between kicks.
        recent = {
            round((beat - stamp) / period)
            for _, stamp in self.confirmed
            if 0 <= now - stamp < 9.5 * period
            and abs((beat - stamp + period / 2) % period - period / 2) < 46
        }
        if {1, 2, 3} <= recent:
            # Do not keep filling a recurring rest in a broken rhythm.
            if 4 not in recent and 8 not in recent and {5, 6, 7, 9} <= recent:
                return "hold"
            return "rise"
        if (
            {2, 4, 6, 8} <= recent
            and 1 not in recent
            and len(recent & {3, 5, 7}) <= 1
            and self.validated >= 3
        ):
            return "rise"
        return "hold"


class QuickRhythm(Rhythm):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.tempo = QuickTempo()
        self.latest_hit = self.last_rise = self.last_target = -1e9
        self.hit_ready = False
        self.direct_only = False
        self.fast = False
        self.accents_mode = False
        self.soft_active = False
        self.accent_at = None
        self.strength = 0.0
        self.losses = {}
        self.last_loss = None
        self.preempted = 0
        self.separation = 325
        self.last_switch = -1e9
        self.recent_rises = deque(maxlen=3)
        self.switch_count = 0

    def adjust(self, key, now):
        if key == "direct":
            if now - self.last_switch < 400:
                return
            self.last_switch = now
            self.switch_count += 1
            self.direct_only = not self.direct_only
            self.hit_ready = False
            self.accent_at = None
            print(
                "  Только обнаруженные удары."
                if self.direct_only
                else "  Автоматический переход к прогнозу.",
                flush=True,
            )
        elif not self.direct_only:
            self.comparison.request(key, now)

    def prime(self, rows, origin):
        """Accept only pre-roll measurements. Do not convert them into direct pulses."""
        for row in rows:
            stamp = row["ms"] - origin * 1000
            if -6000 <= stamp < 0:
                super().observe(row, stamp)
        self.expire(0)

    def observe(self, row, t):
        accepted = super().observe(row, t)
        if row["kick"] and row["fast_bass"] >= -45 and row["rms"] > -70:
            self.latest_hit = t
            self.hit_ready = True
        if self.accents_mode:
            if (
                self.startup
                or self.pulse_on
                or (not self.direct_only and self.tempo.repeat_at is not None)
                or t - max(0.0, self.latest_hit, self.last_target) < soft.WAIT_MS
                or t - self.last_rise < soft.SEPARATION
                or row["rms"] < -58
            ):
                self.accent_at = None
            else:
                # Leave two analysis windows for the bass detector to
                # recognise the same attack. A real kick always wins.
                if self.accent_at is not None and t - self.accent_at > soft.MAX_AGE:
                    self.accent_at = None
                value = soft.strength(self.sound, row, t)
                if value and self.accent_at is None:
                    self.accent_at, self.strength = t, value
                elif self.accent_at is not None:
                    self.strength = max(value, self.strength)
        return accepted

    def reset_gap(self, now):
        self.accent_at = None
        self.reset("stall", now)
        self.predictor.hint = None
        self.hit_ready = False
        self.latest_hit = -1e9
        self.last_target = -1e9
        self.latest = self.live = -1e9
        if self.pulse_on:
            self.release_at = max(now, self.previous_send + self.min_send)

    def ready(self):
        return (
            not self.direct_only
            and self.anchor is not None
            and self.tempo.validated >= (3 if self.tempo.method == "consensus" else 2)
        )

    def next_rise(self, *, direct=False):
        # A short syncopated triple can be 320 + 320 ms. Do not accumulate
        # delay within the triple. Across all output the old 3 x 335 ms
        # budget still holds, including across mode switches and audio gaps.
        limit = self.last_rise + (310 if direct and self.fast else self.separation)
        if self.fast and len(self.recent_rises) == 3:
            limit = max(limit, self.recent_rises[0] + 1005)
        return limit

    def due(self):
        if self.startup:
            return self.previous_send + self.min_send
        if self.pulse_on:
            return self.release_at
        if self.hit_ready and (self.fast or not self.ready()):
            return max(
                self.latest_hit,
                self.previous_send + self.min_send,
                self.next_rise(direct=True) if self.fast else -1e9,
            )
        if self.accents_mode and self.accent_at is not None:
            return max(
                self.accent_at + soft.ATTACK_DELAY, self.previous_send + self.min_send, self.next_rise()
            )
        if self.fast and self.tempo.repeat_at is not None and not self.direct_only:
            return max(
                self.tempo.repeat_at - self.comparison.lead,
                self.next_rise(),
                self.previous_send + self.min_send,
            )
        when = super().due()
        # Move gradually from direct timing to the requested lead, including
        # at 175 BPM. Do not skip the next beat just to make the full shift.
        if self.fast and self.next_beat is not None:
            return max(when, self.next_rise())
        return when

    def frame(self, action):
        return dict(
            value=self.value,
            action=action,
            lock=self.number if self.anchor is not None else 0,
            part=0,
            lead_ms=None,
            anchor_age_ms=None,
            soft=action == "hit" and not self.fast,
            beat_ms=None,
            late_ms=None,
            correction_ms=0,
        )

    def advance(self, now):
        if (
            self.fast
            and self.tempo.repeat_at is not None
            and self.tempo.repeat_at - self.comparison.lead < now
        ):
            self.tempo.repeat_at = None
        if (
            self.next_beat is not None
            and self.next_beat - self.comparison.lead + self.predictor.shift < now
        ):
            while self.next_beat - self.comparison.lead + self.predictor.shift < now:
                self.next_beat += self.period
            self.predictor.update(self.next_beat, self.period, self.tempo.confirmed)

    def after_hit(self, t):
        self.advance(t + (20 if self.fast else self.separation))
        if not self.fast or self.direct_only or self.next_beat is None or self.tempo.repeat_at is not None:
            return
        # A fresh off-grid attack can win while an older prediction is
        # still pending. If even the earliest legal start would be stale,
        # retire that slot now, without shifting phase or queuing a write.
        if self.next_rise() > self.next_beat + self.predictor.shift + MAX_LATE:
            self.preempted += 1
            self.next_beat += self.period
            self.predictor.update(self.next_beat, self.period, self.tempo.confirmed)

    def decide(self, t):
        self.expire(t)
        if self.startup:
            if t < self.due():
                return self.frame("hold")
            self.value = max(self.low, self.value - self.limit)
            self.startup = self.value > self.low
            self.previous_send = t
            self.advance(t + self.min_send)
            return self.frame("settle")
        if self.pulse_on:
            # Increase an existing accent without inserting a new dim/bright pair.
            if (
                self.soft_active
                and self.hit_ready
                and 0 <= t - self.latest_hit <= 55
                and t >= self.previous_send + self.min_send
                and t <= self.release_at + 8
            ):
                self.hit_ready = self.soft_active = False
                self.value = self.high
                self.previous_send = t
                self.release_at = t + 150
                self.after_hit(t)
                return self.frame("boost")
            tick = super().decide(t)
            if not self.pulse_on:
                self.soft_active = False
            return tick
        if self.hit_ready:
            age = t - self.latest_hit
            if age > (55 if self.fast else 75) or (not self.fast and self.ready()):
                self.hit_ready = False
            elif t >= self.due():
                self.hit_ready = False
                # Outside a stable run send a softer pulse immediately. Never
                # echo a kick for which an anticipatory command was sent.
                if (
                    0 <= age <= 75
                    and t >= self.next_rise(direct=True)
                    and self.latest_hit > self.last_target + 110
                ):
                    self.value = self.high if self.fast else self.low + round(0.72 * self.limit)
                    self.previous_send = self.last_rise = t
                    self.recent_rises.append(t)
                    self.release_at = t + (150 if self.fast else 165)
                    self.pulse_on = True
                    self.after_hit(t)
                    return dict(self.frame("hit"), hit_age_ms=round(age, 2))
        if self.next_beat is not None:
            self.advance(self.last_rise + (20 if self.fast else self.separation))
        if self.accents_mode and self.accent_at is not None:
            age = t - self.accent_at
            if age > soft.MAX_AGE or t - self.live > 60:
                self.accent_at = None
            elif t >= self.due() and not self.hit_ready:
                self.accent_at = None
                self.advance(t + 1)
                self.value = self.low + round(self.limit * (0.18 + (soft.SPAN - 0.18) * self.strength))
                self.previous_send = self.last_rise = t
                self.recent_rises.append(t)
                self.soft_active = True
                self.release_at = t + 185
                self.pulse_on = True
                tick = self.frame("accent")
                tick.update(soft=True, accent_age_ms=round(age, 2))
                return tick
            else:
                return self.frame("hold")
        if self.direct_only:
            self.advance(t + 1)
            return self.frame("hold")
        if self.fast and self.tempo.repeat_at is not None:
            # Use one timing source per rise. Continue to fit the underlying
            # grid for resumption when the pattern changes.
            due = self.due()
            if t < due:
                return self.frame("hold")
            beat = self.tempo.repeat_at
            self.tempo.repeat_at = None
            self.advance(t + 1)
            if (
                t - due > 55
                or t > beat
                or beat >= self.duration_ms
                or t - self.latest > 100
                or t - self.live > 100
                or t - self.previous_send < self.min_send
                or t < self.next_rise()
            ):
                self.missed += 1
                return self.frame("hold")
            self.value = self.high
            self.pulse_on = True
            self.previous_send = t
            self.comparison.rises += 1
            tick = self.frame("up")
            tick.update(
                beat_ms=round(beat, 3),
                lead_ms=self.comparison.lead,
                late_ms=round(t - due, 3),
                part=self.comparison.index + 1,
                pattern=True,
            )
        else:
            tick = super().decide(t)
        if tick["action"] == "up":
            self.last_rise = t
            self.recent_rises.append(t)
            self.last_target = tick["beat_ms"]
            if self.fast:
                self.release_at = t + 150
        return tick
