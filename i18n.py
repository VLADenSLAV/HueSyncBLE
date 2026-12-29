"""Display translations, independent of persisted option IDs and BLE state."""

import json
import re
from pathlib import Path

english = False
_table = json.loads((Path(__file__).parent / "assets/en.json").read_text(encoding="utf-8"))
_reverse = {v: k for k, v in _table.items()}
# Longest first for composed labels containing times, numeric values or scene names.
_fragments = re.compile(
    r"(?<![А-Яа-яЁё])(?:"
    + "|".join(re.escape(k) for k in sorted(_table, key=len, reverse=True))
    + r")(?![А-Яа-яЁё])"
)
_legacy = {
    "Лента включена": "Свет включён",
    "Лента выключена": "Свет выключен",
    "На восходе лента уже была выключена": "На восходе свет уже был выключен",
    "На закате лента уже была включена": "На закате свет уже был включён",
    "Включаю ленту…": "Включаю свет…",
    "Лента включена на закате": "Свет включён на закате",
    "Лента выключена на восходе": "Свет выключен на восходе",
    "Связь с лентой прервана.": "Связь с устройством прервана.",
    "Применить к ленте": "Применить",
    "Яркость ленты сохранится": "Яркость сохранится",
}


def text(value):
    if not isinstance(value, str):
        return value
    if not english:
        return _legacy.get(value, value)
    if value in _table:
        return _table[value]
    return _fragments.sub(lambda m: _table[m[0]], value).replace("»", "”").replace("«", "“")


def items(values):
    return [text(v) for v in values]


def original(value):
    """Maps translated city, category and profile selectors to their stable keys."""
    return _reverse.get(value, value) if english else value
