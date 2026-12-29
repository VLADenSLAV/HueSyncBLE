"""Mode 13. Only fresh changes in the sound can request a gentle rise."""

from statistics import median

WAIT_MS = 1500
SEPARATION = 540
ATTACK_DELAY = 40
MAX_AGE = 95
SPAN = 0.42


def strength(sound, row, t):
    """Compare recent loudness with the preceding local range, in dB.

    No metronome. Step changes, gradual swells and simultaneous spectral
    transients are accepted, but continuous tones and silence stay flat.
    """
    if row["rms"] < -58 or len(sound.history) < 14:
        return 0

    def level(r):
        return 0.72 * r["rms"] + 0.28 * r["peak"]

    now = level(row)
    recent = [level(r) for ts, r in reversed(sound.history) if 35 <= t - ts <= 160]
    if len(recent) < 3:
        return 0
    jump = now - median(recent)
    snap = bool(row.get("snap")) and sound.flux[-1] >= 10
    accent = snap or (sound.flux[-1] >= 18 and sound.flux40[-1] >= 20)
    if jump < (0.45 if accent else 1.15):
        if jump < 0.25:
            return 0
        earlier = [level(r) for ts, r in sound.history if 340 <= t - ts <= 620 and r["rms"] > -65]
        if len(earlier) < 8 or now - median(earlier) < 2.4:
            return 0
    base = sorted(level(r) for ts, r in sound.history if 150 <= t - ts <= 2500 and r["rms"] > -65)
    if len(base) < 6:
        return 0
    lo, hi = base[len(base) // 8], base[-1 - len(base) // 8]
    volume = min(1.0, max(0.0, (now - lo) / max(4.0, hi - lo)))
    if volume < 0.28 and not (accent and jump >= 2.5):
        return 0
    return min(1.0, 0.48 * volume + 0.34 * min(1.0, jump / 5) + 0.18 * accent)
