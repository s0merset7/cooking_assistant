"""Recipe edits proposed by the assistant: plan -> preview diff -> (user confirms) -> apply with snapshot -> undo."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import service
from ..ingredients import parse_ingredient
from ..models import Recipe, RecipeRevision
from . import units

TAG_KINDS = {"meal_type": "meal_type", "meal": "meal_type", "meal type": "meal_type", "dish_type": "dish_type",
             "dish": "dish_type", "dish type": "dish_type", "ethnicity": "ethnicity", "cuisine": "ethnicity"}
ACTIONS = ("adjust_amount", "set_amount", "set_ingredient", "add_ingredient", "remove_ingredient", "replace_step", "add_step",
           "remove_step", "set_rating", "add_tag", "remove_tag", "set_servings", "set_time")
_UNIT_WORDS = set(units.VOLUME) | set(units.WEIGHT) | set(units._ALIASES) | {"clove", "cloves", "can", "cans", "pinch"}
_STOP = {"the", "a", "an", "of", "more", "extra", "some", "to", "fresh"}


class EditError(Exception):
    """The request can't be turned into a safe edit; message is a clarifying question or explanation."""


@dataclass
class Plan:
    fields: dict = field(default_factory=dict)       # kwargs for service.update_recipe
    diff: list[tuple[str, str]] = field(default_factory=list)   # ('-'|'+', text)
    summary: str = ""


def _ingredients(r: Recipe) -> list[tuple[str, str | None]]:
    return [(i.raw, i.group) for i in r.ingredients]


def _steps(r: Recipe) -> list[tuple[str, str | None]]:
    return [(i.text, i.group) for i in r.instructions]


def find_ingredient(r: Recipe, query: str) -> int:
    terms = [t for t in re.findall(r"[a-z]+", (query or "").lower()) if t not in _STOP and t not in _UNIT_WORDS]
    if not terms:
        raise EditError("Which ingredient do you mean?")
    scored = []
    for idx, i in enumerate(r.ingredients):
        words = re.findall(r"[a-z]+", i.raw.lower())
        if all(any(w == t or w.rstrip("s") == t.rstrip("s") for w in words) for t in terms):
            scored.append((len(words), idx))
    if not scored:
        raise EditError(f"I can't find '{query}' in the ingredients of {r.title}.")
    scored.sort()
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        opts = "; ".join(r.ingredients[i].raw for _, i in scored[:4])
        raise EditError(f"'{query}' matches several ingredients ({opts}). Which one?")
    return scored[0][1]


_WORDS = {"half": "1/2", "a half": "1/2", "quarter": "1/4", "a quarter": "1/4", "one": "1", "two": "2", "three": "3",
          "four": "4", "five": "5", "a": "1", "an": "1", "a couple": "2"}


def guess_ingredient(r: Recipe, text: str) -> str | None:
    """Pick the ingredient line whose words appear in the user's sentence, if exactly one stands out."""
    words = set(re.findall(r"[a-z]+", text.lower())) - _STOP - _UNIT_WORDS
    best, hits = [], 0
    for i in r.ingredients:
        iw = {w.rstrip("s") for w in re.findall(r"[a-z]+", i.raw.lower())} - _UNIT_WORDS - _STOP
        n = len({w for w in words if w.rstrip("s") in iw})
        if n > hits:
            best, hits = [i.raw], n
        elif n == hits and n:
            best.append(i.raw)
    return best[0] if hits and len(best) == 1 else None


def _amount_only(text: str):
    """'1 tbsp' / '2' -> (amount, unit-or-None); anything with a real ingredient name -> None."""
    t = units.normalize(service.clean_text(text)).strip()
    m = units.LEADING_QTY.match(t)
    if not m:
        return None
    rest = t[m.end():].strip().rstrip(".")
    if rest == "":
        return t[:m.end()].strip(), None
    cu = units.canon_unit(rest)
    return (t[:m.end()].strip(), rest) if (rest.lower() in _UNIT_WORDS or cu in units.VOLUME or cu in units.WEIGHT) else None


def split_amount(op: dict) -> dict:
    """The model often puts '1/4 cup' or '-1/4' in `amount`. Move the unit out and let a minus mean 'subtract'."""
    amt = op.get("amount")
    if isinstance(amt, str):
        t = units.normalize(amt.strip())
        neg = t.startswith("-")
        t = t.lstrip("-+ ").strip()
        m = units.LEADING_QTY.match(t)
        if m:
            rest = t[m.end():].strip().rstrip(".")
            op = dict(op, amount=t[:m.end()].strip())
            if rest and not op.get("unit"):
                op["unit"] = rest
            if neg:
                op["direction"] = "subtract"
        else:
            m = re.match(r"^(half|a half|quarter|a quarter|a|an|one|two|three)\b\s*(.*)$", t, re.I)
            if m:
                op = dict(op, amount=m.group(1))
                unit = re.sub(r"^(?:a|an|of)\s+", "", m.group(2).strip(), flags=re.I)
                if unit and not op.get("unit"):
                    op["unit"] = unit
    elif isinstance(amt, (int, float)) and amt < 0:
        op = dict(op, amount=-amt, direction="subtract")
    return op


def _num(v, what="amount") -> float:
    v = _WORDS.get(str(v).strip().lower(), v)
    try:
        x = units.to_float(units.normalize(str(v)).strip()) if not isinstance(v, (int, float)) else float(v)
    except (ValueError, ZeroDivisionError):
        raise EditError(f"I couldn't understand the {what} '{v}'.")
    if x <= 0:
        raise EditError(f"The {what} must be more than zero.")
    return x


def _step_index(r: Recipe, v) -> int:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        raise EditError("Which step number?")
    if not 1 <= n <= len(r.instructions):
        raise EditError(f"{r.title} has {len(r.instructions)} steps; there's no step {n}.")
    return n - 1


def plan_edit(r: Recipe, op: dict) -> Plan:
    op = split_amount(op)
    a = (op.get("action") or "").strip()
    if a not in ACTIONS:
        raise EditError("I'm not sure what change you want to make.")
    ings, steps = _ingredients(r), _steps(r)
    p = Plan()

    if a == "adjust_amount":
        idx = find_ingredient(r, op.get("ingredient"))
        raw, group = ings[idx]
        q, u, _ = parse_ingredient(raw)
        if q is None:
            raise EditError(f"'{raw}' has no amount to adjust. Tell me the exact new text instead.")
        delta = _num(op.get("amount"))
        du = units.canon_unit(op.get("unit")) or None
        lu = units.canon_unit(u)
        if du and lu and du != lu:
            try:
                delta = units.convert(delta, du, lu)
            except ValueError as e:
                raise EditError(str(e))
        elif du and not lu:
            raise EditError(f"'{raw}' has no unit, so I can't add {op.get('amount')} {op.get('unit')}.")
        sign = -1 if str(op.get("direction", "add")).lower().startswith(("sub", "less", "remove", "reduce", "decrease")) else 1
        new_q = q + sign * delta
        if new_q <= 0:
            raise EditError("That would reduce the ingredient to nothing. Use 'remove' instead.")
        new_raw = units.set_quantity_text(raw, new_q)
        ings[idx] = (new_raw, group)
        p.diff = [("-", raw), ("+", new_raw)]
        p.summary = f"Change '{raw}' to '{new_raw}'"

    elif a == "set_amount":
        idx = find_ingredient(r, op.get("ingredient"))
        raw, group = ings[idx]
        q, u, _ = parse_ingredient(raw)
        if q is None:
            raise EditError(f"'{raw}' has no amount to change. Tell me the exact new text instead.")
        new_unit = units.canon_unit(op.get("unit")) or None
        new_raw = units.set_quantity_text(raw, _num(op.get("amount")), new_unit, u if new_unit else None)
        ings[idx] = (new_raw, group)
        p.diff = [("-", raw), ("+", new_raw)]
        p.summary = f"Change '{raw}' to '{new_raw}'"

    elif a == "set_ingredient" and _amount_only(op.get("text") or ""):
        amt, unit = _amount_only(op["text"])                 # "1 tbsp" alone = change the amount, never erase the name
        return plan_edit(r, {"action": "set_amount", "ingredient": op.get("ingredient"), "amount": amt, "unit": unit})

    elif a == "set_ingredient":
        idx = find_ingredient(r, op.get("ingredient"))
        text = service.clean_text(op.get("text") or "")
        if not text:
            raise EditError("What should the ingredient say?")
        p.diff = [("-", ings[idx][0]), ("+", text)]
        ings[idx] = (text, ings[idx][1])
        p.summary = f"Replace ingredient with '{text}'"

    elif a == "add_ingredient":
        text = service.clean_text(op.get("text") or "")
        if not text:
            raise EditError("What ingredient should I add (e.g. '1 tsp paprika')?")
        ings.append((text, None))
        p.diff = [("+", text)]
        p.summary = f"Add ingredient '{text}'"

    elif a == "remove_ingredient":
        idx = find_ingredient(r, op.get("ingredient"))
        p.diff = [("-", ings[idx][0])]
        del ings[idx]
        p.summary = f"Remove ingredient '{p.diff[0][1]}'"

    elif a in ("replace_step", "add_step", "remove_step"):
        text = service.clean_text(op.get("text") or "")
        if a == "add_step":
            if not text:
                raise EditError("What should the new step say?")
            pos = len(steps) if op.get("step") in (None, "") else _step_index(r, op.get("step")) + 1
            steps.insert(pos, (text, None))
            p.diff = [("+", f"Step {pos + 1}: {text}")]
            p.summary = f"Add step {pos + 1}"
        else:
            idx = _step_index(r, op.get("step"))
            if a == "replace_step":
                if not text:
                    raise EditError("What should the step say?")
                p.diff = [("-", f"Step {idx + 1}: {steps[idx][0]}"), ("+", f"Step {idx + 1}: {text}")]
                steps[idx] = (text, steps[idx][1])
                p.summary = f"Rewrite step {idx + 1}"
            else:
                p.diff = [("-", f"Step {idx + 1}: {steps[idx][0]}")]
                del steps[idx]
                p.summary = f"Remove step {idx + 1}"

    elif a == "set_rating":
        v = op.get("value")
        if v in (None, "", 0, "0", "none"):
            new = None
        else:
            try:
                new = int(float(v))
            except (TypeError, ValueError):
                raise EditError("The rating must be a number from 1 to 5.")
            if not 1 <= new <= 5:
                raise EditError("The rating must be from 1 to 5 stars.")
        old = f"{r.rating} stars" if r.rating else "not rated"
        p.fields["rating"] = new
        p.diff = [("-", old), ("+", f"{new} stars" if new else "not rated")]
        p.summary = f"Set rating to {new if new else 'none'}"

    elif a in ("add_tag", "remove_tag"):
        kind = TAG_KINDS.get(str(op.get("kind", "")).strip().lower().replace("-", "_"))
        value = (op.get("value") or "").strip()
        if not kind or not value:
            raise EditError("Which tag, and is it a meal type, dish type or cuisine?")
        value = service._norm(value)
        key = {"meal_type": "meal_types", "dish_type": "dish_types", "ethnicity": "ethnicities"}[kind]
        cur = r.tag_values(kind)
        if a == "add_tag":
            if value in cur:
                raise EditError(f"{r.title} is already tagged {value}.")
            new = cur + [value]
        else:
            if value not in cur:
                raise EditError(f"{r.title} isn't tagged {value}.")
            new = [t for t in cur if t != value]
        p.fields[key] = new
        p.diff = [("-" if a == "remove_tag" else "+", f"{kind.replace('_', ' ')}: {value}")]
        p.summary = f"{'Add' if a == 'add_tag' else 'Remove'} tag {value}"

    elif a == "set_servings":
        v = str(op.get("value") or "").strip()
        if not v:
            raise EditError("How many servings?")
        p.fields["servings"] = v
        p.diff = [("-", f"servings: {r.servings or 'not set'}"), ("+", f"servings: {v}")]
        p.summary = f"Set servings to {v}"

    elif a == "set_time":
        mins = _num(op.get("value"), "time")
        p.fields["total_time_minutes"] = int(round(mins))
        p.diff = [("-", f"time: {r.total_time_minutes or 'not set'} min"), ("+", f"time: {int(round(mins))} min")]
        p.summary = f"Set total time to {int(round(mins))} minutes"

    if a in ("adjust_amount", "set_amount", "set_ingredient", "add_ingredient", "remove_ingredient"):
        p.fields["ingredients"] = ings
    if a in ("replace_step", "add_step", "remove_step"):
        p.fields["instructions"] = steps
    return p


# ---- snapshots / apply / undo -------------------------------------------------------------------

def snapshot(r: Recipe) -> dict:
    return {"title": r.title, "servings": r.servings, "total_time_minutes": r.total_time_minutes, "rating": r.rating,
            "made": r.made, "ingredients": _ingredients(r), "instructions": _steps(r),
            "meal_types": r.tag_values("meal_type"), "dish_types": r.tag_values("dish_type"),
            "ethnicities": r.tag_values("ethnicity")}


def apply_edit(s: Session, recipe_id: int, op: dict, reason: str) -> RecipeRevision:
    """Re-plan against the *current* recipe (it may have changed since the preview), snapshot, then write."""
    r = service.get_recipe(s, recipe_id)
    if r is None:
        raise EditError("That recipe no longer exists.")
    plan = plan_edit(r, op)
    rev = RecipeRevision(recipe_id=recipe_id, reason=reason, snapshot=json.dumps(snapshot(r)))
    s.add(rev)
    service.update_recipe(s, recipe_id, **plan.fields)
    s.flush()
    return rev


def undo_last(s: Session, recipe_id: int | None = None) -> tuple[RecipeRevision, Recipe] | None:
    stmt = select(RecipeRevision).where(RecipeRevision.undone.is_(False)).order_by(RecipeRevision.id.desc())
    if recipe_id is not None:
        stmt = stmt.where(RecipeRevision.recipe_id == recipe_id)
    rev = s.scalars(stmt.limit(1)).first()
    if rev is None:
        return None
    snap = json.loads(rev.snapshot)
    service.update_recipe(s, rev.recipe_id, **{k: ([tuple(x) for x in v] if k in ("ingredients", "instructions") else v)
                                               for k, v in snap.items()})
    rev.undone = True
    s.flush()
    return rev, service.get_recipe(s, rev.recipe_id)
