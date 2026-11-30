from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from fastapi.templating import Jinja2Templates

from .. import cards, images, service
from ..presets import PRESETS
from ..assistant.engine import Assistant
from ..assistant.chefs import ChefIndex
from ..assistant.flavor import FlavorBase
from ..assistant.knowledge import KnowledgeBase
from ..assistant.llm import make_backend
from ..models import make_session_factory
from ..scraper import ScrapeError, import_url

HERE = Path(__file__).parent


def lines_to_items(text: str) -> list[tuple[str, str | None]]:
    """One item per line; a line ending in ':' starts a named group (e.g. 'Sauce:')."""
    items, group = [], None
    for line in text.replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.endswith(":") and len(line) < 60:
            group = line[:-1].strip() or None
        else:
            items.append((line, group))
    return items


def items_to_lines(items, attr: str) -> str:
    out, last = [], None
    for it in items:
        if it.group != last and it.group:
            out.append(f"{it.group}:")
        last = it.group
        out.append(getattr(it, attr))
    return "\n".join(out)


def csv_list(v: str) -> list[str]:
    return [p.strip() for p in v.split(",") if p.strip()]


def _opt_int(v: str) -> int | None:
    v = (v or "").strip()
    if not v:
        return None
    if not v.isdigit():
        raise ValueError(f"'{v}' is not a whole number")
    return int(v)


TAG_FIELDS = (("meal_types", "meal_type"), ("dish_types", "dish_type"), ("ethnicities", "ethnicity"))


def read_form(form) -> dict:
    """Normalise submitted form data. Tag fields = ticked dropdown boxes + comma-separated 'add new' box."""
    d = {k: (form.get(k) or "") for k in ("title", "servings", "time", "rating", "source", "ingredients",
                                           "instructions", "notes")}
    for key, _ in TAG_FIELDS:
        d[key] = [v for v in form.getlist(key)] + csv_list(form.get(key + "_new") or "")
        d[key] = [v.strip() for v in d[key] if v.strip()]
    return d


def recipe_fields(d: dict) -> dict:
    url, text = service.split_source(d["source"])
    return dict(title=d["title"], servings=d["servings"].strip() or None, total_time_minutes=_opt_int(d["time"]),
                rating=_opt_int(d["rating"]), source_url=url, source_text=text,
                meal_types=d["meal_types"], dish_types=d["dish_types"], ethnicities=d["ethnicities"],
                ingredients=lines_to_items(d["ingredients"]), instructions=lines_to_items(d["instructions"]))


def create_app(db_url: str | None = None, images_dir: str | Path | None = None, backend=None,
               knowledge_db: str | Path | None = None, flavor_db: str | Path | None = None,
               chefs: ChefIndex | None = None, refresh_chefs: bool = False) -> FastAPI:
    Session = make_session_factory(db_url or os.environ.get("SOUS_CHEF_DB", "sqlite:///recipes.db"))
    img_dir = Path(images_dir or os.environ.get("SOUS_CHEF_IMAGES", "images"))
    img_dir.mkdir(parents=True, exist_ok=True)
    app = FastAPI(title="Digital Sous-Chef")
    app.mount("/images", StaticFiles(directory=str(img_dir)), name="images")
    tpl = Jinja2Templates(directory=str(HERE / "templates"))
    tpl.env.globals["items_to_lines"] = items_to_lines

    def render(request, name, status_code=200, **ctx):
        return tpl.TemplateResponse(request, name, ctx, status_code=status_code)

    def edit_options(s, selected: dict[str, list[str]]):
        """Dropdown choices = presets + anything already used + anything currently selected."""
        used = service.tag_options(s)
        out = {}
        for key, kind in TAG_FIELDS:
            vals = {service._norm(v) for v in PRESETS[kind] + used[kind] + selected.get(key, [])}
            out[key] = sorted(vals, key=str.lower)
        return out

    def edit_ctx(s, r, form):
        if form is None and r is not None:
            url_or_text = r.source_url or r.source_text or ""
            form = dict(title=r.title, servings=r.servings or "", time=r.total_time_minutes or "",
                        rating=r.rating or "", source=url_or_text, notes="",
                        meal_types=r.tag_values("meal_type"), dish_types=r.tag_values("dish_type"),
                        ethnicities=r.tag_values("ethnicity"),
                        ingredients=items_to_lines(r.ingredients, "raw"),
                        instructions=items_to_lines(r.instructions, "text"))
        form = form or {}
        sel = {k: [service._norm(v) for v in form.get(k, [])] for k, _ in TAG_FIELDS}
        return dict(r=r, form=form, opts=edit_options(s, sel), sel=sel)

    kb_path = Path(knowledge_db or os.environ.get("SOUS_CHEF_KNOWLEDGE_DB", "knowledge.db"))
    sibling = kb_path.parent if knowledge_db else Path(".")          # tests pass a temp knowledge db: keep everything beside it
    flavor = FlavorBase(flavor_db or os.environ.get("SOUS_CHEF_FLAVOR_DB") or sibling / "flavor.db")
    if chefs is None:
        chefs = ChefIndex(sibling / "chefs_cache.db")
    if refresh_chefs and os.environ.get("SOUS_CHEF_CHEFS", "on") != "off":
        import threading                                                # weekly sitemap refresh, never blocks the page
        threading.Thread(target=lambda: chefs.refresh() if chefs.stale() else None, daemon=True).start()
    assistant = Assistant(Session, backend or make_backend(), KnowledgeBase(kb_path), flavor=flavor, chefs=chefs,
                          searxng=os.environ.get("SOUS_CHEF_SEARXNG_URL"))

    @app.get("/chat", response_class=HTMLResponse)
    def chat_page(request: Request, recipe: int | None = None, q: str = ""):
        return render(request, "chat.html", recipe_id=recipe, q=q[:500], model=assistant.backend.name)

    async def _chat_json(request: Request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(400, "Expected JSON")
        if not isinstance(data, dict):
            raise HTTPException(400, "Expected a JSON object")
        return data

    def _ids(data):
        sid, rid = data.get("session_id"), data.get("recipe_id")
        return (sid if isinstance(sid, int) else None), (rid if isinstance(rid, int) else None)

    @app.post("/chat/message")
    async def chat_message(request: Request):
        data = await _chat_json(request)
        text = data.get("text")
        if not isinstance(text, str) or len(text) > 2000:
            raise HTTPException(400, "text must be a string of at most 2000 characters")
        sid, rid = _ids(data)
        reply = await run_in_threadpool(assistant.handle, sid, text, rid)
        return reply.as_dict()

    for _name, _fn in (("confirm", assistant.confirm), ("cancel", assistant.cancel), ("undo", assistant.undo)):
        def _make(fn):
            async def endpoint(request: Request):
                sid, _ = _ids(await _chat_json(request))
                if sid is None:
                    raise HTTPException(400, "session_id required")
                return (await run_in_threadpool(fn, sid)).as_dict()
            return endpoint
        app.post(f"/chat/{_name}")(_make(_fn))

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, q: str = "", dish_type: str = "", meal_type: str = "", ethnicity: str = "",
              min_rating: str = "", made: str = ""):
        with Session() as s:
            recipes = service.search(
                s, q, dish_type=dish_type or None, meal_type=meal_type or None, ethnicity=ethnicity or None,
                min_rating=int(min_rating) if min_rating.isdigit() else None,
                made={"yes": True, "no": False}.get(made))
            return render(request, "index.html", recipes=recipes, opts=service.tag_options(s),
                          f=dict(q=q, dish_type=dish_type, meal_type=meal_type, ethnicity=ethnicity,
                                 min_rating=min_rating, made=made))

    @app.get("/new", response_class=HTMLResponse)
    def new_form(request: Request):
        with Session() as s:
            return render(request, "edit.html", error=None, **edit_ctx(s, None, None))

    async def _save_upload(s, rid, upload) -> None:
        if upload is not None and getattr(upload, "filename", ""):
            data = await upload.read()
            if data:
                service.update_recipe(s, rid, image_file=images.save_image(img_dir, rid, data))

    @app.post("/new")
    async def new_submit(request: Request):
        form = await request.form()
        d = read_form(form)
        with Session() as s:
            try:
                f = recipe_fields(d)
                r = service.create_recipe(s, notes=d["notes"], **f)
                await _save_upload(s, r.id, form.get("image"))
                s.commit()
            except Exception as e:
                s.rollback()
                return render(request, "edit.html", 400, error=_err(e), **edit_ctx(s, None, d))
            return RedirectResponse(f"/recipe/{r.id}", status_code=303)

    @app.get("/import", response_class=HTMLResponse)
    def import_form(request: Request):
        return render(request, "import.html", error=None, url="")

    @app.post("/import")
    def import_submit(request: Request, url: str = Form("")):
        with Session() as s:
            try:
                r = import_url(s, url.strip(), images_dir=img_dir)
            except (ScrapeError, ValueError) as e:
                s.rollback()
                return render(request, "import.html", 400, error=str(e), url=url)
            return RedirectResponse(f"/recipe/{r.id}", status_code=303)

    def _get(s, rid):
        r = service.get_recipe(s, rid)
        if r is None:
            raise HTTPException(404, "Recipe not found")
        return r

    @app.get("/recipe/{rid}", response_class=HTMLResponse)
    def detail(request: Request, rid: int):
        with Session() as s:
            return render(request, "detail.html", r=_get(s, rid))

    @app.get("/recipe/{rid}/edit", response_class=HTMLResponse)
    def edit_form(request: Request, rid: int):
        with Session() as s:
            return render(request, "edit.html", error=None, **edit_ctx(s, _get(s, rid), None))

    @app.post("/recipe/{rid}/edit")
    async def edit_submit(request: Request, rid: int):
        form = await request.form()
        d = read_form(form)
        with Session() as s:
            r = _get(s, rid)
            try:
                service.update_recipe(s, rid, **recipe_fields(d))
                if form.get("remove_image") and r.image_file:
                    (img_dir / r.image_file).unlink(missing_ok=True)
                    service.update_recipe(s, rid, image_file=None, image_url=None)
                await _save_upload(s, rid, form.get("image"))
                s.commit()
            except Exception as e:
                s.rollback()
                return render(request, "edit.html", 400, error=_err(e), **edit_ctx(s, r, d))
            return RedirectResponse(f"/recipe/{rid}", status_code=303)

    @app.post("/recipe/{rid}/note")
    def note(rid: int, text: str = Form("")):
        with Session() as s:
            _get(s, rid)
            try:
                service.add_note(s, rid, text)
                s.commit()
            except ValueError:
                s.rollback()
        return RedirectResponse(f"/recipe/{rid}", status_code=303)

    @app.post("/recipe/{rid}/note/{nid}/edit")
    def note_edit(rid: int, nid: int, text: str = Form("")):
        with Session() as s:
            _get(s, rid)
            try:
                service.update_note(s, rid, nid, text)
                s.commit()
            except KeyError:
                s.rollback()
                raise HTTPException(404, "Note not found")
            except ValueError:   # blank text: keep the old note unchanged
                s.rollback()
        return RedirectResponse(f"/recipe/{rid}", status_code=303)

    @app.post("/recipe/{rid}/delete")
    def delete(rid: int):
        with Session() as s:
            r = _get(s, rid)
            if r.image_file:
                (img_dir / r.image_file).unlink(missing_ok=True)
            service.delete_recipe(s, rid)
            s.commit()
        return RedirectResponse("/", status_code=303)

    @app.get("/recipe/{rid}/card.pdf")
    def card(rid: int):
        with Session() as s:
            r = _get(s, rid)
            pdf = cards.card_pdf(r, img_dir)
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="recipe-{rid}.pdf"'})

    return app


def _err(e: Exception) -> str:
    from sqlalchemy.exc import IntegrityError
    if isinstance(e, IntegrityError):
        if "source_url" in str(e):
            return "That source URL already belongs to another recipe."
        return "Could not save: database constraint violated."
    return str(e)


app = None


def get_app() -> FastAPI:
    global app
    if app is None:
        app = create_app(refresh_chefs=True)
    return app
