import sqlite3
from io import BytesIO

import pytest
from PIL import Image

from sous_chef import images, service
from sous_chef.models import make_session_factory
from sous_chef.scraper import find_page_image, import_url
from tests.test_import_scrape import HTML


def png(size=(400, 300), mode="RGB", color=(200, 80, 40)):
    buf = BytesIO()
    Image.new(mode, size, color).save(buf, "PNG")
    return buf.getvalue()


def mk(s, **kw):
    d = dict(title="T", ingredients=["a"], instructions=["b"])
    d.update(kw)
    return service.create_recipe(s, **d)


def test_save_image_normalises(tmp_path):
    name = images.save_image(tmp_path, 7, png(mode="RGBA", color=(255, 0, 0, 0)))
    assert name == "recipe-7.jpg"
    im = Image.open(tmp_path / name)
    assert im.format == "JPEG" and im.size == (400, 300)
    big = images.save_image(tmp_path, 8, png((4000, 2000)))
    assert max(Image.open(tmp_path / big).size) == 1600


def test_save_image_rejects_junk(tmp_path):
    with pytest.raises(images.ImageError):
        images.save_image(tmp_path, 1, b"<html>not an image</html>")
    with pytest.raises(images.ImageError):
        images.save_image(tmp_path, 1, b"x" * (images.MAX_BYTES + 1))
    assert not list(tmp_path.iterdir())


def test_download_rejects_non_http():
    with pytest.raises(images.ImageError):
        images.download_image("file:///etc/passwd")


def test_fetch_missing_isolates_failures(s, tmp_path):
    a = mk(s, title="A", image_url="http://x/a.png")
    b = mk(s, title="B", image_url="http://x/bad.png")
    c = mk(s, title="C", source_url="http://x/page")              # no image_url: discover from page
    d = mk(s, title="D", source_url="http://x/nopic")
    s.commit()

    def download(url):
        if "bad" in url:
            raise images.ImageError("boom")
        return png()
    out = {t: st for st, t, _ in images.fetch_missing(
        s, tmp_path, download, find_image=lambda u: "http://x/found.png" if u.endswith("page") else None)}
    assert out == {"A": "saved", "B": "failed", "C": "saved", "D": "failed"}
    s.expire_all()
    assert service.get_recipe(s, a.id).image_file == f"recipe-{a.id}.jpg"
    assert service.get_recipe(s, b.id).image_file is None
    assert service.get_recipe(s, c.id).image_url == "http://x/found.png"
    assert (tmp_path / f"recipe-{c.id}.jpg").exists()
    # idempotent: nothing new to do for A and C
    again = {t for st, t, _ in images.fetch_missing(s, tmp_path, download, find_image=lambda u: None)}
    assert "A" not in again and "C" not in again


def test_failed_discovered_url_not_kept(s, tmp_path):
    r = mk(s, source_url="http://x/p")
    s.commit()
    def boom(url):
        raise images.ImageError("404")
    images.fetch_missing(s, tmp_path, boom, find_image=lambda u: "http://x/broken.png")
    assert service.get_recipe(s, r.id).image_url is None


def test_find_page_image():
    h = '<html><head><meta property="og:image" content="/img/a.jpg"></head></html>'
    assert find_page_image("https://example.com/r/1", h) == "https://example.com/img/a.jpg"
    assert find_page_image("https://example.com", "<html></html>") is None


def test_import_url_stores_picture_and_survives_bad_picture(s, tmp_path):
    html = HTML.replace("http://x/y.jpg", "http://x/pic.jpg")
    r = import_url(s, "https://example.com/soup", html, images_dir=tmp_path, download=lambda u: png())
    assert r.image_file and (tmp_path / r.image_file).exists()
    def boom(u):
        raise images.ImageError("nope")
    r2 = import_url(s, "https://example.com/soup2", html, images_dir=tmp_path, download=boom)
    assert r2.id and r2.image_file is None      # recipe still imported


def test_old_database_is_migrated(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE recipes (id INTEGER PRIMARY KEY, title VARCHAR NOT NULL, source_url VARCHAR UNIQUE,"
                " source_file VARCHAR UNIQUE, servings VARCHAR, total_time_minutes INTEGER, image_url VARCHAR,"
                " rating INTEGER, made BOOLEAN, created_at VARCHAR, updated_at VARCHAR)")
    con.execute("INSERT INTO recipes (id, title, made) VALUES (1, 'Old Recipe', 0)")
    con.commit(); con.close()
    Session = make_session_factory(f"sqlite:///{db}")
    with Session() as s:
        r = service.get_recipe(s, 1)
        assert r.title == "Old Recipe" and r.source_text is None and r.image_file is None
        service.update_recipe(s, 1, source_text="Grandma", image_file="recipe-1.jpg")
        s.commit()
    make_session_factory(f"sqlite:///{db}")        # second open must be a no-op
