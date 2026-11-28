"""Printable recipe cards: 7x5in landscape, 2 pages (front: photo + ingredients, back: steps + notes + lines).

Type size is chosen by *measuring*: each side is rendered at decreasing sizes until it fits on one page.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .models import Recipe
from .sources import source_label

_env = Environment(loader=FileSystemLoader(Path(__file__).parent / "web" / "templates"),
                   autoescape=select_autoescape(["html"]))

# Front levels: (font pt, ingredient columns, photo width in). Largest/most comfortable first; later levels
# shrink the photo to give long ingredient lists more room. Back levels: (font pt, step columns).
_P = 2.45
FRONT_LEVELS = ([(10, 1, _P), (9.5, 1, _P), (9, 1, _P), (8.5, 1, _P), (8, 1, _P), (7.5, 1, _P), (7, 1, _P),
                 (8.5, 2, _P), (8, 2, _P), (7.5, 2, _P), (7, 2, _P)]
                + [(9, 1, 1.6), (8.5, 1, 1.6), (8, 1, 1.6), (7.5, 1, 1.6), (7, 1, 1.6),
                   (8, 2, 1.6), (7.5, 2, 1.6), (7, 2, 1.6), (6.5, 2, 1.6), (6, 2, 1.6)])
BACK_LEVELS = [(12, 1), (11.5, 1), (11, 1), (10.5, 1), (10, 1), (9.5, 1), (9, 1), (8.5, 1), (8, 1), (7.5, 1), (7, 1),
               (8.5, 2), (8, 2), (7.5, 2), (7, 2), (6.5, 2), (6, 2)]


MIN_LINES = 2               # ruled handwriting lines (fixed): the rest of the space goes to bigger instruction type
LINE_IN = 0.245
PAGE_PX, MARGIN_PX = 5 * 96, 0.3 * 96


def _render(recipe, images_dir, part, ing=(9, 1, 2.45), step=(9, 1), n_lines=MIN_LINES):
    from weasyprint import HTML
    html = card_html(recipe, images_dir, part=part, ing=ing, step=step, n_lines=n_lines)
    return HTML(string=html, base_url=str(Path.cwd())).render()


OVERFLOW_BACK = [(9, 1), (8.5, 1), (8, 1), (7.5, 1), (7, 1)]
OVERFLOW_FRONT = [(8.5, 1, 1.6), (8, 1, 1.6), (7.5, 1, 1.6), (7, 1, 1.6)]


def _pick(recipe, images_dir, part, levels):
    """Binary-search the first (largest) level that fits on one page. If even the smallest doesn't, use
    whichever readable single-column size needs the fewest pages (the side continues onto extra page(s))."""
    def fits(lv):
        kw = {"ing": lv} if part == "front" else {"step": lv}
        return len(_render(recipe, images_dir, part, **kw).pages) <= 1
    lo, hi = 0, len(levels)          # answer in [lo, hi]; hi == none fit
    while lo < hi:
        mid = (lo + hi) // 2
        if fits(levels[mid]):
            hi = mid
        else:
            lo = mid + 1
    if lo < len(levels):
        return levels[lo]
    def pages(lv):
        kw = {"ing": lv} if part == "front" else {"step": lv}
        return len(_render(recipe, images_dir, part, **kw).pages)
    return min(OVERFLOW_FRONT if part == "front" else OVERFLOW_BACK, key=lambda lv: (pages(lv), -lv[0]))


def card_html(recipe: Recipe, images_dir: Path | None = None, part: str | None = None,
              ing=(9, 1, 2.45), step=(9, 1), n_lines=MIN_LINES) -> str:
    image_uri = None
    if recipe.image_file and images_dir is not None:
        p = Path(images_dir) / recipe.image_file
        if p.is_file():
            image_uri = p.resolve().as_uri()
    tags = [t.value for kind in ("meal_type", "dish_type", "ethnicity") for t in recipe.tags if t.kind == kind]
    title_pt = 20 if len(recipe.title) <= 28 else 16 if len(recipe.title) <= 48 else 13
    return _env.get_template("card.html").render(
        r=recipe, tags=tags, image_uri=image_uri, part=part, title_pt=title_pt, source=source_label(recipe.source_url, recipe.source_text),
        ing_pt=ing[0], ing_cols=ing[1], photo_w=ing[2], step_pt=step[0], step_cols=step[1], n_lines=n_lines)


def _spare_lines_height(recipe, images_dir, step) -> float:
    """Inches of free space left on the back page below the (min-height) handwriting area."""
    doc = _render(recipe, images_dir, "back", step=step)
    if len(doc.pages) != 1:
        return 0.0
    root = doc.pages[0]._page_box.children[0]
    bottom = max(b.position_y + b.margin_height() for b in root.descendants())
    return max(0.0, (PAGE_PX - MARGIN_PX - bottom) / 96 - 0.02)


def card_pdf(recipe: Recipe, images_dir: Path | None = None, page_count: list | None = None) -> bytes:
    ing = _pick(recipe, images_dir, "front", FRONT_LEVELS)
    step = _pick(recipe, images_dir, "back", BACK_LEVELS)
    doc = _render(recipe, images_dir, None, ing, step, MIN_LINES)
    if page_count is not None:
        page_count.append(len(doc.pages))
    buf = BytesIO()
    doc.write_pdf(buf)
    return buf.getvalue()
