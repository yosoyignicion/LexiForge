"""Interfaz local premium (Streamlit): buscar, chatear, examinar, forjar.

Ejecución: .venv/bin/streamlit run src/app.py
Diseño: CSS a medida, métricas en cabecera, tarjetas de resultados, examen
interactivo con dominio ponderado y export .md/.epub. Todo en local.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # streamlit corre el script sin paquete
from src.search_engine import SearchEngine
from src.summarizer import DEFAULT_MODEL, PROMPT_ASK, OllamaClient, probe

st.set_page_config(page_title="LexiForge", page_icon="⚒", layout="wide")

DB = "outputs/lexiforge.db"
HOST = "http://localhost:11434"
KINDS = ["", "articulo", "titulo", "capitulo", "tema", "seccion", "parrafo"]

CSS = """
<style>
.block-container{padding-top:1.6rem;max-width:1200px}
h1{letter-spacing:-.6px;color:#15234d}
.stTabs [data-baseweb="tab"]{font-size:1.02rem;padding:8px 18px}
.lexi-hit{border:1px solid #e8e8ef;border-radius:12px;padding:.75rem 1rem;margin:.4rem 0;background:#fdfdfd}
.lexi-hit small{color:#8a8a93}
.partner-metric .stMetricValue{color:#2b3a67}
</style>
"""


def engine() -> SearchEngine:
    # conexión por sesión: sqlite no comparte conexión entre sesiones/searches
    if "eng" not in st.session_state:
        st.session_state.eng = SearchEngine(DB)
    return st.session_state.eng


def sidebar(eng: SearchEngine) -> tuple[int | None, bool, str]:
    with st.sidebar:
        st.markdown("## ⚙ Motor")
        model = st.text_input("Modelo Ollama", DEFAULT_MODEL)
        ollama_ok = probe(HOST)
        st.caption(f"Ollama {'🟢 vivo' if ollama_ok else '🔴 caído'}")
        st.divider()
        st.markdown("## 📚 Librería")
        docs = eng.docs()
        sel = {f"{d['id']} · {Path(d['path']).name}": d["id"] for d in docs}
        sel["Toda la librería"] = None
        opciones = list(sel)
        doc_label = st.radio("Documento", opciones, index=len(opciones) - 1)
        doc_id = sel[doc_label]
        st.divider()
        st.markdown("## 🔨 Forja")
        nuevos = st.file_uploader("PDFs al índice", type="pdf",
                                  accept_multiple_files=True)
        if nuevos and st.button("Indexar", type="primary"):
            for f in nuevos:
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as t:
                    t.write(f.getbuffer())
                try:
                    r = eng.index_pdf(t.name)
                    msg = {"indexed": f"✓ {f.name}: {r.chunks} chunks",
                           "reindexed": f"↻ {f.name}: {r.chunks} chunks",
                           "duplicate": f"≡ {f.name}: duplicado (huella)"}[r.action]
                    st.toast(msg, icon=r.action[0])
                except (RuntimeError, ValueError) as exc:
                    st.error(f"{f.name}: {exc}")
        if doc_id is not None:
            if st.button("🧠 Vectorizar este doc"):
                from src.vectors import OllamaEmbeddings, vectorize_doc
                if not ollama_ok:
                    st.error("Necesita Ollama vivo.")
                else:
                    n = vectorize_doc(eng, OllamaEmbeddings(HOST), doc_id)
                    st.toast(f"{n} vectores", icon="🧠")
    return ollama_ok, doc_id, model


def tab_buscar(eng: SearchEngine, doc_id: int | None) -> None:
    c1, c2 = st.columns([4, 2])
    q = c1.text_input("Buscar en el corpus…", placeholder="plazo de subsanación …",
                      label_visibility="collapsed")
    col = c2.selectbox("Tipo", KINDS, label_visibility="collapsed")
    if q:
        hits = eng.search(q, doc_id=doc_id, kind=col or None, limit=15)
        st.caption(f"{len(hits)} resultados · diacrítico‑agnóstico")
        for h in hits:
            st.markdown(
                f"""<div class="lexi-hit"><b>[{h.kind}]</b> {h.banner}
                <br><small>{h.snippet}</small><br>
                <small>bm25 {h.score:.2f}</small></div>""",
                unsafe_allow_html=True)


def tab_chat(eng: SearchEngine, doc_id: int | None, ollama_ok: bool, model: str) -> None:
    for pregunta, respuesta in st.session_state.get("chat", []):
        with st.chat_message("user"):
            st.markdown(pregunta)
        with st.chat_message("assistant"):
            st.markdown(respuesta)
    if msg := st.chat_input("Pregunta sobre el corpus…"):
        if not ollama_ok:
            st.error("Ollama caído: `ollama serve` y p.ej. `ollama pull mistral`.")
            return
        ctx = eng.context_for(msg, doc_id=doc_id)
        cli = OllamaClient(HOST, model)
        with st.chat_message("assistant"):
            prompt = PROMPT_ASK.format(ctx=ctx, q=msg)
            texto = st.write_stream(cli.generate(prompt, stream=True))
        st.session_state.setdefault("chat", []).append((msg, texto))


def tab_ficha(eng: SearchEngine, doc_id: int | None, ollama_ok: bool, model: str) -> None:
    if doc_id is None:
        st.info("Elige un documento concreto en la barra lateral.")
        return
    if st.button("⚒ Destilar ficha de estudio", type="primary"):
        from src.exporter import export_ficha
        cli = OllamaClient(HOST, model)
        partes = eng.chunk_text_by_doc(doc_id)
        if not partes:
            st.warning("Doc sin chunks.")
            return
        doc = eng.db.execute("SELECT title, path FROM documents WHERE id = ?",
                             (doc_id,)).fetchone()
        titulo = doc["title"] or Path(doc["path"]).stem
        with st.spinner("Destilando el tocho…"):
            result = cli.summarize(partes, style="esquema")
            md = result if isinstance(result, str) else "".join(result)
        st.markdown(md)
        md_path, epub_path = export_ficha(f"# {titulo}\n\n{md}", titulo)
        c1, c2 = st.columns(2)
        c1.download_button("⬇ Markdown", Path(md_path).read_text(encoding="utf-8"),
                           file_name=Path(md_path).name, type="primary")
        c2.download_button("📖 EPUB (móvil)", Path(epub_path).read_bytes(),
                           file_name=Path(epub_path).name)


def tab_examen(eng: SearchEngine, doc_id: int | None, ollama_ok: bool, model: str) -> None:
    from src.examiner import (generate_quiz, pending_questions, record_answer, stats)
    if doc_id is None:
        st.info("Elige un documento para examinarte de él.")
        return
    c1, c2, c3 = st.columns([1, 2, 2])
    n = c1.number_input("Nº preguntas", 3, 15, 5)
    dificil = c2.select_slider("Dificultad", ["fácil", "media", "dificil"], "media")
    regenerar = c3.button("🎯 Generar nuevas")
    if regenerar:
        if not ollama_ok:
            st.error("Ollama caído."); return
        cli = OllamaClient(HOST, model)
        with st.spinner("Escribiendo test…"):
            qs = generate_quiz(eng, cli, doc_id, n=n, dificultad=dificil)
        st.toast(f"{len(qs)} preguntas nuevas", icon="🎯")
        st.rerun() if qs else st.info("Conclusiones ya en el banco (dedup).")

    pendientes = pending_questions(eng, doc_id, limit=int(n))
    if not pendientes:
        st.caption("Banco vacío: pulsa 🎯 Generar nuevas.")
        return
    with st.form("examen"):
        respuestas = []
        for i, q in enumerate(pendientes, start=1):
            st.markdown(f"**{i}. {q.question}**  \n`{q.cite}`")
            respuestas.append(st.radio("Elige:", q.options, index=None, key=f"q{q.id}"))
        if st.form_submit_button("Corregir", type="primary"):
            aciertos = 0
            for q, resp in zip(pendientes, respuestas):
                if resp is None:
                    continue
                ok = q.options.index(resp) == q.answer
                record_answer(eng, q.id, ok)
                aciertos += ok
            s = stats(eng, doc_id)
            st.success(f"Acertadas {aciertos}/{len(respuestas)} · "
                       f"dominio {s['right']}/{s['seen']} ({s['accuracy']:.0%}) — {s['verdict']}")
            st.session_state.pop("chat", None)


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    eng = engine()
    st.title("⚒ LexiForge")
    st.caption("Motor local anti‑paywall · SQLite+FTS5 · Ollama · sin límites de páginas")

    ollama_ok, doc_id, model = sidebar(eng)
    nvec = eng.db.execute("SELECT COUNT(*) c FROM vectors").fetchone()["c"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Documentos", len(eng.docs()))
    m2.metric("Chunks", sum(d["nchunks"] for d in eng.docs()))
    m3.metric("Vectores", nvec)
    m4.metric("Ollama", "🟢 vivo" if ollama_ok else "🔴 caído")
    st.divider()

    tb, tq, tf, te = st.tabs(["🔎 Búsqueda", "💬 Preguntar", "📋 Ficha", "🎓 Examen"])
    with tb:
        tab_buscar(eng, doc_id)
    with tq:
        tab_chat(eng, doc_id, ollama_ok, model)
    with tf:
        tab_ficha(eng, doc_id, ollama_ok, model)
    with te:
        tab_examen(eng, doc_id, ollama_ok, model)


if __name__ == "__main__":
    main()
