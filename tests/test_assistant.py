import json

import pytest
from sqlalchemy import select

from sous_chef import service
from sous_chef.assistant import cook, edits, scaling, substitutions, units
from sous_chef.assistant.engine import Assistant
from sous_chef.assistant.knowledge import KnowledgeBase
from sous_chef.assistant.llm import FakeBackend, LLMError, ToolCall
from sous_chef.assistant.resolver import resolve_recipe
from sous_chef.models import ChatSession, PendingAction, Recipe, RecipeRevision


@pytest.fixture
def lib(Session):
    with Session() as s:
        service.create_recipe(s, title="Spaghetti Carbonara", servings="4", total_time_minutes=25, rating=5,
                              ingredients=["1 lb spaghetti", "1 tsp kosher salt", "3 eggs", "3-4 cloves garlic", "Black pepper"],
                              instructions=["Boil water and cook pasta 10 minutes.", "Whisk eggs.", "Toss together."],
                              dish_types=["Pasta"], ethnicities=["Italian"])
        service.create_recipe(s, title="Spaghetti and Meatballs", servings="6", total_time_minutes=60,
                              ingredients=["1 lb spaghetti", "1 lb beef"], instructions=["Roll balls.", "Simmer 20-30 minutes."])
        service.create_recipe(s, title="Chicken Fried Rice", servings="4", total_time_minutes=20, rating=4,
                              ingredients=["2 cups cooked rice", "1 lb chicken", "1/2 cup peas"], instructions=["Cook chicken.", "Add rice."])
        service.create_recipe(s, title="Chocolate Cake", ingredients=["2 cups flour", "1 cup sugar"], instructions=[])
        s.commit()
    return Session


def mk(lib, script=None, kb=None):
    be = FakeBackend(script if script is not None else [])
    return Assistant(lib, be, kb), be


def recipe(lib, title):
    with lib() as s:
        return service.get_recipe(s, service.search(s, title)[0].id)


def ingredients(lib, title):
    return [i.raw for i in recipe(lib, title).ingredients]


# ---------------------------------------------------------------- edits: preview -> confirm -> undo
def test_edit_preview_then_confirm_then_undo(lib):
    a, be = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "adjust_amount", "ingredient": "salt", "amount": 1, "unit": "tsp"})])
    r = a.handle(None, "Add 1 tsp more salt to the carbonara recipe")
    assert r.pending and r.pending["diff"] == [["-", "1 tsp kosher salt"], ["+", "2 tsp kosher salt"]]
    assert "1 tsp kosher salt" in ingredients(lib, "carbonara")            # NOT applied yet
    r2 = a.handle(r.session_id, "yes")
    assert "Done" in r2.text and "2 tsp kosher salt" in ingredients(lib, "carbonara")
    r3 = a.handle(r.session_id, "undo")
    assert "Undone" in r3.text and "1 tsp kosher salt" in ingredients(lib, "carbonara")
    assert "nothing to undo" in a.handle(r.session_id, "undo").text.lower()


def test_cancel_changes_nothing(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_rating", "value": "2"})])
    r = a.handle(None, "rate carbonara 2 stars")
    assert "won't change" in a.handle(r.session_id, "no").text
    assert recipe(lib, "carbonara").rating == 5
    with lib() as s:
        assert s.scalar(select(PendingAction.status)) == "cancelled"
        assert not s.scalars(select(RecipeRevision)).all()


def test_new_proposal_supersedes_old_and_yes_without_pending_goes_to_model(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_rating", "value": "2"}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_rating", "value": "3"}),
                    "Sure!"])
    sid = a.handle(None, "rate it 2").session_id
    a.handle(sid, "actually rate it 3")
    a.handle(sid, "yes")
    assert recipe(lib, "carbonara").rating == 3
    a.handle(sid, "yes")                                      # nothing pending: not treated as a confirmation
    assert recipe(lib, "carbonara").rating == 3


def test_stale_pending_reapplied_against_current_recipe(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "remove_ingredient", "ingredient": "pepper"})])
    r = a.handle(None, "remove the pepper from carbonara")
    with lib() as s:                                           # someone removes it first
        rec = service.get_recipe(s, recipe(lib, "carbonara").id)
        service.update_recipe(s, rec.id, ingredients=[i.raw for i in rec.ingredients if "pepper" not in i.raw])
        s.commit()
    out = a.handle(r.session_id, "yes")
    assert out.error and "couldn't apply" in out.text


def test_edit_errors_are_questions_not_changes(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "adjust_amount", "ingredient": "butter", "amount": 1}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "replace_step", "step": 9, "text": "x"}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "adjust_amount", "ingredient": "pepper", "amount": 1}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "explode"})])
    for msg, needle in [("more butter", "can't find"), ("fix step 9", "no step 9"), ("more pepper", "no amount"), ("do thing", "not sure")]:
        r = a.handle(None, msg)
        assert r.pending is None and needle in r.text.lower(), (msg, r.text)


def test_all_edit_actions_round_trip(lib):
    cases = [
        ({"action": "set_ingredient", "ingredient": "eggs", "text": "4 egg yolks"}, lambda r: "4 egg yolks" in [i.raw for i in r.ingredients]),
        ({"action": "add_ingredient", "text": "1 tsp paprika"}, lambda r: r.ingredients[-1].raw == "1 tsp paprika"),
        ({"action": "remove_ingredient", "ingredient": "garlic"}, lambda r: not any("garlic" in i.raw for i in r.ingredients)),
        ({"action": "replace_step", "step": 2, "text": "Whisk yolks."}, lambda r: r.instructions[1].text == "Whisk yolks."),
        ({"action": "add_step", "text": "Serve."}, lambda r: r.instructions[-1].text == "Serve."),
        ({"action": "remove_step", "step": 1}, lambda r: len(r.instructions) == 2),
        ({"action": "set_rating", "value": 3}, lambda r: r.rating == 3),
        ({"action": "add_tag", "kind": "meal type", "value": "dinner"}, lambda r: "Dinner" in r.tag_values("meal_type")),
        ({"action": "remove_tag", "kind": "cuisine", "value": "italian"}, lambda r: r.tag_values("ethnicity") == []),
        ({"action": "set_servings", "value": "8"}, lambda r: r.servings == "8"),
        ({"action": "set_time", "value": 40}, lambda r: r.total_time_minutes == 40),
    ]
    for op, check in cases:
        a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", **op})])
        before = recipe(lib, "carbonara")
        snap = edits.snapshot(before)
        sid = a.handle(None, "change it").session_id
        a.handle(sid, "yes")
        assert check(recipe(lib, "carbonara")), op
        a.handle(sid, "undo")
        assert edits.snapshot(recipe(lib, "carbonara")) == snap, op


def test_adjust_amount_unit_conversion_and_subtract(lib):
    r = recipe(lib, "carbonara")
    assert edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "salt", "amount": "1/2", "unit": "tbsp"}).diff[1][1] == "2 1/2 tsp kosher salt"
    assert edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "eggs", "amount": 1, "direction": "subtract"}).diff[1][1] == "2 eggs"
    with pytest.raises(edits.EditError):
        edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "salt", "amount": 5, "direction": "subtract"})   # would hit zero
    with pytest.raises(edits.EditError, match="can't convert"):
        edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "salt", "amount": 1, "unit": "lb"})   # weight vs volume


def test_ambiguous_ingredient_asks(lib):
    with lib() as s:
        r = service.create_recipe(s, title="Two Oils", ingredients=["1 tbsp olive oil", "1 tbsp sesame oil"], instructions=["mix"])
        s.commit()
        r = service.get_recipe(s, r.id)
    with pytest.raises(edits.EditError, match="several"):
        edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "oil", "amount": 1})
    assert edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "olive oil", "amount": 1}).diff[1][1] == "2 tbsp olive oil"


def test_undo_walks_back_through_multiple_edits(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_rating", "value": 1}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_servings", "value": "9"})])
    sid = a.handle(None, "rate 1").session_id
    a.handle(sid, "yes")
    a.handle(sid, "servings 9")
    a.handle(sid, "yes")
    a.handle(sid, "undo")
    assert recipe(lib, "carbonara").servings == "4" and recipe(lib, "carbonara").rating == 1
    a.handle(sid, "undo")
    assert recipe(lib, "carbonara").rating == 5


# ---------------------------------------------------------------- rules that never call the model
def test_rules_do_not_call_model(lib):
    a, be = mk(lib)
    sid = a.handle(None, "note on carbonara: used less pepper, great").session_id
    assert "Saved a note" in a.handle(sid, "note: second note about the eggs").text
    assert [n.text for n in recipe(lib, "carbonara").notes] == ["used less pepper, great", "second note about the eggs"]
    assert "×2" in a.handle(sid, "double the carbonara recipe").text
    assert "6 servings" in a.handle(sid, "scale carbonara to 6 servings").text and "1 1/2 tsp kosher salt" in a.handle(sid, "scale carbonara to 6 servings").text
    assert "350 f = 176.67 c" in a.handle(sid, "convert 350 F to C").text.lower()
    assert "= 16 tbsp" in a.handle(sid, "how many tbsp in a cup").text
    assert "Spaghetti Carbonara" in a.handle(sid, "show me the carbonara recipe").text
    assert be.calls == []


def test_scale_edge_cases(lib):
    a, _ = mk(lib)
    assert "no serving count" in a.handle(None, "scale chocolate cake to 4 servings").text
    assert "Which one" in a.handle(None, "double the spaghetti").text
    assert "3-4 cloves garlic" not in a.handle(None, "halve the carbonara").text      # range halved: 1 1/2-2
    assert "1 1/2-2 cloves garlic" in a.handle(None, "halve the carbonara").text


def test_convert_incompatible(lib):
    a, _ = mk(lib)
    assert "can't convert" in a.handle(None, "convert 1 cup to oz").text


# ---------------------------------------------------------------- resolver
def test_resolver(lib):
    with lib() as s:
        assert resolve_recipe(s, "carbonara").recipe.title == "Spaghetti Carbonara"
        assert resolve_recipe(s, "spaghetti and meatballs").recipe.title == "Spaghetti and Meatballs"
        amb = resolve_recipe(s, "spaghetti")
        assert amb.recipe is None and {r.title for r in amb.candidates} == {"Spaghetti Carbonara", "Spaghetti and Meatballs"}
        assert "couldn't find" in resolve_recipe(s, "zzzz").error
        assert resolve_recipe(s, "it").error and resolve_recipe(s, "it", recipe_id_of(s, "Chicken Fried Rice")).recipe
        assert resolve_recipe(s, "spaghetti", recipe_id_of(s, "Spaghetti Carbonara")).recipe.title == "Spaghetti Carbonara"
        assert resolve_recipe(s, "carbonra").recipe.title == "Spaghetti Carbonara"          # typo


def recipe_count(lib, title):
    with lib() as s:
        return len(service.search(s, title))


def recipe_id_of(s, title):
    return s.scalar(select(Recipe.id).where(Recipe.title == title))


def test_ambiguous_name_asks_with_choices(lib):
    a, _ = mk(lib, [ToolCall("show_recipe", {"recipe": "spaghetti"})])
    r = a.handle(None, "tell me about the spaghetti")
    assert "Which one" in r.text and len(r.recipes) == 2


# ---------------------------------------------------------------- search / explain / substitute
def test_search_by_ingredients_time_and_relaxation(lib):
    a, _ = mk(lib, [ToolCall("search_recipes", {"ingredients": ["chicken", "rice"], "max_minutes": 30}),
                    ToolCall("search_recipes", {"ingredients": ["spaghetti", "mushrooms"]}),
                    ToolCall("search_recipes", {"ingredients": ["unicorn"]}),
                    ToolCall("search_recipes", {"query": "Italian"}),
                    ToolCall("search_recipes", {"ingredients": ["spaghetti"], "max_minutes": 30})])
    r = a.handle(None, "chicken and rice under 30 minutes")
    assert [x["title"] for x in r.recipes] == ["Chicken Fried Rice"]
    r = a.handle(None, "spaghetti with mushrooms")
    assert "No recipes mention mushrooms" in r.text and len(r.recipes) == 2          # says so instead of silently ignoring it
    assert "didn't find" in a.handle(None, "unicorn dishes").text
    assert [x["title"] for x in a.handle(None, "italian food").recipes] == ["Spaghetti Carbonara"]
    assert [x["title"] for x in a.handle(None, "quick spaghetti").recipes] == ["Spaghetti Carbonara"]


def test_explain_uses_second_plain_call_and_ignores_garbage_tool_args(lib):
    a, be = mk(lib, [ToolCall("answer", {"text": "What does it mean to deglaze?"}), "Deglazing means loosening browned bits with liquid."])
    r = a.handle(None, "what does it mean to deglaze a pan")
    assert r.text == "Deglazing means loosening browned bits with liquid."
    assert len(be.calls) == 2 and be.calls[1]["tools"] is None


def test_substitute_table_then_llm_fallback(lib):
    a, be = mk(lib, [ToolCall("substitute", {"ingredient": "unsalted butter"}), ToolCall("substitute", {"ingredient": "dragonfruit"}),
                     "Try pear."])
    assert "margarine" in a.handle(None, "sub for butter").text
    assert a.handle(None, "sub dragonfruit").text == "Try pear."
    assert len(be.calls) == 3


def test_knowledge_base_passages_reach_the_model(lib, tmp_path):
    docs = tmp_path / "docs"; docs.mkdir()
    (docs / "meat.md").write_text("Resting steak for ten minutes lets the juices redistribute.")
    kb = KnowledgeBase(tmp_path / "k.db"); kb.index_directory(docs)
    a, be = mk(lib, [ToolCall("explain", {"question": "x"}), "Rest it [meat.md]."], kb)
    a.handle(None, "why should I rest steak")
    assert "[meat.md] Resting steak" in be.calls[1]["messages"][0]["content"]


# ---------------------------------------------------------------- cook-with-me
def test_cook_mode_navigation_and_timers(lib):
    a, be = mk(lib)
    r = a.handle(None, "let's cook the carbonara")
    sid = r.session_id
    assert r.mode == "cooking" and "Step 1 of 3" in r.text and r.timers == [{"label": "10 minutes", "seconds": 600}]
    assert "Step 2 of 3" in a.handle(sid, "next").text
    assert "Step 1 of 3" in a.handle(sid, "back").text
    assert "Step 1 of 3" in a.handle(sid, "back").text                       # can't go below 1
    assert "Step 1 of 3" in a.handle(sid, "repeat").text
    assert "Step 3 of 3" in a.handle(sid, "step 3").text
    assert "last step" in a.handle(sid, "next").text
    assert "has 3 steps" in a.handle(sid, "step 9").text
    assert "1 lb spaghetti" in a.handle(sid, "ingredients").text
    assert a.handle(sid, "step 1").timers == [{"label": "10 minutes", "seconds": 600}]
    assert a.handle(sid, "timer").timers
    assert a.handle(sid, "stop").mode == "chat"
    assert be.calls == []                                                      # navigation is model-free


def test_cook_mode_explain_uses_model_with_step_text(lib):
    a, be = mk(lib, ["It means to whisk quickly."])
    sid = a.handle(None, "cook carbonara").session_id
    a.handle(sid, "next")
    assert a.handle(sid, "explain").text == "It means to whisk quickly."
    assert "Whisk eggs" in be.calls[0]["messages"][1]["content"]


def test_cook_recipe_without_steps(lib):
    a, _ = mk(lib)
    r = a.handle(None, "cook chocolate cake")
    assert r.mode == "chat" and "no steps" in r.text


def test_unrelated_message_in_cook_mode_still_routes(lib):
    a, be = mk(lib, [ToolCall("convert_units", {"value": 2, "from_unit": "cup", "to_unit": "tbsp"})])
    sid = a.handle(None, "cook carbonara").session_id
    r = a.handle(sid, "what's 2 cups in tablespoons")
    assert "32 tablespoons" in r.text and r.kind == "convert"
    assert be.calls == []                      # hands are busy: arithmetic must not wait on the model
    assert a.handle(sid, "next").mode == "cooking"


# ---------------------------------------------------------------- robustness
def test_model_errors_are_friendly_and_change_nothing(lib):
    a, _ = mk(lib, [LLMError("I can't reach the local model (Ollama isn't running).")])
    r = a.handle(None, "find me soup")
    assert r.error and "Ollama" in r.text
    assert a.handle(r.session_id, "next").text                                  # session still usable


def test_no_tool_chosen_becomes_a_plain_answer(lib):
    a, be = mk(lib, ["(routing chatter)", "(still chatter)", "I'm just a kitchen helper."])
    assert a.handle(None, "hello there").text == "I'm just a kitchen helper."
    assert len(be.calls) == 3 and be.calls[1]["tools"] and be.calls[2]["tools"] is None      # route, retry, plain answer


def test_retry_recovers_a_tool_call_after_prose(lib):
    a, be = mk(lib, ["I would advise against that.", ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_amount", "ingredient": "salt", "amount": 1, "unit": "tbsp"})])
    r = a.handle(None, "in the carbonara use 1 tbsp of salt instead")
    assert r.pending["diff"][1] == ["+", "1 tbsp kosher salt"] and len(be.calls) == 2
    assert "Respond ONLY by calling one tool" in be.calls[1]["messages"][-2]["content"]


def test_empty_message_and_unknown_session(lib):
    a, _ = mk(lib)
    assert "Say something" in a.handle(None, "   ").text
    r = a.handle(99999, "convert 1 cup to tbsp")                               # unknown id -> new session
    assert r.session_id != 99999 and "16" in r.text


def test_sessions_persist_messages_and_current_recipe(lib):
    a, _ = mk(lib)
    sid = a.handle(None, "show carbonara").session_id
    with lib() as s:
        chat = s.get(ChatSession, sid)
        assert chat.current_recipe_id and [m.role for m in chat.messages] == ["user", "assistant"]
    out = a.handle(sid, "note: this was great")                                  # no recipe named: uses the current one
    assert "Saved a note on Spaghetti Carbonara" in out.text


def test_recipe_id_sets_context(lib):
    a, _ = mk(lib)
    rid = recipe(lib, "Chicken Fried Rice").id
    r = a.handle(None, "note: used leftover rice", recipe_id=rid)
    assert "Chicken Fried Rice" in r.text


def test_deleted_recipe_mid_session(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_rating", "value": 1})])
    r = a.handle(None, "rate it 1")
    with lib() as s:
        service.delete_recipe(s, recipe(lib, "carbonara").id); s.commit()
    out = a.handle(r.session_id, "yes")                  # the pending change died with the recipe: nothing to apply
    assert out.text and not out.pending and recipe_count(lib, "carbonara") == 0


# ---------------------------------------------------------------- units / scaling / cook helpers
def test_units_helpers():
    assert units.format_quantity(0.75) == "3/4" and units.format_quantity(2.5) == "2 1/2" and units.format_quantity(1 / 3) == "1/3"
    assert units.scale_text("1 1/2 cups flour", 2) == "3 cups flour" and units.scale_text("Salt to taste", 3) == "Salt to taste"
    assert units.scale_text("½ tsp salt", 4) == "2 tsp salt"
    assert round(units.convert(212, "F", "C")) == 100 and round(units.convert(2, "lb", "oz")) == 32
    with pytest.raises(ValueError):
        units.convert(1, "cup", "g")


def test_cook_parse_command():
    assert cook.parse_command("Next!") == ("next", None) and cook.parse_command("step 4") == ("goto", 4)
    assert cook.parse_command("add salt") is None
    assert cook.parse_timers("Bake 25-30 min") == [{"label": "25-30 min", "seconds": 1500}]
    assert cook.parse_timers("no times here") == []


def test_substitution_lookup():
    assert substitutions.lookup("Unsalted Butter")[0] == "butter" and substitutions.lookup("eggs")[0] == "egg"
    assert substitutions.lookup("xyz") is None


def test_cook_rule_does_not_hijack_cooking_questions(lib):
    a, be = mk(lib, ["", "", "Bake at 400F for about 25 minutes.", "", "", "Bring water to a boil first.", "", "", "Sure."])
    for msg in ["cook rice in the oven", "how long should I cook chicken?", "cooking tips for pasta"]:
        r = a.handle(None, msg)
        assert r.mode == "chat" and "couldn't find a recipe" not in r.text, msg
    assert len(be.calls) == 9                                   # each went to the model (route, retry, answer); none started cook mode
    assert a.handle(None, "start cooking carbonara").mode == "cooking"
    assert a.handle(None, "cook with me").text                  # no recipe known: doesn't crash


# ---------------------------------------------------------------- fixes found by the real-model benchmark
def test_salvage_tool_call_from_text():
    from sous_chef.assistant.llm import salvage_tool_call
    from sous_chef.assistant.tools import TOOLS
    c = salvage_tool_call('{"name":"substitute",""parameters":{"ingredient":"buttermilk"}}', TOOLS)   # real model output (typo)
    assert (c.name, c.arguments) == ("substitute", {"ingredient": "buttermilk"})
    c = salvage_tool_call('Sure! {"name": "explain", "arguments": {"question": "why?"}} done', TOOLS)
    assert c.name == "explain"
    assert salvage_tool_call('{"name":"launch_missiles","parameters":{}}', TOOLS) is None     # only offered tools
    assert salvage_tool_call("just words", TOOLS) is None and salvage_tool_call("", TOOLS) is None
    assert salvage_tool_call('{"name":"explain"', TOOLS) is None                                 # broken JSON


def test_rating_servings_substitute_show_rules_skip_the_model(lib):
    a, be = mk(lib)
    r = a.handle(None, "give the fried rice 5 stars")
    assert r.pending and r.pending["summary"] == "Set rating to 5"
    assert a.handle(r.session_id, "no").text
    assert a.handle(None, "rate carbonara 3 stars").pending["diff"][1] == ["+", "3 stars"]
    assert a.handle(None, "set the carbonara to serve 6").pending["summary"] == "Set servings to 6"
    for msg, needle in [("I'm out of buttermilk, what can I use", "milk + 1 tbsp lemon"),
                        ("what can I use instead of heavy cream", "half-and-half"),
                        ("substitute for eggs", "flax"), ("what's a good replacement for butter?", "margarine")]:
        assert needle in a.handle(None, msg).text, msg
    assert "Ingredients:" in a.handle(None, "what's in the chicken fried rice recipe").text
    assert "1 lb spaghetti" in a.handle(None, "what are the ingredients for carbonara?").text
    assert be.calls == []


def test_search_time_limit_recovered_from_the_sentence(lib):
    a, _ = mk(lib, [ToolCall("search_recipes", {})])                 # the model left max_minutes blank
    r = a.handle(None, "any recipes under 30 minutes")
    assert {x["title"] for x in r.recipes} == {"Chicken Fried Rice", "Spaghetti Carbonara"}     # 60-minute meatballs excluded
    from sous_chef.assistant.engine import _minutes_from_text as mt
    assert mt("in 20 minutes") == 20 and mt("less than an hour") == 60 and mt("a 15-minute dinner") == 15 and mt("under 2 hours") == 120
    assert mt("dinner ideas") is None


def test_missing_ingredient_inferred_from_user_sentence(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_amount", "amount": 2}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "adjust_amount", "amount": "half", "unit": "tsp", "direction": "subtract"})])
    r = a.handle(None, "use only 2 eggs in the carbonara instead of 3")
    assert r.pending["diff"] == [["-", "3 eggs"], ["+", "2 eggs"]]
    r = a.handle(None, "reduce the salt in the carbonara by half a tsp")
    assert r.pending["diff"] == [["-", "1 tsp kosher salt"], ["+", "1/2 tsp kosher salt"]]


def test_set_amount_with_unit_change(lib):
    r = recipe(lib, "carbonara")
    assert edits.plan_edit(r, {"action": "set_amount", "ingredient": "salt", "amount": 1, "unit": "tbsp"}).diff[1][1] == "1 tbsp kosher salt"
    with pytest.raises(edits.EditError, match="no amount"):
        edits.plan_edit(r, {"action": "set_amount", "ingredient": "pepper", "amount": 1})
    assert edits.guess_ingredient(r, "make it just 4 eggs") == "3 eggs" and edits.guess_ingredient(r, "hello") is None


def test_user_words_decide_add_vs_set_and_dropped_ingredient_names(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "set_amount", "ingredient": "salt", "amount": 1, "unit": "tsp"}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "adjust_amount", "ingredient": "eggs", "amount": 2}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "add_ingredient", "text": "1 tsp"}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "adjust_amount", "ingredient": "eggs", "amount": 1})])
    assert a.handle(None, "add 1 tsp more salt to the carbonara").pending["diff"][1] == ["+", "2 tsp kosher salt"]   # model said 'set'
    assert a.handle(None, "use only 2 eggs in the carbonara").pending["diff"][1] == ["+", "2 eggs"]                    # model said 'adjust'
    assert a.handle(None, "add 1 tsp paprika to the carbonara").pending["diff"] == [["+", "1 tsp paprika"]]            # model dropped the name
    assert a.handle(None, "take out 1 egg from the carbonara").pending["diff"][1] == ["+", "2 eggs"]


def test_servings_in_sentence_beats_models_misplaced_number(lib):
    # real model output: it put 8 into `factor`. 4 servings -> 8 servings is x2, never x8.
    a, _ = mk(lib, [ToolCall("scale_recipe", {"recipe": "carbonara", "factor": 8}),
                    ToolCall("scale_recipe", {"recipe": "carbonara", "factor": 3}),
                    ToolCall("scale_recipe", {"recipe": "carbonara", "servings": 12})])
    out = a.handle(None, "what would the carbonara ingredients be for 8 people").text
    assert "2 lb spaghetti" in out and "6 eggs" in out and "8 lb" not in out
    assert "3 lb spaghetti" in a.handle(None, "make the carbonara 3 times bigger").text      # real factor words keep factor
    assert "3 lb spaghetti" in a.handle(None, "I need to feed 12, scale the carbonara").text


def test_filler_words_not_searched_as_ingredients(lib):
    a, _ = mk(lib, [ToolCall("search_recipes", {"query": "recipes that take under minutes"})])
    assert {x["title"] for x in a.handle(None, "any recipes that take under 30 minutes").recipes} == {"Chicken Fried Rice", "Spaghetti Carbonara"}


# ---------------------------------------------------------------- generalisations found on unseen prompts
def test_rating_phrasings_and_note_that_is_a_rating(lib):
    a, be = mk(lib, [ToolCall("add_note", {"recipe": "carbonara", "text": "4 stars"})])
    sid = None
    for msg in ["I'd rate the carbonara 4 stars", "i would give the carbonara 4 stars please", "the carbonara gets 4 stars", "rate it 4 out of 5"]:
        r = a.handle(sid, msg)
        sid = r.session_id                                    # "rate it" needs the recipe from the earlier messages
        assert r.pending and r.pending["diff"][1] == ["+", "4 stars"], msg
    assert a.handle(None, "carbonara: 4 stars").pending["diff"][1] == ["+", "4 stars"]      # model saved it as a note: redirected
    assert not recipe(lib, "carbonara").notes


def test_extra_x_adds_to_the_existing_ingredient(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "add_ingredient"}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "add_ingredient", "text": "egg"})])
    assert a.handle(None, "put an extra egg in the carbonara").pending["diff"] == [["-", "3 eggs"], ["+", "4 eggs"]]
    assert a.handle(None, "add another egg to the carbonara").pending["diff"] == [["-", "3 eggs"], ["+", "4 eggs"]]


def test_search_understands_sweet_and_rating_floor(lib):
    a, _ = mk(lib, [ToolCall("search_recipes", {"query": "sweet dinner"}), ToolCall("search_recipes", {"query": "more"})])
    with lib() as s:
        service.update_recipe(s, recipe(lib, "Chocolate Cake").id, meal_types=["Dessert"]); s.commit()
    assert [x["title"] for x in a.handle(None, "something sweet for after dinner").recipes] == ["Chocolate Cake"]
    assert {x["title"] for x in a.handle(None, "which recipes have I rated 4 stars or more").recipes} == {"Spaghetti Carbonara", "Chicken Fried Rice"}
    from sous_chef.assistant.engine import _rating_from_text as rt
    assert rt(None, "rated 4+") == 4 and rt(None, "5 stars and up") == 5 and rt(None, "recipes") is None and rt(3, "") == 3


def test_resolver_finds_title_inside_a_whole_sentence(lib):
    with lib() as s:
        assert resolve_recipe(s, "cut the chocolate cake in half").recipe.title == "Chocolate Cake"
        assert resolve_recipe(s, "make the spaghetti carbonara bigger please").recipe.title == "Spaghetti Carbonara"
        assert resolve_recipe(s, "spaghetti and meatballs for dinner").recipe.title == "Spaghetti and Meatballs"   # longest title wins


def test_scale_factor_from_words(lib):
    a, _ = mk(lib, [ToolCall("scale_recipe", {"recipe": "cut the carbonara in half"}), ToolCall("scale_recipe", {"recipe": "carbonara"})])
    assert "1/2 lb spaghetti" in a.handle(None, "cut the carbonara in half").text
    assert "Tell me how many servings" in a.handle(None, "scale the carbonara").text


# ---------------------------------------------------------------- defects found by re-running the benchmark
def test_removal_phrases_are_removals_not_substitutions(lib):
    a, be = mk(lib)
    r = a.handle(None, "take the garlic out of the carbonara")
    assert r.pending and r.pending["diff"] == [["-", "3-4 cloves garlic"]]
    assert a.handle(None, "remove step 2 from the carbonara").pending["diff"][0][1].startswith("Step 2")
    assert a.handle(None, "get rid of the pepper from the carbonara").pending["diff"] == [["-", "Black pepper"]]
    assert "substitutes" not in r.text.lower() and be.calls == []
    # real "out of" phrasings still mean a substitute request
    for msg in ["we're out of butter", "I'm out of buttermilk, what can I use", "out of eggs"]:
        assert "ubstitute" in a.handle(None, msg).text, msg


def test_extra_noun_uses_that_noun_not_the_whole_sentence(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "add_ingredient", "text": "extra egg"})])
    assert a.handle(None, "put an extra egg in the carbonara").pending["diff"] == [["-", "3 eggs"], ["+", "4 eggs"]]


def test_set_ingredient_never_erases_the_name(lib):
    r = recipe(lib, "carbonara")
    d = edits.plan_edit(r, {"action": "set_ingredient", "ingredient": "salt", "text": "1 tbsp"}).diff
    assert d == [("-", "1 tsp kosher salt"), ("+", "1 tbsp kosher salt")]
    assert edits.plan_edit(r, {"action": "set_ingredient", "ingredient": "eggs", "text": "4"}).diff[1][1] == "4 eggs"
    assert edits.plan_edit(r, {"action": "set_ingredient", "ingredient": "eggs", "text": "4 egg yolks"}).diff[1][1] == "4 egg yolks"
    assert edits._amount_only("1 tbsp") == ("1", "tbsp") and edits._amount_only("1 tbsp salt") is None and edits._amount_only("salt") is None


def test_remember_and_cut_in_half_rules(lib):
    a, be = mk(lib)
    r = a.handle(None, "remember for next time: the carbonara was too salty")
    assert "Saved a note on Spaghetti Carbonara" in r.text
    assert [n.text for n in recipe(lib, "carbonara").notes] == ["the carbonara was too salty"]
    assert "Saved a note on Spaghetti Carbonara" in a.handle(r.session_id, "write down that it needs less pepper").text      # uses current recipe
    assert "1/2 lb spaghetti" in a.handle(None, "cut the carbonara in half").text
    assert "1/2 lb spaghetti" in a.handle(None, "reduce the spaghetti carbonara recipe by half").text
    assert be.calls == []


def test_search_superlatives_and_unmatched_filler_words(lib):
    a, _ = mk(lib, [ToolCall("search_recipes", {"query": "longest"}), ToolCall("search_recipes", {"query": "quickest"}),
                    ToolCall("search_recipes", {"query": "weeknight meals"}), ToolCall("search_recipes", {"query": "zorp"}),
                    ToolCall("search_recipes", {"ingredients": ["spaghetti", "zorp"]})])
    assert [x["title"] for x in a.handle(None, "what's my longest recipe to make").recipes] == ["Spaghetti and Meatballs"]
    assert [x["title"] for x in a.handle(None, "my quickest recipes").recipes] == ["Chicken Fried Rice", "Spaghetti Carbonara", "Spaghetti and Meatballs"]
    assert {x["title"] for x in a.handle(None, "quick weeknight meals under 25 minutes").recipes} == {"Chicken Fried Rice", "Spaghetti Carbonara"}
    assert "didn't find" in a.handle(None, "zorp").text                                   # a nonsense word alone: honest "none"
    out = a.handle(None, "spaghetti zorp")
    assert out.recipes and "No recipes mention zorp" in out.text                          # dead word dropped, and the user is told


# ---------------------------------------------------------------- generalisations from a third unseen set
def test_amount_with_unit_or_minus_sign_from_the_model(lib):
    r = recipe(lib, "carbonara")
    for amt, expect in [("1/2 tsp", "1/2 tsp kosher salt"), ("-1/2 tsp", "1/2 tsp kosher salt"), ("half a tsp", "1/2 tsp kosher salt")]:
        d = edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "salt", "amount": amt, "direction": "subtract"}).diff
        assert d[1][1] == expect, amt
    assert edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "salt", "amount": -0.5, "unit": "tsp"}).diff[1][1] == "1/2 tsp kosher salt"
    assert edits.plan_edit(r, {"action": "adjust_amount", "ingredient": "salt", "amount": "1/2 tsp"}).diff[1][1] == "1 1/2 tsp kosher salt"
    assert edits.split_amount({"amount": "2"}) == {"amount": "2"}


def test_more_phrasings_are_rules(lib):
    a, be = mk(lib)
    assert a.handle(None, "I'd call the carbonara a 3 star recipe").pending["diff"][1] == ["+", "3 stars"]
    assert a.handle(None, "the carbonara serves 8").pending["summary"] == "Set servings to 8"
    assert "Saved a note on Spaghetti Carbonara" in a.handle(None, "note: the carbonara is better with guanciale").text    # recipe named inside
    assert "Ingredients:" in a.handle(None, "what do I need for the chicken fried rice").text
    for msg in ["I don't have any butter", "we don't have buttermilk"]:
        assert "ubstitute" in a.handle(None, msg).text, msg
    assert be.calls == []
    # "I don't have any chicken, what can I make" is a search, not a substitution: must reach the model
    b, bbe = mk(lib, [ToolCall("search_recipes", {"ingredients": ["rice"]})])
    assert b.handle(None, "I don't have any chicken, what can I make with rice").recipes and len(bbe.calls) == 1


def test_highest_rated_and_noop_scale(lib):
    a, _ = mk(lib, [ToolCall("search_recipes", {"query": "highest rated meals"}), ToolCall("scale_recipe", {"recipe": "carbonara", "factor": 1})])
    assert a.handle(None, "show my highest rated meals").recipes[0]["title"] == "Spaghetti Carbonara"
    assert "already what" in a.handle(None, "make the carbonara use 4 servings").text


def test_plural_agreement_after_scaling_and_edits():
    assert units.scale_text("2 cups flour", 0.5) == "1 cup flour" and units.scale_text("1 cup flour", 2) == "2 cups flour"
    assert units.scale_text("2 lemons", 0.5) == "1 lemon" and units.scale_text("1 can beans", 3) == "3 cans beans"
    assert units.scale_text("1 1/2 cup peas", 1) == "1 1/2 cups peas" and units.scale_text("1/2 cup peas", 1) == "1/2 cup peas"
    assert units.scale_text("2 tbsp oil", 2) == "4 tbsp oil" and units.scale_text("3 tomatoes", 1 / 3) == "1 tomato"
    assert units.scale_text("2 cups cooked rice", 3) == "6 cups cooked rice" and units.scale_text("1 lb beef", 2) == "2 lb beef"
    assert units.scale_text("Flour", 2) == "Flour" and units.scale_text("3-4 cloves garlic", 0.25) == "3/4-1 clove garlic"
    assert units.set_quantity_text("1 egg", 3) == "3 eggs" and units.set_quantity_text("1 tsp kosher salt", 2) == "2 tsp kosher salt"


def test_bogus_show_name_falls_back_to_search_and_scale_needs_scaling_words(lib):
    a, _ = mk(lib, [ToolCall("show_recipe", {"recipe": "search_recipes"}),
                    ToolCall("scale_recipe", {"recipe": "fried rice", "factor": 3}),
                    ToolCall("scale_recipe", {"recipe": "fried rice", "factor": 3})])
    assert a.handle(None, "show my highest rated meals").recipes[0]["title"] == "Spaghetti Carbonara"
    r = a.handle(None, "make the fried rice use 3 cups of rice")
    assert "scale all of" in r.text and "×3" not in r.text                            # asks instead of scaling x3
    assert "6 cups cooked rice" in a.handle(None, "make the fried rice three times bigger").text


def test_routing_sees_no_earlier_turns_so_old_filters_cannot_leak(lib):
    # Both of these reach the model: a plain "what can I make with chicken and rice" is now answered by a rule.
    a, be = mk(lib, [ToolCall("search_recipes", {"ingredients": ["chicken", "rice"]}), ToolCall("search_recipes", {"query": "Italian"})])
    sid = a.handle(None, "something comforting with chicken and rice for a cold night").session_id
    a.handle(sid, "Italian dinners")
    msgs = be.calls[1]["messages"]
    assert [m["role"] for m in msgs] == ["system", "user"] and msgs[-1]["content"] == "Italian dinners"
    assert "chicken" not in json.dumps(msgs).lower()                 # nothing from the first question


def test_yes_or_no_with_nothing_pending_is_answered_instantly(lib):
    a, be = mk(lib)
    for msg in ["yes", "no", "ok", "confirm"]:
        assert "nothing waiting" in a.handle(None, msg).text, msg
    sid0 = a.handle(None, "convert 1 cup to tbsp").session_id
    assert "nothing waiting" in a.confirm(sid0).text and "nothing waiting" in a.cancel(sid0).text   # the Apply/Cancel buttons too
    sid = a.handle(None, "cook carbonara").session_id
    assert a.handle(sid, "stop").mode == "chat"                       # cook-mode commands still win over yes/no handling
    assert be.calls == []


# ---------------------------------------------------------------- found in the live trial against the real library
def test_invented_action_names_are_mapped_or_inferred(lib):
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "increase", "ingredient": "salt", "amount": 1, "unit": "tsp"}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "add_more", "ingredient": "eggs", "amount": 1}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "banana", "ingredient": "eggs", "amount": 2}),
                    ToolCall("edit_recipe", {"recipe": "carbonara", "action": "banana"})])      # ("delete ..." is a rule, never reaches the model)
    assert a.handle(None, "add 1 tsp more salt to the carbonara").pending["diff"][1] == ["+", "2 tsp kosher salt"]
    assert a.handle(None, "add one more egg to the carbonara").pending["diff"][1] == ["+", "4 eggs"]
    assert a.handle(None, "use only 2 eggs in the carbonara").pending["diff"][1] == ["+", "2 eggs"]     # unknown action + amount -> amount change
    assert a.handle(None, "delete the pepper from the carbonara").pending["diff"] == [["-", "Black pepper"]]
    assert "not sure" in a.handle(None, "do something to the carbonara").text                            # nothing usable: asks


def test_plural_search_words_fall_back_to_singular_tags(lib):
    with lib() as s:
        service.update_recipe(s, recipe(lib, "Chicken Fried Rice").id, meal_types=["Dinner"]); s.commit()
    a, _ = mk(lib, [ToolCall("search_recipes", {"query": "dinners"})])
    r = a.handle(None, "show me dinners")
    assert [x["title"] for x in r.recipes] == ["Chicken Fried Rice"] and "No recipes mention" not in r.text


def test_more_phrase_adds_to_existing_ingredient_with_amount_and_unit(lib):
    # real model output: add_ingredient with the whole phrase as the new ingredient's text
    a, _ = mk(lib, [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "add_ingredient", "text": "1 tablespoon more olive oil"})] * 3
                    + [ToolCall("edit_recipe", {"recipe": "carbonara", "action": "add_ingredient", "text": "tofu"})])
    with lib() as s:
        rec = recipe(lib, "carbonara")
        service.update_recipe(s, rec.id, ingredients=[i.raw for i in rec.ingredients] + ["2 tablespoons olive oil"]); s.commit()
    assert a.handle(None, "add 1 tablespoon more olive oil to the carbonara").pending["diff"] == [["-", "2 tablespoons olive oil"], ["+", "3 tablespoons olive oil"]]
    assert a.handle(None, "add 1 tsp more salt to the carbonara").pending["diff"][1] == ["+", "2 tsp kosher salt"]
    assert a.handle(None, "add 2 more eggs to the carbonara").pending["diff"][1] == ["+", "5 eggs"]
    assert a.handle(None, "add tofu to the carbonara").pending["diff"] == [["+", "tofu"]]                       # genuinely new: still an addition
    from sous_chef.assistant.engine import _more_phrase
    assert _more_phrase(recipe(lib, "carbonara"), "add more unicorn dust") is None
