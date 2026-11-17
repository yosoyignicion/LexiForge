"""Módulo 4+: ciclo de examen — test tipo test JSON sobre chunks con cita.

Genera preguntas vía LLM local (JSON estricto con recuperación sucia), las
persiste con dedup única (doc, pregunta) y lleva contabilidad de aciertos.
La calidad premium: cada pregunta arrastra `cite` (breadcrumb+page) para
verificar contra el PDF: nada de respuestas sin trazabilidad.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .search_engine import SearchEngine
from .summarizer import OllamaClient

PROMPT_EXAM = """Eres un examinador opositor experto. A partir del CONTEXTO,
genera {n} preguntas tipo test de dificultad {dificultad}. Cada distractor
verosímil pero claramente incorrecto. La respuesta correcta SIEMPRE debe ser
verificable literalmente en el contexto.

CONTEXTO:
{ctx}

Devuelve EXCLUSIVAMENTE JSON válido (sin markdown, sin comentarios):
{{"questions":[{{"question":"…","options":["a","b","c","d"],"answer":0,"cite":"encabezado del fragmento"}}]}}
"""


@dataclass
class Question:
    id: int | None
    doc_id: int
    question: str
    options: list[str]
    answer: int
    cite: str
    n_seen: int = 0
    n_right: int = 0


def _extract_json(raw: str) -> dict:
    """LLMs sueltan ```json …``` o preámbulos: recupera primer objeto balanceado."""
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL)
    try:
        return json.loads(raw)  # camino limpio
    except json.JSONDecodeError:
        start = raw.index("{")
        depth, end = 0, -1
        for i, ch in enumerate(raw[start:], start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end == -1:
            raise
        return json.loads(raw[start:end + 1])


def parse_quiz(raw: str) -> list[dict]:
    questions = (_extract_json(raw).get("questions") or []) if raw.strip() else []
    out = []
    for q in questions:
        options = list(q.get("options") or [])
        answer = int(q.get("answer", -1))
        if not q.get("question") or len(options) < 2 or not 0 <= answer < len(options):
            continue  # pregunta inválida: se descarta, no rompe el lote
        out.append({"question": q["question"], "options": options,
                    "answer": answer, "cite": str(q.get("cite", ""))})
    return out


def generate_quiz(engine: SearchEngine, cli: OllamaClient, doc_id: int,
                  n: int = 5, dificultad: str = "media", seed_q: str = "") -> list[Question]:
    """Genera y PERSISTE n preguntas (dedup por pregunta en ese doc)."""
    ctx = engine.context_for(seed_q or "conceptos y artículos clave",
                             doc_id=doc_id, char_budget=8000)
    raw = cli.generate(PROMPT_EXAM.format(n=n, dificultad=dificultad, ctx=ctx))
    parsed = parse_quiz(raw)
    stored: list[Question] = []
    with engine.db:
        for q in parsed:
            if engine.db.execute(
                "SELECT 1 FROM exams WHERE doc_id = ? AND question = ?",
                (doc_id, q["question"])).fetchone():
                continue
            cur = engine.db.execute(
                "INSERT INTO exams (doc_id, question, options, answer, cite)"
                " VALUES (?,?,?,?,?)",
                (doc_id, q["question"], json.dumps(q["options"], ensure_ascii=False),
                 q["answer"], q["cite"]))
            stored.append(Question(cur.lastrowid, doc_id, q["question"],
                                   q["options"], q["answer"], q["cite"]))
    return stored


def pending_questions(engine: SearchEngine, doc_id: int, limit: int = 10) -> list[Question]:
    """Preguntas menos vistas primero; empate por menos aciertos."""
    rows = engine.db.execute(
        """SELECT * FROM exams WHERE doc_id = ?
           ORDER BY n_seen ASC, (n_right * 1.0 / max(n_seen,1)) ASC, id LIMIT ?""",
        (doc_id, limit)).fetchall()
    return [Question(r["id"], r["doc_id"], r["question"],
                     json.loads(r["options"]), r["answer"], r["cite"],
                     r["n_seen"], r["n_right"]) for r in rows]


def record_answer(engine: SearchEngine, question_id: int, correct: bool) -> None:
    with engine.db:
        engine.db.execute(
            "UPDATE exams SET n_seen = n_seen + 1,"
            " n_right = n_right + ? WHERE id = ?",
            (1 if correct else 0, question_id))


def stats(engine: SearchEngine, doc_id: int | None = None) -> dict:
    """Resumen de dominio: total, vistas, aciertos y dominio ponderado."""
    sql = ("""SELECT COUNT(*) total,
                     SUM(n_seen) seen, SUM(n_right) rights
              FROM exams""") + ("" if doc_id is None else " WHERE doc_id = ?")
    r = (engine.db.execute(sql, (doc_id,) if doc_id is not None else ()).fetchone())
    seen, right = r["seen"] or 0, r["rights"] or 0
    accuracy = round(right / seen, 2) if seen else 0.0
    if seen == 0:
        verdict = "Sin repeticiones todavía: genera un examen y rómpelo."
    elif accuracy >= 0.8:
        verdict = "Dominio alto: revisa solo lo pinchado."
    elif accuracy >= 0.5:
        verdict = "Zona media: repite el examen hasta estebrar >=80%."
    else:
        verdict = "Dominio flojo: re-estudia los breadcrumbs pinchados."
    return {"total": r["total"] or 0, "seen": seen, "right": right,
            "accuracy": accuracy, "verdict": verdict}
