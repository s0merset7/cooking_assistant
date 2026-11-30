"""Riffing (flavor pairing), chef lookups, and their chat integration. All offline: tiny fixture data, fake fetchers."""
import csv

import pytest

from sous_chef import service
from sous_chef.assistant import chefs as chefs_mod, riff
from sous_chef.assistant.chefs import ChefIndex, ChefSource, keywords, web_links
from sous_chef.assistant.engine import Assistant
from sous_chef.assistant.flavor import FlavorBase, canon, download_sources
from sous_chef.assistant.llm import FakeBackend, ToolCall

NAMES = ["lime", "lime_juice", "fresh_cilantro", "cilantro", "fish_sauce", "lemongrass", "thai_basil", "coconut_milk",
         "jalapeno", "garlic", "pork", "soy_sauce", "ginger", "tomato_sauce", "basil", "salt", "flour", "miso", "sesame_oil",
         "rice_vinegar", "mozzarella_cheese", "ziti_pasta", "balsamic_vinegar", "red_pepper_flake", "mushroom", "chicken",
         "ground_cumin", "plain_yogurt"]
EDGES = [("lime", "fresh_cilantro", .9), ("lime", "cilantro", .5), ("lime", "jalapeno", .8), ("lime", "fish_sauce", .7),
         ("lime", "salt", .99), ("lime", "flour", .98),                       # staples must never be suggested
         ("fish_sauce", "lemongrass", .9), ("fish_sauce", "thai_basil", .8), ("fish_sauce", "coconut_milk", .7),
         ("garlic", "soy_sauce", .6), ("garlic", "ginger", .5), ("garlic", "red_pepper_flake", .6),
         ("tomato_sauce", "basil", .9), ("tomato_sauce", "mozzarella_cheese", .8), ("tomato_sauce", "balsamic_vinegar", .5),
         ("tomato_sauce", "mushroom", .4), ("pork", "ginger", .6), ("pork", "miso", .5), ("miso", "sesame_oil", .8),
         ("lime_juice", "cilantro", .6), ("chicken", "ground_cumin", .5), ("ziti_pasta", "tomato_sauce", .7)]


@pytest.fixture
def fg(tmp_path):
    ids = {n: i for i, n in enumerate(NAMES)}
    with open(tmp_path / "nodes.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["node_id", "name", "id", "node_type", "is_hub"])
        for n, i in ids.items():
            w.writerow([i, n, "", "ingredient", "no_hub"])
        w.writerow([999, "some_compound", "", "compound", "no_hub"])
    with open(tmp_path / "edges.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["id_1", "id_2", "score", "edge_type"])
        for a, b, sc in EDGES:
            w.writerow([ids[a], ids[b], sc, "ingr-ingr"])
        w.writerow([ids["lime"], 999, 1, "ingr-fcomp"])                     # compound edges are ignored
    with open(tmp_path / "cate.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["ingredient", "category"]); w.writerow(["lime", "Fruit"])
    base = FlavorBase(tmp_path / "flavor.db")
    base.build(tmp_path / "nodes.csv", tmp_path / "edges.csv", tmp_path / "cate.csv")
    return base


# ---------------------------------------------------------------- flavor data layer
def test_canon_folds_preparation_words():
    assert canon("fresh_cilantro") == "cilantro" and canon("Ground Cumin") == "cumin" and canon("sweet potato") == "sweet potato"
    assert canon("ground") == "ground"                                        # never reduces a name to nothing


def test_build_merges_variants_and_ignores_compounds(fg):
    assert fg.ready()
    assert fg.affinity("lime", "cilantro") == .9                              # fresh_cilantro (.9) beats cilantro (.5)
    assert fg.affinity("cilantro", "lime") == .9                              # symmetric
    assert fg.known("cumin") and not fg.known("some compound")


def test_unbuilt_base_is_not_ready(tmp_path):
    fb = FlavorBase(tmp_path / "nope.db")
    assert not fb.ready() and fb.match_all("1 cup rice") == [] and fb.neighbors("lime") == []


def test_match_all_reads_recipe_lines(fg):
    assert fg.match_all("2 Tbsp Fresh Ginger, minced") == ["ginger"]
    assert fg.match_all("1 lb. Ground Pork (or sub chicken)") == ["pork"]           # parenthetical ignored
    assert fg.match_all("Salt+pepper and 2 cloves garlic") == ["salt", "garlic"]
    assert fg.match_all("3 limes") == ["lime"]                                      # plural
    assert fg.match_all("1 cup lime juice") == ["lime juice"]                       # longest phrase wins
    assert fg.match_all("2 cups xyzzy") == []


def test_rank_orders_by_affinity_and_keeps_unknowns(fg):
    ranked = fg.rank(["fish sauce", "garlic"], ["rice vinegar", "lemongrass", "thai basil", "mystery herb"])
    assert [r[0] for r in ranked][:2] == ["lemongrass", "thai basil"]
    assert ranked[0][2] == ["fish sauce"]
    assert [r[0] for r in ranked][-2:] == ["rice vinegar", "mystery herb"]           # zero-score entries keep their given order


def test_neighbors_skip_staples(fg):
    names = [n for n, _ in fg.neighbors("lime", 10)]
    assert names[0] == "cilantro" and "salt" not in names and "flour" not in names


def test_download_sources_uses_only_github_raw(tmp_path):
    asked = []
    out = download_sources(tmp_path / "d", fetch=lambda url: asked.append(url) or b"x,y\n")
    assert len(asked) == 3 and all(u.startswith("https://raw.githubusercontent.com/lamypark/FlavorGraph/") for u in asked)
    assert set(out) == {"nodes", "edges", "cate"} and all(p.exists() for p in out.values())


# ---------------------------------------------------------------- riff advice
LINES_ZITI = ["1 lb ziti pasta", "2 cans tomato sauce", "Mozzarella cheese for the top", "Garlic", "Salt+pepper"]


def test_detect_roles():
    r = riff.detect_roles(LINES_ZITI)
    assert {"salt", "aromatic", "fat", "acid"} <= r and "heat" not in r and "sweet" not in r
    assert riff.detect_roles(["1 lime", "cilantro"]) == {"acid", "herb"}


@pytest.mark.parametrize("text,expected", [
    ("this tastes a bit flat", "flat"), ("it's too salty", "salty"), ("this is really bland", "bland"),
    ("it's way too sweet", "sweet"), ("tastes bitter", "bitter"), ("that's too spicy", "spicy"), ("it is too rich", "heavy"),
    ("how do I know when oil is hot enough", None), ("the pan is hot", None), ("it was too hot", "spicy"), ("add more salt", None), ("too much salt added to my notes", None), ("a bit of salt", None), ("what can I make with chicken", None)])
def test_complaint_detection(text, expected):
    assert riff.complaint_from_text(text) == expected


def test_whats_missing_names_gaps_and_uses_the_dish(fg):
    out = riff.whats_missing(LINES_ZITI, fg, title="Baked Ziti")
    assert "no clear source of" in out and "heat" in out
    assert "red pepper flake" in out and "goes with garlic" in out                  # ranked by affinity with the dish
    assert "black pepper" not in out                                                # the dish already lists pepper
    names = [ln.split(":")[0].strip("• ").strip() for ln in out.splitlines() if ln.strip().startswith("•")]
    assert len(names) == len(set(names))                                            # no ingredient repeated across roles


def test_whats_missing_when_nothing_is(fg):
    full = ["lime juice", "salt", "soy sauce", "olive oil", "cilantro", "jalapeno", "honey", "garlic", "mushroom"]
    out = riff.whats_missing(full, fg)
    assert "already in the ingredients" in out and "usual suspects" in out and "•" in out       # still offers something to try


def test_complaint_puts_missing_roles_first_and_gives_a_rescue_tip(fg):
    out = riff.whats_missing(["1 lb pork", "2 tbsp soy sauce", "ginger"], fg, complaint="flat", title="Pork")
    assert out.startswith("Flat usually means") and out.index("Acid") < out.index("Salt")
    salty = riff.whats_missing(["soy sauce"], fg, complaint="salty")
    assert "dilute" in salty


def test_dessert_only_checks_dessert_roles(fg):
    out = riff.whats_missing(["2 cups flour", "1 cup sugar"], fg, dessert=True)
    assert "herb" not in out.lower().split("no clear source of")[1].split(".")[0]


def test_advice_works_without_flavor_data(tmp_path):
    empty = FlavorBase(tmp_path / "none.db")
    out = riff.whats_missing(["1 lb pork"], empty, complaint="flat")
    assert "lime juice" in out or "lemon juice" in out
    assert "build-flavor" in riff.pairs_with(empty, "lime")


def test_pairs_with_and_unknown(fg):
    assert riff.pairs_with(fg, "lime").startswith("Goes well with lime: cilantro")
    assert "don't know 'zzz'" in riff.pairs_with(fg, "zzz")


def test_toward_cuisine(fg):
    out = riff.toward_cuisine(["1 lb ziti pasta", "tomato sauce", "garlic"], fg, "Tex-Mex", "Baked Ziti")
    assert "Mexican" in out and "lime juice" in out
    assert "• garlic" not in out                                                    # already in the dish
    assert "I know:" in riff.toward_cuisine([], fg, "martian")
    thai = riff.toward_cuisine(["1 lb pork", "fish sauce"], fg, "thai", "Pork")
    assert "• fish sauce" not in thai and "• lemongrass" in thai                   # already in the dish: not re-suggested


# ---------------------------------------------------------------- chef sources
SITEMAP_INDEX = """<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://a.test/post-sitemap.xml</loc></sitemap><sitemap><loc>https://a.test/category-sitemap.xml</loc></sitemap></sitemapindex>"""
POSTS = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://a.test/smash-burgers</loc></url><url><loc>https://a.test/beef-birria-tacos</loc></url>
<url><loc>https://a.test/chili-crisp-noodles</loc></url><url><loc>https://a.test/about</loc></url><url><loc>https://a.test/</loc></url>
<url><loc>https://a.test/2024-05-01</loc></url><url><loc>https://a.test/hot-sauce</loc></url></urlset>"""
FLAT = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://b.test/library/korean-smash-burger</loc></url></urlset>"""


def make_fetch(pages, log=None):
    def fetch(url):
        if log is not None:
            log.append(url)
        if url in pages:
            return pages[url]
        raise OSError("404 " + url)
    return fetch


SOURCES = [ChefSource("a", "Chef A", "https://a.test/", "recipes", sitemap="https://a.test/sitemap.xml", search_url="https://a.test/?s={q}"),
           ChefSource("b", "Chef B", "https://b.test/", "easy", sitemap="https://b.test/sitemap.xml"),
           ChefSource("sub", "Chef Substack", "https://sub.substack.com/", "technique", search_url="https://sub.substack.com/archive?search={q}")]
PAGES = {"https://a.test/sitemap.xml": SITEMAP_INDEX, "https://a.test/post-sitemap.xml": POSTS,
         "https://a.test/robots.txt": "User-agent: *\nDisallow: /wp-admin/\n", "https://b.test/sitemap.xml": FLAT}


@pytest.fixture
def ix(tmp_path):
    log = []
    index = ChefIndex(tmp_path / "c.db", SOURCES, fetch=make_fetch(PAGES, log))
    index.log = log
    return index


def test_keywords_drop_filler_and_stem():
    assert keywords("How do I make the best smash burgers?") == ["smash", "burger"]
    assert keywords("a an to") == []


def test_refresh_indexes_sitemaps_without_touching_link_only_sites(ix):
    done = ix.refresh()
    assert done == {"a": 4, "b": 1}                                   # about / home / date-only pages are skipped, category sitemap ignored
    assert not any("substack" in u for u in ix.log)                  # forbidden sites are never fetched
    assert not any("category-sitemap" in u for u in ix.log)
    assert ix.refresh() == {} and not ix.stale()                      # fresh cache: nothing re-downloaded


def test_search_matches_titles_locally(ix):
    ix.refresh()
    before = len(ix.log)
    hits = ix.search("how do I make smash burgers")
    assert [(h.source, h.title) for h in hits] == [("Chef A", "Smash Burgers"), ("Chef B", "Korean Smash Burger")]
    assert hits[0].url == "https://a.test/smash-burgers"
    assert len(ix.log) == before                                      # searching never touches the network
    assert ix.search("birria tacos")[0].title == "Beef Birria Tacos"
    assert ix.search("fermenting hot sauce") == []                    # every keyword must match a short question
    assert ix.search("") == [] and ix.search("the best way") == []


def test_robots_disallow_skips_a_source(tmp_path):
    pages = dict(PAGES)
    pages["https://a.test/robots.txt"] = "User-agent: *\nDisallow: /\n"
    index = ChefIndex(tmp_path / "c.db", SOURCES, fetch=make_fetch(pages))
    assert index.refresh()["a"] == -1 and index.search("smash burgers")[0].source == "Chef B"


def test_offline_keeps_old_copy(tmp_path):
    index = ChefIndex(tmp_path / "c.db", SOURCES, fetch=make_fetch(PAGES))
    index.refresh()
    index.fetch = make_fetch({})                                      # network gone
    assert index.refresh(force=True) == {"a": -2, "b": -2}
    assert index.search("smash burgers")                             # old pages still searchable


def test_search_links_are_for_the_user_to_click(ix):
    links = ix.search_links("brine a chicken")
    by_name = {n: u for n, _, u in links}
    assert by_name["Chef A"] == "https://a.test/?s=brine+chicken"
    assert by_name["Chef Substack"] == "https://sub.substack.com/archive?search=brine+chicken"
    assert "Chef B" not in by_name and len(by_name) == 2              # no search page: nothing useful to link
    assert ix.log == []


def test_web_links_default_is_just_a_link_and_searxng_is_optional():
    hits, link = web_links("brine chicken")
    assert hits == [] and link == "https://duckduckgo.com/?q=brine+chicken"
    seen = []
    body = '{"results":[{"title":"Brining 101","url":"https://x.test/brine"},{"title":"no url"}]}'
    hits, link = web_links("brine chicken", fetch=lambda u: seen.append(u) or body, searxng="http://127.0.0.1:8888/")
    assert seen == ["http://127.0.0.1:8888/search?q=brine+chicken&format=json"]
    assert [(h.title, h.url) for h in hits] == [("Brining 101", "https://x.test/brine")]


def test_shipped_sources_file_respects_terms():
    by = {s.key: s for s in chefs_mod.load_sources()}
    assert len(by) >= 7
    for forbidden in ("fallow", "weissman", "tiedemann", "mpw", "byatt"):
        assert by[forbidden].sitemap is None                          # terms forbid automated access or no site exists
    assert by["lagerstrom"].sitemap and by["cookingguy"].sitemap


# ---------------------------------------------------------------- assistant integration
@pytest.fixture
def kitchen(Session, fg, ix):
    with Session() as s:
        service.create_recipe(s, title="Baked Ziti", servings="6", ingredients=LINES_ZITI,
                              instructions=["Boil pasta 10 minutes.", "Mix everything.", "Bake 25 minutes."])
        service.create_recipe(s, title="Lime Pork", ingredients=["1 lb pork", "3 limes", "fish sauce"], instructions=["Cook."])
        s.commit()
    ix.refresh()
    be = FakeBackend([])
    return Assistant(Session, be, flavor=fg, chefs=ix), be


def test_pairing_question_needs_no_model(kitchen):
    a, be = kitchen
    r = a.handle(None, "What goes well with lime?")
    assert "cilantro" in r.text and be.calls == []
    both = a.handle(r.session_id, "what would go well with lime and fish sauce?").text
    head = both.split(":")[0]
    assert "lime" in head and "fish sauce" in head and "lemongrass" in both and "salt" not in both.split(":")[1]
    assert "lemongrass" in a.handle(r.session_id, "what pairs with fish sauce?").text and be.calls == []


def test_missing_and_complaints_use_the_current_recipe(kitchen):
    a, be = kitchen
    r = a.handle(None, "I'm not sure what's missing from the ziti")
    assert "Baked Ziti" in r.text and "no clear source of" in r.text and be.calls == []
    r2 = a.handle(r.session_id, "it tastes a bit flat")                       # remembers the recipe
    assert r2.text.startswith("Flat usually means") and "Baked Ziti" in r2.text
    assert "dilute" in a.handle(None, "this is too salty").text                  # no recipe: generic rescue advice
    assert "Which recipe" in a.handle(None, "something's missing").text


def test_push_toward_a_cuisine(kitchen):
    a, be = kitchen
    r = a.handle(None, "make the lime pork more Thai")
    assert "Thai" in r.text and "• lemongrass" in r.text and "• fish sauce" not in r.text and be.calls == []
    assert "Which recipe" in a.handle(None, "make this more Mexican").text
    r = a.handle(None, "find me Mexican recipes")                               # a library search, not a riff
    assert "To push" not in r.text and be.calls                                 # it went to the model's router instead


def test_riffing_works_in_cook_mode_without_leaving_it(kitchen):
    a, be = kitchen
    r = a.handle(None, "cook the ziti")
    assert r.mode == "cooking"
    r2 = a.handle(r.session_id, "what's missing?")
    assert "Baked Ziti" in r2.text and r2.mode == "cooking"
    assert a.handle(r.session_id, "next").text.startswith("Step 2")             # position preserved


def test_lookup_asks_chefs_first_then_offers_web(kitchen):
    a, be = kitchen
    r = a.handle(None, "look up smash burgers")
    assert r.text.startswith("From your chefs:") and "https://a.test/smash-burgers" in r.text and be.calls == []
    assert [l["source"] for l in r.links][:2] == ["Chef A", "Chef B"] and r.links[-1]["source"] == "Web"
    r2 = a.handle(None, "look up brining a chicken")                            # nothing matches by title
    assert "None of your chefs' pages match" in r2.text and "Chef Substack" in r2.text and "duckduckgo.com" in r2.text


def test_explain_adds_chef_pages_only_when_useful(kitchen):
    a, be = kitchen
    be.script = [ToolCall("explain", {"question": "x"}), "Smash burgers are pressed thin on a hot griddle."]
    r = a.handle(None, "how are smash burgers made?")
    assert "pressed thin" in r.text and "From your chefs:" in r.text and r.links[0]["url"] == "https://a.test/smash-burgers"
    be.script = [ToolCall("explain", {"question": "x"}), "Deglazing means loosening browned bits with liquid."]
    r = a.handle(None, "what does deglazing mean?")
    assert r.links == [] and "From your chefs" not in r.text and "Web" not in r.text     # confident answer: no clutter
    be.script = [ToolCall("explain", {"question": "x"}), "I'm not sure about that."]
    r = a.handle(None, "what is the secret to restaurant-style dumplings?")
    assert "None of your chefs' pages match" in r.text                          # unsure: chefs then web


def test_empty_library_search_falls_back_to_chefs(kitchen):
    a, _ = kitchen
    a.backend.script = [ToolCall("search_recipes", {"query": "birria tacos"})]
    r = a.handle(None, "do I have any birria tacos recipe?")
    assert "in your library" in r.text and "https://a.test/beef-birria-tacos" in r.text


def test_assistant_without_chefs_or_flavor_still_works(Session, tmp_path):
    a = Assistant(Session, FakeBackend([ToolCall("explain", {"question": "x"}), "Whisk constantly."]))
    assert "build-flavor" in a.handle(None, "what goes with lime?").text
    assert a.handle(None, "how do I keep sauce from splitting?").text == "Whisk constantly."
    assert a.handle(None, "look up smash burgers").text == "Or search the web: https://duckduckgo.com/?q=smash+burgers"   # no chefs: just a link


def test_chat_endpoint_returns_links_and_riff(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from sous_chef.web.app import create_app
    fb = FlavorBase(tmp_path / "flavor.db")
    ids = {n: i for i, n in enumerate(NAMES)}
    with open(tmp_path / "n.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["node_id", "name", "id", "node_type", "is_hub"])
        [w.writerow([i, n, "", "ingredient", "no_hub"]) for n, i in ids.items()]
    with open(tmp_path / "e.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["id_1", "id_2", "score", "edge_type"])
        [w.writerow([ids[a], ids[b], s, "ingr-ingr"]) for a, b, s in EDGES]
    fb.build(tmp_path / "n.csv", tmp_path / "e.csv")
    index = ChefIndex(tmp_path / "c.db", SOURCES, fetch=make_fetch(PAGES)); index.refresh()
    app = create_app(f"sqlite:///{tmp_path/'w.db'}", tmp_path / "img", backend=FakeBackend([]), knowledge_db=tmp_path / "k.db",
                     flavor_db=tmp_path / "flavor.db", chefs=index)
    c = TestClient(app, follow_redirects=False)
    r = c.post("/chat/message", json={"text": "look up smash burgers"}).json()
    assert r["links"][0] == {"title": "Smash Burgers", "url": "https://a.test/smash-burgers", "source": "Chef A"}
    assert "cilantro" in c.post("/chat/message", json={"text": "what goes with lime?"}).json()["text"]
    assert "elinks" in c.get("/chat").text and "noopener" in c.get("/chat").text


# ---------------------------------------------------------------- phrase coverage (benchmarks/riff_phrases.json)
def _signature(text):
    import re
    if re.match(r"Goes well with|I don't know '|I don't have the flavor", text): return "pairs"
    if re.match(r"To push|Which recipe should I push|I don't have a '", text): return "cuisine"
    if text.startswith(("From your chefs", "None of your chefs", "Or search the web")): return "lookup"
    if re.match(r"(Looking at the ingredients|Every basic taste|Which recipe are you working on|Nothing obvious)", text): return "missing"
    if "Here's what I'd try" in text: return "complaint"
    return "none"


def test_riff_phrase_set_routes_without_the_model(kitchen):
    import json
    from pathlib import Path
    cases = json.loads((Path(__file__).resolve().parent.parent / "benchmarks" / "riff_phrases.json").read_text())["cases"]
    bad = []
    for c in cases:
        a, be = kitchen
        be.script = lambda m, t: ""                                   # the model says nothing: only rules can answer
        r = a.handle(None, "show the lime pork")
        got = _signature(a.handle(r.session_id, c["text"]).text)
        if not (got == c["kind"] or {got, c["kind"]} <= {"missing", "complaint"}):
            bad.append((c["kind"], got, c["text"]))
    assert not bad, bad
