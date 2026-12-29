import ctypes
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

base = Path(__file__).resolve().parent
sys.path.insert(0, str(base / "engine"))
os.environ["OPENBLAS_NUM_THREADS"] = "1"


def run():
    from system import ROOT, singleton

    logging.basicConfig(
        level=logging.INFO,
        handlers=[
            RotatingFileHandler(ROOT / "hue.log", maxBytes=400000, backupCount=2, encoding="utf8")
        ],
        format="%(asctime)s %(levelname)s %(message)s",
    )
    wakeup = singleton()
    logging.info("Hue Sync BLE 1.6.0")
    from ui import launch

    while (code := launch(wakeup)) == 73:
        if "--tray" in sys.argv:
            sys.argv.remove("--tray")
    return code


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception as exc:
        logging.exception("Ошибка запуска")
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(0, "Ошибка запуска. " + str(exc), "Hue Sync BLE", 16)
        raise
