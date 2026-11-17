<div align="center">

# ⚒ LexiForge PDF

**Motor local anti-paywall para opositores e investigadores.**
Ningún estudiante debería pagar 20 €/mes para que una web le deje buscar
en un PDF de 500 páginas. LexiForge corre en tu máquina, rompe los tochos
sin rechistar y exprime modelos locales — **sin límites de páginas ni mensajes**.

`Python 3.11+` · `PyMuPDF` · `SQLite FTS5` · `Ollama` · `Streamlit` · **0 SDKs externos**

**31 tests** ✅ · **~2.000 líneas** · huella de contenido con dedup · búsqueda híbrida BM25⊕vectores

</div>

---

## 🗺️ Pipeline

```mermaid
flowchart LR
    A[PDF tocho<br/>+300/800 págs] --> B[extractor.py<br/>limpieza estadística<br/>de cabeceras/pies]
    B --> C[chunker.py<br/>TÍTULO > CAPÍTULO > Art.<br/>breadcrumb trazable]
    C --> D[(SQLite<br/>FTS5 + huella + vectores)]
    D --> E[busca BM25<br/>o híbrido RRF]
    E --> F[💬 RAG<br/>Ollama streaming]
    E --> G[🎓 examen<br/>test JSON + dominio]
    E --> H[📋 ficha<br/>.md + EPUB3]
    I[vigía data/<br/>polling mtime] --> D
```

## 🚀 Arranque

```bash
uv venv && uv pip install -r requirements.txt   # o tu pip de confianza
.venv/bin/python -m unittest discover -s tests  # batería en <2 s

# Solo lectura/búsqueda sin LLM (no necesitas Ollama)
ollama serve                                    # solo para RAG/fichas/examen
.venv/bin/streamlit run src/app.py              # GUI premium
.venv/bin/python -m src.cli                     # o terminal sin adornos
```

> **Solo lectura/uso CLI** (sin LLM): no necesitas Ollama ni nada añadido.
> El motor léxico (BM25 + dedup + ingesta + vigil) es 100 % stdlib + PyMuPDF.

## 🧪 CLI — recetas rápidas

| Quieres… | Comando |
|---|---|
| Indexo un tocho (dedup automático) | `cli forja data/*.pdf` |
| Ver la librería | `cli docs` |
| Buscar (diacríticos da igual) | `cli busca "plazo subsanación" --doc 1` |
| Buscar semánticamente | `cli vectorizar` → `cli busca "… X" --hybrid` |
| Preguntar al PDF (RAG con cita) | `cli pregunta "¿qué es el visto bueno?" --doc 1` |
| Ficha de estudio (md + epub) | `cli ficha 1` |
| Examen interactivo con dominio | `cli examen 1 --n 5 --de-nuevo` |
| Progreso de repaso | `cli estatus` |
| Vigía automático de `data/` | `cli vigil data --veces 1` |
| Escaneo único del vigil | `cli vigil data --veces 0` |

## 🖥️ GUI (Streamlit)

Cuatro pestañas premium: **Búsqueda** (tarjetas breadcrumb+snippets), **Preguntar**
(chat con respuesta en streaming desde chunks reales), **Ficha** (descarga
`.md` y `📖 EPUB` para el móvil) y **Examen** (radios, corrección inline y
% de dominio ponderado). Barra lateral: forja PDFs, vectoriza y elige doc.

### 📸 Capturas

| Búsqueda | Preguntar (RAG streaming) |
|---|---|
| ![Búsqueda](.playwright-mcp/gui-01-home.png) | ![Preguntar](.playwright-mcp/gui-03-preguntar.png) |

| Ficha (md + EPUB) | Examen interactivo |
|---|---|
| ![Ficha](.playwright-mcp/gui-05-ficha.png) | ![Examen](.playwright-mcp/gui-04-examen.png) |

Resultados con breadcrumb (`TÍTULO I > CAPÍTULO II > Art. 3 · Requerimiento (p.4)`) y citas verificables en las respuestas del chat.

## 📐 Arquitectura de decisión (lo que distingue a LexiForge)

| Decisión | Por qué |
|---|---|
| **Limpieza estadística** de cabeceras (línea idéntica en >25 % de páginas, doc ≥5) | Inductiva: aguanta cualquier editorial sin listas de artefactos a mano. |
| **Dedup por huella sha256** del texto normalizado (tildes/espacios/casing da igual) | Re-descargar el mismo BOE no duplica índice; tabla `alias_paths` silencia al vigil. |
| **Breadcrumbs jerárquicos** en cada chunk (`TÍTULO I > CAPÍTULO II > Art. 3 · Requerimiento (p.4)`) | Snippets y respuestas del LLM llevan cita verificable contra el PDF. |
| **Híbrido RRF** (`1/(60+rango)`) en vez de pesos BM25⊕coseno | Rank fusion no exige tuning; con vectores ausentes manda léxico puro. |
| Vectores como **BLOB en SQLite** + coseno en Python | 0 extensiones; de sobra para librerías locales (<10⁵ chunks). |
| Ollama por **urllib** (streaming NDJSON parseado a mano) | Cero SDKs, cero strings de cierre de sesión de proveedor. |
| Examen con JSON estricto y **recuperación de JSON sucio** | LLMs sueltan ` ```json ` y preámbulos; el test nunca se pierde. |
| Lazy map-reduce para fichas >12 k chars | Nunca rellena el contexto del modelo a lo bruto. |

## 🗂️ Estructura

```
lexiforge/
├── data/                    # Suelta tus PDFs aquí (el vigil los forja)
├── outputs/                 # DB, fichas .md/.epub (gitignored)
├── src/
│   ├── extractor.py         # PyMuPDF por páginas, limpieza inductiva, ToC
│   ├── chunker.py           # Jerarquía (Título/Capítulo/Art./Tema) + breadcrumb
│   ├── search_engine.py     # FTS5, huella/dedup, coseno, RRF, WAL, migraciones
│   ├── vectors.py           # /api/embed via urllib + hybrid_search con fallback
│   ├── examiner.py          # examen JSON, dedup, stats de dominio
│   ├── exporter.py          # EPUB3 + Markdown (zipfile, mimetype STORED)
│   ├── stalker.py           # vigil de carpeta (mtime+size, alias, corruptos sobreviven)
│   ├── summarizer.py        # OllamaClient (str|stream), map-reduce, prompts RAG
│   ├── cli.py               # 9 subcomandos (tabla arriba)
│   └── app.py               # GUI Streamlit premium
├── tests/                   # test_motor (fases 1-4) + test_extra (premium)
├── requirements.txt         # pymupdf, streamlit — y nada más
└── README_PHASES.md         # checklist de la sesión (auditoría de calidad)
```

## 🔧 Config rápida

| Clave | Dónde | Por defecto |
|---|---|---|
| Ollama host | `HOST` en `cli.py` / `app.py` | `http://localhost:11434` |
| Modelo chat | `--model` / sidebar | `mistral` |
| Modelo embeddings | `DEFAULT_EMBED_MODEL` (`vectors.py`) | `nomic-embed-text` |
| Budget de contexto | `--ctx` / `context_for` | 8 000 chars |
| Troceo duro de tochos | `MAX_SPLIT` (`chunker.py`) | 6 000 chars |

## 🩺 Troubleshooting

| Síntoma | Causa/probables | Arreglo |
|---|---|---|
| `HTTP Error 404` en `/api/generate` | **Modelo no instalado** (`ollama pull mistral` / `nomic-embed-text`) o nombre erróneo en sidebar | Comprueba `curl localhost:11434/api/tags` y usa un modelo existente |
| `Ollama no accesible` | Daemon parado | `ollama serve` (+ `ollama pull mistral` / `nomic-embed-text`) |
| `≡ duplicado` en `forja` | Huella idéntica ya forjada (o re-descarga renombrada) | Correcto: el índice está limpio |
| PDF escaneado da `0 chunks` | Sin capa de texto | Necesitas OCR (p. e. `ocrmypdf`) antes de la forja |
| DB vieja sin columnas nuevas | Esquema pre-premium | Automático: migración `ALTER` al abrir (`search_engine._migrate`) |
| El chat no cita | Contexto insuficiente | `--ctx` más alto o `vectorizar` + `--hybrid` |

## 🧯 Estado honesto

- ✅ Probado con PDFs sintéticos (31 tests) y smoke end-to-end real.
- ⚠️ El resultado **visual** de la GUI y el ajuste fino de RRF **pendiente de tu revisión en persona**.
- ⚠️ PDFs sin capas de texto (foto) requieren OCR externo — roadmap.

## 🛣️ Roadmap

- [ ] EPUB de múltiples documentos (libros de estudio por asignatura)
- [ ] Modo "papeleta": repaso programado (spaced repetition sobre `exams.n_seen`)
- [ ] Búsqueda en frases por tabla de artículos con ventanas de contexto
- [ ] Export PDF directo (vía `pymupdf` Story) para fichas imprimibles

---
<div align="center">

Forjado en local, con cero telemetría y cero cuotas. *Nihil sub sole novum, salvo el índice.*

</div>
