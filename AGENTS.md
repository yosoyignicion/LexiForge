# AGENTS.md — LexiForge PDF

Motor local de indexación/RAG sobre PDFs grandes (Python 3.11+, solo `pymupdf` y `streamlit` como deps externas; el resto es stdlib, incluido el cliente Ollama vía urllib). `README.md` es la fuente de verdad actual; `spec.md` es la propuesta original y su código esqueleto está desfasado — no lo uses como referencia.

## Comandos

```bash
.venv/bin/python -m unittest discover -s tests        # 31 tests, <2 s, sin Ollama (todo mockeado)
.venv/bin/python -m unittest tests.test_extra.NombreClase.test_metodo   # test suelto
.venv/bin/python -m src.cli --help                    # CLI
.venv/bin/streamlit run src/app.py                    # GUI
```

No hay lint/typecheck config; la verificación es la batería unittest.

## Puntos que rompen cosas si no lo sabes

- **Imports de paquete**: todos los módulos usan imports relativos (`from .search_engine import`). Ejecutar `python src/cli.py` falla con `ImportError`; siempre `-m src.cli`. Los tests importan `from src...`, así que corren desde la raíz del repo.
- **Rutas relativas hardcodeadas**: la DB vive en `outputs/lexiforge.db` (ver `DB` en `src/cli.py`). Ejecutar CLI/tests fuera de la raíz crea/lee una DB equivocada. `outputs/` y `data/*.pdf` están gitignored: borrar `outputs/` pierde el índice completo.
- **Ollama solo hace falta para** `pregunta`/`ficha`/`examen`/`vectorizar`. El motor (forja, busca léxica, vigil) funciona sin daemon. Modelos: chat `mistral`, embeddings `nomic-embed-text` (`ollama pull ...`). El host está hardcodeado (`HOST` en `src/cli.py` y `src/app.py`, por defecto `http://localhost:11434`). Fallback: `--hybrid` sin Ollama degrada a léxico puro, no falla.
- **Dedup por huella sha256** del texto normalizado: re-forjar un PDF ya indexado (aunque esté renombrado) es un no-op (`≡ duplicado`) — es comportamiento esperado, no bug. La tabla `alias_paths` silencia re-descargas ante el vigil.
- **Migraciones automáticas**: abrir una DB con esquema viejo dispara `ALTER` en `search_engine._migrate`. No escribas migraciones manuales; confía en esa ruta y añade tests si tocas el esquema.
- **PDFs escaneados**: devuelven `0 chunks` (PyMuPDF no hace OCR); requiere OCR externo (p. ej. `ocrmypdf`) antes de `forja`.
- **Chunking**: `MAX_SPLIT = 6000` en `chunker.py`; los cortes duros pierden breadcrumb jerárquico — si cambias el troceo, mira el efecto en las citas.
