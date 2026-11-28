"""All recipe database operations live here; the CLI and web app are thin wrappers."""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from .ingredients import parse_ingredient
from .models import Ingredient, Instruction, Note, Recipe, Tag, TAG_KINDS


_MD_LINK = re.compile(r"!?\[([^\]]*)\]\((?:[^()\s]|\([^)]*\))*\)")


def clean_text(t: str) -> str:
    """Strip Markdown noise (links, bold/italic markers) and odd whitespace from imported text."""
    t = _MD_LINK.sub(r"\1", t)
    t = re.sub(r"\*{1,3}|__", "", t)
    t = t.replace("\xa0", " ")
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Cf")  # zero-width / word-joiner junk
    return " ".join(t.split())


def _norm(v: str) -> str:
    return " ".join(v.split()).title() if v.islower() or v.isupper() else " ".join(v.split())


def set_tags(recipe: Recipe, kind: str, values: list[str]) -> None:
    assert kind in TAG_KINDS, kind
    wanted = {_norm(v) for v in values if v and v.strip()}
    keep = [t for t in recipe.tags if t.kind != kind or t.value in wanted]  # reuse rows: INSERT runs before DELETE
    have = {t.value for t in keep if t.kind == kind}
    recipe.tags[:] = keep + [Tag(kind=kind, value=v) for v in sorted(wanted - have)]


def set_ingredients(recipe: Recipe, items: list[tuple[str, str | None]]) -> None:
    recipe.ingredients[:] = []
    items = [(clean_text(raw), group) for raw, group in items]
    for i, (raw, group) in enumerate([x for x in items if x[0]]):
        q, u, n = parse_ingredient(raw)
        recipe.ingredients.append(Ingredient(position=i, raw=raw, quantity=q, unit=u, name=n, group=group))


def set_instructions(recipe: Recipe, items: list[tuple[str, str | None]]) -> None:
    items = [(clean_text(t), g) for t, g in items]
    recipe.instructions[:] = [Instruction(position=i, text=t, group=g) for i, (t, g) in enumerate(x for x in items if x[0])]


def split_source(value: str | None) -> tuple[str | None, str | None]:
    """One 'source' box: a URL goes to source_url, anything else is a text description."""
    v = (value or "").strip()
    if not v:
        return None, None
    return (v, None) if re.match(r"^https?://\S+$", v, re.I) else (None, v)


def validate_rating(rating):
    if rating is None:
        return None
    if not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 5:
        raise ValueError("rating must be an integer 1-5 (or None)")
    return rating


def create_recipe(s: Session, *, title: str, ingredients, instructions, source_url=None, source_text=None, image_file=None, source_file=None,
                  servings=None, total_time_minutes=None, image_url=None, rating=None, made=None,
                  meal_types=(), dish_types=(), ethnicities=(), notes: str = "") -> Recipe:
    if not title.strip():
        raise ValueError("title is required")
    rating = validate_rating(rating)
    r = Recipe(title=title.strip(), source_url=source_url, source_text=source_text, image_file=image_file, source_file=source_file, servings=servings,
               total_time_minutes=total_time_minutes, image_url=image_url, rating=rating,
               made=bool(made) if made is not None else rating is not None)
    set_ingredients(r, [(i, None) if isinstance(i, str) else i for i in ingredients])
    set_instructions(r, [(i, None) if isinstance(i, str) else i for i in instructions])
    set_tags(r, "meal_type", list(meal_types))
    set_tags(r, "dish_type", list(dish_types))
    set_tags(r, "ethnicity", list(ethnicities))
    if notes.strip():
        r.notes.append(Note(text=notes.strip()))
    s.add(r)
    s.flush()
    return r


def get_recipe(s: Session, recipe_id: int) -> Recipe | None:
    return s.scalar(select(Recipe).where(Recipe.id == recipe_id).options(
        selectinload(Recipe.ingredients), selectinload(Recipe.instructions),
        selectinload(Recipe.tags), selectinload(Recipe.notes)))


def update_recipe(s: Session, recipe_id: int, **f) -> Recipe:
    r = get_recipe(s, recipe_id)
    if r is None:
        raise KeyError(recipe_id)
    for k in ("title", "servings", "total_time_minutes", "source_url", "source_text", "image_url", "image_file", "made"):
        if k in f:
            if k == "title" and not (f[k] or "").strip():
                raise ValueError("title is required")
            setattr(r, k, f[k])
    if "rating" in f:
        r.rating = validate_rating(f["rating"])
        if r.rating is not None:
            r.made = True
    if "ingredients" in f:
        set_ingredients(r, [(i, None) if isinstance(i, str) else i for i in f["ingredients"]])
    if "instructions" in f:
        set_instructions(r, [(i, None) if isinstance(i, str) else i for i in f["instructions"]])
    for kind, key in (("meal_type", "meal_types"), ("dish_type", "dish_types"), ("ethnicity", "ethnicities")):
        if key in f:
            set_tags(r, kind, list(f[key]))
    s.flush()
    return r


def delete_recipe(s: Session, recipe_id: int) -> bool:
    r = s.get(Recipe, recipe_id)
    if r is None:
        return False
    s.delete(r)
    s.flush()
    return True


def add_note(s: Session, recipe_id: int, text: str) -> Note:
    if not text.strip():
        raise ValueError("note is empty")
    if s.get(Recipe, recipe_id) is None:
        raise KeyError(recipe_id)
    n = Note(recipe_id=recipe_id, text=text.strip())
    s.add(n)
    s.flush()
    return n


def update_note(s: Session, recipe_id: int, note_id: int, text: str) -> Note:
    """Edit a note's text. The note must belong to `recipe_id`; its original date is kept."""
    if not text.strip():
        raise ValueError("note is empty")
    n = s.get(Note, note_id)
    if n is None or n.recipe_id != recipe_id:
        raise KeyError(note_id)
    n.text = text.strip()
    s.flush()
    return n


def search(s: Session, q: str = "", *, dish_type=None, meal_type=None, ethnicity=None,
           min_rating: int | None = None, made: bool | None = None, limit: int = 500) -> list[Recipe]:
    stmt = select(Recipe).options(selectinload(Recipe.tags)).order_by(func.lower(Recipe.title))
    if q.strip():
        for term in q.split():
            like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            stmt = stmt.where(or_(
                Recipe.title.ilike(like, escape="\\"),
                Recipe.id.in_(select(Ingredient.recipe_id).where(Ingredient.raw.ilike(like, escape="\\"))),
                Recipe.id.in_(select(Tag.recipe_id).where(Tag.value.ilike(like, escape="\\"))),
            ))
    for kind, val in (("dish_type", dish_type), ("meal_type", meal_type), ("ethnicity", ethnicity)):
        if val:
            stmt = stmt.where(Recipe.id.in_(select(Tag.recipe_id).where(Tag.kind == kind, func.lower(Tag.value) == val.lower())))
    if min_rating:
        stmt = stmt.where(Recipe.rating >= min_rating)
    if made is not None:
        stmt = stmt.where(Recipe.made == made)
    return list(s.scalars(stmt.limit(limit)))


def tag_options(s: Session) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {k: [] for k in TAG_KINDS}
    for kind, val in s.execute(select(Tag.kind, Tag.value).distinct().order_by(Tag.value)):
        out[kind].append(val)
    return out
