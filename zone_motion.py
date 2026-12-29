"""Rate-limited live meter with a bounded, single-use peak hold."""

from collections import deque

import zone_plan as plan

# Intervals are minimum spacing, not a promise of radio throughput.
PROFILES = {
    "Шаг 1": (1, 0, 100, 100, 125, 125, False),
    "Баланс": (2, 0, 100, 100, 125, 125, False),
    "Акценты": (0, 0, 100, 100, 125, 125, True),
    "Живее": (1, 100, 100, 0, 125, 150, False),
    "Плавно": (1, 200, 200, 0, 205, 280, False),
    "Медленнее": (1, 300, 300, 0, 320, 405, False),
}
PROFILE_KEYS = ("step", "rise", "fall", "hold", "edge_ms", "center_ms", "soft")
DEFAULTS = dict(
    layout=plan.EDGE,
    reverse=False,
    fine=True,
    level=20,
    gain=1,
    palette=list(plan.DEFAULT_PALETTE),
    quiet=25,
    predict=True,
    lead=23,
    accents=True,
    **dict(zip(PROFILE_KEYS, PROFILES["Шаг 1"])),
)
BOUNDS = dict(
    level=range(1, 51),
    gain=range(-6, 7),
    lead=range(261),
    step=range(5),
    rise=range(0, 401, 100),
    fall=range(0, 401, 100),
    hold=range(0, 161, 10),
    edge_ms=range(125, 501, 5),
    center_ms=range(125, 501, 5),
    quiet=(0, 25, 90, 300),
)


def normalized(settings):
    settings = settings if isinstance(settings, dict) else {}
    result = DEFAULTS.copy()
    for k, default in DEFAULTS.items():
        v = settings.get(k)
        if type(v) is not type(default) or (k in BOUNDS and v not in BOUNDS[k]):
            continue
        if k == "layout" and v not in plan.NAMES:
            continue
        if k == "palette":
            if len(v) != 4 or not all(isinstance(c, str) for c in v):
                continue
            try:
                plan.shades(tuple(v))
            except ValueError:
                continue
        result[k] = v
    result["palette"] = result["palette"].copy()
    return result


def profile(cfg):
    signature = tuple(cfg[k] for k in PROFILE_KEYS)
    return next((name for name, values in PROFILES.items() if signature == values), "Свои настройки")


def brightness(cfg):
    return min(127, max(1, round(cfg["level"] * 2.54)))


PLATEAU = 0.030
THRESHOLD = 0.64


def amount(layout, bars):
    return bars if layout == plan.EDGE else max(0, 2 * bars - 1)


def desired(level, layout, audible, fine=False):
    # Compress intermediate lengths a little but leave the top reachable.
    if not audible:
        return 0.0
    return max(1.0, min(1.0, max(0.0, level)) ** 1.25 * plan.count(layout, fine))


def next_bars(previous, layout, reverse, target, fine=None):
    if fine is None:
        fine = previous.fine
    if previous.fine != fine or (fine and (previous.layout != layout or reverse != previous.reverse)):
        filled = 1 - previous.pattern.count(".") / len(previous.pattern)
        if not filled:
            return 0
        # The two scales have different physical coverage for the same index.
        return min(
            range(1, plan.count(layout, fine) + 1),
            key=lambda j: abs(
                filled - ((j / plan.count(layout, True)) if fine else amount(layout, j) / 9)
            ),
        )
    if previous.layout != layout or reverse != previous.reverse:
        # Keep the number of active points as close as possible at a layout change.
        old = amount(previous.layout, previous.bars)
        if layout == plan.CENTER:
            return (old + 1) // 2
        return old
    delta = target - previous.bars
    if abs(delta) < THRESHOLD:
        return previous.bars
    return previous.bars + (1 if delta > 0 else -1)


def travel(delta, count, step_cap=None):
    """Bound travel in fractions of the scale, including mirrored pairs."""
    gap = abs(delta)
    if gap < THRESHOLD:
        return 0
    if step_cap is not None:
        # Keep each side fixed in colour. Only the leading boundary moves.
        # "Баланс" allows a double step for a large discrepancy only.
        if step_cap > 2:
            return (1 if delta > 0 else -1) * min(step_cap, max(1, int(gap * 0.64 + 0.5)))
        limit = 2 if step_cap == 2 and gap >= max(2.0, count / 3) else 1
        return limit if delta > 0 else -limit
    # Maximum 4 of 16 at the edge, 2 of 8 mirrored pairs. A modest
    # change moves by one. Never overshoot a requested discrete position.
    limit = max(1, round(count * (0.25 if delta > 0 else 0.19)))
    step = min(limit, max(1, int(gap * (0.64 if delta > 0 else 0.60) + 0.50)))
    return step if delta > 0 else -step


class Motion:
    def __init__(self, last, *, instant=True, soft=True):
        self.last = last
        self.due = -1e9
        self.fade_end = -1e9
        self.instant = instant
        self.soft = soft
        self.reset()

    def reset(self):
        self.config = None
        self.peaks = deque(maxlen=32)
        self.goal = 0.0
        self.held_ms = 0.0

    def choice(self, t, level, audible, cfg, fine_allowed=True):
        layout = cfg["layout"]
        reverse = layout == plan.EDGE and cfg["reverse"]
        fine = cfg["fine"] and fine_allowed and self.last.mode == plan.SEGMENTS
        config = (layout, reverse, fine)
        switch = (self.last.layout, self.last.reverse, self.last.fine) != config
        if cfg is not self.config or switch or not audible:
            self.peaks.clear()
            self.config = cfg
        target = desired(level, layout, audible, fine)
        self.goal, self.held_ms = target, 0.0
        hold = cfg["hold"] * 0.001
        if hold and audible and not switch:
            while self.peaks and t - self.peaks[0][0] > hold:
                self.peaks.popleft()
            size = plan.count(layout, fine)
            if target - self.last.bars >= max(THRESHOLD, 0.18 * size):
                while self.peaks and self.peaks[-1][1] <= target:
                    self.peaks.pop()
                self.peaks.append((t, target))
            for stamp, peak in self.peaks:
                aged = peak - max(0.0, t - stamp - PLATEAU) * 7.0 * size
                if aged > self.goal:
                    self.goal = aged
                    self.held_ms = (t - stamp) * 1000
        if t < self.due:
            return self.last
        if switch:
            pos = next_bars(self.last, layout, reverse, target, fine)
        else:
            pos = self.last.bars + travel(
                self.goal - self.last.bars, plan.count(layout, fine), cfg["step"] or None
            )
        fade = cfg["rise"] if not switch and pos > self.last.bars else cfg["fall"]
        if fade == 0 and not self.instant:
            fade = 100
        pic = plan.picture(
            layout,
            pos,
            reverse,
            self.last.mode,
            fade,
            fine,
            cfg["soft"] and self.soft,
            tuple(cfg["palette"]),
            brightness(cfg),
        )
        # Keep an unchanged position if only the last transition differed.
        if not switch and pic.color == self.last.color and pic.level == self.last.level:
            return self.last
        return pic

    def commit(self, pic, t, cfg, fast):
        self.last = pic
        self.peaks.clear()
        self.fade_end = t + pic.fade / 1000
        interval = cfg["edge_ms" if pic.layout == plan.EDGE else "center_ms"] / 1000
        self.due = max(self.fade_end, t + interval, t + 1 / (plan.RATE if fast else 6))
