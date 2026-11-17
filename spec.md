# Spec Técnico: LexiForge PDF (Motor Local Anti-Paywall para Opositores e Investigadores)

> **Manifiesto:** Ningún estudiante debería pagar 20 €/mes para que una web le deje buscar un artículo en un PDF de 500 páginas. Este motor corre en local, procesa ficheros pesados sin rechistar y exprime modelos locales o APIs directas sin límites de páginas.

## 1. Stack Tecnológico Propuesto

- **Core / Backend:** Python 3.11+
- **Extracción de PDF:** `PyMuPDF` (`fitz`) — *Imbatible en velocidad y rendimiento frente a pypdf o pdfplumber para textos complejos y columnas múltiples.*
- **Procesamiento de Texto &amp; Chunking:** `NLTK` o división basada en expresiones regulares orientada a normativa/temarios (detección de "Artículo X", "Capítulo", "Título").
- **Búsqueda e Indexación:** SQLite (con tablas virtuales FTS5 para búsqueda de texto completo ultrarrápida) + opcional indexación vectorial ligera si se quiere IA semántica local.
- **Interfaz de Usuario:** Streamlit (para tener una GUI local en 5 minutos) o un CLI robusto para automatizaciones por script.

## 2. Estructura de Directorios del Proyecto (Scaffold)

Plaintext

```
lexiforge/
├── data/                    # Carpeta para almacenar los PDFs grandes de prueba
├── outputs/                 # Informes generados, resúmenes y fragmentos exportados
├── src/
│   ├── __init__.py
│   ├── extractor.py         # Módulo 1: Extracción limpia de texto y metadatos con PyMuPDF
│   ├── chunker.py           # Módulo 2: Troceado inteligente (por artículos, leyes o bloques temáticos)
│   ├── search_engine.py     # Módulo 3: Motor de búsqueda híbrido (FTS5 + filtrado por palabras clave)
│   ├── summarizer.py        # Módulo 4: Conexión con motor LLM local (Ollama/Mistral) o API ligera
│   └── app.py               # Interfaz gráfica local (Streamlit)
├── requirements.txt
└── README.md

```

## 3. Capacidades Completas por Fase de Desarrollo

### Fase 1: Ingestión y Extracción de Alta Resistencia ([`extractor.py`](http://extractor.py))

- **Objetivo:** Romper la barrera de los 10 MB y los límites de páginas de las herramientas privativas.
- **Capacidades técnicas:**
  - Carga de PDFs masivos (+300, +800 páginas) consumiendo un mínimo de RAM mediante iteración por bloques (`get_text("blocks")`).
  - Limpieza automática de cabeceras, pies de página, números de página sueltos y artefactos de maquetación que ensucian el texto.
  - Extracción de la tabla de contenido (ToC / Bookmarks) nativa del PDF para mapear la estructura del documento.

### Fase 2: Segmentación y Estructuración Semántica ([`chunker.py`](http://chunker.py))

- **Objetivo:** Entender la jerarquía legal o académica en lugar de cortar el texto a ciegas por número de caracteres.
- **Capacidades técnicas:**
  - Parser basado en RegEx especializado en textos legislativos y académicos españoles (detección de patrones tipo `Artículo \d+`, `Capítulo [IVX]+`, `Título [IVX]+`).
  - Generación de *chunks* contextuales que mantienen el título del capítulo o artículo vinculado al párrafo para no perder trazabilidad.

### Fase 3: Motor de Búsqueda y Recuperación Instantánea (`search_[engine.py](http://engine.py)`)

- **Objetivo:** Encontrar la aguja en el pajar en milisegundos sin depender de servidores externos.
- **Capacidades técnicas:**
  - Indexación en SQLite con FTS5 (Full-Text Search) para consultas de palabras clave instantáneas.
  - Filtrado cruzado: buscar conceptos específicos dentro de un rango de artículos o temas concretos.

### Fase 4: Inteligencia de Resumen y Consultas ([`summarizer.py`](http://summarizer.py) y [`app.py`](http://app.py))

- **Objetivo:** Interactuar con el documento (tipo chat/preguntas) o generar esquemas de estudio sin restricciones de mensajes.
- **Capacidades técnicas:**
  - Envío de fragmentos relevantes (*context padding*) a un modelo local (ej. vía Ollama con Mistral/Llama local) o API optimizada.
  - Generación automática de fichas de resumen por tema, esquemas para opositores y listados de artículos clave que más caen en exámenes.
  - Exportación limpia a Markdown o PDF resumido listo para imprimir o repasar en el móvil.

## 4. Esqueletos de Código Base (Pragmáticos)

### `src/[extractor.py](http://extractor.py)` (Extracción limpia con PyMuPDF)

Python

```
import fitz  # PyMuPDF
import re

def extract_clean_text(pdf_path: str) -> str:
    """Extrae y limpia el texto de un PDF masivo eliminando ruido básico."""
    doc = fitz.open(pdf_path)
    full_text = []
    
    for page_num in range(len(doc)):
        page = doc[page_num]
        text = page.get_text("text")
        
        # Limpieza básica de patrones repetitivos (ej. números de página sueltos al inicio/fin de línea)
        cleaned_lines = []
        for line in text.split('\n'):
            line_stripped = line.strip()
            # Omitir líneas que parezcan numeración simple de página si es necesario
            if re.match(r'^\d{1,3}$', line_stripped):
                continue
            cleaned_lines.append(line_stripped)
            
        full_text.append(f"\n--- PÁGINA {page_num + 1} ---\n" + "\n".join(cleaned_lines))
        
    return "\n".join(full_text)

if __name__ == "__main__":
    print("Módulo de extracción cargado. Listo para procesar tochos.")
```