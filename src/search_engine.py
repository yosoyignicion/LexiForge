"""Módulo 3+: motor de búsqueda sobre SQLite FTS5 con dedup por huella e
híbrido BM25⊕vectorial (mezcla por RRF — Reciprocal Rank Fusion).

Huella sha256 del texto normalizado: re-descargar el mismo BOE bajo otro
nombre no duplica el índice. Vectores como BLOB (extensión cero): coseno en
Python es de sobra para librerías locales (<10⁵ chunks). WAL para sesiones
Streamlit concurrentes.
"""
from __future__ import annotations

import hashlib
import math
import re
import sqlite3
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .chunker import chunk_text
from .extractor import extract_pdf

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    npages INTEGER NOT NULL,
    title TEXT DEFAULT '',
    author TEXT DEFAULT '',
    fingerprint TEXT DEFAULT '',
    fsize INTEGER DEFAULT 0,
    mtime REAL DEFAULT 0,
    nchunks INTEGER DEFAULT 0,
    indexed_at TEXT DEFAULT (strftime('%Y-%m-%d %H:%M','now'))
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(
    banner,       -- breadcrumb + página: traducción directa a snippets
    body,
    doc_id UNINDEXED,
    kind UNINDEXED,
    page UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS vectors (
    chunk_id INTEGER PRIMARY KEY,   -- = chunks.rowid
    vec BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS alias_paths (
    path TEXT PRIMARY KEY,          -- alias de una huella ya indexada (re-descarga)
    fsize INTEGER DEFAULT 0,
    mtime REAL DEFAULT 0,
    seen_at TEXT DEFAULT (strftime('%Y-%m-%d %H:%M','now'))
);
CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY,
    doc_id INTEGER NOT NULL,
    question TEXT NOT NULL,
    options TEXT NOT NULL,          -- JSON array
    answer INTEGER NOT NULL,        -- índice de la correcta
    cite TEXT DEFAULT '',
    n_seen INTEGER DEFAULT 0,
    n_right INTEGER DEFAULT 0,
    UNIQUE (doc_id, question)
);
"""

_WORD = re.compile(r'[\wáéíóúüñ]{2,}', re.UNICODE)


@dataclass
class IndexResult:
    doc_id: int
    action: str        # indexed | reindexed | duplicate
    chunks: int        # chunks escritos (0 en duplicate)
    npages: int = 0


@dataclass
class Hit:
    doc_id: int
    doc_path: str
    kind: str
    page: int
    banner: str
    snippet: str
    score: float          # bm25: menor = mejor | híbrido RRF: mayor = mejor
    source: str = "bm25"  # bm25 | hibrido | vector
    body: str = field(default="", repr=False)


def _fts_query(q: str, wildcard: bool = True) -> str:
    """Lenguaje natural → MATCH seguro. Comillas = frases exactas."""
    parts: list[str] = []
    for phrase, word in re.findall(r'"([^"]+)"|(\S+)', q):
        if phrase:
            parts.append(f'"{phrase}"')
        elif toks := _WORD.findall(word):
            parts.extend(f'"{t}"*' if wildcard else f'"{t}"' for t in toks)
    return " OR ".join(parts) or ""


def fingerprint_text(text: str) -> str:
    """Huella de contenido: insensible a espacios/tildes/casing/minérmia (SHA256)."""
    norm = re.sub(r"\s+", " ", text.lower().strip())
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"),
                 ("ú", "u"), ("ü", "u"), ("ñ", "n")):
        norm = norm.replace(a, b)
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


class SearchEngine:
    def __init__(self, db_path: str | Path = "outputs/lexiforge.db"):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, timeout=30)  # sesiones concurrentes
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self):
        """DBs pre-huella: ALTER si falta alguna columna."""
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(documents)")}
        for col, ddl in (("fingerprint", "TEXT DEFAULT ''"),
                         ("fsize", "INTEGER DEFAULT 0"),
                         ("mtime", "REAL DEFAULT 0"),
                         ("nchunks", "INTEGER DEFAULT 0")):
            if col not in cols:
                self.db.execute(f"ALTER TABLE documents ADD COLUMN {col} {ddl}")
        self.db.commit()

    # ------------------------ indexación -----------------------------------
    def index_pdf(self, pdf_path: str, replace: bool = True) -> IndexResult:
        """Ingesta full: extract → chunk → FTS5 en una transacción.

        Dedup: huella idéntica bajo OTRO path → no toca nada (dice 'duplicate').
        Mismo path: re-forja siempre (actualiza huella/tamaño/mtime).
        """
        st = Path(pdf_path).stat()
        doc = extract_pdf(pdf_path)
        fp = fingerprint_text(doc.full_text)

        row = self.db.execute(
            "SELECT id FROM documents WHERE path = ?", (pdf_path,)).fetchone()
        if not row and (
            dup := self.db.execute(
                "SELECT id FROM documents WHERE fingerprint = ?", (fp,)).fetchone()
        ):
            # mismo contenido bajo otro nombre (re-descarga): no se toca nada
            return IndexResult(dup["id"], "duplicate", 0, doc.npages)
        doc_id = row["id"] if row else None

        chunks = chunk_text([p.text for p in doc.pages])
        with self.db:
            if row:
                self.db.execute(
                    "DELETE FROM vectors WHERE chunk_id IN"
                    " (SELECT rowid FROM chunks WHERE doc_id = ?)", (doc_id,))
                self.db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
                self.db.execute(
                    """UPDATE documents SET npages = ?, title = ?, author = ?,
                       fingerprint = ?, fsize = ?, mtime = ?, nchunks = ?,
                       indexed_at = strftime('%Y-%m-%d %H:%M','now') WHERE id = ?""",
                    (doc.npages, doc.title, doc.author, fp,
                     st.st_size, st.st_mtime, len(chunks), doc_id))
            else:
                cur = self.db.execute(
                    """INSERT INTO documents
                       (path, npages, title, author, fingerprint, fsize, mtime, nchunks)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (pdf_path, doc.npages, doc.title, doc.author, fp,
                     st.st_size, st.st_mtime, len(chunks)))
                doc_id = cur.lastrowid
            self.db.executemany(
                "INSERT INTO chunks (banner, body, doc_id, kind, page) VALUES (?,?,?,?,?)",
                [(c.banner, c.text, doc_id, c.kind, c.page) for c in chunks])
        return IndexResult(doc_id, "reindexed" if row else "indexed",
                           len(chunks), doc.npages)

    def forget(self, doc_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM vectors WHERE chunk_id IN"
                            " (SELECT rowid FROM chunks WHERE doc_id = ?)", (doc_id,))
            self.db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            self.db.execute("DELETE FROM exams WHERE doc_id = ?", (doc_id,))
            self.db.execute("DELETE FROM documents WHERE id = ?", (doc_id,))

    def remember_alias(self, path: str, fsize: int, mtime: float) -> None:
        """Registra un path alias (re-descarga duplicada) para el vigil."""
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO alias_paths (path, fsize, mtime) VALUES (?,?,?)",
                (path, fsize, mtime))

    def alias_state(self) -> dict[str, tuple[int, float]]:
        return {r["path"]: (r["fsize"], r["mtime"])
                for r in self.db.execute("SELECT path, fsize, mtime FROM alias_paths")}

    # ------------------------ consulta léxica ------------------------------
    def search(self, q: str, *, doc_id: int | None = None, kind: str | None = None,
               limit: int = 10, wildcard: bool = True) -> list[Hit]:
        """BM25 con filtros; q acepta frases entrecomilladas."""
        match = _fts_query(q, wildcard)
        if not match:
            return []
        conds: list[str] = ["chunks MATCH ?"]
        args: list = [match]
        if doc_id is not None:
            conds.append("d.id = ?")
            args.append(doc_id)
        if kind:
            conds.append("c.kind = ?")
            args.append(kind)
        rows = self.db.execute(
            f"""SELECT d.id doc_id, d.path, c.kind, c.page, c.banner,
                       snippet(chunks, 1, '«', '»', '…', 18) snip,
                       bm25(chunks) score
                FROM chunks c JOIN documents d ON d.id = c.doc_id
                WHERE {' AND '.join(conds)}
                ORDER BY score LIMIT ?""",
            [*args, limit]).fetchall()
        return [Hit(r["doc_id"], r["path"], r["kind"], r["page"],
                    r["banner"], r["snip"], r["score"]) for r in rows]

    # ------------------------ consulta vectorial ---------------------------
    def store_vectors(self, doc_id: int, vecs: list[list[float]]) -> int:
        """Reemplaza los BLOBs alineados con chunks ORDER BY rowid."""
        rows = self.db.execute(
            "SELECT rowid FROM chunks WHERE doc_id = ? ORDER BY rowid",
            (doc_id,)).fetchall()
        if len(rows) != len(vecs):
            raise ValueError(f"alineación rota: {len(rows)} chunks vs {len(vecs)} vecs")
        with self.db:
            self.db.execute("DELETE FROM vectors WHERE chunk_id IN"
                            " (SELECT rowid FROM chunks WHERE doc_id = ?)", (doc_id,))
            self.db.executemany(
                "INSERT INTO vectors (chunk_id, vec) VALUES (?, ?)",
                [(r["rowid"], self._pack(v)) for r, v in zip(rows, vecs)])
        return len(vecs)

    def has_vectors(self, doc_id: int | None = None) -> bool:
        sql = "SELECT EXISTS(SELECT 1 FROM vectors v JOIN chunks c ON c.rowid = v.chunk_id"
        args: list = []
        if doc_id is not None:
            sql += " WHERE c.doc_id = ?"
            args.append(doc_id)
        return bool(self.db.execute(sql + ")", args).fetchone()[0])

    def search_similar(self, vec: list[float], *, doc_id: int | None = None,
                       limit: int = 8) -> list[Hit]:
        """Top-k por coseno (mayor = mejor). Snippet = primeros 180 chars."""
        sql = ("""SELECT c.rowid cid, d.id doc_id, d.path, c.kind, c.page,
                         c.banner, c.body, v.vec
                  FROM vectors v
                  JOIN chunks c    ON c.rowid = v.chunk_id
                  JOIN documents d ON d.id = c.doc_id""")
        args: list = []
        if doc_id is not None:
            sql += " WHERE c.doc_id = ?"
            args.append(doc_id)
        scored = []
        qnorm = math.sqrt(sum(x * x for x in vec)) or 1.0
        for r in self.db.execute(sql, args):
            v = self._unpack(r["vec"])
            denom = math.sqrt(sum(x * x for x in v))
            cos = sum(a * b for a, b in zip(vec, v)) / (qnorm * denom or 1.0)
            scored.append((cos, r))
        scored.sort(key=lambda t: -t[0])
        return [Hit(r["doc_id"], r["path"], r["kind"], r["page"], r["banner"],
                    r["body"][:180], cos, source="vector", body=r["body"])
                for cos, r in scored[:limit]]

    def fuse(self, lex: list[Hit], vec: list[Hit], k: int = 60,
             limit: int = 10) -> list[Hit]:
        """RRF: score += 1/(k + rango) por lista. Empate → orden de entrada."""
        scores: dict[tuple[int, str], float] = {}
        best: dict[tuple[int, str], Hit] = {}
        for rank, h in enumerate(lex):
            key = (h.doc_id, h.banner)
            scores[key] = scores.get(key, 0.0) + 1 / (k + rank + 1)
            first = best.get(key)
            best[key] = first if first and first.body else h
        for rank, h in enumerate(vec, start=1):
            key = (h.doc_id, h.banner)
            scores[key] = scores.get(key, 0.0) + 1 / (k + rank)
            first = best.get(key)
            best[key] = first if first and first.body else h
        merged = []
        for key, h in best.items():
            merged.append(Hit(h.doc_id, h.doc_path, h.kind, h.page, h.banner,
                              h.snippet, scores[key], source="hibrido", body=h.body))
        merged.sort(key=lambda x: -x.score)
        return merged[:limit]

    def hybrid(self, q: str, doc_id: int | None = None, limit: int = 10,
               vec: list[float] | None = None) -> list[Hit]:
        """Léxico siempre; se funde con coseno si entregas `vec` (RRF)."""
        lex = self.search(q, doc_id=doc_id, limit=limit * 2)
        if vec is None:
            return lex
        similarity = self.search_similar(vec, doc_id=doc_id, limit=limit * 2)
        return self.fuse(lex, similarity, limit=limit)

    # ------------------------ util ------------------------------------------
    @staticmethod
    def _pack(vec: list[float]) -> bytes:
        return struct.pack(f"{len(vec)}f", *vec)

    @staticmethod
    def _unpack(blob: bytes | memoryview) -> list[float]:
        n = len(blob) // 4
        return list(struct.unpack(f"{n}f", bytes(blob)))

    def docs(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT d.*, (SELECT COUNT(*) FROM chunks WHERE doc_id = d.id) nchunks"
            " FROM documents d ORDER BY d.id").fetchall()

    def chunk_text_by_doc(self, doc_id: int) -> list[tuple[str, int, str]]:
        """Chunks crudos: [(banner, page, body)], ordenados (map-reduce y fichas)."""
        rows = self.db.execute(
            "SELECT banner, page, body FROM chunks WHERE doc_id = ? ORDER BY page",
            (doc_id,)).fetchall()
        return [(r["banner"], r["page"], r["body"]) for r in rows]

    def context_for(self, q: str, doc_id: int | None = None,
                    char_budget: int = 8000, vec: list[float] | None = None) -> str:
        """Prompt packing: top-k con híbrido si hay `vec`, presupuesto en chars."""
        hits = self.hybrid(q, doc_id=doc_id, limit=8, vec=vec)
        parts, used = [], 0
        for h in hits:
            if used >= char_budget:
                break
            piece = f"### {h.banner}\n{h.body or h.snippet[:1200]}"
            parts.append(piece)
            used += len(piece)
        return "\n\n".join(parts) if parts else "(sin contexto indexado para esta consulta)"


if __name__ == "__main__":
    import sys
    eng = SearchEngine(sys.argv[1] if len(sys.argv) > 2 else "outputs/lexiforge.db")
    docs = eng.docs()
    print(f"{len(docs)} documentos indexados:")
    for d in docs:
        print(f"  [{d['id']}] {Path(d['path']).name} (huella {d['fingerprint']}): "
              f"{d['npages']}p, {d['nchunks']} chunks")
    if len(sys.argv) > 2:
        print(f"\nBúsqueda {sys.argv[2]!r}:")
        for h in eng.search(sys.argv[2]):
            print(f"  · [{h.kind} p.{h.page}] {h.doc_path}")
            print(f"    {h.snippet[:180]}")
