"""First-stop lookup in the user's favorite chefs, before any general web search.

How it works, and why it is privacy-friendly and polite to the sites:
  * For sites that publish a sitemap and allow it in robots.txt, we download that sitemap occasionally (weekly) and keep the
    page URLs locally. Matching your question against page titles happens on YOUR machine, so the question never leaves it.
  * We never download or copy recipe text. A match is just a title and a link back to the chef's own page.
  * Sites whose terms forbid automated access (e.g. Substack, joshuaweissman.com) or that have no website are never fetched:
    we only hand you a search link to click yourself.
  * General web search is off unless you point us at a SearXNG instance (SOUS_CHEF_SEARXNG_URL); otherwise you get a link.
Sources are listed in chef_sources.json so you can add or remove chefs without touching code.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

UA = "sous-chef-personal/1.0 (personal recipe assistant)"
DEFAULT_SOURCES = Path(__file__).resolve().parents[2] / "chef_sources.json"
_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_STOP = set("""a an the and or of for to in on at with without from by is are was be do does did can could should would will how what
why when where which who whom this that these those it its i me my we you your our they them his her their recipe recipes make
making made cook cooking cooked best easy good great new way ways tell about chef chefs look find any some something someone
thing things use using used want need please just really very much more most like get got give show video videos""".split())
_SKIP_SLUGS = re.compile(r"^(about|contact|shop|store|privacy|terms|cart|checkout|login|account|search|tag|category|author|"
                         r"podcast|archive|subscribe|press|faq|cookbooks?|merch|newsletter|home|sitemap|accessibility|affiliate)", re.I)


@dataclass
class ChefSource:
    key: str
    name: str
    home: str
    blurb: str = ""
    sitemap: str | None = None          # only set when the site publishes one and allows it
    search_url: str | None = None       # a link for the USER to click ({q} is the url-encoded question)


@dataclass
class Hit:
    source: str
    title: str
    url: str


def load_sources(path: str | Path | None = None) -> list[ChefSource]:
    p = Path(path) if path else DEFAULT_SOURCES
    if not p.exists():
        return []
    return [ChefSource(**d) for d in json.loads(p.read_text(encoding="utf-8")).get("sources", [])]


def keywords(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) < 3 or w in _STOP:
            continue
        out.append(_stem(w))
    return list(dict.fromkeys(out))


def _stem(w: str) -> str:
    for suf, rep in (("ies", "y"), ("es", ""), ("s", ""), ("ing", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)] + rep
    return w


def _default_fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


class ChefIndex:
    def __init__(self, path: str | Path = "chefs_cache.db", sources: list[ChefSource] | None = None,
                 fetch=None, max_age_days: float = 7, respect_robots: bool = True):
        self.path = str(path)
        self.sources = sources if sources is not None else load_sources()
        self.fetch = fetch or _default_fetch
        self.max_age = max_age_days * 86400
        self.respect_robots = respect_robots
        with self._db() as c:
            c.execute("CREATE TABLE IF NOT EXISTS pages (source TEXT, url TEXT, title TEXT, words TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS meta (source TEXT PRIMARY KEY, fetched REAL)")

    def _db(self):
        return sqlite3.connect(self.path)

    # ------------------------------------------------------------------ building the local index
    def _allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urllib.parse.urlsplit(url)
        try:
            rp = urllib.robotparser.RobotFileParser()
            rp.parse(self.fetch(f"{parts.scheme}://{parts.netloc}/robots.txt").splitlines())
            return rp.can_fetch(UA, url)
        except Exception:
            return True               # no readable robots.txt means no restrictions were published

    @staticmethod
    def _title(url: str) -> tuple[str, str] | None:
        path = urllib.parse.urlsplit(url).path.strip("/")
        if not path:
            return None
        slug = path.split("/")[-1]
        if _SKIP_SLUGS.match(slug) or re.fullmatch(r"[\d\-]+", slug):
            return None
        words = [w for w in re.split(r"[-_]+", slug) if w and not w.isdigit()]
        if len(words) < 2 and len(slug) < 6:
            return None
        return " ".join(w.capitalize() for w in words), " ".join(_stem(w.lower()) for w in words)

    def _urls(self, sitemap_url: str, depth: int = 0) -> list[str]:
        root = ET.fromstring(self.fetch(sitemap_url))
        out = []
        for node in root.iter(f"{_NS}sitemap"):
            loc = (node.findtext(f"{_NS}loc") or "").strip()
            if depth < 1 and re.search(r"post|recipe|library|article|video", loc, re.I):
                out += self._urls(loc, depth + 1)
        for node in root.iter(f"{_NS}url"):
            loc = (node.findtext(f"{_NS}loc") or "").strip()
            if loc:
                out.append(loc)
        return out

    def refresh(self, force: bool = False) -> dict[str, int]:
        """Update each sitemap-based source whose cached copy is older than max_age. Returns {source key: pages}."""
        done = {}
        with self._db() as c:
            for src in self.sources:
                if not src.sitemap:
                    continue
                row = c.execute("SELECT fetched FROM meta WHERE source=?", (src.key,)).fetchone()
                if row and not force and time.time() - row[0] < self.max_age:
                    continue
                try:
                    if not self._allowed(src.sitemap):
                        done[src.key] = -1
                        continue
                    pages = []
                    for u in self._urls(src.sitemap):
                        t = self._title(u)
                        if t:
                            pages.append((src.key, u, t[0], t[1]))
                except Exception:
                    done[src.key] = -2           # offline or the site changed: keep any older copy
                    continue
                c.execute("DELETE FROM pages WHERE source=?", (src.key,))
                c.executemany("INSERT INTO pages VALUES (?,?,?,?)", pages)
                c.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (src.key, time.time()))
                done[src.key] = len(pages)
        return done

    def stale(self) -> bool:
        with self._db() as c:
            fetched = dict(c.execute("SELECT source, fetched FROM meta"))
        return any(s.sitemap and time.time() - fetched.get(s.key, 0) >= self.max_age for s in self.sources)

    # ------------------------------------------------------------------ lookups
    def search(self, question: str, k: int = 4) -> list[Hit]:
        q = keywords(question)
        if not q:
            return []
        need = len(q) if len(q) <= 3 else -(-len(q) * 7 // 10)      # short questions: every keyword must match
        names = {s.key: s.name for s in self.sources}
        scored = []
        with self._db() as c:
            for source, url, title, words in c.execute("SELECT source, url, title, words FROM pages"):
                w = set(words.split())
                got = sum(1 for t in q if t in w)
                if got >= need:
                    scored.append((got / len(q), got, -len(w), source, title, url))
        scored.sort(reverse=True)
        return [Hit(names.get(s, s), t, u) for *_, s, t, u in scored[:k]]

    def search_links(self, question: str) -> list[tuple[str, str, str]]:
        """Links for the USER to click: (chef, what they're good for, url). Nothing is fetched."""
        q = urllib.parse.quote_plus(" ".join(keywords(question)) or question)
        out = []
        for s in self.sources:
            if s.search_url:                                  # sources with no search page have nothing useful to link
                out.append((s.name, s.blurb, s.search_url.replace("{q}", q)))
        return out


def web_links(question: str, fetch=None, searxng: str | None = None, limit: int = 3) -> tuple[list[Hit], str]:
    """General web search, used only after the chefs. Returns (hits, note).

    With a SearXNG instance configured (your own, or a trusted one) we search it; otherwise we only build a link,
    so no question leaves your machine without you clicking.
    """
    q = urllib.parse.quote_plus(question)
    if not searxng:
        return [], f"https://duckduckgo.com/?q={q}"
    fetch = fetch or _default_fetch
    data = json.loads(fetch(f"{searxng.rstrip('/')}/search?q={q}&format=json"))
    hits = [Hit("Web", r.get("title", "")[:90], r.get("url", "")) for r in data.get("results", [])[:limit] if r.get("url")]
    return hits, f"{searxng.rstrip('/')}/search?q={q}"
