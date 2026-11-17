"""Capa semántica opcional: embeddings vía Ollama y búsqueda híbrida.

Cero dependencias: /api/embed por urllib. Si Ollama está caído o el doc no
tiene vectores, `hybrid_search` degrada a léxico puro (nunca rompe la sesión).
Vectores persistidos como BLOB en SQLite (coseno local).
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from .search_engine import Hit, SearchEngine

DEFAULT_EMBED_MODEL = "nomic-embed-text"


@dataclass
class OllamaEmbeddings:
    host: str = "http://localhost:11434"
    model: str = DEFAULT_EMBED_MODEL

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Batch: POST /api/embed {"input":[...]} → {"embeddings":[[...]]}."""
        if not texts:
            return []
        req = urllib.request.Request(
            f"{self.host}/api/embed",
            data=json.dumps({"model": self.model, "input": texts}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            resp = urllib.request.urlopen(req, timeout=300)
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"Embeddings no accesibles en {self.host}: {e}") from e
        body = json.loads(resp.read())
        out = body.get("embeddings") or []
        expected = len(texts)
        if len(out) != expected:
            raise RuntimeError(f"embed desalineado: {len(out)} de {expected}")
        return out


def vectorize_doc(engine: SearchEngine, emb: OllamaEmbeddings, doc_id: int) -> int:
    """Vectoriza body+banner de cada chunk del doc (banner semántico ayuda)."""
    chunks = engine.chunk_text_by_doc(doc_id)
    texts = [f"{banner}\n{body}" for banner, _page, body in chunks]
    vecs = emb.embed(texts)
    return engine.store_vectors(doc_id, vecs)


def hybrid_search(engine: SearchEngine, emb: OllamaEmbeddings | None, q: str,
                  *, doc_id: int | None = None, limit: int = 10) -> list[Hit]:
    """Híbrido premium: embeddings si se puede, léxico si no. Nunca rompe."""
    vec: list[float] | None = None
    if emb is not None and engine.has_vectors(doc_id):
        try:
            vec = emb.embed([q])[0]
        except (RuntimeError, IndexError, KeyError):
            vec = None  # degradación silenciosa y avisable por el llamador
    return engine.hybrid(q, doc_id=doc_id, limit=limit, vec=vec)
