"""Best-effort ingredient line parser. `raw` is always kept, so failures lose nothing."""
from __future__ import annotations

import re
from fractions import Fraction

UNITS = {
    "tsp": "tsp", "teaspoon": "tsp", "teaspoons": "tsp", "tbsp": "tbsp", "tbs": "tbsp", "tablespoon": "tbsp",
    "tablespoons": "tbsp", "cup": "cup", "cups": "cup", "c": "cup", "oz": "oz", "ounce": "oz", "ounces": "oz",
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb", "g": "g", "gram": "g", "grams": "g", "kg": "kg",
    "ml": "ml", "l": "l", "can": "can", "cans": "can", "clove": "clove", "cloves": "clove", "pinch": "pinch",
    "stick": "stick", "sticks": "stick", "package": "package", "packages": "package", "pkg": "package",
}
_UNICODE = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}
_QTY = re.compile(r"^(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)(?:\s*-\s*(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?))?")


def _to_float(s: str) -> float:
    s = s.strip()
    if " " in s:
        whole, frac = s.split()
        return int(whole) + float(Fraction(frac))
    return float(Fraction(s))


def parse_ingredient(raw: str) -> tuple[float | None, str | None, str]:
    """Return (quantity, unit, name). Ranges use the lower bound. Never raises."""
    text = raw.strip()
    for k, v in _UNICODE.items():
        text = re.sub(rf"(\d)\s*{k}", rf"\1 {v}", text).replace(k, v)
    m = _QTY.match(text)
    if not m:
        return None, None, text
    try:
        qty = _to_float(m.group(1))
    except (ValueError, ZeroDivisionError):
        return None, None, text
    rest = text[m.end():].strip()
    um = re.match(r"([A-Za-z]+)\.?\s*(.*)$", rest)
    if um and um.group(1).lower() in UNITS:
        name = re.sub(r"^of\s+", "", um.group(2).strip(), flags=re.I)
        return qty, UNITS[um.group(1).lower()], name or rest
    return qty, None, rest
