#!/usr/bin/env python3
"""Command line entry point:  python sous_chef_cli.py {import-md,import-url,list,show,card,serve}"""
import argparse
import sys
from pathlib import Path

from sous_chef import cards, service
from sous_chef.importer import import_directory
from sous_chef.models import make_session_factory
from sous_chef.scraper import ScrapeError, import_url


def chat_repl(Session, model=None) -> int:
    """Terminal chat using the same engine as the web UI."""
    from sous_chef.assistant.engine import Assistant
    from sous_chef.assistant.knowledge import KnowledgeBase
    from sous_chef.assistant.llm import OllamaBackend
    from sous_chef.assistant.chefs import ChefIndex
    from sous_chef.assistant.flavor import FlavorBase
    import os
    bot = Assistant(Session, OllamaBackend(model), KnowledgeBase("knowledge.db"), flavor=FlavorBase("flavor.db"),
                    chefs=ChefIndex("chefs_cache.db"), searxng=os.environ.get("SOUS_CHEF_SEARXNG_URL"))
    print(f"Sous-Chef chat ({bot.backend.name}). Type 'quit' to leave.")
    sid = None
    while True:
        try:
            text = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if text.lower() in ("quit", "exit", "q"):
            return 0
        r = bot.handle(sid, text)
        sid = r.session_id
        print(f"\nchef> {r.text}")
        for r_ in r.recipes:
            print(f"      [{r_['id']}] {r_['title']}")
        if r.pending:
            for sign, line in r.pending["diff"]:
                print(f"      {sign} {line}")
            print("      (type 'yes' to apply or 'no' to cancel)")
        for t in r.timers:
            print(f"      ⏱ {t['label']} ({t['seconds']}s)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sous-chef")
    ap.add_argument("--db", default="sqlite:///recipes.db")
    ap.add_argument("--images", default="images", help="folder where recipe pictures are stored")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("import-md"); p.add_argument("dir"); p.add_argument("--report", default="import_report.csv")
    p = sub.add_parser("enrich"); p.add_argument("--report", default="enrich_report.csv")
    sub.add_parser("fetch-images")
    p = sub.add_parser("import-url"); p.add_argument("url")
    p = sub.add_parser("list"); p.add_argument("query", nargs="?", default="")
    p = sub.add_parser("show"); p.add_argument("id", type=int)
    p = sub.add_parser("card"); p.add_argument("id", type=int); p.add_argument("-o", "--out")
    p = sub.add_parser("chat"); p.add_argument("--model", help="Ollama model (default llama3.2:3b)")
    p = sub.add_parser("index-knowledge"); p.add_argument("dir", help="folder of .md/.txt research documents")
    sub.add_parser("build-flavor", help="download the public FlavorGraph data once and build flavor.db")
    p = sub.add_parser("refresh-chefs", help="update the cached page lists of your favorite chefs' sites"); p.add_argument("--force", action="store_true")
    p = sub.add_parser("serve"); p.add_argument("--port", type=int, default=8000); p.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args(argv)
    Session = make_session_factory(a.db)
    with Session() as s:
        if a.cmd == "import-md":
            res = import_directory(s, Path(a.dir), Path(a.report))
            for st in ("imported", "skipped", "failed"):
                print(f"{st}: {sum(r.status == st for r in res)}")
            for r in res:
                if r.status == "failed":
                    print(f"  FAILED {r.file}: {r.reason}")
            print(f"report written to {a.report}")
        elif a.cmd == "enrich":
            from sous_chef.importer import enrich_from_urls
            res = enrich_from_urls(s, report_csv=Path(a.report), images_dir=Path(a.images))
            print(f"enriched: {sum(r.status == 'enriched' for r in res)}  failed: {sum(r.status == 'failed' for r in res)}")
            for r in res:
                if r.status == "failed":
                    print(f"  {r.title}: {r.reason}")
        elif a.cmd == "fetch-images":
            from sous_chef import images
            res = images.fetch_missing(s, Path(a.images))
            print(f"saved: {sum(x[0] == 'saved' for x in res)}  failed: {sum(x[0] == 'failed' for x in res)}")
            for st, title, why in res:
                if st == "failed":
                    print(f"  {title}: {why}")
        elif a.cmd == "import-url":
            try:
                r = import_url(s, a.url, images_dir=Path(a.images))
            except ScrapeError as e:
                print(f"error: {e}", file=sys.stderr); return 1
            print(f"imported #{r.id}: {r.title}")
        elif a.cmd == "list":
            for r in service.search(s, a.query):
                print(f"{r.id:4d}  {'★' * (r.rating or 0):<5}  {r.title}")
        elif a.cmd == "show":
            r = service.get_recipe(s, a.id)
            if not r:
                print("not found", file=sys.stderr); return 1
            print(f"# {r.title}\n"); print("\n".join(f"- {i.raw}" for i in r.ingredients))
            print(); print("\n".join(f"{n+1}. {i.text}" for n, i in enumerate(r.instructions)))
        elif a.cmd == "card":
            r = service.get_recipe(s, a.id)
            if not r:
                print("not found", file=sys.stderr); return 1
            out = a.out or f"recipe-{r.id}.pdf"
            Path(out).write_bytes(cards.card_pdf(r, Path(a.images))); print(f"wrote {out}")
        elif a.cmd == "chat":
            return chat_repl(Session, a.model)
        elif a.cmd == "index-knowledge":
            from sous_chef.assistant.knowledge import KnowledgeBase
            n = KnowledgeBase("knowledge.db").index_directory(Path(a.dir))
            print(f"indexed {n} passages into knowledge.db")
        elif a.cmd == "build-flavor":
            from sous_chef.assistant.flavor import FlavorBase, download_sources
            files = download_sources(Path(".scratch") / "flavorgraph")
            n = FlavorBase("flavor.db").build(files["nodes"], files["edges"], files["cate"])
            print(f"built flavor.db with {n} ingredient pairs (source files kept in .scratch/flavorgraph)")
        elif a.cmd == "refresh-chefs":
            from sous_chef.assistant.chefs import ChefIndex
            for key, n in ChefIndex("chefs_cache.db").refresh(force=a.force).items():
                print(f"{key}: " + (f"{n} pages" if n >= 0 else "skipped (robots.txt disallows)" if n == -1 else "could not reach the site, kept the old copy"))
        elif a.cmd == "serve":
            import os, uvicorn
            os.environ["SOUS_CHEF_DB"] = a.db
            os.environ["SOUS_CHEF_IMAGES"] = a.images
            uvicorn.run("sous_chef.web.app:get_app", factory=True, host=a.host, port=a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
