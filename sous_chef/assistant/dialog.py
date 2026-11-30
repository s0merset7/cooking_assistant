"""What the conversation is currently *about*, so follow-up turns make sense.

Speech is full of references backwards: "what about with pork instead", "the second one", "how long does that take",
"something quicker". None of those mean anything on their own. The engine used to send the model no history at all (a 3B
model reused old filters and made things worse), so every such turn was answered cold. Instead of history, we keep a tiny,
explicit, code-owned state: what food we're talking about, which recipes were just offered, and which filters are in force.
It is cheap, inspectable, and the model never gets to invent it.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

_ORDINALS = {"first": 1, "1st": 1, "one": 1, "second": 2, "2nd": 2, "two": 2, "third": 3, "3rd": 3, "three": 3,
             "fourth": 4, "4th": 4, "four": 4, "fifth": 5, "5th": 5, "five": 5, "sixth": 6, "6th": 6, "six": 6,
             "seventh": 7, "7th": 7, "eighth": 8, "8th": 8}
_ORDINAL_WORDS = [w for w in _ORDINALS if w not in ("one", "two", "three", "four", "five", "six")]
# "the second one" picks #2, but the bare "one" in it is a noun, not a count. Cardinals only count after "number".
_ORDINAL_RE = re.compile(r"\bnumber\s+(" + "|".join(_ORDINALS) + r"|\d+)\b|"
                         r"\b(?:the\s+)?(" + "|".join(_ORDINAL_WORDS) + r"|\d+)(?:\s+(?:one|recipe|option|dish))?\b", re.I)
_PICKY = re.compile(r"\b(?:one|recipe|option|dish|choice)\b|^\s*(?:the\s+)?(?:number\s+)?\d+\s*[.!?]*$", re.I)
_LAST = re.compile(r"\b(?:the\s+)?last\s+(?:one|recipe|option)\b", re.I)
# "that", "it", "this one" with no dish named: the thing we were just talking about.
_ANAPHOR = re.compile(r"\b(?:it|its|that|this|those|these|them|they|the dish|the recipe|that one|this one)\b", re.I)
_FOLLOW_ON = re.compile(r"^\s*(?:and|or|but|also|then|what about|how about|ok(?:ay)?|well|actually|instead|plus)\b", re.I)


@dataclass
class Focus:
    """The living state of one conversation. Persisted as JSON on the chat session."""
    terms: list[str] = field(default_factory=list)       # food words in play ("chicken", "rice")
    filters: dict = field(default_factory=dict)          # max_minutes / min_rating / meal_type ... carried across turns
    offered: list[int] = field(default_factory=list)     # recipe ids from the last list, in the order they were read out
    shown: list[int] = field(default_factory=list)       # ids already suggested, so "something else" can skip them
    last_kind: str = ""                                  # what we did last turn
    asked: str = ""                                      # a question WE asked that the next turn probably answers

    @classmethod
    def load(cls, raw: str | None) -> "Focus":
        try:
            data = json.loads(raw) if raw else {}
        except (ValueError, TypeError):
            data = {}
        f = cls()
        for k, v in (data or {}).items():
            if hasattr(f, k) and isinstance(v, type(getattr(f, k))):
                setattr(f, k, v)
        return f

    def dump(self) -> str:
        return json.dumps(asdict(self))

    def remember(self, *, kind: str = "", terms: list[str] | None = None, filters: dict | None = None,
                 offered: list[int] | None = None, asked: str = "") -> None:
        if kind:
            self.last_kind = kind
        if terms is not None:
            self.terms = list(dict.fromkeys(terms))[:4]
        if filters is not None:
            self.filters = {k: v for k, v in filters.items() if v is not None}
        if offered is not None:
            self.offered = offered[:12]
            self.shown = list(dict.fromkeys(self.shown + offered))[-60:]
        self.asked = asked

    def clear_filters(self) -> None:
        self.filters = {}


def ordinal(text: str) -> int | None:
    """'the second one' -> 2, 'number 3' -> 3, 'the last one' -> -1. None when no pick is being made."""
    t = text.strip()
    if _LAST.search(t):
        return -1
    if not _PICKY.search(t) and not re.fullmatch(r"\s*(?:the\s+)?\w+\s*[.!?]*", t):
        return None
    m = _ORDINAL_RE.search(t)
    if not m:
        return None
    word = (m.group(1) or m.group(2)).lower()
    n = _ORDINALS.get(word, int(word) if word.isdigit() else 0)
    return n if 1 <= n <= 12 else None


def refers_back(text: str) -> bool:
    """True when this turn leans on the previous one ('what about with pork', 'how long does it take')."""
    return bool(_FOLLOW_ON.match(text) or _ANAPHOR.search(text))


def pick(text: str, offered: list[int]) -> int | None:
    """Resolve 'the second one' against the list we just read out. Returns a recipe id."""
    if not offered:
        return None
    n = ordinal(text)
    if n is None:
        return None
    if n == -1:
        return offered[-1]
    return offered[n - 1] if n <= len(offered) else None
