"""Quantity formatting, scaling and unit conversion (deterministic - never done by the LLM)."""
from __future__ import annotations

import re
from fractions import Fraction

_UNICODE = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}
_NUM = r"\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?"
LEADING_QTY = re.compile(rf"^(?P<a>{_NUM})(?:\s*(?:-|–|to)\s*(?P<b>{_NUM}))?")

# canonical unit -> size in the base unit of its dimension
VOLUME = {"tsp": 1.0, "tbsp": 3.0, "fl oz": 6.0, "cup": 48.0, "pint": 96.0, "quart": 192.0, "gallon": 768.0,
          "ml": 0.202884, "l": 202.884}
WEIGHT = {"oz": 1.0, "lb": 16.0, "g": 0.035274, "kg": 35.274}
_ALIASES = {
    "teaspoon": "tsp", "teaspoons": "tsp", "tsps": "tsp", "tbsps": "tbsp", "tablespoon": "tbsp", "tablespoons": "tbsp",
    "tbs": "tbsp", "cups": "cup", "c": "cup", "ounce": "oz", "ounces": "oz", "pound": "lb", "pounds": "lb", "lbs": "lb",
    "gram": "g", "grams": "g", "kilogram": "kg", "kilograms": "kg", "milliliter": "ml", "milliliters": "ml",
    "liter": "l", "liters": "l", "litre": "l", "litres": "l", "pints": "pint", "pt": "pint", "quarts": "quart",
    "qt": "quart", "gallons": "gallon", "floz": "fl oz", "fluid ounce": "fl oz", "fluid ounces": "fl oz",
}


def canon_unit(u: str | None) -> str | None:
    if not u:
        return None
    u = u.strip().lower().rstrip(".")
    u = _ALIASES.get(u, u)
    return u if u in VOLUME or u in WEIGHT else u


def dimension(u: str | None) -> str | None:
    u = canon_unit(u)
    return "volume" if u in VOLUME else "weight" if u in WEIGHT else None


def normalize(text: str) -> str:
    for k, v in _UNICODE.items():
        text = re.sub(rf"(\d)\s*{k}", rf"\1 {v}", text).replace(k, v)
    return text


def to_float(tok: str) -> float:
    tok = tok.strip()
    if " " in tok:
        whole, frac = tok.split()
        return int(whole) + float(Fraction(frac))
    return float(Fraction(tok))


def format_quantity(q: float) -> str:
    """1.5 -> '1 1/2', 0.333 -> '1/3', 2.0 -> '2'. Falls back to a trimmed decimal."""
    if q < 0:
        raise ValueError("negative quantity")
    for d in (1, 2, 3, 4, 8):
        n = round(q * d)
        if n > 0 and abs(q - n / d) < 0.02:
            whole, rem = divmod(n, d)
            if rem == 0:
                return str(whole)
            return f"{whole} {rem}/{d}" if whole else f"{rem}/{d}"
    return f"{q:.2f}".rstrip("0").rstrip(".")


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert within volume or weight, or between F and C. Raises ValueError if impossible."""
    f, t = (from_unit or "").strip().lower(), (to_unit or "").strip().lower()
    temps = {"f": "f", "°f": "f", "fahrenheit": "f", "c": "c", "°c": "c", "celsius": "c"}
    if f in temps and t in temps:
        if temps[f] == temps[t]:
            return value
        return (value - 32) * 5 / 9 if temps[f] == "f" else value * 9 / 5 + 32
    f, t = canon_unit(f), canon_unit(t)
    for table in (VOLUME, WEIGHT):
        if f in table and t in table:
            return value * table[f] / table[t]
    raise ValueError(f"can't convert {from_unit} to {to_unit} (volume and weight can't be converted without knowing the ingredient)")


_COUNTABLE = {"cup", "tbsp", "tsp", "clove", "can", "stick", "package", "slice", "lemon", "lime", "egg", "onion", "carrot",
              "potato", "pepper", "tortilla", "fillet", "breast", "thigh", "bunch", "sprig", "head", "rib", "stalk", "pinch",
              "tomato", "pound", "ounce", "orange", "apple", "banana", "bell", "shallot", "bag", "jar", "bottle", "piece"}
_IRREGULAR = {"tomato": "tomatoes", "potato": "potatoes", "pinch": "pinches", "bunch": "bunches", "peppers": "peppers"}


def fix_plural(rest: str, qty: float) -> str:
    """Make the first word after a quantity agree with it: '1 cups flour' -> '1 cup flour', '2 can beans' -> '2 cans beans'."""
    m = re.match(r"^(\s*)([A-Za-z]+)(\b.*)$", rest, re.S)
    if not m:
        return rest
    lead, word, tail = m.groups()
    low = word.lower()
    singular = next((k for k in _COUNTABLE if low == k or low == _IRREGULAR.get(k, k + "s")), None)
    if singular is None:
        return rest
    plural = _IRREGULAR.get(singular, singular + "s")
    if singular in ("tbsp", "tsp"):                       # abbreviations never take an s
        new = singular
    else:
        new = singular if qty <= 1 else plural
    if word[0].isupper():
        new = new.capitalize()
    return f"{lead}{new}{tail}"


def scale_text(raw: str, factor: float) -> str:
    """Scale the leading quantity (or range) of an ingredient line. Lines with no quantity are returned as-is."""
    text = normalize(raw.strip())
    m = LEADING_QTY.match(text)
    if not m:
        return raw.strip()
    qa = to_float(m.group("a")) * factor
    a = format_quantity(qa)
    out, top = a, qa
    if m.group("b"):
        top = to_float(m.group("b")) * factor
        out = f"{a}-{format_quantity(top)}"
    return out + fix_plural(text[m.end():], top)


def set_quantity_text(raw: str, new_qty: float, new_unit: str | None = None, old_unit: str | None = None) -> str:
    """Replace the leading quantity (and unit word, if given) of an ingredient line."""
    text = normalize(raw.strip())
    m = LEADING_QTY.match(text)
    if not m:
        raise ValueError("ingredient has no amount to change")
    rest = text[m.end():]
    if new_unit and old_unit:
        rest = re.sub(rf"^\s*{re.escape(old_unit)}\b\.?", f" {new_unit}", rest, count=1, flags=re.I)
    return format_quantity(new_qty) + fix_plural(rest, new_qty)
