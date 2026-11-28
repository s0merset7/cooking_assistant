import pytest
from sqlalchemy.exc import IntegrityError

from sous_chef import service


def mk(s, title="Pasta", **kw):
    d = dict(title=title, ingredients=["1 cup rice", "salt"], instructions=["boil", "eat"],
             dish_types=["pasta"], meal_types=["dinner"], ethnicities=["italian"])
    d.update(kw)
    return service.create_recipe(s, **d)


def test_create_and_fetch(s):
    r = mk(s, rating=4)
    s.commit()
    g = service.get_recipe(s, r.id)
    assert g.made and g.rating == 4
    assert [i.position for i in g.ingredients] == [0, 1]
    assert g.ingredients[0].quantity == 1 and g.ingredients[0].unit == "cup"
    assert g.tag_values("dish_type") == ["Pasta"]  # normalised


@pytest.mark.parametrize("bad", [0, 6, -1, 2.5, "4", True])
def test_rating_validation(s, bad):
    with pytest.raises(ValueError):
        mk(s, rating=bad)


def test_title_required(s):
    with pytest.raises(ValueError):
        mk(s, title="  ")


def test_duplicate_url_rejected(s):
    mk(s, source_url="http://a")
    with pytest.raises(IntegrityError):
        mk(s, title="Other", source_url="http://a")


def test_update_replaces_children_and_tags(s):
    r = mk(s)
    service.update_recipe(s, r.id, ingredients=["a", "b", "c"], dish_types=["soup"], rating=5)
    s.commit()
    g = service.get_recipe(s, r.id)
    assert [i.raw for i in g.ingredients] == ["a", "b", "c"]
    assert g.tag_values("dish_type") == ["Soup"] and g.tag_values("meal_type") == ["Dinner"]
    assert g.rating == 5 and g.made


def test_update_missing_raises(s):
    with pytest.raises(KeyError):
        service.update_recipe(s, 999, title="x")


def test_delete_cascades(s):
    from sqlalchemy import select, func
    from sous_chef.models import Ingredient, Tag
    r = mk(s)
    service.add_note(s, r.id, "hi")
    s.commit()
    assert service.delete_recipe(s, r.id)
    s.commit()
    assert s.scalar(select(func.count()).select_from(Ingredient)) == 0
    assert s.scalar(select(func.count()).select_from(Tag)) == 0
    assert not service.delete_recipe(s, r.id)


def test_notes(s):
    r = mk(s)
    service.add_note(s, r.id, "less salt")
    with pytest.raises(ValueError):
        service.add_note(s, r.id, "  ")
    with pytest.raises(KeyError):
        service.add_note(s, 999, "x")
    s.commit()
    assert [n.text for n in service.get_recipe(s, r.id).notes] == ["less salt"]


def test_search_and_filters(s):
    mk(s, "Spaghetti", ingredients=["1 lb spaghetti", "tomato"], rating=5)
    mk(s, "Fried Rice", ingredients=["2 cups rice", "egg"], dish_types=["rice"], ethnicities=["asian"], rating=2)
    mk(s, "Cake", ingredients=["flour"], dish_types=["cake"], meal_types=["dessert"])
    s.commit()
    titles = lambda **k: [r.title for r in service.search(s, **k)]
    assert titles() == ["Cake", "Fried Rice", "Spaghetti"]
    assert titles(q="tomato") == ["Spaghetti"]            # ingredient search
    assert titles(q="asian") == ["Fried Rice"]            # tag search
    assert titles(q="rice egg") == ["Fried Rice"]         # all terms must match
    assert titles(dish_type="CAKE") == ["Cake"]
    assert titles(meal_type="dessert") == ["Cake"]
    assert titles(min_rating=3) == ["Spaghetti"]
    assert titles(made=False) == ["Cake"]
    assert titles(q="nothing here") == []
    assert titles(q="%") == []                              # LIKE wildcards are escaped
    assert titles(q="_") == []


def test_update_same_tags_twice_is_safe(s):
    r = mk(s)
    s.commit()
    for _ in range(2):
        service.update_recipe(s, r.id, dish_types=["pasta"], meal_types=["dinner", "lunch"])
        s.commit()
    assert service.get_recipe(s, r.id).tag_values("meal_type") == ["Dinner", "Lunch"]


def test_markdown_noise_cleaned(s):
    r = mk(s, ingredients=["**1\xa0pound\xa0[chicken](https://goto.target.com/x?a=(1))**", "[**Kosher salt](https://x.com/y)"],
           instructions=["Mix **well**; see [note](http://a.b/c_d)."])
    s.commit()
    g = service.get_recipe(s, r.id)
    assert [i.raw for i in g.ingredients] == ["1 pound chicken", "Kosher salt"]
    assert g.ingredients[0].quantity == 1 and g.ingredients[0].unit == "lb"
    assert g.instructions[0].text == "Mix well; see note."


def test_update_note(s):
    r, other = mk(s), mk(s, title="Other")
    n = service.add_note(s, r.id, "less salt")
    s.commit()
    created = n.created_at
    service.update_note(s, r.id, n.id, "  much less salt ")
    s.commit()
    got = service.get_recipe(s, r.id).notes[0]
    assert got.text == "much less salt" and got.created_at == created   # date preserved
    with pytest.raises(ValueError):
        service.update_note(s, r.id, n.id, " ")
    with pytest.raises(KeyError):
        service.update_note(s, other.id, n.id, "x")     # note belongs to a different recipe
    with pytest.raises(KeyError):
        service.update_note(s, r.id, 9999, "x")
