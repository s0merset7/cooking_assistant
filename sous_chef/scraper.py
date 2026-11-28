"""Import a single recipe from a URL using recipe-scrapers. Network is only touched here."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import service
from .models import Recipe


class ScrapeError(Exception):
    pass


def scrape(url: str, html: str | None = None) -> dict:
    """Return recipe fields for `url`. Pass `html` to skip the network (used in tests)."""
    from recipe_scrapers import scrape_html
    if not re.match(r"^https?://", url):
        raise ScrapeError("URL must start with http:// or https://")
    if html is None:
        import requests
        try:
            resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0 (sous-chef)"})
            resp.raise_for_status()
        except requests.RequestException as e:
            raise ScrapeError(f"could not fetch page: {e}") from e
        html = resp.text
    try:
        sc = scrape_html(html, org_url=url, supported_only=False)
        ingredients = sc.ingredients()
        steps = sc.instructions_list()
        title = sc.title()
    except Exception as e:
        raise ScrapeError(f"no recipe data found on page ({type(e).__name__})") from e
    if not title or not ingredients or not steps:
        raise ScrapeError("page had no usable recipe (need title, ingredients and steps)")

    def opt(fn):
        try:
            return fn()
        except Exception:
            return None
    return dict(title=title, ingredients=ingredients, instructions=steps, source_url=url,
                servings=opt(sc.yields), total_time_minutes=opt(sc.total_time), image_url=opt(sc.image))


def import_url(s: Session, url: str, html: str | None = None, images_dir=None, download=None) -> Recipe:
    if s.scalar(select(Recipe.id).where(Recipe.source_url == url)):
        raise ScrapeError("that URL is already in your collection")
    data = scrape(url, html)
    r = service.create_recipe(s, **data)
    s.commit()
    if images_dir is not None:  # a missing picture must never fail the import
        from . import images
        try:
            images.fetch_for_recipe(s, images_dir, r, download or images.download_image)
        except Exception:
            s.rollback()
    return r


def find_page_image(url: str, html: str | None = None) -> str | None:
    """Return the page's social-share image (og:image / twitter:image) or None. Never raises."""
    try:
        if html is None:
            import requests
            resp = requests.get(url, timeout=20, headers={"User-Agent": "sous-chef/1.0"})
            resp.raise_for_status()
            html = resp.text
        from urllib.parse import urljoin
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        for prop in ("og:image", "og:image:url", "twitter:image"):
            tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
            if tag and tag.get("content"):
                return urljoin(url, tag["content"].strip())
    except Exception:
        return None
    return None
