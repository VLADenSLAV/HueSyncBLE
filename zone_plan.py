"""Finite LCX004 command set. 07 carries chromaticities, not per-point brightness."""

import re
from dataclasses import dataclass
from functools import lru_cache

import colors

LEVEL = 51
IDLE = 3
RATE = 8
SEGMENTS, SMOOTH = 6, 0
EDGE, CENTER = "edge", "center"
NAMES = {EDGE: "От края", CENTER: "От центра"}
SHADES = {"G": "#00ff00", "Y": "#ffff00", "R": "#ff0000", ".": "#0040ff"}
# A softened boundary is still one of the nine palette entries. Lowercase
# distinguishes the intermediate chromaticity from the saturated interior.
SHADES.update(g="#00dbb0", y="#ffeb94", r="#ff4482")
RANGES = {EDGE: "GGGGYYYRR", CENTER: "GGYYR"}
WINDOW = bytes([72, 0])


def graph(layout, bars, reverse=False):
    key = RANGES[layout]
    if type(bars) is not int or not 0 <= bars <= len(key):
        raise ValueError("Недопустимая длина индикатора")
    part = key[:bars].ljust(len(key), ".")
    if layout == CENTER:
        # Explicit pairs around point 5 are independent of strip direction.
        return part[:0:-1] + part
    return part[::-1] if reverse else part


# Trial profile only. The device reported 16 logical pixels via A001.
# This models a point-sampled, uniform, segmented renderer. It does NOT
# imply 16 addressable LEDs; the real pixel grouping must be observed.
PIXELS = 16
FINE_RANGES = {EDGE: "GGGGGGGYYYYRRRRR", CENTER: "GGGYYYYR"}


def count(layout, fine=False):
    return len((FINE_RANGES if fine else RANGES)[layout])


def fine_graph(layout, bars, reverse=False):
    seq = FINE_RANGES[layout]
    if type(bars) is not int or not 0 <= bars <= len(seq):
        raise ValueError("Шаг вне диапазона")
    on = seq[:bars].ljust(len(seq), ".")
    if layout == CENTER:
        return on[::-1] + on
    return on[::-1] if reverse else on


def fine_fields(layout, bars, reverse):
    """Use only the four planned windows (units of 1/8), reflected for R.
    Derive the nine chromaticities from the requested logical pattern.
    Reject a frame if a mapped slot would need more than one chromaticity.
    """
    goal = fine_graph(layout, bars, reverse)
    width, offset = 64, 4 if bars % 2 else 0
    if layout == EDGE:
        if bars in (8, 10):
            width, offset = 68, 4
        if bars in (12, 14):
            width, offset = 72, 0
        if bars == 16:
            width, offset = 64, 4
    else:
        if bars in (4, 6):
            width, offset = 72, 0
        if bars == 8:
            width, offset = 64, 4
    if reverse:
        offset = 72 - width - offset
    slots = [None] * 9
    for i, code in enumerate(goal):
        j = (offset * 32 + width * (2 * i + 1)) // 256
        if slots[j] not in (None, code):
            raise ValueError("Несовместимые точки окна")
        slots[j] = code
    return goal, "".join(k or "." for k in slots), bytes([width, offset])


def soften(pattern, codes, window, fine):
    # Color only slots touching blue on the active side. The two sides can
    # share one slot near the centre, or a slot may span two model positions.
    if "." not in pattern or not pattern.strip("."):
        return pattern, codes
    width, offset = window
    slots = [(offset * 32 + width * (2 * i + 1)) // 256 if fine else i for i in range(len(pattern))]
    codes = list(codes)
    for i, current in enumerate(pattern):
        if current != "." and ((i and pattern[i - 1] == ".") or pattern[i + 1 : i + 2] == "."):
            j = slots[i]
            codes[j] = codes[j].lower()
    return "".join(codes[j] for j in slots), "".join(codes)


@dataclass(frozen=True)
class Picture:
    layout: str
    bars: int
    reverse: bool
    mode: int
    pattern: str
    color: bytes
    command: bytes
    level: int
    fade: int
    fine: bool
    palette_codes: str
    window: bytes

    @property
    def softened(self):
        return any(c.islower() for c in self.palette_codes)

    def state(self):
        return dict(power=1, level=self.level, color=self.color.hex())


DEFAULT_PALETTE = tuple(SHADES[k] for k in "GYR.")


@lru_cache(maxsize=48)
def shades(palette):
    if len(palette) != 4 or not all(
        isinstance(c, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", c) and c != "#000000" for c in palette
    ):
        raise ValueError("Укажите четыре цвета. Чёрный не поддерживается.")
    result = dict(zip("GYR.", palette))
    for k in "GYR":
        if result[k].lower() == SHADES[k] and result["."].lower() == SHADES["."]:
            result[k.lower()] = SHADES[k.lower()]
        else:
            c = bytes.fromhex(result[k][1:])
            bg = bytes.fromhex(result["."][1:])
            result[k.lower()] = (
                "#" + bytes(round((a * a * 0.70 + b * b * 0.30) ** 0.5) for a, b in zip(c, bg)).hex()
            )
    return result


@lru_cache(maxsize=1024)
def picture(
    layout, bars, reverse, mode, fade=100, fine=False, soft=False, palette=DEFAULT_PALETTE, level=LEVEL
):
    if fade not in (0, 100, 200, 300, 400) or type(level) is not int or not 1 <= level <= 127:
        raise ValueError("Переход или яркость вне диапазона")
    if mode not in (SEGMENTS, SMOOTH) or (reverse and layout == CENTER):
        raise ValueError("Недопустимый режим")
    if fine:
        if mode != SEGMENTS:
            raise ValueError("Для 16 позиций нужен сегментный режим")
        pattern, codes, window = fine_fields(layout, bars, reverse)
    else:
        pattern = codes = graph(layout, bars, reverse)
        window = WINDOW
    if soft:
        pattern, codes = soften(pattern, codes, window, fine)
    if not bars:
        level = min(IDLE, level)
    mapping = shades(palette)
    payload = bytes([0x90, mode, 0, 0]) + b"".join(
        colors.gradient_point(*colors.xy(mapping[c])) for c in codes
    )
    value = colors.grad(payload, window)
    return Picture(
        layout,
        bars,
        reverse,
        mode,
        pattern,
        value,
        colors.paint(value, level, fade),
        level,
        fade,
        fine,
        codes,
        window,
    )
