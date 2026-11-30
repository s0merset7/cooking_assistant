"""Riffing: "something's missing", "what goes with X", "push this toward Thai".

All advice is built by plain code from two reviewable sources:
  * the tables below (basic taste roles, classic complaint fixes, cuisine signature ingredients), and
  * FlavorGraph affinity scores (flavor.py), which decide WHICH candidate suits THIS dish.
The language model is not involved, so replies are instant and the same every time.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .flavor import FlavorBase, canon

# role -> (what the role does, regex that spots it in an ingredient line, candidates with a how-much hint)
ROLES: dict[str, dict] = {
    "acid": dict(why="brightness; lifts and wakes up heavy or flat flavors",
                 detect=r"lemon|lime|vinegar|wine|tomato|yogh?urt|buttermilk|tamarind|pickle|citrus|orange|sour cream|mustard|sumac",
                 options=[("lime juice", "a squeeze"), ("lemon juice", "a squeeze"), ("rice vinegar", "1/2 tsp at a time"),
                          ("red wine vinegar", "1/2 tsp at a time"), ("apple cider vinegar", "1/2 tsp at a time"),
                          ("balsamic vinegar", "1/2 tsp at a time"), ("tamarind", "a teaspoon"), ("plain yogurt", "a spoonful")]),
    "salt": dict(why="makes every other flavor louder",
                 detect=r"\bsalt|soy|fish sauce|miso|anchov|caper|olive|parmesan|pecorino|feta|bacon|prosciutto|tamari|worcestershire|bouillon|oyster sauce",
                 options=[("salt", "a pinch, then taste"), ("soy sauce", "a teaspoon"), ("fish sauce", "a few drops"),
                          ("miso", "a teaspoon, stirred in"), ("parmesan", "a handful, grated"),
                          ("capers", "a spoonful"), ("anchovy", "1 fillet, melted in")]),
    "umami": dict(why="savory depth; makes it taste cooked-all-day",
                  detect=r"soy|fish sauce|miso|mushroom|parmesan|tomato paste|anchov|worcestershire|kombu|dashi|oyster sauce|bacon|stock|broth|beef|pork",
                  options=[("soy sauce", "a teaspoon"), ("fish sauce", "a few drops"), ("tomato paste", "a tablespoon, browned first"),
                           ("miso", "a teaspoon"), ("mushroom", "a handful, browned"), ("parmesan", "a rind or a handful"),
                           ("worcestershire sauce", "a dash"), ("anchovy", "1 fillet, melted in")]),
    "fat": dict(why="richness and mouthfeel; carries flavor",
                detect=r"\boil|butter|cream|cheese|bacon|coconut milk|egg|avocado|tahini|nut|sausage|ground beef|ground pork|ghee|mayo",
                options=[("olive oil", "a drizzle"), ("butter", "a knob stirred in off the heat"), ("sesame oil", "a few drops"),
                         ("cream", "a splash"), ("coconut milk", "a splash"), ("tahini", "a spoonful")]),
    "herb": dict(why="freshness; a green note on top",
                 detect=r"parsley|cilantro|coriander leaf|basil|mint|dill|chive|scallion|green onion|thyme|oregano|rosemary|tarragon|sage|herb",
                 options=[("cilantro", "a handful, torn"), ("parsley", "a handful, chopped"), ("basil", "a handful, torn"),
                          ("mint", "a few leaves"), ("dill", "a small handful"), ("scallion", "sliced on top"), ("thyme", "a few sprigs")]),
    "heat": dict(why="a little spice makes flavors pop, even if it isn't hot",
                 detect=r"chil[ie]|jalape|cayenne|pepper flake|red pepper|sriracha|gochujang|hot sauce|habanero|serrano|harissa|wasabi|horseradish",
                 options=[("red pepper flake", "a pinch"), ("jalapeno", "half, minced"), ("sriracha", "a squeeze"),
                          ("cayenne", "a small pinch"), ("black pepper", "freshly cracked"), ("gochujang", "a teaspoon")]),
    "sweet": dict(why="rounds off sharp, salty or hot edges",
                  detect=r"sugar|honey|maple|molasses|syrup|mirin|agave|jam|jelly|caramel",
                  options=[("honey", "a teaspoon"), ("maple syrup", "a teaspoon"), ("brown sugar", "a pinch"), ("mirin", "a teaspoon")]),
    "aromatic": dict(why="the savory base that everything else sits on",
                     detect=r"garlic|onion|shallot|ginger|leek|scallion|green onion",
                     options=[("garlic", "1 clove, minced"), ("onion", "sauteed first"), ("shallot", "1, minced"), ("ginger", "a thumb, grated")]),
}

DEFAULT_ORDER = ["acid", "salt", "umami", "herb", "heat", "fat", "aromatic", "sweet"]
DESSERT_ORDER = ["salt", "acid", "fat"]

# what people say -> roles to try first, in order, plus a plain-language rescue tip
COMPLAINTS: dict[str, dict] = {
    "flat":   dict(roles=["acid", "salt", "umami", "herb"], tip="Flat usually means missing acid or salt. Add a little at a time and taste between additions."),
    "bland":  dict(roles=["salt", "acid", "heat", "umami"], tip="Bland is usually under-salted first, then missing acid or heat."),
    "heavy":  dict(roles=["acid", "herb", "heat"], tip="Rich food needs contrast: acid and fresh herbs cut through fat."),
    "sweet":  dict(roles=["acid", "salt", "heat"], tip="Too sweet is balanced by acid and a pinch of salt; a little heat or bitterness also helps."),
    "salty":  dict(roles=["acid", "sweet", "fat"], tip="You can't take salt out, but you can dilute it: add unsalted liquid, potato, rice, or more of the base, then balance with acid or a little sugar."),
    "sour":   dict(roles=["sweet", "fat", "salt"], tip="Soften too much acid with a little sweetness or fat, or dilute with more of the base."),
    "spicy":  dict(roles=["fat", "sweet", "acid"], tip="Dairy or fat calms heat the best (cream, yogurt, coconut milk); sweetness and more base also help."),
    "bitter": dict(roles=["sweet", "salt", "fat"], tip="Bitterness is softened by salt, sweetness and fat. Don't add more acid."),
}
COMPLAINT_WORDS = {
    "flat": "flat", "dull": "flat", "muddy": "flat", "boring": "flat", "blah": "flat", "one-note": "flat", "one note": "flat",
    "lifeless": "flat", "bland": "bland", "tasteless": "bland", "heavy": "heavy", "rich": "heavy", "greasy": "heavy",
    "oily": "heavy", "sweet": "sweet", "sugary": "sweet", "salty": "salty", "sour": "sour", "acidic": "sour", "tart": "sour",
    "bitter": "bitter", "spicy": "spicy", "hot": "spicy",
}

CUISINES: dict[str, list[str]] = {
    "thai": ["fish sauce", "lime juice", "lemongrass", "galangal", "thai basil", "coconut milk", "palm sugar", "kaffir lime leaf", "thai chile", "cilantro"],
    "vietnamese": ["fish sauce", "lime juice", "mint", "cilantro", "lemongrass", "rice vinegar", "thai basil", "shallot", "chile", "sugar"],
    "mexican": ["lime juice", "cilantro", "cumin", "chipotle", "jalapeno", "mexican oregano", "avocado", "tomatillo", "corn tortilla", "black bean"],
    "italian": ["basil", "oregano", "garlic", "parmesan", "olive oil", "tomato", "balsamic vinegar", "capers", "rosemary", "red pepper flake"],
    "indian": ["cumin", "coriander", "turmeric", "garam masala", "ginger", "garlic", "curry leaf", "cardamom", "yogurt", "ghee", "tamarind"],
    "japanese": ["soy sauce", "mirin", "sake", "miso", "dashi", "rice vinegar", "sesame oil", "ginger", "scallion", "nori"],
    "korean": ["gochujang", "sesame oil", "soy sauce", "garlic", "ginger", "kimchi", "scallion", "sesame seed", "brown sugar", "rice vinegar"],
    "chinese": ["soy sauce", "rice wine", "ginger", "scallion", "sesame oil", "five spice", "white pepper", "oyster sauce", "rice vinegar", "star anise"],
    "greek": ["oregano", "lemon juice", "olive oil", "feta", "garlic", "dill", "mint", "yogurt", "olive", "capers"],
    "middle eastern": ["tahini", "cumin", "sumac", "lemon juice", "parsley", "mint", "chickpea", "yogurt", "cinnamon", "garlic"],
    "french": ["thyme", "butter", "dijon mustard", "white wine", "shallot", "tarragon", "cream", "garlic", "parsley"],
    "cajun": ["cayenne", "paprika", "thyme", "oregano", "garlic", "onion", "bell pepper", "celery", "black pepper", "hot sauce"],
    "moroccan": ["cumin", "cinnamon", "ginger", "turmeric", "preserved lemon", "harissa", "coriander", "honey", "apricot", "mint"],
}
CUISINE_ALIASES = {"tex-mex": "mexican", "tex mex": "mexican", "mediterranean": "greek", "asian": "chinese", "levantine": "middle eastern",
                   "lebanese": "middle eastern", "turkish": "middle eastern", "spanish": "italian", "creole": "cajun"}


def cuisine_key(word: str) -> str | None:
    w = (word or "").strip().lower()
    w = CUISINE_ALIASES.get(w, w)
    return w if w in CUISINES else None


def detect_roles(lines: list[str]) -> set[str]:
    blob = " \n ".join(lines).lower()
    return {role for role, spec in ROLES.items() if re.search(spec["detect"], blob)}


def complaint_from_text(text: str) -> str | None:
    t = text.lower()
    for word, key in COMPLAINT_WORDS.items():
        if re.search(rf"\b(?:too|so|really|very|kinda|kind of|a bit|a little|slightly|pretty|way too|overly)\s+(?:\w+\s+)?{re.escape(word)}\b", t) \
                or re.search(rf"\b(?:tastes?|seems?|feels?|came out|(?:it|this|that)(?:'s|\s+is|\s+was))\s+(?:a bit |kinda |kind of |really |so |pretty |a little )?{re.escape(word)}\b", t):
            return key
    return None


@dataclass
class Suggestion:
    name: str
    hint: str
    because: list[str]
    role: str | None = None


def _suggest(flavor: FlavorBase | None, have: list[str], role: str, present_names: set[str], limit: int,
             used: set[str] | None = None) -> list[Suggestion]:
    spec = ROLES[role]
    skip = set(present_names) | (used or set())
    if "pepper" in present_names:
        skip.add("black pepper")                      # the dish already lists pepper
    opts = [(n, h) for n, h in spec["options"] if canon(n) not in skip]
    hints = dict(opts)
    names = [n for n, _ in opts]
    if flavor is not None and flavor.ready() and have:
        ranked = flavor.rank(have, names)
        return [Suggestion(n, hints[n], why, role) for n, _, why in ranked[:limit]]
    return [Suggestion(n, hints[n], [], role) for n in names[:limit]]


def whats_missing(lines: list[str], flavor: FlavorBase | None, complaint: str | None = None, dessert: bool = False,
                  title: str = "") -> str:
    have = list(dict.fromkeys(m for l in lines for m in flavor.match_all(l))) if flavor is not None and flavor.ready() else []
    present_roles = detect_roles(lines)
    present_names = {canon(h) for h in have}
    comp = COMPLAINTS.get(complaint or "")
    out = []
    what = f" for {title}" if title else ""
    if comp:
        roles = sorted(comp["roles"], key=lambda r: r in present_roles)[:3]     # roles the dish lacks come first
        out.append(f"{comp['tip']}\nHere's what I'd try{what}:")
    else:
        order = DESSERT_ORDER if dessert else DEFAULT_ORDER
        missing = [r for r in order if r not in present_roles]
        if missing:
            roles = missing[:3]
            out.append(f"Looking at the ingredients{what}, it has no clear source of: {', '.join(missing)}. Most likely to help first:")
        else:                       # every role is covered, so the gap is balance or amount: try the usual suspects
            roles = COMPLAINTS["flat"]["roles"][:3]
            out.append(f"Every basic taste role (acid, salt, savory depth, richness, freshness, heat, sweetness) is already in the ingredients{what}, "
                       "so it's likely about balance or amounts. The usual suspects are a touch more acid, salt or freshness. "
                       "(Telling me how it tastes, e.g. 'too sweet' or 'too rich', narrows it down.)")
    shown = 0
    used: set[str] = set()                           # never suggest the same ingredient under two roles
    for role in roles:
        flag = "" if role not in present_roles else " (the dish already has some, so go lighter)"
        sug = _suggest(flavor, have, role, present_names, 2, used)
        if not sug:
            continue
        used.update(canon(sg.name) for sg in sug)
        shown += 1
        out.append(f"\n{role.capitalize()}{flag}: {ROLES[role]['why']}.")
        for sg in sug:
            why = f" (goes with {' and '.join(sg.because)} in this dish)" if sg.because else ""
            out.append(f"  • {sg.name}: {sg.hint}{why}")
    if not shown:
        return "I couldn't find a good suggestion for that."
    out.append("\nAdd a little, stir, and taste before adding more. Change one thing at a time so you can tell what helped.")
    return "\n".join(out)


def pairs_with(flavor: FlavorBase | None, ingredient: str, k: int = 8) -> str:
    if flavor is None or not flavor.ready():
        return ("I don't have the flavor-pairing data yet. Run `python sous_chef_cli.py build-flavor` once (it downloads "
                "a small public dataset), then ask again.")
    cand = flavor.match_all(ingredient)
    if not cand:
        return f"I don't know '{ingredient}' as an ingredient yet. Try a simpler name (e.g. 'lime' or 'pork')."
    name = cand[0]
    names = cand[:3]
    if len(names) == 1:
        near = flavor.neighbors(names[0], k)
    else:                                  # several ingredients: favor what goes with ALL of them
        pool: dict[str, list[float]] = {}
        for n in names:
            for other, sc in flavor.neighbors(n, 60, exclude=set(names)):
                pool.setdefault(other, []).append(sc)
        near = sorted(((o, sum(v) * len(v)) for o, v in pool.items()), key=lambda t: -t[1])[:k]
    if not near:
        return f"I have no pairing data for {' and '.join(names)}."
    return (f"Goes well with {' and '.join(names)}: " + ", ".join(n for n, _ in near) +
            ".\n(From a public database of what is actually combined in recipes; use it as inspiration, not a rule.)")


def toward_cuisine(lines: list[str], flavor: FlavorBase | None, cuisine: str, title: str = "") -> str:
    key = cuisine_key(cuisine)
    if key is None:
        return f"I don't have a '{cuisine}' profile yet. I know: " + ", ".join(sorted(CUISINES)) + "."
    have = list(dict.fromkeys(m for l in lines for m in flavor.match_all(l))) if flavor is not None and flavor.ready() else []
    present = {canon(h) for h in have} | {canon(l) for l in lines}
    blob = " ".join(lines).lower()
    cands = [c for c in CUISINES[key] if canon(c) not in present and canon(c) not in blob]
    if not cands:
        return f"{title or 'This'} already has most of the {key.title()} signatures."
    if flavor is not None and flavor.ready() and have:
        ranked = flavor.rank(have, cands)
    else:
        ranked = [(c, 0.0, []) for c in cands]
    out = [f"To push {title or 'this'} toward {key.title()}, try 2 or 3 of these (not all at once):"]
    for name, _, why in ranked[:5]:
        out.append(f"  • {name}" + (f" (goes with {' and '.join(why)} in this dish)" if why else ""))
    out.append("Start small, taste, and keep the dish's own character.")
    return "\n".join(out)
