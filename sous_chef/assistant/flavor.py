"""Ingredient-affinity data (from FlavorGraph) in a small local SQLite file.

FlavorGraph (Park et al., Scientific Reports 2021, github.com/lamypark/FlavorGraph, code Apache-2.0) scores how often
ingredients are combined in recipes. We download its plain CSV files once (`sous_chef_cli.py build-flavor`), fold variants
("fresh cilantro" -> "cilantro"), and keep only the ingredient-ingredient scores. Nothing here is a model: lookups are
plain arithmetic, so answers are instant, repeatable and testable. The data is NOT committed to the repo.
"""
from __future__ import annotations

import csv
import re
import sqlite3
import urllib.request
from collections import defaultdict
from pathlib import Path

RAW = "https://raw.githubusercontent.com/lamypark/FlavorGraph/master/input/"
FILES = {
    "nodes": "nodes_191120.csv",
    "edges": "edges_191120.csv",
    "cate": "dict_ingr2cate%20-%20Top300%2BFDB400%2BHyperFoods104%3D616.csv",
}

# leading words that only describe preparation, not a different ingredient
_MODS = {"fresh", "ground", "dried", "dry", "chopped", "minced", "whole", "raw", "cooked", "large", "small", "sliced",
         "diced", "crushed", "grated", "toasted", "roasted", "powdered", "organic", "unsalted", "salted", "frozen",
         "canned", "ripe", "finely", "coarsely", "extra", "virgin", "boneless", "skinless", "lean", "shredded"}

# everyday staples that co-occur with everything in baking, so they make useless "pairing" suggestions
STAPLES = {"salt", "sugar", "flour", "water", "oil", "butter", "egg", "milk", "all purpose flour", "baking powder",
           "baking soda", "vegetable oil", "shortening", "pepper", "black pepper", "wheat flour", "egg yolk", "egg white",
           "hot water", "cold water", "ice", "cooking spray", "vanilla"}


def canon(name: str) -> str:
    """'fresh_cilantro' -> 'cilantro'; 'Ground Cumin' -> 'cumin'."""
    words = re.sub(r"[_\-]+", " ", name.lower()).split()
    while len(words) > 1 and words[0] in _MODS:
        words.pop(0)
    return " ".join(words)


def _singular(w: str) -> list[str]:
    out = [w]
    if w.endswith("ies") and len(w) > 4:
        out.append(w[:-3] + "y")
    if w.endswith("es") and len(w) > 3:
        out.append(w[:-2])
    if w.endswith("s") and len(w) > 3:
        out.append(w[:-1])
    return out


def download_sources(directory: str | Path, fetch=None) -> dict[str, Path]:
    """Download FlavorGraph's three CSV files into `directory`. Only talks to raw.githubusercontent.com."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)

    def default_fetch(url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "sous-chef-personal/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    fetch = fetch or default_fetch
    out = {}
    for key, fname in FILES.items():
        dest = directory / f"{key}.csv"
        dest.write_bytes(fetch(RAW + fname))
        out[key] = dest
    return out


class FlavorBase:
    def __init__(self, path: str | Path = "flavor.db"):
        self.path = str(path)
        self._pairs: dict[str, dict[str, float]] | None = None
        self._cate: dict[str, str] = {}

    # ------------------------------------------------------------------ build
    def build(self, nodes_csv, edges_csv, cate_csv=None) -> int:
        """(Re)build the database from FlavorGraph's CSVs. Returns the number of ingredient pairs stored."""
        names = {r["node_id"]: r["name"] for r in csv.DictReader(open(nodes_csv, encoding="utf-8"))
                 if r.get("node_type") == "ingredient"}
        pairs: dict[tuple[str, str], float] = {}
        for e in csv.DictReader(open(edges_csv, encoding="utf-8")):
            if e["edge_type"] != "ingr-ingr":
                continue
            a, b = names.get(e["id_1"]), names.get(e["id_2"])
            if not a or not b:
                continue
            a, b = canon(a), canon(b)
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            pairs[key] = max(pairs.get(key, 0.0), float(e["score"]))     # variants collapse to their best score
        cate = {}
        if cate_csv:
            for r in csv.DictReader(open(cate_csv, encoding="utf-8")):
                cate[canon(r["ingredient"])] = r["category"]
        with sqlite3.connect(self.path) as c:
            c.execute("DROP TABLE IF EXISTS pairs")
            c.execute("DROP TABLE IF EXISTS cate")
            c.execute("CREATE TABLE pairs (a TEXT, b TEXT, score REAL)")
            c.execute("CREATE TABLE cate (name TEXT PRIMARY KEY, category TEXT)")
            c.executemany("INSERT INTO pairs VALUES (?,?,?)", [(a, b, s) for (a, b), s in pairs.items()])
            c.executemany("INSERT INTO cate VALUES (?,?)", cate.items())
        self._pairs = None
        return len(pairs)

    # ------------------------------------------------------------------ load
    def ready(self) -> bool:
        if not Path(self.path).exists():
            return False
        try:
            with sqlite3.connect(self.path) as c:
                return c.execute("SELECT count(*) FROM pairs").fetchone()[0] > 0
        except sqlite3.Error:
            return False

    def _load(self) -> dict[str, dict[str, float]]:
        if self._pairs is None:
            adj: dict[str, dict[str, float]] = defaultdict(dict)
            if self.ready():
                with sqlite3.connect(self.path) as c:
                    for a, b, s in c.execute("SELECT a, b, score FROM pairs"):
                        adj[a][b] = adj[b][a] = s
                    self._cate = dict(c.execute("SELECT name, category FROM cate"))
            self._pairs = adj
        return self._pairs

    def known(self, name: str) -> bool:
        return canon(name) in self._load()

    def category(self, name: str) -> str | None:
        self._load()
        return self._cate.get(canon(name))

    # ------------------------------------------------------------------ matching recipe text to ingredients
    def match_all(self, text: str) -> list[str]:
        """Find the known ingredients named in a recipe line, longest phrases first, without overlap."""
        vocab = self._load()
        text = re.sub(r"\([^)]*\)", " ", text.lower()).split(",")[0]
        words = re.findall(r"[a-z]+", text)
        used = [False] * len(words)
        found: list[str] = []
        for n in (4, 3, 2, 1):
            for i in range(len(words) - n + 1):
                if any(used[i:i + n]):
                    continue
                hit = None
                last = _singular(words[i + n - 1])
                for variant in last:
                    cand = canon(" ".join(words[i:i + n - 1] + [variant]))
                    if cand in vocab:
                        hit = cand
                        break
                if hit:
                    for j in range(i, i + n):
                        used[j] = True
                    if hit not in found:
                        found.append(hit)
        return found

    # ------------------------------------------------------------------ affinity
    def affinity(self, a: str, b: str) -> float:
        return self._load().get(canon(a), {}).get(canon(b), 0.0)

    def rank(self, have: list[str], candidates: list[str]) -> list[tuple[str, float, list[str]]]:
        """Score each candidate by how strongly it goes with what's already in the dish.

        Returns [(candidate, score, [the dish ingredients it pairs best with])], best first. A candidate the graph has
        never seen scores 0 and keeps its given order at the back, so a curated list never silently loses entries.
        """
        have_c = [h for h in dict.fromkeys(canon(h) for h in have) if h not in STAPLES]
        out = []
        for order, cand in enumerate(candidates):
            cc = canon(cand)
            ties = sorted(((self.affinity(cc, h), h) for h in have_c if self.affinity(cc, h) > 0), reverse=True)
            score = sum(s for s, _ in ties)
            out.append((cand, score, [h for _, h in ties[:2]], order))
        out.sort(key=lambda t: (-t[1], t[3]))
        return [(c, s, why) for c, s, why, _ in out]

    def neighbors(self, name: str, k: int = 10, exclude: set[str] | None = None) -> list[tuple[str, float]]:
        """Ingredients that go best with `name`. Prefers curated ingredients (those with a category) when available."""
        adj = self._load().get(canon(name), {})
        skip = STAPLES | (exclude or set())
        rows = [(n, s) for n, s in adj.items() if n not in skip and n != canon(name)]
        if self._cate:
            curated = [(n, s) for n, s in rows if n in self._cate]
            if len(curated) >= k:
                rows = curated
        rows.sort(key=lambda t: -t[1])
        return rows[:k]
