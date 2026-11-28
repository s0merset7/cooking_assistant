import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

import pytest

from sous_chef import cards, images, service
from tests.test_images import png

HAVE_PDFTOTEXT = shutil.which("pdftotext") is not None


def pdf_text(tmp_path, pdf: bytes) -> str:
    f = tmp_path / "c.pdf"
    f.write_bytes(pdf)
    out = subprocess.run(["pdftotext", str(f), "-"], capture_output=True, text=True).stdout
    return re.sub(r"[\s-]+", "", unicodedata.normalize("NFKC", out))


def squash(t: str) -> str:
    return re.sub(r"[\s-]+", "", unicodedata.normalize("NFKC", t))


def mk(s, n_ing=6, n_steps=4, step_len=60, **kw):
    d = dict(title="Test Card", ingredients=[f"{i+1} cup ingredient number {i}" for i in range(n_ing)],
             instructions=[("Step %d " % i) + "word " * (step_len // 5) for i in range(n_steps)],
             dish_types=["Pasta"], meal_types=["Dinner"], ethnicities=["Italian"], rating=4, servings="4")
    d.update(kw)
    r = service.create_recipe(s, **d)
    s.commit()
    return service.get_recipe(s, r.id)


def pages_of(r, tmp_path):
    pc = []
    pdf = cards.card_pdf(r, tmp_path, pc)
    return pc[0], pdf


def n_images(pdf: bytes) -> int:
    from io import BytesIO
    from pypdf import PdfReader
    return sum(len(pg.images) for pg in PdfReader(BytesIO(pdf)).pages)


def test_landscape_two_page_card(s, tmp_path):
    from io import BytesIO
    from pypdf import PdfReader
    r = mk(s)
    n, pdf = pages_of(r, tmp_path)
    pdf_pages = PdfReader(BytesIO(pdf)).pages
    assert n == 2 and len(pdf_pages) == 2
    w, h = float(pdf_pages[0].mediabox.width), float(pdf_pages[0].mediabox.height)
    assert (round(w / 72, 1), round(h / 72, 1)) == (7.0, 5.0)          # landscape 7x5 in


@pytest.mark.skipif(not HAVE_PDFTOTEXT, reason="pdftotext not installed")
def test_front_has_title_tags_ingredients_back_has_steps_and_lines(s, tmp_path):
    r = mk(s, notes="use less salt")
    n, pdf = pages_of(r, tmp_path)
    from io import BytesIO
    from pypdf import PdfReader
    pages = [squash(p.extract_text()) for p in PdfReader(BytesIO(pdf)).pages]
    front, back = pages
    for needle in ("TestCard", "DINNER", "PASTA", "ITALIAN", "Ingredients".upper(), "1cupingredientnumber0"):
        assert needle in front or needle.lower() in front.lower(), needle
    assert "Step0" not in front
    assert "INSTRUCTIONS" in back and "Step0" in back and "Step3" in back and "uselesssalt" in back
    assert "MYNOTES" in back and "1cupingredient" not in back


def test_photo_on_card_when_present(s, tmp_path):
    r = mk(s)
    r.image_file = images.save_image(tmp_path, r.id, png())
    s.commit()
    n, with_pdf = pages_of(r, tmp_path)
    r.image_file = None
    _, without_pdf = pages_of(r, tmp_path)
    from io import BytesIO
    from pypdf import PdfReader
    paints = lambda pdf: [bool(re.search(rb"/\w+ Do\b", pg.get_contents().get_data()))
                          for pg in PdfReader(BytesIO(pdf)).pages]
    assert n == 2 and paints(with_pdf) == [True, False]          # photo drawn on the front only
    assert paints(without_pdf) == [False, False]
    r.image_file = "recipe-missing.jpg"           # file deleted from disk: still prints, no crash
    assert paints(pages_of(r, tmp_path)[1]) == [False, False]


def test_no_steps_and_groups(s, tmp_path):
    r = mk(s, instructions=[], ingredients=[("1 egg", None), ("2 tbsp soy", "Sauce"), ("1 tsp salt", "Sauce")])
    n, pdf = pages_of(r, tmp_path)
    assert n == 2


def test_html_in_text_is_escaped(s, tmp_path):
    r = mk(s, title="<b>Bold</b> & Sons", ingredients=["<script>x</script> 1 cup"])
    assert "<script>" not in cards.card_html(r, tmp_path)
    assert pages_of(r, tmp_path)[0] == 2


@pytest.mark.skipif(not HAVE_PDFTOTEXT, reason="pdftotext not installed")
def test_many_ingredients_fit_front_without_losing_any(s, tmp_path):
    r = mk(s, n_ing=30)
    n, pdf = pages_of(r, tmp_path)
    txt = pdf_text(tmp_path, pdf)
    assert all(squash(i.raw) in txt for i in r.ingredients)


@pytest.mark.skipif(not HAVE_PDFTOTEXT, reason="pdftotext not installed")
def test_very_long_method_continues_on_extra_page_and_loses_nothing(s, tmp_path):
    r = mk(s, n_steps=30, step_len=200)
    n, pdf = pages_of(r, tmp_path)
    assert n > 2                                 # continuation page(s) rather than clipping
    txt = pdf_text(tmp_path, pdf)
    assert all(squash(i.text) in txt for i in r.instructions)


@pytest.mark.skipif(not HAVE_PDFTOTEXT, reason="pdftotext not installed")
def test_real_collection_cards_lose_nothing(s, tmp_path):
    from sous_chef.importer import import_directory
    coll = Path(__file__).resolve().parent.parent / "Recipe_Collection"
    if not coll.exists():
        pytest.skip("collection missing")
    import_directory(s, coll)
    for name in ("Butter Chicken", "wontons", "tortellini", "ziti", "Red Velvet"):
        r = service.get_recipe(s, service.search(s, name)[0].id)
        n, pdf = pages_of(r, tmp_path)
        txt = pdf_text(tmp_path, pdf)
        missing = [i for i in [x.raw for x in r.ingredients] + [x.text for x in r.instructions] if squash(i) not in txt]
        assert not missing, (name, missing)
        assert 2 <= n <= 3


def test_exactly_two_handwriting_lines_and_bigger_steps(s, tmp_path):
    r = mk(s)
    html = cards.card_html(r, tmp_path)
    assert html.count('class="ln"') == 2
    assert cards._pick(r, tmp_path, "back", cards.BACK_LEVELS)[0] >= 11   # short method -> large type
