"""Bulk import of the Markdown collection. Idempotent: re-running updates nothing twice."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import service
from .models import Recipe
from .parse_md import parse_markdown

_NOTION_ID = re.compile(r"\s+[0-9a-f]{32}$")


@dataclass
class Result:
    file: str
    status: str      # imported | skipped | failed
    reason: str = ""
    title: str = ""


def import_directory(s: Session, directory: Path, report_csv: Path | None = None) -> list[Result]:
    results: list[Result] = []
    for path in sorted(Path(directory).rglob("*.md")):
        rel = str(path.relative_to(directory))
        try:
            p = parse_markdown(path.read_text(encoding="utf-8"))
            title = p.title or _NOTION_ID.sub("", path.stem).replace("_", " ")
            if not (p.ingredients or p.instructions or p.source_url or p.notes):
                results.append(Result(rel, "failed", "empty recipe (nothing to import)", title))
                continue
            if s.scalar(select(Recipe.id).where(Recipe.source_file == rel)):
                results.append(Result(rel, "skipped", "already imported", title))
                continue
            url = p.source_url
            if url and s.scalar(select(Recipe.id).where(Recipe.source_url == url)):
                results.append(Result(rel, "skipped", f"duplicate url (kept first): {url}", title))
                continue
            with s.begin_nested():
                service.create_recipe(
                    s, title=title, ingredients=p.ingredients, instructions=p.instructions,
                    source_url=url, source_file=rel, servings=p.servings,
                    total_time_minutes=p.total_time_minutes, rating=p.rating, made=p.made,
                    meal_types=p.meal_types, dish_types=p.dish_types, ethnicities=p.ethnicities, notes=p.notes)
            results.append(Result(rel, "imported", "; ".join(p.warnings), title))
        except Exception as e:  # one bad file must never abort the batch
            results.append(Result(rel, "failed", f"{type(e).__name__}: {e}"))
    s.commit()
    if report_csv:
        with open(report_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["status", "title", "reason", "file"])
            for r in results:
                w.writerow([r.status, r.title, r.reason, r.file])
    return results


def enrich_from_urls(s: Session, fetch=None, report_csv: Path | None = None, images_dir=None,
                     download=None) -> list[Result]:
    """Fill missing ingredients/instructions (and time, servings, image) by scraping each recipe's URL.

    User-written content is never overwritten; only gaps are filled. `fetch(url)` can be injected for tests.
    """
    from .scraper import ScrapeError, scrape
    results: list[Result] = []
    todo = s.scalars(select(Recipe).where(Recipe.source_url.is_not(None)).order_by(Recipe.id)).all()
    for r in todo:
        if r.instructions and r.ingredients and (r.image_file or images_dir is None):
            continue
        try:
            html = fetch(r.source_url) if fetch else None
            d = scrape(r.source_url, html)
        except ScrapeError as e:
            results.append(Result(r.source_url, "failed", str(e), r.title))
            continue
        except Exception as e:
            results.append(Result(r.source_url, "failed", f"{type(e).__name__}: {e}", r.title))
            continue
        if not r.instructions:
            service.set_instructions(r, [(t, None) for t in d["instructions"]])
        if not r.ingredients:
            service.set_ingredients(r, [(t, None) for t in d["ingredients"]])
        r.total_time_minutes = r.total_time_minutes or d["total_time_minutes"]
        r.servings = r.servings or (str(d["servings"]) if d["servings"] else None)
        r.image_url = r.image_url or d["image_url"]
        s.commit()
        note = ""
        if images_dir is not None:
            from . import images
            try:
                images.fetch_for_recipe(s, images_dir, r, download or images.download_image)
            except Exception as e:
                s.rollback()
                note = f"no picture: {e}"
        results.append(Result(r.source_url, "enriched", note, r.title))
    if report_csv:
        with open(report_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["status", "title", "reason", "url"])
            for x in results:
                w.writerow([x.status, x.title, x.reason, x.file])
    return results
