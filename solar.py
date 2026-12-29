"""Local sunrise and sunset calculations. Dates are local, instants are always UTC."""

import math as m
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CITIES = {
    "Москва": (55.7558, 37.6173),
    "Санкт-Петербург": (59.9343, 30.3351),
    "Казань": (55.79, 49.12),
    "Екатеринбург": (56.84, 60.61),
    "Новосибирск": (55.03, 82.92),
    "Краснодар": (45.04, 38.98),
    "Ростов-на-Дону": (47.23, 39.72),
    "Сочи": (43.59, 39.72),
    "Самара": (53.20, 50.15),
    "Калининград": (54.71, 20.51),
    "Нижний Новгород": (56.33, 44.01),
    "Пермь": (58.01, 56.25),
    "Уфа": (54.74, 55.97),
    "Красноярск": (56.01, 92.87),
    "Омск": (54.99, 73.37),
    "Челябинск": (55.16, 61.40),
    "Владивосток": (43.12, 131.88),
    "Киев": (50.45, 30.52),
    "Харьков": (49.99, 36.23),
    "Одесса": (46.48, 30.73),
    "Днепр": (48.46, 35.05),
    "Мариуполь": (47.0951, 37.5413),
    "Волноваха": (47.6008, 37.4936),
    "Мангуш": (47.0563, 37.3119),
    "Новоазовск": (47.1139, 38.0860),
    "Урзуф": (46.9150, 37.1043),
    "Ялта (Приазовье)": (46.9610, 37.2745),
    "Розовка (Запорожская обл.)": (47.3954, 37.0708),
    "Бердянск": (46.7558, 36.7882),
    "Львов": (49.84, 24.03),
    "Минск": (53.90, 27.57),
    "Брест": (52.10, 23.69),
    "Гомель": (52.43, 30.98),
    "Алматы": (43.24, 76.92),
    "Астана": (51.17, 71.43),
    "Ташкент": (41.31, 69.28),
    "Тбилиси": (41.72, 44.79),
    "Ереван": (40.18, 44.51),
    "Рига": (56.95, 24.11),
    "Вильнюс": (54.69, 25.28),
    "Таллин": (59.44, 24.75),
    "Варшава": (52.23, 21.01),
    "Берлин": (52.52, 13.40),
    "Прага": (50.08, 14.43),
    "Кишинёв": (47.01, 28.86),
    "Баку": (40.41, 49.87),
    "Лондон": (51.51, -0.13),
}


# IANA rules for the offline city list. No additional location service is contacted.
CITY_ZONES = {
    city: key
    for key, names in {
        "Europe/Moscow": (
            "Москва",
            "Санкт-Петербург",
            "Казань",
            "Краснодар",
            "Ростов-на-Дону",
            "Сочи",
            "Нижний Новгород",
        ),
        "Asia/Yekaterinburg": ("Екатеринбург", "Пермь", "Уфа", "Челябинск"),
        "Asia/Novosibirsk": ("Новосибирск",),
        "Europe/Samara": ("Самара",),
        "Europe/Kaliningrad": ("Калининград",),
        "Asia/Krasnoyarsk": ("Красноярск",),
        "Asia/Omsk": ("Омск",),
        "Asia/Vladivostok": ("Владивосток",),
        "Europe/Kyiv": (
            "Киев",
            "Харьков",
            "Одесса",
            "Днепр",
            "Мариуполь",
            "Волноваха",
            "Мангуш",
            "Новоазовск",
            "Урзуф",
            "Ялта (Приазовье)",
            "Розовка (Запорожская обл.)",
            "Бердянск",
            "Львов",
        ),
        "Europe/Minsk": ("Минск", "Брест", "Гомель"),
        "Asia/Almaty": ("Алматы", "Астана"),
        "Asia/Tashkent": ("Ташкент",),
        "Asia/Tbilisi": ("Тбилиси",),
        "Asia/Yerevan": ("Ереван",),
        "Europe/Riga": ("Рига",),
        "Europe/Vilnius": ("Вильнюс",),
        "Europe/Tallinn": ("Таллин",),
        "Europe/Warsaw": ("Варшава",),
        "Europe/Berlin": ("Берлин",),
        "Europe/Prague": ("Прага",),
        "Europe/Chisinau": ("Кишинёв",),
        "Asia/Baku": ("Баку",),
        "Europe/London": ("Лондон",),
    }.items()
    for city in names
}


def city_zone(cfg):
    """Pick the civil day of a known city, falling back to the computer clock."""
    name = cfg.get("city")
    key = cfg.get("place_zone") if name == "Свои координаты" else CITY_ZONES.get(name)
    if not isinstance(key, str) or not key or len(key) > 80:
        return None
    try:
        return ZoneInfo(key)
    except (ValueError, ZoneInfoNotFoundError, OSError):
        return None


def destination(lat, lon, km, bearing):
    """Approximate point at the specified great-circle distance and initial bearing."""
    phi, lam, angle = map(m.radians, (lat, lon, bearing))
    arc = km / 6371.0088
    y = m.asin(m.sin(phi) * m.cos(arc) + m.cos(phi) * m.sin(arc) * m.cos(angle))
    x = lam + m.atan2(m.sin(angle) * m.sin(arc) * m.cos(phi), m.cos(arc) - m.sin(phi) * m.sin(y))
    return round(m.degrees(y), 4), round((m.degrees(x) + 180) % 360 - 180, 4)


def _event(day, lat, lon, zone, sign):
    """NOAA solar coordinates, iterative apparent upper-limb crossing."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Координаты вне диапазона")
    if abs(lat) == 90:
        return None
    r = m.radians
    for k in (0, -1, 1):
        base = datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=k)
        mins = 720 + sign * 360 - 4 * lon
        for _ in range(4):
            t = (base.timestamp() / 86400 + mins / 1440 - 10957.5) / 36525
            L = r((280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360)
            M = r(357.52911 + t * (35999.05029 - 0.0001537 * t))
            e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
            c = (
                (1.914602 - t * (0.004817 + 0.000014 * t)) * m.sin(M)
                + (0.019993 - 0.000101 * t) * m.sin(2 * M)
                + 0.000289 * m.sin(3 * M)
            )
            w = r(125.04 - 1934.136 * t)
            la = L + r(c - 0.00569 - 0.00478 * m.sin(w))
            ob = r(23.439291 - 0.0130042 * t + 0.00256 * m.cos(w))
            d = m.asin(m.sin(ob) * m.sin(la))
            y = m.tan(ob / 2) ** 2
            eq = 4 * m.degrees(
                y * m.sin(2 * L)
                - 2 * e * m.sin(M)
                + 4 * e * y * m.sin(M) * m.cos(2 * L)
                - 0.5 * y * y * m.sin(4 * L)
                - 1.25 * e * e * m.sin(2 * M)
            )
            cosH = (m.cos(r(90.833)) - m.sin(r(lat)) * m.sin(d)) / (m.cos(r(lat)) * m.cos(d))
            if abs(cosH) > 1:
                break
            mins = 720 - 4 * lon - eq + sign * 4 * m.degrees(m.acos(cosH))
        else:
            v = base + timedelta(minutes=mins)
            if v.astimezone(zone).date() == day:
                return v.replace(microsecond=0)
    return None


def sunset(day, lat, lon, zone=None):
    return _event(day, lat, lon, zone, 1)


def sunrise(day, lat, lon, zone=None):
    return _event(day, lat, lon, zone, -1)


def schedule(cfg, now, zone=None, kind="sun"):
    if zone is None:
        zone = cfg.get("_zone")
    day = now.astimezone(zone).date()
    fn, shift = (sunrise, "dawn_offset") if kind == "dawn" else (sunset, "offset")
    for delta in (-1, 0, 1, 2):
        dt = day + timedelta(days=delta)
        stamp = cfg.get("_online", {}).get(dt.isoformat(), {}).get(kind)
        event = (
            datetime.fromtimestamp(stamp, UTC)
            if stamp is not None
            else fn(dt, cfg["lat"], cfg["lon"], zone)
        )
        if event is not None:
            yield dt.isoformat(), event, event + timedelta(minutes=cfg.get(shift, 0))


def events(cfg, now, zone=None, include_done=False):
    # Keeping both offset dates avoids duplicate triggers around local midnight.
    for kind, record, since in (("sun", "lastday", "enabled_at"), ("dawn", "lastdawn", "dawn_enabled")):
        if not cfg.get(kind) or not cfg.get("city"):
            continue
        for day, _, at in schedule(cfg, now, zone, kind):
            if (not include_done and day <= cfg.get(record, "")) or at.timestamp() < cfg.get(since, 0):
                continue
            yield at, kind, day


def pending_event(cfg, now, zone=None):
    pool = [
        e
        for e in events(cfg, now, zone, include_done=True)
        if e[0] <= now < e[0] + timedelta(minutes=90)
    ]
    # The latest action wins when the wake-up windows overlap in high latitudes.
    winner = max(pool, key=lambda e: (e[0], e[1] == "dawn"), default=None)
    if winner and winner[2] > cfg.get("lastday" if winner[1] == "sun" else "lastdawn", ""):
        return winner
    return None


def pending(cfg, now, zone=None):
    item = pending_event(cfg, now, zone)
    return item[2] if item and item[1] == "sun" else None


def countdown(at, now):
    seconds = max(0, m.ceil((at - now).total_seconds()))
    h, rem = divmod(seconds, 3600)
    minutes, s = divmod(rem, 60)
    return f"{h:02d}:{minutes:02d}:{s:02d}"
