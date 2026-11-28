"""Parser for the user's Notion-exported Markdown recipe files."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

URL_RE = re.compile(r"https?://[^\s)\]}>]+")
SECTION_KEYS = {
    "notes": "notes", "ingredients": "ingredients", "directions": "instructions",
    "instructions": "instructions", "method": "instructions", "link": "link",
}
META_KEYS = {"best for": "meal_type", "dish type": "dish_type", "dish ethnicity": "ethnicity",
             "rating": "rating", "servings": "servings", "total time (prep+cook)": "time"}
KEY_LINE = re.compile(r"^([A-Za-z][A-Za-z0-9 ()+&/'.-]{0,40}):\s*(.*)$")
BULLET = re.compile(r"^\s*(?:[-*+]\s+(?:\[[ xX]\]\s*)?|\d+[.)]\s+)")
FALLBACK_TITLES = {"recipe", "untitled"}


@dataclass
class ParsedRecipe:
    title: str = ""
    servings: str | None = None
    total_time_minutes: int | None = None
    rating: int | None = None
    made: bool = False
    meal_types: list[str] = field(default_factory=list)
    dish_types: list[str] = field(default_factory=list)
    ethnicities: list[str] = field(default_factory=list)
    notes: str = ""
    ingredients: list[tuple[str, str | None]] = field(default_factory=list)   # (text, group)
    instructions: list[tuple[str, str | None]] = field(default_factory=list)  # (text, group)
    source_url: str | None = None
    warnings: list[str] = field(default_factory=list)


def _split(v: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,/]", v) if p.strip() and p.strip().lower() != "unknown"]


def _clean_group(name: str) -> str:
    name = re.sub(r"^for the\s+", "", name.strip().rstrip(":"), flags=re.I).strip()
    return name.title() if name.isupper() else name


def parse_markdown(text: str) -> ParsedRecipe:
    r = ParsedRecipe()
    section = "meta"
    group: str | None = None
    notes: list[str] = []
    link_lines: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not r.title and stripped.startswith("#"):
            r.title = stripped.lstrip("#").strip()
            continue
        if not stripped:
            continue
        m = KEY_LINE.match(stripped)
        key = m.group(1).strip().lower() if m else None
        # Known section header
        if m and key in SECTION_KEYS and not BULLET.match(line):
            section = SECTION_KEYS[key]
            group = None
            if m.group(2):
                (link_lines if section == "link" else notes).append(m.group(2))
            continue
        if m and key in META_KEYS and section in ("meta", "notes") and not BULLET.match(line):
            _meta(r, META_KEYS[key], m.group(2).strip())  # metadata can appear after a stray section header
            continue
        if section == "meta":
            continue
        if section == "notes" and re.match(r"^\s*[-*+]\s+\[[ xX]\]\s*\S", line):
            r.ingredients.append((BULLET.sub("", stripped, count=1).strip(), None))  # checkbox = ingredient
            continue
        if section == "notes":
            notes.append(stripped)
        elif section == "link":
            link_lines.append(stripped)
        elif section in ("ingredients", "instructions"):
            is_item = bool(BULLET.match(line))
            body = BULLET.sub("", stripped, count=1).strip()
            # Sub-heading: "SAUCE:", "For the Sauce:", "Dry Rub:" (a line ending with ':', not a numbered step)
            if body.endswith(":") and len(body) < 60 and not re.match(r"^\d+[.)]", stripped):
                group = _clean_group(body)
                continue
            if m and not is_item and m.group(2) == "" and len(stripped) < 60:
                group = _clean_group(stripped)
                continue
            if not body:
                continue
            if section == "ingredients":
                r.ingredients.append((body, group))
            elif is_item or not r.instructions:
                r.instructions.append((body, group))
            else:  # unnumbered continuation line -> belongs to the previous step
                prev, g = r.instructions[-1]
                r.instructions[-1] = (prev + " " + body, g)
    r.notes = "\n".join(n for n in notes if n).strip()
    for ln in link_lines:
        u = URL_RE.search(ln)
        if u:
            r.source_url = u.group(0).rstrip(".,")
            break
    if not r.title or r.title.lower() in FALLBACK_TITLES:
        r.warnings.append("missing or placeholder title")
    if not r.ingredients:
        r.warnings.append("no ingredients")
    if not r.instructions:
        r.warnings.append("no instructions")
    return r


def _meta(r: ParsedRecipe, k: str, v: str) -> None:
    if k == "meal_type":
        r.meal_types = _split(v)
    elif k == "dish_type":
        r.dish_types = _split(v)
    elif k == "ethnicity":
        r.ethnicities = _split(v)
    elif k == "servings":
        r.servings = v or None
    elif k == "time":
        m = re.search(r"\d+", v)
        r.total_time_minutes = int(m.group()) if m else None
    elif k == "rating":
        stars = v.count("⭐")
        if stars:
            r.rating, r.made = min(stars, 5), True
        elif v and "havent" not in v.lower().replace("'", "").replace(" ", "") and v.isdigit():
            r.rating, r.made = min(int(v), 5), True
