"""LCX004 colour conversion and constrained partial updates."""

import struct

from scene import parse_tlv, xy_near

ORIGINAL = bytes.fromhex("50000000 673e63 d33c6b 72ab69 ace326 56730e")
DEFAULT = ["#ff0000", "#ff4b23", "#ff6751", "#006bff", "#3000ff"]

# Counter-clockwise primaries for Hue Gamut C in the CIE 1931 xy plane.
GAMUT_C = ((0.6915, 0.3083), (0.1700, 0.7000), (0.1532, 0.0475))
_EDGES = tuple(zip(GAMUT_C, GAMUT_C[1:] + GAMUT_C[:1]))


def clip(n, lo, hi):
    return min(hi, max(n, lo))


def field(t, data):
    return bytes((t, len(data))) + data


def transition(ms):
    if ms not in (0, 100, 200, 300, 400):
        raise ValueError("Некорректное время перехода")
    return field(5, struct.pack("<H", ms // 100))


def lum(level):
    if not 1 <= level <= 254:
        raise ValueError("Яркость вне диапазона")
    return bytes((2, 1, level))


def xy(color):
    rgb = bytes.fromhex(color.lstrip("#"))
    r, g, b = [((v / 255 + 0.055) / 1.055) ** 2.4 if v > 10 else v / 3294.6 for v in rgb]
    X = 0.4124564 * r + 0.3575761 * g + 0.1804375 * b
    Y = 0.2126729 * r + 0.7151522 * g + 0.072175 * b
    Z = 0.0193339 * r + 0.119192 * g + 0.9503041 * b
    if X + Y + Z < 1e-10:
        return 0.3127, 0.329
    return X / (X + Y + Z), Y / (X + Y + Z)


def rgb(x, y):
    X = x / max(0.00001, y)
    Z = (1 - x - y) / max(0.00001, y)
    v = [
        3.2404542 * X - 1.5371385 - 0.4985314 * Z,
        -0.969266 * X + 1.8760108 + 0.041556 * Z,
        0.0556434 * X - 0.2040259 + 1.0572252 * Z,
    ]
    return "#" + "".join(
        "%02x" % round(255 * (1.055 * k ** (1 / 2.4) - 0.055 if k > 0.0031308 else k * 12.92))
        for k in [max(0, a / max(v)) for a in v]
    )


def gamut_c(x, y):
    """Keep in-gamut xy or find the nearest point on the three finite edges."""
    if all((u - a) * (y - b) >= (v - b) * (x - a) for (a, b), (u, v) in _EDGES):
        return x, y
    best = float("inf")
    for (a, b), (u, v) in _EDGES:
        dx, dy = u - a, v - b
        t = clip(((x - a) * dx + (y - b) * dy) / (dx * dx + dy * dy), 0.0, 1.0)
        px, py = a + t * dx, b + t * dy
        dist = (x - px) ** 2 + (y - py) ** 2
        if dist < best:
            best, result = dist, (px, py)
    return result


def solid_xy(x, y):
    return struct.pack("<HH", *(round(a * 65535) for a in gamut_c(x, y)))


def pair(c):
    return solid_xy(*xy(c))


def pack(x, y):
    return (
        clip(round(4095 * x / 0.7347), 0, 4095) + (clip(round(4095 * y / 0.8431), 0, 4095) << 12)
    ).to_bytes(3, "little")


def unpack(data):
    n = int.from_bytes(data, "little")
    return (n & 4095) * 0.7347 / 4095, (n >> 12) * 0.8431 / 4095


def gradient_point(x, y):
    # LCX004 clips the *decoded* 12-bit point. Rounding only after projection
    # would shift some channels compared with the device readback.
    point = unpack(pack(x, y))
    return pack(*gamut_c(*point))


def palette(colors):
    if len(colors) != 5:
        raise ValueError("Нужно пять цветов")
    return b"\x50\x00\x00\x00" + b"".join(gradient_point(*xy(c)) for c in colors)


def decode_palette(p):
    # Both five-point scenes and the segmented nine-point indicator need
    # to be readable here, including during recovery after a disconnect.
    if (
        len(p) < 7
        or p[1] not in (0, 2, 4, 6)
        or p[2:4] != bytes(2)
        or p[0] & 15
        or not 1 <= (p[0] >> 4) <= 9
        or len(p) != 4 + 3 * (p[0] >> 4)
    ):
        raise ValueError("Эта палитра пока не поддерживается")
    points = [unpack(p[j : j + 3]) for j in range(4, len(p), 3)]
    if not all(x > 0 and y > 0 and x + y <= 1.001 for x, y in points):
        raise ValueError("Координаты вне диапазона")
    return [rgb(x, y) for x, y in points]


def grad(p, window=b"\x28\x00"):
    decode_palette(p)
    if len(window) != 2 or not 1 <= window[0] <= 72 or window[1] > 72:
        raise ValueError("Неизвестное окно градиента")
    return field(7, p) + field(9, window)


def color_fields(tags):
    if (
        tags.get(6, b"\0") != b"\0"
        or tags.get(10, b"\0") != b"\0"
        or set(tags) - {1, 2, 3, 4, 5, 6, 7, 9, 10}
    ):
        raise ValueError("Остановите динамический эффект в Hue")
    if 7 in tags:
        if 9 not in tags:
            raise ValueError("Нет параметров градиента")
        return grad(tags[7], tags[9])
    if len(tags.get(4, b"")) == 4 and tags[4] != b"\xff" * 4:
        a, b = struct.unpack("<HH", tags[4])
        if a * b and a + b <= 65535:
            return field(4, tags[4])
    if len(tags.get(3, b"")) == 2 and 153 <= int.from_bytes(tags[3], "little") <= 500:
        return field(3, tags[3])
    raise ValueError("Цвет нельзя надёжно сохранить. Выберите статичную сцену в Hue.")


def snapshot(raw):
    tags = parse_tlv(raw)
    if tags.get(1) not in (b"\0", b"\1") or len(tags.get(2, b"")) != 1:
        raise ValueError("Нет состояния питания и яркости")
    lum(tags[2][0])
    return dict(power=tags[1][0], level=tags[2][0], color=color_fields(tags).hex())


def validate(s):
    if s["power"] not in (0, 1) or type(s["level"]) != int:
        raise ValueError("Повреждён снимок")
    c = bytes.fromhex(s["color"])
    if c and color_fields(parse_tlv(c)) != c:
        raise ValueError("Недопустимое поле")
    lum(s["level"])
    return s


def match(x, y):
    a, b = parse_tlv(bytes.fromhex(x)), parse_tlv(bytes.fromhex(y))
    if 4 in a and 4 in b:
        return xy_near(a[4].hex(), b[4].hex())
    return a == b


def palette_rounding(actual, target):
    """Only for applying a new scene. Never relax the recovery comparison."""
    a, b = (parse_tlv(bytes.fromhex(value)) for value in (actual, target))
    if set(a) != {7, 9} or set(b) != {7, 9} or a[9] != b[9]:
        return False
    left, right = a[7], b[7]
    if len(left) != len(right) or left[:4] != right[:4] or len(left) < 7:
        return False
    for pos in range(4, len(left), 3):
        x, y = (int.from_bytes(p[pos : pos + 3], "little") for p in (left, right))
        if abs((x & 4095) - (y & 4095)) > 2 or abs((x >> 12) - (y >> 12)) > 2:
            return False
    return True


def paint(value, level=None, ms=100):
    tags = parse_tlv(value)
    if value and color_fields(tags) != value:
        raise ValueError("Цвет")
    if not value and level is None:
        raise ValueError("Пустая команда")
    tags[5] = transition(ms)[2:]
    if level is not None:
        tags[2] = lum(level)[2:]
    return b"".join(field(k, tags[k]) for k in sorted(tags))


def custom(cfg, group):
    """Only explicit selections request a change of scene."""
    style = cfg.get(group + "_style", 0)
    if (group == "music" and style == 4) or (group == "dusk" and style == 3):
        from presets import chosen

        return chosen(cfg, group).scene()
    if style == 1:
        return field(4, pair(cfg[group + "_color"]))
    if style == 2:
        return grad(palette(cfg[group + "_palette"]))
    return b""
