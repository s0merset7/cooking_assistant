"""Turn 'the spaghetti recipe' into a recipe row, or a short disambiguation list."""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Recipe

_STOP = {"the", "a", "an", "my", "recipe", "recipes", "for", "of", "to", "please", "with", "and"}


@dataclass
class Resolution:
    recipe: Recipe | None = None
    candidates: list[Recipe] | None = None     # set when ambiguous
    error: str | None = None


def fold(s: str) -> str:
    """'Chicken Française' -> 'chicken francaise'. Speech-to-text never produces accents, and neither do most typists."""
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c)).replace("’", "'")


def _terms(name: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9']+", fold(name)) if t not in _STOP]


def resolve_recipe(s: Session, name: str | None, current_id: int | None = None) -> Resolution:
    name = (name or "").strip()
    if not name or name.lower() in {"it", "this", "this recipe", "that", "that recipe", "current", "the recipe"}:
        if current_id and (r := s.get(Recipe, current_id)):
            return Resolution(recipe=r)
        return Resolution(error="Which recipe do you mean? Tell me its name.")
    recipes = list(s.scalars(select(Recipe)))
    low = fold(name).strip()
    exact = [r for r in recipes if fold(r.title) == low]
    if len(exact) == 1:
        return Resolution(recipe=exact[0])
    terms = _terms(name)
    if not terms:
        return Resolution(error="Which recipe do you mean? Tell me its name.")
    def words(r):
        return set(re.findall(r"[a-z0-9']+", fold(r.title)))
    hits = [r for r in recipes if all(t in words(r) or any(w.startswith(t) for w in words(r)) for t in terms)]
    if not hits:                      # a whole sentence ("cut the carbonara in half"): best title overlap, if clear-cut
        phrase = set(terms) | set(re.findall(r"[a-z0-9']+", low))
        scored = []
        for r in recipes:
            tw = words(r) - _STOP
            if tw:
                n = len(tw & phrase)
                if n and n / len(tw) >= 0.5:
                    scored.append((n, n / len(tw), r))
        if scored:
            scored.sort(key=lambda x: (-x[0], -x[1]))
            top = [x for x in scored if x[0] == scored[0][0] and x[1] == scored[0][1]]
            hits = [x[2] for x in top]
    if not hits:                      # typo tolerance, word by word ("carbonra" -> carbonara)
        def fuzzy(t, r):
            return bool(difflib.get_close_matches(t, list(words(r)), n=1, cutoff=0.8))
        hits = [r for r in recipes if all(t in words(r) or fuzzy(t, r) for t in terms)]
        if not hits:
            return Resolution(error=f"I couldn't find a recipe matching '{name}'.")
    if len(hits) == 1:
        return Resolution(recipe=hits[0])
    scored = sorted(hits, key=lambda r: -difflib.SequenceMatcher(None, low, fold(r.title)).ratio())
    top = difflib.SequenceMatcher(None, low, fold(scored[0].title)).ratio()
    nxt = difflib.SequenceMatcher(None, low, fold(scored[1].title)).ratio()
    if top - nxt >= 0.2:
        return Resolution(recipe=scored[0])
    if current_id and any(r.id == current_id for r in hits):       # prefer what we're already talking about
        return Resolution(recipe=next(r for r in hits if r.id == current_id))
    return Resolution(candidates=scored[:6])
