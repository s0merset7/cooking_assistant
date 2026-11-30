"""Conversations, not one-off messages.

Every assertion here is a turn that only makes sense next to the turn before it — the kind of thing a voice loop produces
all day and the old single-prompt tests never covered. The model is a FakeBackend with an EMPTY script throughout: if a
turn needs the model to answer, these tests fail. That is the point — on a kitchen speaker, anything that reaches a 3B
model on a CPU takes seconds, so the follow-ups people say most often have to be handled in plain code.
"""
from __future__ import annotations

import pytest

from sous_chef import service
from sous_chef.assistant.engine import Assistant
from sous_chef.assistant.llm import FakeBackend


@pytest.fixture
def kitchen(Session):
    with Session() as s:
        service.create_recipe(s, title="Classic Shrimp Scampi", servings="4", total_time_minutes=30, rating=3,
                              ingredients=["12 oz linguine", "1 lb shrimp", "4 cloves garlic", "1/2 cup white wine"],
                              instructions=["Boil the linguine.", "Sear the shrimp 2 minutes.", "Toss with the sauce."],
                              dish_types=["Pasta"])
        service.create_recipe(s, title="Mongolian Beef", servings="3", total_time_minutes=40, rating=4,
                              ingredients=["1 lb flank steak", "soy sauce", "brown sugar"],
                              instructions=["Slice the beef.", "Fry it.", "Add the sauce."])
        service.create_recipe(s, title="Beef Ho Chow Fun", servings="2", total_time_minutes=20, rating=4,
                              ingredients=["rice noodles", "1 lb beef", "scallions"],
                              instructions=["Soak the noodles.", "Stir fry."])
        service.create_recipe(s, title="Chicken Française", servings="4", total_time_minutes=60, rating=4,
                              ingredients=["chicken breast", "lemon", "butter"], instructions=["Dredge.", "Fry.", "Sauce."])
        service.create_recipe(s, title="Grandma’s Wontons", servings="8", total_time_minutes=90, rating=5,
                              ingredients=["pork", "wonton wrappers"], instructions=["Fill them.", "Boil them."])
        service.create_recipe(s, title="Steak and Potatoes", servings="2", total_time_minutes=20,
                              ingredients=["steak", "potatoes"], instructions=["Sear.", "Roast."])
        s.commit()
    return Session


@pytest.fixture
def bot(kitchen):
    """An assistant whose model refuses to answer, so only rule-handled turns can pass."""
    return Assistant(kitchen, FakeBackend([]))


def say(bot, sid, text):
    r = bot.handle(sid, text)
    return r, r.session_id


# ---------------------------------------------------------------- picking out of a list that was read aloud
def test_the_second_one_picks_from_what_was_just_listed(bot):
    r, sid = say(bot, None, "find me something with beef")
    assert r.kind == "search"
    listed = [x["title"] for x in r.recipes]
    assert len(listed) >= 2
    r, sid = say(bot, sid, "how about the second one")
    assert r.kind == "show" and r.text.startswith(listed[1])


def test_the_last_one_and_then_cooking_it(bot):
    r, sid = say(bot, None, "find me something with beef")
    last = r.recipes[-1]["title"]
    r, sid = say(bot, sid, "the last one")
    assert r.kind == "show" and r.text.startswith(last)
    r, sid = say(bot, sid, "okay let's cook that")
    assert r.kind == "cook_start" and r.mode == "cooking" and last in r.text


def test_the_one_with_a_distinguishing_word(bot):
    r, sid = say(bot, None, "find me something with beef")
    r, sid = say(bot, sid, "the one with the noodles")
    assert r.kind == "show" and "Ho Chow Fun" in r.text


def test_a_pick_is_not_read_into_an_ordinary_question(bot):
    _, sid = say(bot, None, "find me something with beef")
    r, _ = say(bot, sid, "what flavors complement pork")       # 'pork' is in a listed title; still not a pick
    assert r.kind != "show"


# ---------------------------------------------------------------- the topic carries across turns
def test_how_long_does_that_take_is_answered_from_the_database(bot):
    _, sid = say(bot, None, "show me the mongolian beef")
    r, _ = say(bot, sid, "how long does that take")
    assert r.kind == "show" and "40 minutes" in r.text
    assert len(r.text.splitlines()) == 1                        # one spoken line, not the whole recipe card


def test_attribute_questions_need_no_model(bot):
    _, sid = say(bot, None, "show me the mongolian beef")
    for said, want in [("how many servings", "3"), ("how many steps", "3 steps"), ("what's the rating", "4 out of 5")]:
        r, _ = say(bot, sid, said)
        assert want in r.text, (said, r.text)


def test_something_else_keeps_hunting_without_repeating_itself(bot):
    r, sid = say(bot, None, "find me something with beef")
    first = {x["title"] for x in r.recipes}
    r, sid = say(bot, sid, "what else")
    assert r.kind in ("search", "lookup", "clarify")
    assert not ({x["title"] for x in r.recipes} & first)        # never offers the same dish twice


def test_i_have_these_ingredients_is_a_search(bot):
    r, _ = say(bot, None, "I've got steak and potatoes what should I do")
    assert r.kind == "search" and "Steak and Potatoes" in r.text


# ---------------------------------------------------------------- hands-free cooking
def test_cooking_mode_survives_spoken_navigation(bot):
    r, sid = say(bot, None, "let's cook the shrimp scampi")
    assert r.kind == "cook_start" and r.mode == "cooking"
    for said, expect in [("next step please", "Step 2"), ("keep going", "Step 3"), ("wait go back", "Step 2"),
                         ("one more time", "Step 2"), ("what's next", "Step 3"), ("take me to step 1", "Step 1")]:
        r, _ = say(bot, sid, said)
        assert r.kind == "cook_step" and expect in r.text, (said, r.text)
        assert r.mode == "cooking"


def test_a_timer_is_set_from_speech_without_the_model(bot):
    _, sid = say(bot, None, "let's cook the shrimp scampi")
    r, _ = say(bot, sid, "set a timer for twenty five minutes")
    assert r.kind == "timer" and r.timers == [{"label": "25 minutes", "seconds": 1500}]


def test_a_conversion_mid_step_is_instant_and_keeps_the_place(bot):
    _, sid = say(bot, None, "let's cook the shrimp scampi")
    r, _ = say(bot, sid, "next")
    r, _ = say(bot, sid, "what's 2 cups in tablespoons")
    assert r.kind == "convert" and "32 tablespoons" in r.text and r.mode == "cooking"
    r, _ = say(bot, sid, "okay next")
    assert r.kind == "cook_step" and "Step 3" in r.text         # we did not lose our place


def test_leaving_cooking_mode_is_explicit(bot):
    _, sid = say(bot, None, "let's cook the shrimp scampi")
    r, _ = say(bot, sid, "we're done")
    assert r.kind == "cook_stop" and r.mode == "chat"


# ---------------------------------------------------------------- spoken input, spoken output
def test_a_transcript_with_filler_and_a_wake_word_still_works(bot):
    r, _ = say(bot, None, "hey sous chef um okay so show me the mongolian beef")
    assert r.kind == "show" and r.text.startswith("Mongolian Beef")


def test_an_accented_title_is_found_from_a_plain_transcript(bot):
    r, _ = say(bot, None, "show me the chicken francaise")
    assert r.kind == "show" and "Française" in r.text
    r, _ = say(bot, None, "show me grandmas wontons")
    assert r.kind == "show" and "Wontons" in r.text


def test_a_recipe_card_is_never_read_out_in_full(bot):
    r, _ = say(bot, None, "show me the shrimp scampi")
    assert len(r.text.splitlines()) > 5                         # the screen gets everything
    assert len(r.speech.splitlines()) == 1                      # the speaker gets one line
    assert "Classic Shrimp Scampi" in r.speech and "30 minutes" in r.speech
    assert "linguine" not in r.speech


def test_starting_to_cook_does_not_read_every_ingredient_aloud(bot):
    r, _ = say(bot, None, "cook the shrimp scampi")
    assert "12 oz linguine" in r.text and "12 oz linguine" not in r.speech     # the ingredient list is not read out
    assert "Boil the linguine" in r.speech                      # it goes straight to step 1
    assert "Say 'next'" not in r.speech


def test_a_long_list_is_cut_short_for_the_speaker(bot):
    r, _ = say(bot, None, "find me something with beef")
    if len(r.recipes) > 3:
        assert "more" in r.speech.lower()
    assert "★" not in r.speech
