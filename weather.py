"""Optional sun services, queried only after the user selects a source or starts a place search."""

import hashlib
import ipaddress
import json
import math
import re
import socket
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import i18n
import solar

SOURCES = {
    "local": "На компьютере · без интернета",
    "meteo": "Open-Meteo",
    "norway": "MET Norway · Sunrise",
    "sunset": "Sunrise-Sunset.org",
    "custom": "Свой сайт или API",
}
HOSTS = {
    "meteo": "api.open-meteo.com",
    "norway": "api.met.no",
    "sunset": "api.sunrise-sunset.org",
}
MAX_BYTES = 1_500_000
MAX_SKEW = 20 * 60


class Problem(ValueError):
    """Only these curated errors may be displayed in the UI."""


def template(value):
    """Validate a public HTTPS address before persisting it. No authentication data."""
    text = value.strip()
    try:
        if not text or len(text) > 2048 or any(ord(x) < 32 for x in text) or "\\" in text:
            raise ValueError
        url = urlsplit(text)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.port not in (443, None)
        ):
            raise ValueError
        host = url.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", host) or host.endswith(
            (".local", ".internal", ".localhost")
        ):
            raise ValueError
        if any(
            k.lower() in ("key", "apikey", "api_key", "token", "access_token", "appid", "password")
            for k, _ in parse_qsl(url.query)
        ):
            raise Problem("Используйте публичный адрес без ключа API или пароля.")
        rest = url.path + url.query
        for word in ("{lat}", "{lon}", "{date}"):
            rest = rest.replace(word, "")
        if "{" in rest or "}" in rest:
            raise Problem("Допустимы только {lat}, {lon} и {date}.")
        return urlunsplit(
            (
                "https",
                host,
                quote(url.path or "/", safe="/%{}:@,+;=-"),
                quote(url.query, safe="&=+/%{},:?@;-"),
                "",
            )
        )
    except Problem:
        raise
    except (ValueError, UnicodeError):
        raise Problem("Укажите полный публичный адрес https:// без логина и пароля.") from None


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        raise Problem("Сайт перенаправляет запрос. Вставьте конечный HTTPS-адрес.")


def download(url, custom=False):
    if custom:
        host = urlsplit(url).hostname
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise Problem("Нужен публичный HTTPS-адрес.")
    req = Request(
        url,
        headers={
            "User-Agent": "HueSyncBLE/1.6.0 (desktop client for Windows)",
            "Accept": "application/json, application/geo+json, text/html;q=0.8",
        },
    )
    with build_opener(Direct()).open(req, timeout=7) as r:
        if r.status != 200:
            raise Problem("Сервис временно недоступен.")
        body = r.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise Problem("Ответ слишком большой. Используйте адрес API.")
        charset = r.headers.get_content_charset() or "utf-8-sig"
        if charset.lower() not in ("utf-8", "utf-8-sig", "windows-1251", "cp1251", "us-ascii"):
            charset = "utf-8-sig"
        return body.decode(charset, errors="replace").lstrip("\ufeff")


def search(query):
    query = query.strip()
    if not 2 <= len(query) <= 100:
        raise Problem("Введите название населённого пункта.")
    params = urlencode(
        dict(name=query, count=10, language="en" if i18n.english else "ru", format="json")
    )
    data = json.loads(download("https://geocoding-api.open-meteo.com/v1/search?" + params))
    choices = []
    for p in data.get("results", [])[:10]:
        lat, lon = round(float(p["latitude"]), 4), round(float(p["longitude"]), 4)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        names = [p.get(k) for k in ("name", "admin2", "admin1", "country")]
        name = ", ".join(dict.fromkeys(" ".join(n.split()) for n in names if isinstance(n, str) and n))[
            :140
        ]
        if name:
            choice = (name, lat, lon)
            key = p.get("timezone")
            if solar.city_zone({"city": "Свои координаты", "place_zone": key}):
                choice += (key,)
            choices.append(choice)
    if not choices:
        raise Problem("Место не найдено. Попробуйте другое написание или латиницу.")
    return choices


def fingerprint(cfg):
    name = cfg["sun_source"]
    address = cfg.get("sun_url", "") if name == "custom" else ""
    identity = [name, round(cfg["lat"], 4), round(cfg["lon"], 4), address]
    if cfg.get("city") == "Свои координаты" and cfg.get("place_zone"):
        identity.append(cfg["place_zone"])
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def address(cfg, day, zone=None):
    provider = cfg["sun_source"]
    # A thousandth of a degree is enough for solar times. Never send the device address.
    lat, lon = (f"{cfg[k]:.3f}" for k in ("lat", "lon"))
    if provider == "custom":
        return (
            template(cfg["sun_url"])
            .replace("{lat}", lat)
            .replace("{lon}", lon)
            .replace("{date}", day.isoformat())
        )
    base = "https://" + HOSTS[provider]
    if provider == "meteo":
        return (
            base
            + f"/v1/forecast?latitude={lat}&longitude={lon}&daily=sunrise,sunset&current=temperature_2m,cloud_cover&timezone=auto&timeformat=unixtime&forecast_days=4&past_days=1"
        )
    if provider == "sunset":
        return base + "/json?" + urlencode(dict(lat=lat, lng=lon, date=day.isoformat(), formatted=0))
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=zone).astimezone(zone)
    off = noon.strftime("%z")
    return (
        base
        + "/weatherapi/sunrise/3.0/sun?"
        + urlencode(dict(lat=lat, lon=lon, date=day.isoformat(), offset=off[:3] + ":" + off[3:]))
    )


class Page(HTMLParser):
    """Read explicit labels in static pages. No scripts, cookies, or linked content."""

    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template"):
            self.hidden += 1
        if not self.hidden:
            labels = dict(attrs)
            field = labels.get("itemprop", "")
            if field in ("sunrise", "sunset"):
                stamp = labels.get("datetime") or labels.get("content") or ""
                self.chunks.append(field + " " + stamp)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.chunks.append(data)


def page_pair(body):
    page = Page()
    page.feed(body)
    text = " ".join(" ".join(page.chunks).lower().split())
    pair = []
    for key in ("восход|рассвет|схід|sunrise", "закат|захід|sunset"):
        matches = set(
            re.findall(
                r"(?<!\w)(?:"
                + key
                + r")(?: (?:солнца|сонця))?\s*(?:[:—–-]|в)?\s*((?:\d{4}-\d\d-\d\d[t ])?\d{1,2}:\d\d(?::\d\d)?(?:z|[+-]\d\d:\d\d)?(?: ?[ap]m)?)",
                text,
            )
        )
        if len(matches) != 1:
            raise Problem(
                "На странице нет одной однозначной пары «Восход / Закат». Попробуйте JSON API."
            )
        pair.append(matches.pop().upper())
    return pair


def instant(value, day, zone=None):
    if isinstance(value, dict):
        value = value.get("time")
    if type(value) in (float, int):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
    val = str(value).strip()
    if re.fullmatch(r"\d{10}|\d{13}", val):
        return instant(int(val), day, zone)
    if re.match(r"^\d{1,2}:", val):
        if re.search(r"[AP]M$", val, re.I):
            raw = val.upper().replace(" ", "")
            hour, rest = raw[:-2].split(":", 1)
            val = f"{int(hour) % 12 + (12 if raw.endswith('PM') else 0):02d}:" + rest
        if val[1] == ":":
            val = "0" + val
        val = day.isoformat() + "T" + val
    dt = datetime.fromisoformat(val)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=zone)
    return dt.astimezone(UTC)


def parse(body, day, zone=None, custom=False):
    """Return pairs of UTC instants and optional current weather for display."""
    if body.lstrip().startswith("<") and custom:
        a, b = page_pair(body)
        obj = {"sunrise": a, "sunset": b}
    else:
        obj = json.loads(body)
    obs = {}
    current = obj.get("current", {})
    if isinstance(current, dict):
        for key, lo, hi in (("temperature_2m", -100, 70), ("cloud_cover", 0, 100), ("time", 0, 1e11)):
            val = current.get(key)
            if type(val) in (int, float) and lo <= val <= hi:
                obs[key] = val
    node = obj
    for name in ("daily", "results", "properties", "sys", "current"):
        if isinstance(obj.get(name), dict) and "sunrise" in obj[name]:
            node = obj[name]
            break
    rise, setting = node.get("sunrise"), node.get("sunset")

    def series(v):
        return v if isinstance(v, list) else [v]

    result = []
    for i, (r, s) in enumerate(zip(series(rise)[:12], series(setting)[:12])):
        if r is None or s is None:
            continue
        try:
            d = day
            dates = node.get("date", node.get("time"))
            if isinstance(dates, list) and i < len(dates):
                dates = dates[i]
            if isinstance(dates, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dates):
                d = date.fromisoformat(dates)
            result.append((instant(r, d, zone), instant(s, d, zone)))
        except (ValueError, TypeError, OverflowError, OSError):
            continue
    return result, obs


def checked(cfg, entries, now, zone=None):
    """Reject wrong days, implausible times, reversed fields and polar placeholders."""
    clean = {}
    today = now.astimezone(zone).date()
    for delta in (-1, 0, 1, 2):
        d = today + timedelta(days=delta)
        item = entries.get(d.isoformat(), {})
        if not isinstance(item, dict) or not item:
            continue
        valid = {}
        for k, fn in (("dawn", solar.sunrise), ("sun", solar.sunset)):
            stamp = item.get(k)
            if type(stamp) not in (int, float) or not 0 < stamp < 1e11 or not math.isfinite(stamp):
                continue
            actual = fn(d, cfg["lat"], cfg["lon"], zone)
            if (
                actual
                and abs(stamp - actual.timestamp()) <= MAX_SKEW
                and datetime.fromtimestamp(stamp, UTC).astimezone(zone).date() == d
            ):
                valid[k] = int(stamp)
        if len(valid) == 2:
            clean[d.isoformat()] = valid
    return clean


def load(cfg, now, zone=None):
    source = cfg["sun_source"]
    today = now.astimezone(zone).date()
    entries = {}
    observation = {}
    multi = source in ("norway", "sunset") or (source == "custom" and "{date}" in cfg["sun_url"])
    for i in range(2 if multi else 1):
        day = today + timedelta(days=i)
        try:
            raw = download(address(cfg, day, zone), custom=source == "custom")
            rows, obs = parse(raw, day, zone, source == "custom")
            if i == 0:
                observation = obs
            for pair in rows:
                for kind, event in zip(("dawn", "sun"), pair):
                    d = event.astimezone(zone).date().isoformat()
                    entries.setdefault(d, {})[kind] = int(event.timestamp())
            if i == 0 and today.isoformat() not in checked(cfg, entries, now, zone):
                raise Problem(
                    "Время не подходит для выбранного места и даты. Проверьте адрес и часовой пояс."
                )
        except Exception:
            if i == 0:
                raise
            break
    days = checked(cfg, entries, now, zone)
    if today.isoformat() not in days:
        raise Problem("Восход и закат на сегодня недоступны.")
    return dict(identity=fingerprint(cfg), stamp=now.timestamp(), days=days, weather=observation)


def available(cache, cfg, now, zone=None):
    if not cfg.get("city") or cfg.get("sun_source", "local") == "local" or not isinstance(cache, dict):
        return {}
    stamp = cache.get("stamp")
    if (
        cache.get("identity") != fingerprint(cfg)
        or type(stamp) not in (float, int)
        or not 0 <= now.timestamp() - stamp <= 36 * 3600
        or not isinstance(cache.get("days"), dict)
    ):
        return {}
    return checked(cfg, cache["days"], now, zone)
