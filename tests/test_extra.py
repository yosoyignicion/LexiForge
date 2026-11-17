"""Tests premium de fases B–E: vectorización mockeada, examen JSON sucio,
EPUB válido y vigía de carpeta. Nada depende de red ni de Ollama real.
"""
from __future__ import annotations

import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from src.search_engine import SearchEngine
from src.vectors import OllamaEmbeddings, hybrid_search
from src.examiner import (generate_quiz, pending_questions, parse_quiz,
                          record_answer, stats)
from src.exporter import build_epub, export_ficha, md_to_xhtml

from test_motor import make_pdf  # factory sintética del corpus


class BaseDB(unittest.TestCase):
    """Showbase shared: DB temporal con 1 doc forjado."""

    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "t.db"
        self.eng = SearchEngine(self.db)
        self.pdf = make_pdf(tempfile.mkdtemp())
        self.r = self.eng.index_pdf(self.pdf)


class _FakeResp:
    def __init__(self, payload: bytes):
        self._b = io.BytesIO(payload)
        self.status = 200

    def read(self):
        return self._b.read()


class TestVectors(BaseDB):
    def _mock(self, model):
        """fake(args, **kwargs) → urlopen(req, timeout=…) kwargs compatibles."""
        def fake(payload_bytes):
            body = json.loads(bytes(payload_bytes))
            n = len(body["input"])
            return _FakeResp(json.dumps({
                "embeddings": [[1.0, 0.0, 0.5] for _ in range(n)]
            }).encode())
        return fake

    def test_store_and_similar(self):
        rows = self.eng.chunk_text_by_doc(self.r.doc_id)
        self.assertEqual(len(rows), 4)
        self.eng.store_vectors(self.r.doc_id, [[0.2, 1, 3], [0.2, 1, 3],
                                               [1, 0, 0.5], [1, 0, 0.5]])
        self.assertTrue(self.eng.has_vectors(self.r.doc_id))
        hits = self.eng.search_similar([0.2, 1, 3])
        self.assertGreater(len(hits), 0)
        self.assertEqual(hits[0].source, "vector")
        self.assertGreaterEqual(len(hits), 2)

    def test_embed_mock_batch(self):
        emb = OllamaEmbeddings("http://fake", "nomic")
        with patch("urllib.request.urlopen",
                   return_value=_FakeResp(json.dumps(
                       {"embeddings": [[0.1, 0.2], [0.3, 0.4]]}).encode())):
            vecs = emb.embed(["a", "b"])
        self.assertEqual(vecs, [[0.1, 0.2], [0.3, 0.4]])

    def test_hybrid_fallback_sin_red(self):
        emb = OllamaEmbeddings("http://fake", "x")
        with patch("urllib.request.urlopen", side_effect=TimeoutError()):
            # has_vectors=False → ni va a la red: léxico puro, no se rompe
            hits = hybrid_search(self.eng, emb, "recurso de reposición")
        self.assertTrue(hits)
        self.assertEqual(hits[0].source, "bm25")

    def test_hybrid_fusion_aretes_por_coseno(self):
        """Con vectores idénticos al query, el RRF debe fusionar sin romper."""
        self.eng.store_vectors(self.r.doc_id, [[1.0, 0], [1.0, 0], [0, 1], [0, 1]])
        emb = OllamaEmbeddings("http://fake", "x")
        def fake(req, **kwargs):
            body = json.loads(bytes(req.data))
            return _FakeResp(json.dumps(
                {"embeddings": [[1.0, 0] for _ in body["input"]]}).encode())
        with patch("urllib.request.urlopen", side_effect=fake):
            hits = hybrid_search(self.eng, emb, "recurso")
        self.assertTrue(hits)
        self.assertTrue(all(h.source == "hibrido" for h in hits))
        self.assertGreaterEqual(hits[0].score, 1 / 61)  # RRF mínimo legitimo


class TestExaminer(BaseDB):
    RAW = json.dumps({"questions": [
        {"question": "¿Qué plazo cabe para reposición?",
         "options": ["un mes", "un año"], "answer": 0, "cite": "Art. 3 (p.4)"},
        {"question": "¿El silencio es positivo?",
         "options": ["sí salvo norma", "nunca"], "answer": 0, "cite": "Art. 4"},
        {"question": "inválida", "options": ["sola"], "answer": 7, "cite": ""},
    ]})

    def test_parse_filtra_invalidas(self):
        qs = parse_quiz(self.RAW)
        self.assertEqual(len(qs), 2)
        self.assertEqual(qs[0]["answer"], 0)

    def test_parse_recupera_json_sucio(self):
        sucio = "Claro, aquí tienes:\n```json\n" + self.RAW + "\n``` donde lo ves"
        self.assertEqual(len(parse_quiz(sucio)), 2)

    def test_generate_y_dedup(self):
        cli = None

        class FakeCLI:
            generate = staticmethod(lambda *a, **k: self.RAW)
        qs = generate_quiz(self.eng, FakeCLI, self.r.doc_id, n=3)
        self.assertEqual(len(qs), 2)  # la inválida fuera; 2 nuevas
        qs2 = generate_quiz(self.eng, FakeCLI, self.r.doc_id, n=3)
        self.assertEqual(len(qs2), 0)  # dedup: UNIQUE(doc, question)

    def test_respuestas_y_stats(self):
        class FakeCLI:
            generate = staticmethod(lambda *a, **k: self.RAW)
        generate_quiz(self.eng, FakeCLI, self.r.doc_id)
        pendientes = pending_questions(self.eng, self.r.doc_id)
        record_answer(self.eng, pendientes[0].id, True)
        record_answer(self.eng, pendientes[0].id, False)
        s = stats(self.eng, self.r.doc_id)
        self.assertEqual(s["seen"], 2)
        self.assertEqual(s["right"], 1)
        self.assertEqual(s["accuracy"], 0.5)


class TestExporter(unittest.TestCase):
    MD = """# Ficha — Ley de forja
## Ideas clave
- **Art. 1** regula los plazos de subsanación
- el silencio *administra* efectos

> Cita: TÍTULO I > CAPÍTULO II > Art. 3 (p.4)
"""

    def test_xhtml_bullets_y_bold(self):
        x = md_to_xhtml(self.MD)
        self.assertIn("<li><strong>Art. 1</strong>", x)
        self.assertIn("<blockquote>", x)
        self.assertIn("<h2>Ideas clave</h2>", x)

    def test_epub_valido(self):
        out = Path(tempfile.mkdtemp()) / "t.epub"
        build_epub("Ficha de prueba", [("Cap 1", self.MD), ("Cap 2", "# x\n")], out)
        with zipfile.ZipFile(out) as z:
            self.assertIsNone(z.testzip(), "EPUB corrupto")
            specs = z.namelist()
            self.assertEqual(specs[0], "mimetype")
            self.assertNotIn("mimetype", z.read("META-INF/container.xml").decode())
            self.assertNotIn("compressed_size", ())
            info = z.getinfo("mimetype")
            self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
            self.assertEqual(z.read("mimetype").decode(), "application/epub+zip")
            opf = z.read("OEBPS/content.opf").decode()
            self.assertIn('<dc:title>Ficha de prueba</dc:title>', opf)
            self.assertIn('href="cap001.xhtml"', opf)
            self.assertIn("epub:type=\"toc\"", z.read("OEBPS/nav.xhtml").decode())

    def test_export_ficha_rutas(self):
        md_path, epub = export_ficha(self.MD, "Ley 39/2015 — Plazos")
        self.assertTrue(md_path.exists() and epub.exists())
        with zipfile.ZipFile(epub) as z:
            self.assertIn("OEBPS/cap001.xhtml", z.namelist())


class TestStalker(BaseDB):
    def test_detect_nuevo_cambio_ignora_mismo(self):
        from src.stalker import scan_dir
        tmp = Path(tempfile.mkdtemp())
        shutil = __import__("shutil")
        target = tmp / "ley.pdf"
        shutil.copy(self.pdf, target)
        # el PDF ya está en el índice (setUp) con la misma huella: duplicate
        r1 = scan_dir(self.eng, tmp)
        self.assertIn(str(target), r1.duplicated)
        r2 = scan_dir(self.eng, tmp)          # snapshot igual (mtime+size): sin trabajo
        self.assertTrue(r2.noisy is False, "re-escaneo sin cambios debe silenciarse")
        (tmp / "otros.pdf").write_bytes(b"no es un pdf valido")
        r3 = scan_dir(self.eng, tmp)
        self.assertEqual(len(r3.errored), 1)  # corrupto reportado sin rumbar sesión


if __name__ == "__main__":
    unittest.main()
