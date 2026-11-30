"""Clean up what speech-to-text hands us, before any rule or model sees it.

The kitchen end-goal is hands-free: a microphone transcribes whatever you said, mistakes and all. Transcripts differ from
typing in ways that break plain regexes — no punctuation or capitals, filler words, spelled-out numbers, a wake word stuck on
the front, and mid-sentence corrections. Everything here is deliberately HIGH PRECISION: when in doubt we leave the words
alone, because a wrong "fix" is worse than no fix (resolver.py already tolerates ordinary typos by itself).
"""
from __future__ import annotations

import re

WAKE = re.compile(r"^\s*(?:hey|ok|okay|hi|yo)?\s*(?:sous[- ]?chef|souschef|sue chef|sous[- ]?shef)\s*[,.!?]*\s*", re.I)
_FILLER = re.compile(r"\b(?:um+|uh+|erm+|ah+|hmm+|er|you know|i guess|kinda|sorta)\b", re.I)
_OPENER = re.compile(r"^\s*(?:(?:ok|okay|alright|right|so|well|and|but|now|hey|yeah)\b[,\s]*)+", re.I)
_POLITE = re.compile(r"\b(?:please|for me|if you (?:can|could|would)|would you|could you)\b", re.I)
# "make it five -- no wait, four servings": keep only what was said after the correction.
_CORRECT = re.compile(r".*\b(?:no wait|wait no|scratch that|strike that|i meant|i mean|no sorry|sorry i meant|actually no|no no)\b[,\s]*",
                      re.I | re.S)
# Spelled-out numbers only become digits in front of a word that makes them a quantity, never inside a recipe name
# ("One Pot Teriyaki Chicken Bowl" must survive intact).
_COUNTED = (r"(?=\s*(?:serving|servings|people|person|portions?|minutes?|mins?|hours?|hrs?|seconds?|secs?|cups?|"
            r"tablespoons?|teaspoons?|tbsps?|tsps?|grams?|g|kilos?|kg|ounces?|oz|pounds?|lbs?|quarts?|pints?|liters?|litres?|ml|"
            r"cloves?|sticks?|stars?|steps?|times?|degrees?|inch(?:es)?)\b)")
_AFTER = r"(?:step|number|serves?|servings?|rate|rated|stars?|timer for|for about|about|to serve|makes|out of)\s+"
_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40,
          "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_TENS = {k: v for k, v in _WORDS.items() if v >= 20}
_UNITS = {k: v for k, v in _WORDS.items() if v < 10}
# Mis-hearings worth correcting: each is either not an English word at all, or never means anything else in a kitchen.
_HEARD = {
    "recipie": "recipe", "recipies": "recipes", "reciepe": "recipe", "recepie": "recipe", "resipe": "recipe",
    "tumeric": "turmeric", "tumaric": "turmeric", "corriander": "coriander", "cilentro": "cilantro",
    "wooster": "worcestershire", "worchestershire": "worcestershire", "balsamic vinegre": "balsamic vinegar",
    "vinegre": "vinegar", "parmasean": "parmesan", "parmazan": "parmesan", "mozarella": "mozzarella",
    "jalepeno": "jalapeno", "jalapeño": "jalapeno", "siracha": "sriracha", "sirracha": "sriracha",
    "tablespoonful": "tablespoon", "bay saw": "basil", "bayh saw": "basil", "corn stirch": "cornstarch", "sause": "sauce", "souce": "sauce", "oregeno": "oregano", "basal": "basil",
}
_HALVES = ((r"\ba half\b", "0.5"), (r"\bhalf a\b", "0.5"), (r"\bone and a half\b", "1.5"), (r"\ba quarter\b", "0.25"),
           (r"\bthree quarters\b", "0.75"), (r"\ba third\b", "0.33"), (r"\ba couple of\b", "2"), (r"\ba dozen\b", "12"))


def _numbers(text: str) -> str:
    """twenty five minutes -> 25 minutes; serve eight -> serve 8; step three -> step 3. Bare counts are left alone."""
    def tens(m):
        return str(_TENS[m.group(1).lower()] + _UNITS[m.group(2).lower()])
    text = re.sub(rf"\b({'|'.join(_TENS)})[\s-]({'|'.join(_UNITS)})\b{_COUNTED}", tens, text, flags=re.I)
    text = re.sub(rf"\b({'|'.join(_TENS)})[\s-]({'|'.join(_UNITS)})\b(?=\s*$)", tens, text, flags=re.I)
    for word, val in sorted(_WORDS.items(), key=lambda kv: -len(kv[0])):
        text = re.sub(rf"\b{word}\b{_COUNTED}", str(val), text, flags=re.I)
        text = re.sub(rf"({_AFTER})\b{word}\b", lambda m, v=val: f"{m.group(1)}{v}", text, flags=re.I)
    # "add to cups of rice": 'two' misheard. Needs BOTH an asking verb in front and a unit behind, so that a real
    # "convert 1 cup to oz" and "add it to the pan" are left completely alone.
    # "rate it for out of five": 'four' misheard as 'for', only ever a number in this shape.
    text = re.sub(r"\bfor\b(?=\s+out of\s+(?:5|five))", "4", text, flags=re.I)
    text = re.sub(r"(^|\b(?:add|use|put|need|needs|want|grab|include|measure|pour|stir in|mix in|that'?s|its|it'?s)\s+)"
                  r"(?:to|too)\b(?=\s+(?:cups?|tablespoons?|teaspoons?|tbsps?|tsps?|ounces?|pounds?|lbs?|cloves?)\b)",
                  r"\g<1>2", text, flags=re.I)
    return text


def normalize(text: str) -> str:
    """Make a spoken transcript look like a typed message. Returns the original when cleaning would empty it."""
    original = (text or "").strip()
    if not original:
        return original
    out = WAKE.sub("", original)
    if (m := _CORRECT.match(out)) and out[m.end():].strip():
        out = out[m.end():]                       # keep what was said after the last self-correction
    out = _FILLER.sub(" ", out)
    out = _POLITE.sub(" ", out)
    out = _OPENER.sub("", out)
    for wrong, right in _HEARD.items():
        out = re.sub(rf"\b{re.escape(wrong)}\b", right, out, flags=re.I)
    out_fix = ((r"^ad\b(?=\s+(?:a\s+)?note\b)", "add"), (r"\b(?:to|2)\b(?=\s+(?:thin|thick|salty|sweet|spicy|dry|wet|runny|much|little)\b)", "too"))
    for pat, rep in out_fix:
        out = re.sub(pat, rep, out, flags=re.I)
    for pat, rep in _HALVES:
        out = re.sub(pat, rep, out, flags=re.I)
    out = _numbers(out)
    out = re.sub(r"\s+([,.?!])", r"\1", re.sub(r"\s{2,}", " ", out)).strip(" ,;")
    return out or original


# ---------------------------------------------------------------------------- speaking the answer out loud
_BULLET = re.compile(r"^[•\-*]\s*", re.M)
_URL = re.compile(r"https?://\S+")
_STARS = re.compile(r"★{1,5}")


def speakable(text: str, max_items: int = 3) -> str:
    """A version of a reply that makes sense through a speaker: no URLs, no symbols, long lists cut to the first few.

    The screen keeps the full text; this is what a text-to-speech voice would read. Kept here (not in the templates) so the
    voice layer in Phase 3 has one honest source for it.
    """
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    items = [i for i, ln in enumerate(lines) if ln.lstrip().startswith(("•", "-", "*"))]
    if len(items) > max_items:
        keep = set(items[:max_items])
        rest = len(items) - max_items
        lines = [ln for i, ln in enumerate(lines) if i not in items or i in keep]
        lines.append(f"...and {rest} more. Say 'more' to hear the rest.")
    out = "\n".join(lines)
    out = _URL.sub("", out)
    out = _STARS.sub(lambda m: f"{len(m.group(0))} stars", out)
    out = _BULLET.sub("", out)
    out = re.sub(r"[#*_`]", "", out)
    out = re.sub(r"\(\s*\)", "", out)
    return re.sub(r"\n{2,}", "\n", re.sub(r"[ \t]{2,}", " ", out)).strip()
