"""Transcript clean-up, dialogue state, and the spoken form of a reply."""
from __future__ import annotations

import pytest

from sous_chef.assistant import dialog
from sous_chef.assistant.voice import normalize, speakable


@pytest.mark.parametrize("said, want", [
    ("hey sous chef what can i make with chicken", "what can i make with chicken"),
    ("Hey Sous-Chef, start cooking the carbonara", "start cooking the carbonara"),
    ("sue chef how long do i cook rice", "how long do i cook rice"),
    ("um what uh goes with lime", "what goes with lime"),
    ("okay so what's missing", "what's missing"),
    ("scale the chili to eight servings", "scale the chili to 8 servings"),
    ("double the recipe to serve eight", "double the recipe to serve 8"),
    ("set a timer for twenty minutes", "set a timer for 20 minutes"),
    ("set a timer for twenty five minutes", "set a timer for 25 minutes"),
    ("go to step three", "go to step 3"),
    ("add to cups of rice", "add 2 cups of rice"),
    ("what's the recipie for butter chicken", "what's the recipe for butter chicken"),
    ("i need tumeric", "i need turmeric"),
    ("make it five no wait make it four servings", "make it 4 servings"),
    ("scratch that, show me the shakshuka", "show me the shakshuka"),
    ("could you please show me the chili", "show me the chili"),
])
def test_normalize_cleans_up_a_transcript(said, want):
    assert normalize(said) == want


@pytest.mark.parametrize("said", [
    "convert 1 cup to oz",                      # 'to' is the conversion target, not a misheard 'two'
    "add it to the pan",
    "one pot teriyaki chicken bowl",            # a real recipe title: digits here would break the lookup
    "cook the one pot mongolian beef and noodles",
    "what do i do with the second one",
    "actually something quicker",               # 'actually' alone is a request, not a self-correction
])
def test_normalize_leaves_real_words_alone(said):
    assert normalize(said) == said


def test_normalize_never_returns_nothing():
    for said in ("um", "uh", "ok", "hey sous chef", "   "):
        assert normalize(said).strip() == said.strip() or normalize(said)


def test_speakable_trims_lists_and_strips_symbols():
    text = ("Here's what I found:\n• Butter Chicken — ★★★★★, 40 min\n• Chicken Curry — ★★★, 45 min\n"
            "• Khao Soy\n• Rice Pilaf\n• Shakshuka")
    out = speakable(text)
    assert "★" not in out and "•" not in out
    assert "5 stars" in out
    assert "Butter Chicken" in out and "Shakshuka" not in out      # only the first few are read aloud
    assert "2 more" in out


def test_speakable_drops_urls_so_a_speaker_does_not_read_them():
    out = speakable("From your chefs:\n• Steak Diane (Brian Lagerstrom) https://brianlagerstrom.com/recipes/steak-diane/")
    assert "http" not in out and "Steak Diane" in out


def test_speakable_leaves_a_short_answer_alone():
    assert speakable("Add a squeeze of lime.") == "Add a squeeze of lime."


# ---------------------------------------------------------------------------- dialogue state
def test_focus_survives_a_round_trip_and_ignores_junk():
    f = dialog.Focus()
    f.remember(kind="search", terms=["chicken", "rice"], filters={"max_minutes": 30, "min_rating": None},
               offered=[3, 1, 2])
    back = dialog.Focus.load(f.dump())
    assert back.terms == ["chicken", "rice"] and back.offered == [3, 1, 2]
    assert back.filters == {"max_minutes": 30}        # None filters are dropped, not carried as a filter
    assert back.last_kind == "search"
    for junk in (None, "", "not json", "[]", '{"terms": "not a list"}'):
        assert dialog.Focus.load(junk).terms == []


def test_focus_remembers_what_was_already_shown():
    f = dialog.Focus()
    f.remember(offered=[1, 2])
    f.remember(offered=[3, 4])
    assert f.offered == [3, 4] and f.shown == [1, 2, 3, 4]


@pytest.mark.parametrize("said, want", [
    ("the second one", 2), ("second", 2), ("number 3", 3), ("the first one", 1),
    ("3", 3), ("the last one", -1), ("the third recipe", 3),
])
def test_ordinal_picks_an_item(said, want):
    assert dialog.ordinal(said) == want


@pytest.mark.parametrize("said", [
    "what can i make with chicken and rice",        # '3' nowhere; a plain request
    "scale it to 8 servings",                       # a number, but not a pick
    "add 2 cups of rice",
    "something with chicken",
])
def test_ordinal_ignores_ordinary_sentences(said):
    assert dialog.ordinal(said) is None


def test_pick_resolves_against_what_was_offered():
    offered = [11, 22, 33]
    assert dialog.pick("the second one", offered) == 22
    assert dialog.pick("the last one", offered) == 33
    assert dialog.pick("the ninth one", offered) is None        # out of range: not a pick
    assert dialog.pick("the second one", []) is None
    assert dialog.pick("what goes with lime", offered) is None


@pytest.mark.parametrize("said", ["what about with pork", "how long does it take", "and without the cheese",
                                  "is that one spicy", "actually something quicker"])
def test_refers_back_spots_a_follow_up(said):
    assert dialog.refers_back(said)


@pytest.mark.parametrize("said", ["what can i make with chicken", "start cooking the carbonara",
                                  "how do i sear a steak"])
def test_refers_back_leaves_a_fresh_request_alone(said):
    assert not dialog.refers_back(said)
