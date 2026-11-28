from pathlib import Path

import pytest
from sqlalchemy import func, select

from sous_chef import service
from sous_chef.importer import enrich_from_urls, import_directory
from sous_chef.models import Recipe
from sous_chef.scraper import ScrapeError, import_url, scrape

COLLECTION = Path(__file__).resolve().parent.parent / "Recipe_Collection"

HTML = """<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Recipe","name":"Test Soup","recipeYield":"4 servings",
 "totalTime":"PT30M","image":"http://x/y.jpg","recipeIngredient":["1 cup water","salt"],
 "recipeInstructions":[{"@type":"HowToStep","text":"Boil water."},{"@type":"HowToStep","text":"Add salt."}]}
</script></head><body></body></html>"""


def test_scrape_offline_html():
    d = scrape("https://example.com/soup", HTML)
    assert d["title"] == "Test Soup" and d["total_time_minutes"] == 30
    assert d["ingredients"] == ["1 cup water", "salt"] and d["instructions"] == ["Boil water.", "Add salt."]


def test_scrape_rejects_bad_input():
    with pytest.raises(ScrapeError):
        scrape("ftp://nope", HTML)
    with pytest.raises(ScrapeError):
        scrape("https://example.com", "<html><body>no recipe</body></html>")


def test_import_url_and_duplicate(s):
    r = import_url(s, "https://example.com/soup", HTML)
    assert r.title == "Test Soup" and len(r.instructions) == 2
    with pytest.raises(ScrapeError):
        import_url(s, "https://example.com/soup", HTML)


def test_import_dir_idempotent_and_isolates_failures(s, tmp_path):
    (tmp_path / "Good abcdef0123456789abcdef0123456789.md").write_text(
        "# Good\n\nRating: ⭐⭐⭐\n\nIngredients:\n\n- [ ] 1 egg\n\nDirections:\n\n1. cook\n")
    (tmp_path / "empty.md").write_text("# Recipe\n\nIngredients:\n\n- [ ]  \n\nLink:")
    (tmp_path / "dupe.md").write_text("# Good2\n\nIngredients:\n\n- [ ] 1 egg\n\nLink: https://a.com/x\n")
    (tmp_path / "dupe2.md").write_text("# Good3\n\nIngredients:\n\n- [ ] 1 egg\n\nLink: https://a.com/x\n")
    (tmp_path / "binary.md").write_bytes(b"\xff\xfe\x00bad")
    res = {r.file: r for r in import_directory(s, tmp_path, tmp_path / "rep.csv")}
    assert res["Good abcdef0123456789abcdef0123456789.md"].status == "imported"
    assert res["empty.md"].status == "failed"
    assert {res["dupe.md"].status, res["dupe2.md"].status} == {"imported", "skipped"}
    assert res["binary.md"].status == "failed"
    assert (tmp_path / "rep.csv").exists()
    n = s.scalar(select(func.count()).select_from(Recipe))
    res2 = import_directory(s, tmp_path)
    assert s.scalar(select(func.count()).select_from(Recipe)) == n  # no duplicates on re-run
    assert sum(r.status == "imported" for r in res2) == 0


def test_enrich_fills_gaps_only(s):
    a = service.create_recipe(s, title="Linked", ingredients=["my own ingredient"], instructions=[],
                              source_url="https://example.com/soup")
    s.commit()
    out = enrich_from_urls(s, fetch=lambda url: HTML)
    assert out[0].status == "enriched"
    g = service.get_recipe(s, a.id)
    assert [i.raw for i in g.ingredients] == ["my own ingredient"]  # user data kept
    assert [i.text for i in g.instructions] == ["Boil water.", "Add salt."]
    assert g.total_time_minutes == 30 and g.title == "Linked"


def test_enrich_survives_failures(s):
    service.create_recipe(s, title="L", ingredients=["x"], instructions=[], source_url="https://example.com/a")
    s.commit()
    def boom(url):
        raise RuntimeError("network down")
    out = enrich_from_urls(s, fetch=boom)
    assert out[0].status == "failed"


@pytest.mark.skipif(not COLLECTION.exists(), reason="real collection not present")
def test_real_collection(s):
    res = import_directory(s, COLLECTION)
    failed = [r for r in res if r.status == "failed"]
    assert len(res) == 79
    assert [Path(f.file).name.split()[0] for f in failed] == ["Recipe"]  # only the blank template
    total = s.scalar(select(func.count()).select_from(Recipe))
    assert total == 78
    assert not [r for r in service.search(s) if not r.title.strip()]
    # spot-check hand-written recipes
    ziti = service.search(s, "ziti")[0]
    assert ziti.rating == 4 and ziti.servings == "6" and len(ziti.instructions) == 9
    assert ziti.tag_values("ethnicity") == ["Italian"]
    wontons = service.search(s, "wontons")[0]
    assert wontons.total_time_minutes == 90 and len(wontons.instructions) == 7
    assert any(i.group == "Wonton Sauce" for i in wontons.ingredients)
    butter = service.search(s, "butter chicken")[0]
    assert {i.group for i in butter.ingredients} >= {"Sauce", "Rice", "Garnish"}
    tort = service.search(s, "tortellini")[0]
    assert len(tort.ingredients) == 11
    # unrated recipes
    assert all(r.rating is None for r in service.search(s, made=False))
    assert len(service.search(s, made=False)) == 20
