import pytest

from sous_chef.sources import source_label


@pytest.mark.parametrize("url,expected", [
    ("https://www.foodandwine.com/beef-negimaki-8687667", "Food and Wine"),
    ("https://anitalianinmykitchen.com/spaghetti-carbonara/#recipe", "An Italian in My Kitchen"),
    ("https://www.thegoodbite.co.uk/x", "The Good Bite"),
    ("https://www.instagram.com/reel/C5Wgy/?igsh=abc", "Instagram"),
    ("HTTP://WWW.EatingWell.com/recipe/1/", "EatingWell"),
    ("https://some-new-blog.com/p/1", "Some New Blog"),         # unknown domain: tidy fallback
    ("https://blog.example.org/x", "Example"),                   # subdomain ignored
])
def test_url_labels(url, expected):
    assert source_label(url) == expected


def test_text_and_empty():
    assert source_label(None, "Grandma's recipe box") == "Grandma's recipe box"
    assert source_label(None, "  ") is None and source_label(None, None) is None
    assert source_label("not a url at all") is None               # garbage in: no crash, no label


def test_url_beats_text():
    assert source_label("https://www.foodnetwork.com/r", "ignored") == "Food Network"


def test_label_on_card(s, tmp_path):
    from sous_chef import cards, service
    r = service.create_recipe(s, title="T", ingredients=["a"], instructions=["b"],
                              source_url="https://www.foodandwine.com/beef-negimaki-8687667")
    html = cards.card_html(r, tmp_path)
    assert "Source: Food and Wine" in html and "8687667" not in html
    r2 = service.create_recipe(s, title="T2", ingredients=["a"], instructions=["b"], source_text="Aunt May")
    assert "Source: Aunt May" in cards.card_html(r2, tmp_path)
