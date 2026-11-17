# Plan de fases LexiForge premium (checklist de sesión)

- [x] **A. Motor core limpio**: dedup por huella (sha256 normalizado), migración
  `ALTER` de DBs viejas, WAL, `store_vectors`/`search_similar`(coseno)/`fuse`(RRF)
  /`hybrid` funcionales. Smoke: unittest 19 OK + CLI `≡ duplicado` en re-descarga.
- [x] **B. vectors.py**: OllamaEmbeddings (/api/embed) + hybrid_search con
  fallback léxico si Ollama está caído. Smoke: tests mockeados + CLI léxico.
- [x] **C. examiner.py**: generador de test JSON robusto (recuperación de
  JSON sucio), persistencia en exams, stats de repaso. Smoke: tests (dedup UNIQUE).
- [x] **D. exporter.py**: EPUB3 válido desde Markdown-lite (zipfile stdlib,
  mimetype STORED primero) + ficha .md. Smoke: zip/OPF/nav con tests.
- [x] **E. stalker.py**: vigía de carpeta por polling (mtime+size, dedup de
  huella + tabla alias_paths que silencia re-descargas). Smoke: tempdir OK.
- [x] **F. CLI premium**: forja/docs/busca/vectorizar/pregunta/ficha/examen/
  estatus/vigil (0 = escaneo único, 1 = bucle). Smoke: end-to-end con PDF
  sintético y error legible sin Ollama.
- [x] **G. app.py diseño premium**: CSS a medida, métricas, tarjetas de hits,
  chat en streaming, Ficha (.md + .epub) y Examen interactivo con dominio.
  Smoke: streamlit headless HTTP 200.
- [x] **H. Batería completa + fixture Q/A extra** (10 aristas con evidencia):
  31 unittest OK + fixture Q1–Q10 automatizada OK.
