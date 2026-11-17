"""Tests del motor completo: extractor → chunker → FTS5 → RAG (mockeado).

Se genera un PDF legislativo sintético en memoria; ningún test depende de
red ni de Ollama (el cliente LLM se sustituye por su contrato).
Ejecutar: .venv/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import io
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pymupdf

from src.chunker import Chunk, chunk_text
from src.extractor import extract_pdf
from src.search_engine import SearchEngine, _fts_query
from src.summarizer import OllamaClient, PROMPT_ASK

PDF_LEY = """TÍTULO I. Disposiciones generales
CAPÍTULO I. Objeto de la ley
Art. 1 — Objeto
La presente ley tiene por objeto regular los plazos de subsanación.
Art. 2 — Ampliación
Los plazos podrán ampliarse mediante visto bueno del órgano competente.
CAPÍTULO II. Recursos
Art. 3 — Requerimiento
Contra el requerimiento cabe recurso de reposición en el plazo de un mes.
TÍTULO II. Cómo proceder al silencio administrativo
Art. 4 — Silencio
El silencio administrativo produce efectos positivos salvo norma contraria.
"""


def make_pdf(tmp: str) -> str:
    """PDF sintético de 5 páginas: cabecera/pie repetidos + un artículo por página."""
    bloques = re.split(r"(?=Art\. \d)", PDF_LEY)
    doc = pymupdf.open()
    for n, bloque in enumerate(bloques):
        page = doc.new_page()
        page.insert_text((72, 72), "--- CABECERA TEMARIO OPOSICIÓN ---")
        page.insert_text((72, 90), bloque)
        page.insert_text((72, 760), str(n + 1))
    doc.set_metadata({"title": "Ley de forja de prueba", "author": "LexiForge"})
    path = Path(tmp) / "ley.pdf"
    doc.save(path)
    doc.close()
    return str(path)


class TestExtractor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pdf = make_pdf(self.tmp)
        self.doc = extract_pdf(self.pdf)

    def test_limpia_cabeceras_repetidas(self):
        full = self.doc.full_text
        self.assertNotIn("CABECERA TEMARIO", full)      # artefacto estadístico fuera
        self.assertIn("plazos de subsanación", full)    # contenido real intacto

    def test_niveles_escaneo(self):
        d = extract_pdf(self.pdf, index_pages=False)
        self.assertEqual(d.npages, self.doc.npages)
        self.assertEqual(d.pages, [])                   # modo escaneo: sin páginas

    def test_toc_vacía_no_rompe(self):
        self.assertIsInstance(self.doc.toc, list)


class TestChunker(unittest.TestCase):
    def setUp(self):
        self.doc = extract_pdf(make_pdf(tempfile.mkdtemp()))
        self.chunks = chunk_text([p.text for p in self.doc.pages])

    def test_estructura_detectada(self):
        self.assertGreater(len(self.chunks), 3)
        kinds = {c.kind for c in self.chunks}
        self.assertIn("articulo", kinds)

    def test_breadcrumb_con_ancestros(self):
        art3 = [c for c in self.chunks if "Art. 3" in c.breadcrumb]
        self.assertTrue(art3, "Art. 3 sin chunk propio")
        self.assertIn("CAPÍTULO II", art3[0].breadcrumb)

    def test_modo_parrafo_fallback(self):
        paginas = ["" for _ in range(3)]
        narrativo = "Los plazos de subsanación evalúan cierta incidencia." * 8
        paginas[1] = narrativo + "\n\n" + narrativo
        paginas[2] = narrativo * 2
        chunks = chunk_text(paginas)
        self.assertTrue(chunks)
        self.assertEqual(chunks[0].kind, "parrafo")

    def test_pack_bn_tochos(self):
        tocho = Chunk("articulo", "Art. 99", 1, "palabra " * 20000)
        from src.chunker import _split
        partes = _split(tocho)
        self.assertGreater(len(partes), 1)
        self.assertTrue(all(len(p.text) <= 6001 for p in partes))


class TestSearch(unittest.TestCase):
    """Ingesta end-to-end y consultas filtradas en un SQLite temporal."""

    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "test.db"
        self.eng = SearchEngine(self.db)
        self.pdf = make_pdf(tempfile.mkdtemp())
        self.eng.index_pdf(self.pdf)

    def test_fts_query_build(self):
        q = _fts_query('"prima de riesgo" subsanación')
        self.assertIn('"prima de riesgo"', q)
        self.assertIn('"subsanación"*', q)  # el tokenizador fts5 quita la ó al consultar

    def test_busqueda_basica(self):
        hits = self.eng.search("subsanación")
        self.assertTrue(hits)
        self.assertIn("subsan", hits[0].snippet.lower())

    def test_diacriticos_ignorados(self):
        self.assertTrue(self.eng.search("silencio administrativo"))
        self.assertTrue(self.eng.search("administrativo"))  # sin diacrítico específico

    def test_filtro_doc_y_kind(self):
        d = self.eng.docs()[0]["id"]
        self.assertTrue(self.eng.search("recurso", doc_id=d, kind="articulo"))
        self.assertFalse(self.eng.search("recurso", doc_id=d, kind="parrafo"))

    def test_contexto_para_rag(self):
        ctx = self.eng.context_for("recurso de reposición", char_budget=3000)
        self.assertIn("###", ctx)
        self.assertIn("Art. 3", ctx)

    def test_reingesta_idempotente(self):
        r = self.eng.index_pdf(self.pdf)   # reemplaza: no duplica
        total = self.eng.db.execute(
            "SELECT COUNT(*) c FROM chunks WHERE doc_id = ?",
            (r.doc_id,)).fetchone()["c"]
        self.assertEqual(r.action, "reindexed")
        self.assertEqual(r.chunks, total)

    def test_dedup_re_descarga_otro_path(self):
        """Mismo contenido re-descargado con otro nombre: no duplica docs."""
        import shutil, tempfile
        otro = Path(tempfile.mkdtemp()) / "copia_re_descargada.pdf"
        shutil.copy(self.pdf, otro)
        r = self.eng.index_pdf(str(otro))
        self.assertEqual(r.action, "duplicate")
        self.assertEqual(r.chunks, 0)
        self.assertEqual(self.eng.db.execute(
            "SELECT COUNT(*) c FROM documents").fetchone()["c"], 1)

    def test_fingerprint_normalizada(self):
        from src.search_engine import fingerprint_text
        self.assertEqual(fingerprint_text("PLAZOS  de Subsanación "),
                         fingerprint_text("plazos de subsanacion"))


class TestSummarizer(unittest.TestCase):
    """Contrato del cliente sin red: se parchea urlopen con NDJSON fake."""

    def _json(self, txt: str):
        body = io.BytesIO(json.dumps({"response": txt}).encode())
        body.status = 200
        return body

    def _ndjson(self, piezas: list[str]):
        body = io.BytesIO("".join(
            json.dumps({"response": p}) + "\n" for p in piezas).encode())
        body.status = 200
        return body

    def test_generate_no_stream(self):
        cli = OllamaClient("http://fake", "mistral")
        with patch("urllib.request.urlopen", return_value=self._json("hola forja")):
            self.assertEqual(cli.generate("ping"), "hola forja")

    def test_generate_streaming(self):
        cli = OllamaClient("http://fake", "mistral")
        with patch("urllib.request.urlopen", return_value=self._ndjson(["a", "b", "c"])):
            out = list(cli.generate("ping", stream=True))
        self.assertEqual(out, ["a", "b", "c"])

    def test_ollama_caído_da_error_legible(self):
        cli = OllamaClient("http://fake", "mistral")
        error = urllib.error.URLError("Conexión rechazada")
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError) as cm:
                cli.generate("ping")
        self.assertIn("no accesible", str(cm.exception))

    def test_prompt_ask_cierra_con_cita(self):
        self.assertIn("encabezado", PROMPT_ASK)
        self.assertIn("no consta", PROMPT_ASK.lower())


if __name__ == "__main__":
    unittest.main()
