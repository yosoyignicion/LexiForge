"""CLI de LexiForge premium: forja, busca (híbrido si hay vectores), pregunta,
ficha, exporta y vigila. Todo local.

Ejemplos:
  .venv/bin/python -m src.cli forja data/*.pdf        # dedup por huella
  .venv/bin/python -m src.cli docs
  .venv/bin/python -m src.cli busca "plazo subsanación" --doc 1
  .venv/bin/python -m src.cli vectorizar 1            # embeddings Ollama
  .venv/bin/python -m src.cli pregunta "¿qué es visto bueno?" --doc 1
  .venv/bin/python -m src.cli ficha 1                 # .md + .epub
  .venv/bin/python -m src.cli examen 1 --n 5          # test interactivo
  .venv/bin/python -m src.cli estatus 1               # dominio por doc
  .venv/bin/python -m src.cli vigil data --cada 20    # vigía de carpeta
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .search_engine import SearchEngine
from .summarizer import DEFAULT_MODEL, OllamaClient, probe

DB = "outputs/lexiforge.db"
HOST = "http://localhost:11434"


def _engine() -> SearchEngine:
    return SearchEngine(DB)


def _client_or_die(host: str, model: str) -> OllamaClient:
    if not probe(host):
        sys.exit(f"Ollama no responde en {host}: arranca `ollama serve`.")
    return OllamaClient(host, model)


# ------------------------------ cmd: forja ---------------------------------
def cmd_forja(a: argparse.Namespace) -> None:
    eng = _engine()
    for pdf in a.pdfs:
        r = eng.index_pdf(pdf)
        verbo = {"indexed": "✓ forjado", "reindexed": "↻ re-forjado",
                 "duplicate": "≡ duplicado (huella ya en índice)"}[r.action]
        print(f"{verbo}: {r.chunks} chunks · {pdf}")


def cmd_docs(a: argparse.Namespace) -> None:
    eng = _engine()
    docs = eng.docs()
    if not docs:
        sys.exit("Librería vacía: forja algo primero (`forja data/*.pdf`).")
    nvec = eng.db.execute("SELECT COUNT(*) c FROM vectors").fetchone()["c"]
    for d in docs:
        print(f"[{d['id']}] {Path(d['path']).name} — {d['npages']}p · "
              f"{d['nchunks']} chunks · vectores={'sí' if nvec else 'no'} · "
              f"{d['title'] or 'sin título'}")


# ------------------------------ cmd: busca ---------------------------------
def cmd_busca(a: argparse.Namespace) -> None:
    from .vectors import OllamaEmbeddings, hybrid_search
    eng = _engine()
    emb = None
    if a.hybrid and eng.has_vectors(a.doc):
        if probe(HOST):
            emb = OllamaEmbeddings(HOST)
    hits = hybrid_search(eng, emb, a.query, doc_id=a.doc, limit=a.limit) \
        if emb else eng.search(a.query, doc_id=a.doc, kind=a.kind, limit=a.limit)
    if not hits:
        sys.exit("Sin resultados (los diacríticos da igual; revisa el término).")
    for h in hits:
        s = f"{h.score:.2f}" if h.source == "hibrido" else f"{h.score:.3f}"
        print(f"· [{h.kind} p.{h.page}|{h.source}] {Path(h.doc_path).name} ({s})")
        print(f"    {h.banner}")
        print(f"    {h.snippet[:200]}")


# ------------------------------ cmd: vectorizar ----------------------------
def cmd_vectorizar(a: argparse.Namespace) -> None:
    from .vectors import OllamaEmbeddings, vectorize_doc
    eng = _engine()
    if not probe(HOST):
        sys.exit(f"Ollama caído ({HOST}): arranca `ollama serve` y ten "
                 f"'nomic-embed-text' (`ollama pull nomic-embed-text`).")
    emb = OllamaEmbeddings(HOST)
    ids = [a.doc] if a.doc else [d["id"] for d in eng.docs()]
    for i in ids:
        n = vectorize_doc(eng, emb, i)
        print(f"✓ doc {i}: {n} vectores almacenados")


# ------------------------------ cmd: pregunta ------------------------------
def cmd_pregunta(a: argparse.Namespace) -> None:
    from .vectors import OllamaEmbeddings, hybrid_search
    eng = _engine()
    cli = _client_or_die(a.host or HOST, a.model)
    vec = None
    if eng.has_vectors(a.doc) and probe(HOST):
        try:
            vec = OllamaEmbeddings(HOST).embed([a.query])[0]
        except RuntimeError:
            vec = None
    ctx = eng.context_for(a.query, doc_id=a.doc, char_budget=a.ctx, vec=vec)
    print(cli.ask(a.query, ctx))


# ------------------------------ cmd: ficha ---------------------------------
def cmd_ficha(a: argparse.Namespace) -> None:
    from .exporter import export_ficha
    eng = _engine()
    cli = _client_or_die(a.host or HOST, a.model)
    partes = eng.chunk_text_by_doc(a.doc)
    if not partes:
        sys.exit(f"Doc {a.doc} sin chunks: reforja el PDF.")
    doc = eng.db.execute("SELECT title, path FROM documents WHERE id = ?",
                         (a.doc,)).fetchone()
    titulo = doc["title"] or Path(doc["path"]).stem
    result = cli.summarize(partes, style=a.estilo)
    md = result if isinstance(result, str) else "".join(result)  # streaming
    md_path, epub_path = export_ficha(f"# {titulo}\n\n{md}", titulo)
    print(f"✓ {md_path}\n✓ {epub_path}")


# ------------------------------ cmd: examen --------------------------------
def cmd_examen(a: argparse.Namespace) -> None:
    from .examiner import (generate_quiz, pending_questions,
                           record_answer, stats)
    eng = _engine()
    cli = _client_or_die(a.host or HOST, a.model)
    if a.de_nuevo:
        qs = generate_quiz(eng, cli, a.doc, n=a.n, dificultad=a.dificultad)
        print(f"✓ {len(qs)} preguntas nuevas generadas (dedup aplicado).")
    pendientes = pending_questions(eng, a.doc, limit=a.n)
    if not pendientes:
        sys.exit("Sin preguntas: usa `examen 1 --n 5 --de-nuevo` para forjarlas.")
    correctas = 0
    for i, q in enumerate(pendientes, start=1):
        print(f"\n[{i}/{len(pendientes)}] {q.question}   ({q.cite})")
        for j, op in enumerate(q.options, start=1):
            print(f"   {j}) {op}")
        try:
            eleccion = int(input("→ número (0 = mostrar y pasar): "))
        except (ValueError, EOFError):
            continue
        if eleccion == 0:
            print(f"   correcta: {q.answer + 1}) {q.options[q.answer]}")
            record_answer(eng, q.id, False)
            continue
        ok = (eleccion - 1) == q.answer
        correctas += ok
        record_answer(eng, q.id, ok)
        print("   ✓" if ok else f"   ✗ correcta: {q.options[q.answer]}")
    s = stats(eng, a.doc)
    print(f"\nCiclo: {correctas}/{len(pendientes)} · "
          f"dominio doc: {s['right']}/{s['seen']} ({s['accuracy']:.0%}) — "
          f"{s['verdict']}")


def cmd_estatus(a: argparse.Namespace) -> None:
    from .examiner import stats
    eng = _engine()
    s = stats(eng, None if a.doc is None else a.doc)
    print(f"{s['right']}/{s['seen']} aciertos ({s['accuracy']:.0%}) de "
          f"{s['total']} preguntas — {s['verdict']}")


# ------------------------------ cmd: vigil ---------------------------------
def cmd_vigil(a: argparse.Namespace) -> None:
    from .stalker import scan_dir, watch
    eng = _engine()
    if a.veces == 0:
        rep = scan_dir(eng, a.dir)
        verbos = [("nuevos", rep.indexed), ("cambios", rep.reindexed),
                  ("duplicados", rep.duplicated), ("sin cambios", rep.ignored),
                  ("errores", [e[0] for e in rep.errored])]
        for nombre, lista in verbos:
            for p in lista:
                print(f"{nombre}: {p}")
        return
    watch(a.dir, every=a.cada)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lexiforge", description="LexiForge: motor local anti-paywall")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("forja", help="ingesta e indexación (dedup por huella)")
    p.add_argument("pdfs", nargs="+")
    p.set_defaults(fn=cmd_forja)

    p = sub.add_parser("docs", help="listado de la librería")
    p.set_defaults(fn=cmd_docs)

    p = sub.add_parser("busca", help="BM25 o híbrido si hay vectores")
    p.add_argument("query")
    p.add_argument("--doc", type=int, default=None)
    p.add_argument("--kind")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--hybrid", action="store_true", help="mezcla RRF con vectores")
    p.set_defaults(fn=cmd_busca)

    p = sub.add_parser("vectorizar", help="embeddings de un doc (o todos)")
    p.add_argument("doc", type=int, nargs="?", default=None)
    p.set_defaults(fn=cmd_vectorizar)

    p = sub.add_parser("pregunta", help="RAG contra Ollama")
    p.add_argument("query")
    p.add_argument("--doc", type=int, default=None)
    p.add_argument("--ctx", type=int, default=8000)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--host")
    p.set_defaults(fn=cmd_pregunta)

    p = sub.add_parser("ficha", help="ficha → .md + .epub")
    p.add_argument("doc", type=int)
    p.add_argument("estilo", nargs="?", default="esquema")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--host")
    p.set_defaults(fn=cmd_ficha)

    p = sub.add_parser("examen", help="ciclo de examen interactivo")
    p.add_argument("doc", type=int)
    p.add_argument("--n", type=int, default=5)
    p.add_argument("--dificultad", default="media")
    p.add_argument("--de-nuevo", action="store_true")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--host")
    p.set_defaults(fn=cmd_examen)

    p = sub.add_parser("estatus", help="dominio de repaso (stats exams)")
    p.add_argument("doc", type=int, nargs="?", default=None)
    p.set_defaults(fn=cmd_estatus)

    p = sub.add_parser("vigil", help="vigía de carpeta (ingesta automática)")
    p.add_argument("dir", nargs="?", default="data")
    p.add_argument("--cada", type=int, default=20)
    p.add_argument("--veces", type=int, default=1, help="0 = solo un escaneo")
    p.set_defaults(fn=cmd_vigil)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
