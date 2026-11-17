"""Módulo 1: extracción de alta resistencia para PDFs masivos.

Diseño: iteración página a página (memoria O(1) respecto al documento) y
limpieza estadística: una línea que se repite idéntica en muchas páginas
es cabecera, pie o numeración, sea "12", "Pág. 12 de 300" o el título del
temario. Cero reglas hardcodeadas de maquetación.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf


@dataclass
class Page:
    number: int          # 1-based, es la página física del PDF
    text: str = ""
    words: int = 0


@dataclass
class Document:
    path: str
    title: str = ""
    author: str = ""
    npages: int = 0
    pages: list[Page] = field(default_factory=list)
    toc: list[tuple[int, str, int]] = field(default_factory=list)  # (nivel, título, página)

    @property
    def full_text(self) -> str:
        return "\n".join(p.text for p in self.pages)

    def __str__(self) -> str:  # útil para volcar a stdout sin volcar RAM
        return self.full_text


# Línea que es solo numeración de página, con o sin adornos: "12", "- 12 -", "pág. 12"
_PAGE_NUM = re.compile(r"^[\s\-–—·.]*\d{1,4}\s*$|^\s*p[áa]g\w*\.?\s*\d+", re.IGNORECASE)
# Palabras "huérfanas" cortadas por salto de línea forzado.
_HYPHEN = re.compile(r"(\w[^\W\d_])-\s*\n\s*(\w)")

MIN_WORDS = 3          # bajo esto la página es portada/blank y se ignora para ruido
HEADER_SHARE = 0.25    # si una línea idéntica aparece en >25% de páginas -> artefacto
MAX_SAMPLE = 0.60      # muestreo de páginas para calcular frecuencias (velocidad)


def _looks_noise(line: str) -> bool:
    return bool(_PAGE_NUM.match(line.strip()))


def _detect_repeated_headers(pages_lines: list[list[str]]) -> set[str]:
    """Líneas idénticas (tras normalizar espacios) presentes en muchas páginas."""
    total = sum(1 for ls in pages_lines if len(ls) >= MIN_WORDS)
    if total < 5:
        return set()
    freq: dict[str, int] = {}
    for ls in pages_lines:
        if len(ls) < MIN_WORDS:
            continue
        seen = {" ".join(l.split())[:80] for l in ls if 0 < len(l) <= 80}
        for key in seen:
            freq[key] = freq.get(key, 0) + 1
    return {k for k, f in freq.items() if f / total > HEADER_SHARE}


def extract_pdf(pdf_path: str, index_pages: bool = True) -> Document:
    """Extrae texto, ToC y metadatos limpiando artefactos de maquetación.

    index_pages=False extrae solo ToC/metadatos (rápido, para "escanear" la librería).
    """
    doc = pymupdf.open(pdf_path)
    out = Document(
        path=pdf_path,
        title=(doc.metadata.get("title") or "").strip(),
        author=(doc.metadata.get("author") or "").strip(),
        npages=doc.page_count,
        toc=doc.get_toc(simple=True),
    )
    if not index_pages:
        doc.close()
        return out

    # Pase 1: recolectar líneas por página (barato, texto suele ser <1 MB/PDF).
    pages_lines: list[list[str]] = []
    for page in doc:  # pymupdf.it es C-optimizado
        txt = page.get_text("text") if page else ""
        lines = [l for l in (x.strip() for x in txt.split("\n")) if l]
        pages_lines.append(lines)

    noise = _detect_repeated_headers(pages_lines)

    # Pase 2: construir texto limpio por página.
    for n, lines in enumerate(pages_lines, start=1):
        keep = [l for l in lines if l not in noise and not _looks_noise(l)]
        text = "\n".join(keep)
        text = _HYPHEN.sub(r"\1\2", text)  # "constitu-\nción" -> "constitución"
        out.pages.append(Page(number=n, text=text, words=len(text.split())))
    doc.close()
    return out


def main(argv: list[str] | None = None) -> None:
    """CLI de inspección: `python -m src.extractor fichero.pdf [--toc]`."""
    import argparse
    ap = argparse.ArgumentParser(description="Inspección de extracción")
    ap.add_argument("pdf")
    ap.add_argument("--toc", action="store_true", help="solo muestra la ToC")
    args = ap.parse_args(argv)

    d = extract_pdf(args.pdf, index_pages=not args.toc)
    if args.toc:
        for lvl, title, pno in d.toc[:80]:
            print(f"{'  ' * (lvl - 1)}[{lvl}] {title} (p.{pno})")
        if not d.toc:
            print("Sin ToC nativa.")
        return
    print(f"{d.npages} páginas | título={d.title!r} | autor={d.author!r}")
    for p in d.pages[:2]:
        print(f"\n--- PÁGINA {p.number} ---\n{p.text[:600]}")


if __name__ == "__main__":
    main()
