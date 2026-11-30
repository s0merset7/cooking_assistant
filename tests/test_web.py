from sous_chef.web.app import items_to_lines, lines_to_items

FORM = dict(title="Chili", servings="4", time="40", rating="4", source="", meal_types=["Dinner"],
            dish_types=["Soup", "Stew"], ethnicities=["American"], ingredients="1 lb beef\nSauce:\n2 tbsp oil",
            instructions="Brown beef\nSimmer", notes="first try")


def make(client, **over):
    r = client.post("/new", data={**FORM, **over})
    assert r.status_code == 303, r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def test_empty_index(client):
    r = client.get("/")
    assert r.status_code == 200 and "0 recipes" in r.text


def test_create_view_search(client):
    rid = make(client)
    d = client.get(f"/recipe/{rid}")
    assert d.status_code == 200 and "Chili" in d.text and "2 tbsp oil" in d.text and "Sauce" in d.text
    assert "first try" in d.text and "★★★★☆" in d.text
    assert "Chili" in client.get("/?q=beef").text
    assert "Chili" in client.get("/?dish_type=Stew").text
    assert "Chili" not in client.get("/?min_rating=5").text
    assert "Chili" not in client.get("/?q=zzz").text


def test_validation_errors_keep_input(client):
    r = client.post("/new", data={**FORM, "title": " "})
    assert r.status_code == 400 and "title is required" in r.text
    r = client.post("/new", data={**FORM, "rating": "9"})
    assert r.status_code == 400 and "1-5" in r.text and "Chili" in r.text
    r = client.post("/new", data={**FORM, "time": "abc"})
    assert r.status_code == 400
    assert "0 recipes" in client.get("/").text


def test_html_is_escaped(client):
    rid = make(client, title="<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in client.get(f"/recipe/{rid}").text
    assert "<script>alert(1)</script>" not in client.get("/").text


def test_edit_roundtrip_preserves_groups(client):
    rid = make(client)
    page = client.get(f"/recipe/{rid}/edit").text
    assert "Sauce:" in page and "1 lb beef" in page
    r = client.post(f"/recipe/{rid}/edit", data={**FORM, "title": "Chili v2", "rating": ""})
    assert r.status_code == 303
    d = client.get(f"/recipe/{rid}").text
    assert "Chili v2" in d and "Sauce" in d


def test_duplicate_url_message(client):
    make(client, source="http://dup")
    r = client.post("/new", data={**FORM, "title": "Other", "source": "http://dup"})
    assert r.status_code == 400 and "already belongs" in r.text


def test_notes_delete_404(client):
    rid = make(client)
    assert client.post(f"/recipe/{rid}/note", data={"text": "more garlic"}).status_code == 303
    assert "more garlic" in client.get(f"/recipe/{rid}").text
    client.post(f"/recipe/{rid}/note", data={"text": "  "})  # ignored, no crash
    assert client.post(f"/recipe/{rid}/delete").status_code == 303
    assert client.get(f"/recipe/{rid}").status_code == 404
    assert client.post("/recipe/999/delete").status_code == 404
    assert client.get("/recipe/999/card.pdf").status_code == 404


def test_pdf_card(client):
    rid = make(client)
    r = client.get(f"/recipe/{rid}/card.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and len(r.content) > 1000


def test_import_page_error(client):
    r = client.post("/import", data={"url": "notaurl"})
    assert r.status_code == 400 and "http" in r.text


def test_line_helpers():
    items = lines_to_items("a\nG:\nb\n\nc")
    assert items == [("a", None), ("b", "G"), ("c", "G")]


def test_dropdown_has_presets_and_custom_values(client):
    page = client.get("/new").text
    for v in ("Breakfast", "Dessert", "Mexican", "Thai", "Pizza", "Casserole"):
        assert f'value="{v}"' in page          # presets present although no recipe uses them
    rid = make(client, dish_types=["Soup"], dish_types_new="Smoothie Bowl, Fondue", ethnicities_new="Peruvian")
    d = client.get(f"/recipe/{rid}").text
    assert "Smoothie Bowl" in d and "Fondue" in d and "Peruvian" in d
    assert 'value="Peruvian"' in client.get("/new").text   # newly added value is offered next time
    assert 'value="Fondue" checked' in client.get(f"/recipe/{rid}/edit").text


def test_source_url_or_text(client):
    a = make(client, source="https://example.com/x")
    b = make(client, title="B", source="Grandma's cookbook")
    da, db = client.get(f"/recipe/{a}").text, client.get(f"/recipe/{b}").text
    assert 'href="https://example.com/x"' in da
    assert "Grandma&#39;s cookbook" in db and "href=\"Grandma" not in db
    assert "Grandma&#39;s cookbook" in client.get(f"/recipe/{b}/edit").text
    # switching text -> URL clears the text
    client.post(f"/recipe/{b}/edit", data={**FORM, "title": "B", "source": "https://b.com/"})
    assert 'href="https://b.com/"' in client.get(f"/recipe/{b}").text
    assert "Grandma" not in client.get(f"/recipe/{b}").text


def _png():
    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (400, 300), (200, 80, 40)).save(buf, "PNG")
    return buf.getvalue()


def test_image_upload_serve_remove(client, tmp_path):
    r = client.post("/new", data=FORM, files={"image": ("pic.png", _png(), "image/png")})
    assert r.status_code == 303
    rid = int(r.headers["location"].rsplit("/", 1)[1])
    page = client.get(f"/recipe/{rid}").text
    assert f"/images/recipe-{rid}.jpg" in page
    img = client.get(f"/images/recipe-{rid}.jpg")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    assert f"/images/recipe-{rid}.jpg" in client.get("/").text            # thumbnail on list
    client.post(f"/recipe/{rid}/edit", data={**FORM, "remove_image": "on"})
    assert client.get(f"/images/recipe-{rid}.jpg").status_code == 404


def test_bad_image_rejected(client):
    r = client.post("/new", data=FORM, files={"image": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 400 and "not a valid image" in r.text
    assert "0 recipes" in client.get("/").text


def test_rating_is_dropdown_and_preselected(client):
    page = client.get("/new").text
    assert '<select name="rating">' in page and "Not rated" in page and page.count('<option value="') >= 5
    rid = make(client, rating="3")
    assert 'value="3" selected' in client.get(f"/recipe/{rid}/edit").text
    client.post(f"/recipe/{rid}/edit", data={**FORM, "rating": ""})   # "Not rated" clears it
    assert "Not rated" in client.get(f"/recipe/{rid}").text


def test_edit_note_in_web(client):
    rid = make(client)
    client.post(f"/recipe/{rid}/note", data={"text": "more garlic"})
    page = client.get(f"/recipe/{rid}").text
    import re
    nid = int(re.findall(rf"/recipe/{rid}/note/(\d+)/edit", page)[-1])   # newest note; "first try" is note 1
    assert "more garlic" in page
    assert client.post(f"/recipe/{rid}/note/{nid}/edit", data={"text": "<b>double</b> garlic"}).status_code == 303
    page = client.get(f"/recipe/{rid}").text
    assert "double" in page and "more garlic" not in page and "<b>double</b>" not in page   # escaped
    client.post(f"/recipe/{rid}/note/{nid}/edit", data={"text": "  "})                     # blank: unchanged
    assert "double" in client.get(f"/recipe/{rid}").text
    assert client.post(f"/recipe/{rid}/note/9999/edit", data={"text": "x"}).status_code == 404
    other = make(client, title="Other")
    assert client.post(f"/recipe/{other}/note/{nid}/edit", data={"text": "x"}).status_code == 404
    assert "double" in client.get(f"/recipe/{rid}").text


# ---------------------------------------------------------------- chat endpoints (scripted model)
def chat_client(tmp_path, script):
    from fastapi.testclient import TestClient
    from sous_chef.assistant.llm import FakeBackend
    from sous_chef.web.app import create_app
    app = create_app(f"sqlite:///{tmp_path/'c.db'}", tmp_path / "img", backend=FakeBackend(script),
                     knowledge_db=tmp_path / "k.db")
    return TestClient(app, follow_redirects=False)


def test_chat_endpoints_edit_confirm_undo(tmp_path):
    from sous_chef.assistant.llm import ToolCall
    c = chat_client(tmp_path, [ToolCall("edit_recipe", {"recipe": "chili", "action": "set_rating", "value": "2"})])
    rid = make(c)
    assert "Ask about this recipe" in c.get(f"/recipe/{rid}").text and "/chat" in c.get("/").text
    page = c.get(f"/chat?recipe={rid}&q=<script>x</script>").text
    assert "<script>x</script>" not in page.replace('"\\u003cscript\\u003ex\\u003c/script\\u003e"', "")   # q is JSON-escaped, not raw HTML
    r = c.post("/chat/message", json={"text": "rate chili 2", "recipe_id": rid}).json()
    assert r["pending"]["diff"] == [["-", "4 stars"], ["+", "2 stars"]] and r["session_id"]
    sid = r["session_id"]
    assert "4 stars" in c.get(f"/recipe/{rid}/edit").text or "★★★★☆" in c.get(f"/recipe/{rid}").text   # unchanged
    assert "Done" in c.post("/chat/confirm", json={"session_id": sid}).json()["text"]
    assert "★★☆☆☆" in c.get(f"/recipe/{rid}").text
    assert "Undone" in c.post("/chat/undo", json={"session_id": sid}).json()["text"]
    assert "★★★★☆" in c.get(f"/recipe/{rid}").text


def test_chat_endpoint_validation_and_errors(tmp_path):
    from sous_chef.assistant.llm import LLMError
    c = chat_client(tmp_path, [LLMError("Ollama isn't running.")])
    assert c.post("/chat/message", content=b"not json").status_code == 400
    assert c.post("/chat/message", json=[1, 2]).status_code == 400
    assert c.post("/chat/message", json={"text": 5}).status_code == 400
    assert c.post("/chat/message", json={"text": "x" * 2001}).status_code == 400
    assert c.post("/chat/confirm", json={}).status_code == 400
    r = c.post("/chat/message", json={"text": "find soup"})
    assert r.status_code == 200 and r.json()["error"] and "Ollama" in r.json()["text"]


def test_chat_cook_mode_over_http(tmp_path):
    c = chat_client(tmp_path, [])
    make(c)
    r = c.post("/chat/message", json={"text": "cook chili"}).json()
    assert r["mode"] == "cooking" and "Step 1 of 2" in r["text"]
    r2 = c.post("/chat/message", json={"session_id": r["session_id"], "text": "next"}).json()
    assert "Step 2 of 2" in r2["text"]
