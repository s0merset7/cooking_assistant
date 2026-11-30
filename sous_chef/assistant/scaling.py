"""Scale a recipe's ingredient list (display only; saving goes through the normal propose/confirm edit)."""
from __future__ import annotations

import re

from ..models import Recipe
from . import units


def base_servings(r: Recipe) -> float | None:
    m = re.search(r"\d+(?:\.\d+)?", r.servings or "")
    return float(m.group()) if m else None


def scale_recipe(r: Recipe, servings: float | None = None, factor: float | None = None) -> tuple[float, list[str]]:
    """Return (factor, scaled ingredient lines). Give either target `servings` or an explicit `factor`."""
    if factor is None:
        base = base_servings(r)
        if servings is None:
            raise ValueError("Tell me how many servings you want (or say 'double' / 'halve').")
        if not base:
            raise ValueError(f"{r.title} has no serving count saved, so I can't work out the scale. "
                             f"Say 'double' or 'halve', or set its servings first.")
        factor = servings / base
    if factor <= 0 or factor > 50:
        raise ValueError("That scale factor doesn't look right.")
    return factor, [units.scale_text(i.raw, factor) for i in r.ingredients]
