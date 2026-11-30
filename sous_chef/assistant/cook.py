"""Cook-with-me mode: pure-code step navigation (no model needed, so it's instant)."""
from __future__ import annotations

import re

from ..models import Recipe

_TIMER = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?)\b", re.I)
_MULT = {"h": 3600, "m": 60, "s": 1}


def parse_timers(text: str) -> list[dict]:
    """Find durations in a step. Uses the lower bound of ranges ('10-15 minutes' -> 10 min) and labels the range."""
    out = []
    for m in _TIMER.finditer(text):
        secs = float(m.group(1)) * _MULT[m.group(3)[0].lower()]
        if 0 < secs <= 24 * 3600:
            label = f"{m.group(1)}{'-' + m.group(2) if m.group(2) else ''} {m.group(3).lower()}"
            out.append({"label": label, "seconds": int(secs)})
    return out


def show_step(r: Recipe, idx: int) -> tuple[str, list[dict]]:
    n = len(r.instructions)
    st = r.instructions[idx]
    head = f"Step {idx + 1} of {n}" + (f" ({st.group})" if st.group else "")
    tail = "\nThat's the last step. Say 'done' when you're finished." if idx == n - 1 else "\nSay 'next' when you're ready."
    return f"{head}: {st.text}{tail}", parse_timers(st.text)


COMMANDS = [
    # Said out loud, with both hands busy. Order matters: the first pattern that matches the whole utterance wins.
    ("next", r"(?:next|n|continue|carry on|keep going|go on|move on|onwards?|ready|next step|what'?s next|"
             r"what now|then what|and then|done with (?:this|that|it)(?: step)?|got it|okay got it|that'?s done)"),
    ("back", r"(?:back|previous|prev|go back|last step|previous step|back a step|back one|go back a step|"
             r"one step back|before that)"),
    ("repeat", r"(?:repeat|again|say that again|repeat that|what was that|one more time|come again|"
               r"say it again|read that again|what did you say)"),
    ("restart", r"(?:start over|restart|from the top|start again|back to the beginning)"),
    ("ingredients", r"(?:ingredients|what do i need|what ingredients|list the ingredients|read the ingredients|"
                    r"what goes in(?:to)? (?:this|it)|what do i need again)"),
    ("stop", r"(?:stop|exit|quit|finish|finished|done|i'?m done|all done|end|stop cooking|exit cooking|"
             r"that'?s it|we'?re done|never ?mind)"),
    ("explain", r"(?:explain(?: this| that| it)?(?: step)?|what does that mean|what do you mean|why|how|"
                r"explain that again|i don'?t understand|what'?s that mean)"),
    ("timer", r"(?:timer|set a timer|start a timer|how much time(?: is)? left|how long left|time left|"
              r"how much longer|is the timer (?:done|up))"),
]
# Spoken commands arrive wrapped in filler the transcript keeps: "wait, go back", "okay next step please".
_LEAD = re.compile(r"^(?:(?:wait|hang on|hold on|hold up|ok|okay|alright|right|so|now|then|well|and|but|yeah|yep|"
                   r"sous ?chef|please|um+|uh+)\b[,\s]*)+", re.I)
_TRAIL = re.compile(r"[,\s]*(?:\b(?:please|now|then|for me|buddy|chef)\b[,\s]*)+$", re.I)
_TIMER_FOR = re.compile(r"^(?:set|start|put on|give me)?\s*(?:a|the)?\s*timer\s*(?:for|of)?\s*"
                        r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?)\b", re.I)


def parse_command(text: str) -> tuple[str, int | None] | None:
    """A spoken step command, or None. Tolerant of lead-in filler, but still whole-utterance: a sentence that merely
    CONTAINS 'next' ("what goes next to the pork?") must not move the pointer."""
    t = re.sub(r"[.!?]+$", "", text.strip().lower())
    t = _TRAIL.sub("", _LEAD.sub("", t)).strip()
    if not t:
        return None
    if m := _TIMER_FOR.match(t):                       # "set a timer for 25 minutes" carries its own duration
        secs = float(m.group(1)) * {"h": 3600, "m": 60, "s": 1}[m.group(2)[0]]
        return ("timer", int(secs)) if 0 < secs <= 24 * 3600 else ("timer", None)
    m = re.fullmatch(r"(?:go to |jump to |show |skip to |take me to )?step\s+(\d+)", t)
    if m:
        return "goto", int(m.group(1))
    for name, pat in COMMANDS:
        if re.fullmatch(pat, t):
            return name, None
    return None
