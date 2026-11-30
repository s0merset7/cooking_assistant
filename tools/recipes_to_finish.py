#!/usr/bin/env python3
"""Write recipes_to_finish.md: what's missing from each recipe, as a fill-in-the-blanks worksheet.

Twenty-odd recipes came in from sites that answer scripts with 403, so their steps never arrived. Cook-with-me cannot run
on a recipe with no steps, which makes this the biggest limitation of the assistant — and it is a data gap, not a code
one, so no amount of model work touches it. This builds a file you can fill in on a phone, away from the machine that
holds the database, and import in bulk later.

Usage:  python tools/recipes_to_finish.py [--db recipes.db] [--out recipes_to_finish.md]
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from sqlalchemy import select

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sous_chef.models import Recipe, make_session_factory  # noqa: E402

HEADER = """# Recipes to finish

Fill in the blanks below, then hand the file back for bulk import. **Do not change the `<!-- id: N -->` lines or the
`## Title` headings** — they are how the importer finds each recipe. Leave anything marked OK alone.

Rules that make the import clean:
- One ingredient per line under `### Ingredients`, written the way you'd say it: `2 cloves garlic, minced`.
- One step per line under `### Steps`, numbered. Keep each step a single action where you can — the cook-along mode
  reads one step at a time out loud, so "Boil the pasta, meanwhile sear the chicken" is really two steps.
- `servings:` a plain number (`4`) or a range (`4-6`). `time:` total minutes as a number (`35`).
- `source:` a URL, or `none` if it's yours or off a card.
"""


# Two recipes (Khao Soy, Red Velvet Cake) were imported with their METHOD pasted into the ingredient list, so they look
# like they have no steps when the steps are really sitting in the wrong table. Flag those lines rather than make the
# user rewrite from memory — they are the ones with no source link to fall back on.
_METHOD = re.compile(
    r"^\s*(?:preheat|heat|stir|add|cook|bake|mix|combine|place|remove|season|pour|bring|serve|transfer|whisk|simmer"
    r"|boil|drain|cut|slice|taste|set aside|let|once|when|repeat|fry|saute|sauté|roast|reduce|cover|top|garnish)\b",
    re.I)


def looks_like_a_step(raw: str) -> bool:
    return bool(_METHOD.match(raw)) or len(raw) > 160


def missing_of(r: Recipe) -> list[str]:
    miss = []
    if not r.instructions:
        miss.append("steps")
    if not r.ingredients:
        miss.append("ingredients")
    if not (r.servings or "").strip():
        miss.append("servings")
    if not r.total_time_minutes:
        miss.append("time")
    if not (r.source_url or "").strip():
        miss.append("source")
    return miss


def block(r: Recipe, miss: list[str]) -> list[str]:
    out = [f"## {r.title}", f"<!-- id: {r.id} -->", f"missing: {', '.join(miss)}", ""]
    out.append(f"- servings: {'____' if 'servings' in miss else r.servings}")
    out.append(f"- time: {'____' if 'time' in miss else r.total_time_minutes}")
    out.append(f"- source: {'____' if 'source' in miss else r.source_url}")
    if r.source_file:
        out.append(f"- original file: {r.source_file}")
    raws = [i.raw for i in sorted(r.ingredients, key=lambda i: i.position)]
    strays = [x for x in raws if looks_like_a_step(x)] if "steps" in miss else []
    out += ["", "### Ingredients"]
    if raws:
        if strays:
            out.append(f"<!-- {len(strays)} lines below are marked STEP? — they read like method, not ingredients. "
                       "Move them down to Steps and delete them from here. -->")
        else:
            out.append("<!-- OK, nothing to do -->")
        out += [f"- {'**STEP?** ' if x in strays else ''}{x}" for x in raws]
    else:
        out += ["- ____"] * 3
    out += ["", "### Steps"]
    if r.instructions:
        out.append("<!-- OK, nothing to do -->")
        out += [f"{n}. {s.text}" for n, s in enumerate(sorted(r.instructions, key=lambda s: s.position), 1)]
    elif strays:
        out.append("<!-- the STEP? lines above, in order, reworded one action per line -->")
        out += [f"{n}. {x}" for n, x in enumerate(strays, 1)]
    else:
        out += [f"{n}. ____" for n in range(1, 6)]
    out.append("")
    return out


def build(db: str) -> str:
    Session = make_session_factory(f"sqlite:///{db}")
    with Session() as s:
        recipes = sorted(s.scalars(select(Recipe)), key=lambda r: r.title.lower())
        incomplete = [(r, m) for r in recipes if (m := missing_of(r))]
        no_steps = [x for x in incomplete if "steps" in x[1]]
        rest = [x for x in incomplete if "steps" not in x[1]]

        out = [HEADER]
        out.append(f"**{len(incomplete)} of {len(recipes)} recipes need something.** {len(no_steps)} have no steps at "
                   "all — those are the ones that break hands-free cooking, so they come first.\n")
        out += ["## Checklist\n", "| ✓ | Recipe | Missing | Source |", "|---|---|---|---|"]
        for r, m in no_steps + rest:
            src = f"[link]({r.source_url})" if r.source_url else "**none — from memory**"
            out.append(f"| ☐ | {r.title} | {', '.join(m)} | {src} |")
        out.append("")

        out.append(f"---\n\n# Missing steps ({len(no_steps)})\n")
        for r, m in no_steps:
            out += block(r, m)
        out.append(f"---\n\n# Missing details only ({len(rest)})\n")
        for r, m in rest:
            out += block(r, m)
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="recipes.db")
    ap.add_argument("--out", default="recipes_to_finish.md")
    args = ap.parse_args()
    text = build(args.db)
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"wrote {args.out} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
