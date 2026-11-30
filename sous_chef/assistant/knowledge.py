"""Research library: full-text search (SQLite FTS5) over documents the user adds under `knowledge/`.

Passages (with their source file) are handed to the model as reference material and cited in answers.
Empty until the user adds documents - the assistant works fine without it.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

CHUNK = 900


@dataclass
class Passage:
    source: str
    text: str


class KnowledgeBase:
    def __init__(self, path: str | Path = "knowledge.db"):
        self.path = str(path)
        with self._db() as c:
            c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(source UNINDEXED, text, tokenize='porter')")

    def _db(self):
        return sqlite3.connect(self.path)

    @staticmethod
    def _chunks(text: str):
        buf = ""
        for para in re.split(r"\n\s*\n", text):
            para = " ".join(para.split())
            if not para:
                continue
            if buf and len(buf) + len(para) > CHUNK:
                yield buf
                buf = ""
            buf = f"{buf} {para}".strip()
            while len(buf) > CHUNK * 1.5:                    # one huge paragraph
                yield buf[:CHUNK]
                buf = buf[CHUNK:]
        if buf:
            yield buf

    def index_directory(self, directory: str | Path) -> int:
        """(Re)index every .md/.txt file under `directory`. Returns the number of passages stored."""
        n = 0
        with self._db() as c:
            for f in sorted(Path(directory).rglob("*")):
                if f.suffix.lower() not in (".md", ".txt") or not f.is_file():
                    continue
                rel = str(f.relative_to(directory))
                c.execute("DELETE FROM passages WHERE source = ?", (rel,))
                for ch in self._chunks(f.read_text(encoding="utf-8", errors="replace")):
                    c.execute("INSERT INTO passages (source, text) VALUES (?, ?)", (rel, ch))
                    n += 1
        return n

    def count(self) -> int:
        with self._db() as c:
            return c.execute("SELECT count(*) FROM passages").fetchone()[0]

    def search(self, query: str, k: int = 3) -> list[Passage]:
        words = [w for w in re.findall(r"[a-zA-Z]{3,}", query.lower())][:12]
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in words)
        with self._db() as c:
            rows = c.execute("SELECT source, text FROM passages WHERE passages MATCH ? ORDER BY rank LIMIT ?",
                             (match, k)).fetchall()
        return [Passage(s, t) for s, t in rows]
