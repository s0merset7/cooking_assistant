#!/usr/bin/env python3
"""Command line entry point:  python sous_chef_cli.py {import-md,import-url,list,show,card,serve}"""
import argparse
import sys
from pathlib import Path

from sous_chef import cards, service
from sous_chef.importer import import_directory
from sous_chef.models import make_session_factory
from sous_chef.scraper import ScrapeError, import_url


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
        elif a.cmd == "serve":
            import os, uvicorn
            os.environ["SOUS_CHEF_DB"] = a.db
            os.environ["SOUS_CHEF_IMAGES"] = a.images
            uvicorn.run("sous_chef.web.app:get_app", factory=True, host=a.host, port=a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
