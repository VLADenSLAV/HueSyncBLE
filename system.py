import ctypes
import json
import logging
import os
import sys
from copy import deepcopy
from pathlib import Path

import zone_motion
from colors import DEFAULT
from presets import CATALOG, DEFAULT_PICK

NAME = "Hue Sync BLE"
ROOT = Path(os.getenv("LOCALAPPDATA", Path.home())) / "HueSyncBLE-Community"
ROOT.mkdir(exist_ok=True, parents=True)
CONFIG = ROOT / "preferences.json"
RECOMMENDED = dict(intensity=2, cap=50, sensitivity=60, predict=True, lead=140, soft=False, whole=True)
DEFAULTS = dict(
    **RECOMMENDED,
    address="",
    device_name="",
    language="",
    format_version=12,
    music_view=0,
    zones=zone_motion.normalized({}),
    music_preset=DEFAULT_PICK["music"],
    dusk_preset=DEFAULT_PICK["dusk"],
    light_preset=DEFAULT_PICK["light"],
    light_scene_level=True,
    favorites=[],
    music_style=0,
    music_color="#a469ff",
    music_palette=DEFAULT.copy(),
    band_colors=["#ff4838", "#ae50ff", "#33dfff"],
    dusk_style=0,
    dusk_color="#ff9847",
    dusk_palette=["#ff532d", "#ff7432", "#ff9748", "#ffb266", "#ffce92"],
    adjust_dusk=False,
    dusk_level=45,
    fade=0,
    dawn=False,
    dawn_offset=0,
    dawn_enabled=0.0,
    lastdawn="",
    locate=False,
    fix_date="",
    output="",
    screen_intensity=1,
    screen_gain=50,
    screen_cap=48,
    reverse=False,
    style=0,
    monitor="",
    city="",
    place_label="",
    place_zone="",
    sun_source="local",
    sun_url="",
    lat=0.0,
    lon=0.0,
    offset=0,
    sun=False,
    enabled_at=0.0,
    lastday="",
    tray=True,
    palette=DEFAULT.copy(),
    solid="#ff873f",
    warned=False,
)


def load_config():
    cfg = deepcopy(DEFAULTS)
    if CONFIG.exists():
        try:
            incoming = json.loads(CONFIG.read_text(encoding="utf-8"))
            for k, v in cfg.items():
                if type(incoming.get(k)) == type(v):
                    cfg[k] = incoming[k]
            import strip

            try:
                cfg["address"] = strip.address_of(cfg["address"])
            except ValueError:
                cfg.update(address="", device_name="", sun=False, dawn=False)
            cfg["device_name"] = " ".join(cfg["device_name"].split())[:64]
            if incoming.get("format_version", 0) < 11:
                cfg.update(RECOMMENDED)
            cfg["format_version"] = 12
            if cfg["sun_source"] not in ("local", "meteo", "norway", "sunset", "custom"):
                cfg["sun_source"] = "local"
            cfg["sun_url"] = cfg["sun_url"][:2048]
            cfg["place_label"] = cfg["place_label"][:140]
            for group, default in DEFAULT_PICK.items():
                key = group + "_preset"
                if cfg[key] not in CATALOG:
                    cfg[key] = default
                    if group != "light":
                        cfg[group + "_style"] = 0
            if cfg["music_style"] == 5 and CATALOG[cfg["music_preset"]].mired:
                cfg["music_style"] = 4
            cfg["favorites"] = list(
                dict.fromkeys(n for n in cfg["favorites"] if isinstance(n, str) and n in CATALOG)
            )
            for k in (
                "palette",
                "music_palette",
                "dusk_palette",
                "band_colors",
                "solid",
                "music_color",
                "dusk_color",
            ):
                values = cfg[k] if isinstance(cfg[k], list) else [cfg[k]]
                count = 3 if k == "band_colors" else 5 if k.endswith("palette") else 1
                try:
                    if len(values) != count or not all(
                        isinstance(c, str)
                        and len(c) == 7
                        and c.startswith("#")
                        and len(bytes.fromhex(c[1:])) == 3
                        for c in values
                    ):
                        raise ValueError(k)
                except (TypeError, ValueError):
                    cfg[k] = deepcopy(DEFAULTS[k])
            if cfg["fade"] not in range(0, 31, 5):
                cfg["fade"] = 0
            for k, lo, hi in [
                ("music_view", 0, 1),
                ("cap", 10, 50),
                ("dawn_offset", -120, 120),
                ("music_style", 0, 5),
                ("dusk_style", 0, 3),
                ("dusk_level", 1, 100),
                ("screen_cap", 10, 65),
                ("sensitivity", 0, 100),
                ("intensity", 0, 3),
                ("lead", 0, 260),
                ("style", 0, 2),
                ("screen_intensity", 0, 3),
                ("screen_gain", 0, 100),
                ("lat", -90, 90),
                ("lon", -180, 180),
                ("offset", -120, 120),
            ]:
                if not lo <= cfg[k] <= hi:
                    cfg[k] = DEFAULTS[k]
                    if k in ("lat", "lon"):
                        cfg["city"] = ""
        except Exception:
            logging.exception("Ошибка загрузки настроек")
            cfg = deepcopy(DEFAULTS)
    cfg["zones"] = zone_motion.normalized(cfg["zones"])
    cfg["palette"] = cfg["palette"].copy()
    return cfg


def autorun(enable=None):
    import winreg

    key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    exe = os.environ.get("HUESYNC_EXE")
    if exe:
        command = '"' + exe + '" --tray'
    else:
        python = Path(sys.executable)
        hidden = python.with_name("pythonw.exe")
        if hidden.is_file():
            python = hidden
        command = f'"{python}" "{Path(__file__).resolve().with_name("main.py")}" --tray'
    if len(command) > 260:
        raise RuntimeError("Слишком длинный путь для автозапуска.")
    if enable is None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                return winreg.QueryValueEx(handle, "HueSyncBLE-Community")[0] == command
        except FileNotFoundError:
            return False
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
        if enable:
            winreg.SetValueEx(handle, "HueSyncBLE-Community", 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(handle, "HueSyncBLE-Community")
            except FileNotFoundError:
                pass
    return enable


def singleton():
    if sys.platform != "win32":
        return lambda: False
    d = ctypes.WinDLL("kernel32", use_last_error=True)
    d.CreateEventW.restype = ctypes.c_void_p
    d.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    event = d.CreateEventW(None, False, False, "Local\\HueSyncBLE_LCX004_show")
    if not event:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        d.SetEvent(ctypes.c_void_p(event))
        sys.exit(0)
    return lambda: d.WaitForSingleObject(ctypes.c_void_p(event), 0) == 0
