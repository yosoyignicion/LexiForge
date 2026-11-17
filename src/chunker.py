"""Módulo 2: troceado semántico para normativa y temarios españoles.

No corta por caracteres a ciegas: detecta la jerarquía (Título > Capítulo >
Sección > Artículo/Tema) y produce chunks con breadcrumb ("Título I >
CAPÍTULO II > Art. 5 — Plazos"), para que la búsqueda y el LLM conserven
trazabilidad. Si el texto no tiene estructura reconocible, cae a párrafos
con solapamiento.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace


@dataclass
class Chunk:
    kind: str          # titulo | capitulo | seccion | articulo | tema | parrafo
    breadcrumb: str    # ruta jerárquica completa, incluida la propia unidad
    page: int          # página (física) de inicio de la unidad
    text: str          # cuerpo, sin la línea de encabezado

    @property
    def banner(self) -> str:  # encabezado listo para indexar/crear prompt
        return f"{self.breadcrumb} (p.{self.page})"


# --- Encabezados normativos/académicos españoles ---------------------------
_TIT = re.compile(r"^TÍTULO\s+([IVXLCDM]+)\.?\s*(.*)$", re.IGNORECASE)
_CAP = re.compile(r"^CAPÍTULO\s+([IVXLCDM]+)\.?\s*(.*)$", re.IGNORECASE)
_SEC = re.compile(r"^Secci[óo]n\s+([IVXLCDM]+|\d+)\.?\s*(.*)$", re.IGNORECASE)
_ART = re.compile(r"^Art(?:ículo|\.)\s*(\d+)\s*[.\-–—·:]?\s*(.*)$", re.IGNORECASE)
_TEMA = re.compile(r"^(?:TEMA|Unidad)\s+(\d+)\s*[.:—·-]?\s*(.*)$", re.IGNORECASE)
_NUMSEC = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+\S")   # "3.2. Marco normativo"

_HEAD_KINDS = ((_TIT, "titulo"), (_CAP, "capitulo"), (_SEC, "seccion"),
               (_ART, "articulo"), (_TEMA, "tema"))

MIN_SECT_BODY = 40    # encabezado con menos cuerpo → se fusiona con el anterior
MIN_PARA_BODY = 150   # mínimo de chunk en modo párrafo
PARA_OVERLAP = 3      # últimas líneas arrastradas como contexto del siguiente
MAX_SPLIT = 6000      # cuerpo que supere esto se trocea duro
MAX_LABEL = 120


def chunk_text(pages: list[str]) -> list[Chunk]:
    """Trocea los textos por página en unidades semánticas."""
    return _chunk_structured(pages) if _has_structure(pages) else _chunk_paragraphs(pages)


def _iter_lines(pages: list[str]):
    """Rinde (línea, nº_página) con origen trazable."""
    for n, text in enumerate(pages, start=1):
        for line in text.split("\n"):
            if line.strip():
                yield line.strip(), n


def _has_structure(pages: list[str]) -> bool:
    """¿Hay suficientes encabezados para pagar el parseo estructurado?"""
    return sum(1 for line, _ in _iter_lines(pages) if _match_header(line)) >= 5


def _match_header(line: str) -> tuple[str, str] | None:
    """Devuelve (nivel, etiqueta) o None; el primer patrón que casa gana."""
    for pat, kind in _HEAD_KINDS:
        if pat.match(line):
            label = line if len(line) <= MAX_LABEL else line[:MAX_LABEL - 1] + "…"
            return kind, label
    if len(line) <= MAX_LABEL and _NUMSEC.match(line):
        return "seccion", line
    return None


def _chunk_structured(pages: list[str]) -> list[Chunk]:
    """Construye la jerarquía con una pila de niveles."""
    crumb: dict[str, str] = {}
    chunks: list[Chunk] = []
    buf: list[str] = []
    open_meta: tuple[str, str, int] | None = None

    def flush():
        if buf and open_meta:
            kind, breadcrumb, page = open_meta
            chunks.append(Chunk(kind, breadcrumb, page, "\n".join(buf).strip()))

    for line, pno in _iter_lines(pages):
        header = _match_header(line)
        if header is None:
            buf.append(line)
            continue
        flush()
        buf = []
        kind, label = header
        open_meta = (kind, _update_crumb(crumb, kind, label), pno)
    flush()
    return _pack(chunks)


def _update_crumb(crumb: dict[str, str], kind: str, label: str) -> str:
    """Actualiza la pila: cada nivel invalida a los inferiores."""
    if kind == "titulo":
        crumb |= {"titulo": label, "capitulo": "", "seccion": "", "articulo": ""}
    elif kind == "capitulo":
        crumb |= {"capitulo": label, "seccion": "", "articulo": ""}
    elif kind == "seccion":
        crumb |= {"seccion": label, "articulo": ""}
    elif kind == "tema":
        crumb.clear()
        crumb["tema"] = label
    else:
        crumb["articulo"] = label
    order = ("titulo", "capitulo", "seccion", "tema", "articulo")
    return " > ".join(crumb[k] for k in order if crumb.get(k)) or label


def _pack(chunks: list[Chunk]) -> list[Chunk]:
    """Encabezados casi vacíos → al chunk anterior; tochos → troceados duros."""
    packed: list[Chunk] = []
    for c in chunks:
        if packed and c.kind in ("articulo", "seccion") and len(c.text) < MIN_SECT_BODY:
            packed[-1].text += "\n" + c.text
            continue
        packed.extend(_split(c))
    return packed


def _split(c: Chunk) -> list[Chunk]:
    """Trocea cuerpo gigante conservando breadcrumb y página de inicio."""
    out, body = [], c.text
    while len(body) > MAX_SPLIT:
        cut = body.rfind("\n", MAX_SPLIT // 2, MAX_SPLIT)
        cut = cut + 1 if cut != -1 else MAX_SPLIT
        out.append(replace(c, text=body[:cut].rstrip()))
        body = body[cut:].lstrip()
    out.append(replace(c, text=body) if body else None)  # type: ignore[arg-type]
    return [chunk for chunk in out if chunk]


def _chunk_paragraphs(pages: list[str]) -> list[Chunk]:
    """Modo narrativo: acumula por párrafos y suelta al llegar a tamaño."""
    chunks: list[Chunk] = []
    block: list[str] = []
    block_page = 1

    def flush():
        nonlocal block
        if not block:
            return
        body = "\n".join(block).strip()
        if len(body) < MIN_PARA_BODY:
            return
        first = block[0][:MAX_LABEL]
        crumb = f"Bloque narrativo: {first}"
        chunks.extend(_split(Chunk("parrafo", crumb, block_page, body)))
        block = body.split("\n")[-PARA_OVERLAP:] if PARA_OVERLAP else []

    for n, text in enumerate(pages, start=1):
        had_text = False
        for line in text.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue
            if not block:
                block_page = n
            block.append(stripped)
            had_text = True
        if had_text and sum(map(len, block)) >= MIN_PARA_BODY:
            flush()
    flush()
    return chunks


if __name__ == "__main__":
    import sys
    from .extractor import extract_pdf
    d = extract_pdf(sys.argv[1])
    cs = chunk_text([p.text for p in d.pages])
    print(f"{len(cs)} chunks:")
    for c in cs[:15]:
        print(f"  [{c.kind}] {c.banner!r} — {len(c.text)} chars")
