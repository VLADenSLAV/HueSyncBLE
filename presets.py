"""Scene data and BLE encodings. Every catalogue entry comes from local, static data."""

import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import colors


def white(mired):
    # Planckian locus approximation in CIE 1931. Extrapolate the last 167 K
    # using the slope at the end of the fit for the very warm nightlight.
    temp = 1e6 / mired

    def point(t):
        if t <= 4000:
            x = -0.2661239e9 / t**3 - 0.2343580e6 / t**2 + 0.8776956e3 / t + 0.179910
        else:
            x = -3.0258469e9 / t**3 + 2.1070379e6 / t**2 + 0.2226347e3 / t + 0.240390
        if t <= 2222:
            y = -1.1063814 * x**3 - 1.34811020 * x * x + 2.18555832 * x - 0.20219683
        elif t <= 4000:
            y = -0.9549476 * x**3 - 1.37418593 * x * x + 2.09137015 * x - 0.16748867
        else:
            y = 3.081758 * x**3 - 5.8733867 * x * x + 3.75112997 * x - 0.37001483
        return x, y

    if temp < 1667:
        return tuple(v + (v - w) * (1667 - temp) / 10 for v, w in zip(point(1667), point(1677)))
    return point(temp)


@dataclass(frozen=True)
class Preset:
    name: str
    ru: str
    category: str
    level: int | None
    points: tuple
    mired: int | None

    @cached_property
    def swatches(self):
        return tuple(colors.rgb(*colors.gamut_c(*p)) for p in self.points)

    @property
    def description(self):
        if self.mired:
            return f"Белый свет  ·  ≈{round(1e6 / self.mired / 50) * 50} К"
        if self.category == "Музыка":
            return "Палитра Hue Sync  ·  адаптация"
        return "Палитра Hue  ·  5 точек XY"

    def tone(self, index):
        xy = self.points[0 if self.mired else index]
        return colors.field(4, colors.solid_xy(*xy))

    def scene(self):
        if self.mired:
            return self.tone(0)
        # Map from the catalogue XY directly, without an intermediate RGB preview.
        return colors.grad(
            b"\x50\x00\x00\x00" + b"".join(colors.gradient_point(*p) for p in self.points)
        )

    def band(self, focus):
        return self.tone((0, 2, 4)[focus])


def load():
    items = json.loads(
        Path(__file__).with_name("assets").joinpath("scenes.json").read_text(encoding="utf-8")
    )
    data = {}
    for entry in items:
        mired = entry.get("mired")
        if mired:
            points = (white(mired),)
        elif "xy" in entry:
            points = tuple(tuple(p) for p in entry["xy"])
        else:
            points = tuple(colors.xy(c) for c in entry["colors"])
        item = Preset(entry["name"], entry["ru"], entry["category"], entry["level"], points, mired)
        if (
            item.name in data
            or (item.level is not None and not 1 <= item.level <= 254)
            or len(points) != (1 if mired else 5)
            or any(x <= 0 or y <= 0 or x + y > 1 for x, y in points)
        ):
            raise ValueError(f"Недопустимая сцена {item.name}")
        data[item.name] = item
    return data


CATALOG = load()
DEFAULT_PICK = {"music": "Happy Energetic", "dusk": "Savannah Sunset", "light": "Arctic Aurora"}


def chosen(cfg, group):
    return CATALOG[cfg.get(group + "_preset", DEFAULT_PICK[group])]
