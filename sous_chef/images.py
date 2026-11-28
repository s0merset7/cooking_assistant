"""Recipe pictures: validated, normalised to JPEG and stored as <images_dir>/recipe-<id>.jpg."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
MAX_SIDE = 1600


class ImageError(Exception):
    pass


def save_image(images_dir: Path, recipe_id: int, data: bytes) -> str:
    from PIL import Image, UnidentifiedImageError
    if len(data) > MAX_BYTES:
        raise ImageError("image is larger than 10 MB")
    try:
        im = Image.open(BytesIO(data))
        im.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise ImageError("file is not a valid image") from e
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    images_dir = Path(images_dir)
    images_dir.mkdir(parents=True, exist_ok=True)
    name = f"recipe-{recipe_id}.jpg"
    im.save(images_dir / name, "JPEG", quality=88)
    return name


def download_image(url: str) -> bytes:
    import requests
    if not url.lower().startswith(("http://", "https://")):
        raise ImageError("image URL must be http(s)")
    try:
        resp = requests.get(url, timeout=20, stream=True, headers={"User-Agent": "sous-chef/1.0"})
        resp.raise_for_status()
        chunks, size = [], 0
        for chunk in resp.iter_content(65536):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ImageError("image is larger than 10 MB")
            chunks.append(chunk)
    except requests.RequestException as e:
        raise ImageError(f"could not download image: {e}") from e
    return b"".join(chunks)


def fetch_for_recipe(s, images_dir: Path, recipe, download=download_image) -> bool:
    """Download recipe.image_url into the images dir. Returns True if a picture was stored."""
    if not recipe.image_url or recipe.image_file:
        return False
    recipe.image_file = save_image(images_dir, recipe.id, download(recipe.image_url))
    s.commit()
    return True


def fetch_missing(s, images_dir: Path, download=download_image, find_image=None) -> list[tuple[str, str, str]]:
    """Fetch every missing picture. Returns [(status, title, reason)]; one failure never stops the rest."""
    from sqlalchemy import select
    from .models import Recipe
    from .scraper import find_page_image
    find_image = find_image or find_page_image
    out = []
    todo = s.scalars(select(Recipe).where(Recipe.image_file.is_(None),
                                          (Recipe.image_url.is_not(None)) | (Recipe.source_url.is_not(None)))).all()
    for r in todo:
        discovered = not r.image_url
        try:
            if not r.image_url:
                r.image_url = find_image(r.source_url)
                if not r.image_url:
                    out.append(("failed", r.title, "no picture found on the source page"))
                    continue
            fetch_for_recipe(s, images_dir, r, download)
            out.append(("saved", r.title, ""))
        except Exception as e:
            s.rollback()
            if discovered:  # don't keep a guessed URL that doesn't work
                r.image_url = None
                s.commit()
            out.append(("failed", r.title, str(e)))
    return out
