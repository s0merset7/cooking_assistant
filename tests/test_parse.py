from sous_chef.ingredients import parse_ingredient
from sous_chef.parse_md import parse_markdown

SIMPLE = """# Baked Ziti

Best For: Dinner, Lunch
Dish Ethnicity: Italian
Dish Type: Pasta
Rating: ⭐⭐⭐⭐
Total Time (Prep+Cook): 45

Notes:
Use less salt

Servings: 6

Ingredients:

- [ ]  1lb of ziti pasta
- [ ]  Garlic

Directions:

1. Brown sausage
2. Bake at 350

Link: [https://example.com/ziti](https://example.com/ziti)
"""


def test_full_parse():
    r = parse_markdown(SIMPLE)
    assert r.title == "Baked Ziti"
    assert r.rating == 4 and r.made
    assert r.meal_types == ["Dinner", "Lunch"] and r.dish_types == ["Pasta"] and r.ethnicities == ["Italian"]
    assert r.servings == "6" and r.total_time_minutes == 45
    assert [i for i, _ in r.ingredients] == ["1lb of ziti pasta", "Garlic"]
    assert [i for i, _ in r.instructions] == ["Brown sausage", "Bake at 350"]
    assert r.source_url == "https://example.com/ziti"
    assert r.notes == "Use less salt"


def test_havent_made_and_unknown():
    r = parse_markdown("# X\n\nRating: Havent Made\nDish Ethnicity: Unknown\n\nIngredients:\n\n- [ ] a\n")
    assert r.rating is None and r.made is False and r.ethnicities == []


def test_groups_and_alt_headers():
    r = parse_markdown("# X\n\nIngredients:\n\n- [ ] 1 egg\n- [ ] For the Sauce:\n- [ ] 2 tbsp soy\nSAUCE:\n- [ ] x\n\nMethod:\n1. go\n")
    assert r.ingredients == [("1 egg", None), ("2 tbsp soy", "Sauce"), ("x", "Sauce")]
    assert r.instructions == [("go", None)]


def test_ingredients_after_notes_section():
    r = parse_markdown("# T\n\nIngredients:\n\nNotes:\n\n- salty!\n\nServings: 4\n\n- [ ] 2 tbsp oil\n- [ ] garlic\n")
    assert [i for i, _ in r.ingredients] == ["2 tbsp oil", "garlic"]
    assert r.servings == "4" and r.notes == "- salty!"


def test_empty_template_is_flagged():
    r = parse_markdown("# Recipe\n\nNotes:\n\nIngredients:\n\n- [ ]  \n\nLink:")
    assert not r.ingredients and not r.instructions and r.warnings


def test_multiline_step_joined():
    r = parse_markdown("# X\n\nDirections:\n\n1. Do a\ncontinued\n2. Do b\n")
    assert r.instructions == [("Do a continued", None), ("Do b", None)]


def test_ingredient_parsing():
    assert parse_ingredient("1 1/2 cups flour") == (1.5, "cup", "flour")
    assert parse_ingredient("½ tsp salt") == (0.5, "tsp", "salt")
    assert parse_ingredient("2 Tbsp Fresh Ginger, minced") == (2.0, "tbsp", "Fresh Ginger, minced")
    assert parse_ingredient("Garlic") == (None, None, "Garlic")
    assert parse_ingredient("1lb of ziti pasta (1 box)") == (1.0, "lb", "ziti pasta (1 box)")
    assert parse_ingredient("2tbsp flour") == (2.0, "tbsp", "flour")
    assert parse_ingredient("3-4 cloves garlic") == (3.0, "clove", "garlic")
    assert parse_ingredient("") == (None, None, "")


def test_example_files_in_readme_import_cleanly(s):
    """The files in examples/ are what the README documents: they must import exactly as described."""
    from pathlib import Path
    from sous_chef import service
    from sous_chef.importer import import_directory
    ex = Path(__file__).resolve().parent.parent / "examples"
    res = {Path(r.file).name: r for r in import_directory(s, ex)}
    assert {r.status for r in res.values()} == {"imported"}
    full = service.search(s, "fried rice")[0]
    assert (full.rating, full.servings, full.total_time_minutes) == (4, "4", 30)
    assert full.tag_values("meal_type") == ["Dinner", "Lunch"] and full.tag_values("ethnicity") == ["Asian"]
    assert len(full.ingredients) == 9 and {i.group for i in full.ingredients} == {None, "Sauce"}
    assert len(full.instructions) == 4 and full.source_url == "https://example.com/chicken-fried-rice"
    assert full.notes[0].text.startswith("Day-old rice")
    mini = service.search(s, "toast")[0]
    assert len(mini.ingredients) == 2 and len(mini.instructions) == 2 and mini.rating is None
    link = service.search(s, "found online")[0]
    assert link.source_url and not link.made and link.tag_values("dish_type") == ["Pasta"]
