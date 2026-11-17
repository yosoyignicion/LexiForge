"""Módulo 4: resumen y preguntas vía motor local (Ollama) — sin dependencias.

Solo `urllib`: ni openai SDK ni httpx. Streaming NDJSON de Ollama parseado
a mano; si Ollama no está caído pero falla, se degrade a `disabled` con
afección clara. El prompt packing se hace con `SearchEngine.context_for`.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Iterator

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "mistral"


@dataclass
class OllamaClient:
    host: str = DEFAULT_HOST
    model: str = DEFAULT_MODEL
    options: dict | None = None  # p. ej. {"num_ctx": 8192, "temperature": 0.2}

    # ------------------------------ core ------------------------------------
    def generate(self, prompt: str, context: str | None = None,
                 stream: bool = False) -> str | Iterator[str]:
        """POST /api/generate. stream=False → str; stream=True → Iterator[str]."""
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": stream,
            **({"context": context} if context else {}),
            **({"options": self.options} if self.options else {}),
        }
        req = urllib.request.Request(
            f"{self.host}/api/generate",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        try:
            resp = urllib.request.urlopen(req, timeout=600)  # tochos: LLM tarda
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"Ollama no accesible en {self.host}: {e}") from e
        if not stream:
            body = json.loads(resp.read())
            resp.close()
            return body.get("response", "")
        return self._iter_stream(resp)

    @staticmethod
    def _iter_stream(resp) -> Iterator[str]:
        """Streaming NDJSON: rinde fragmentos según llegan."""
        for line in resp:
            if line.strip() and (piece := json.loads(line).get("response", "")):
                yield piece
        resp.close()

    def ask(self, question: str, context: str) -> str:
        """RAG: pregunta+contexto en un único prompt cerrado."""
        return self.generate(PROMPT_ASK.format(ctx=context, q=question),
                             stream=False)  # type: ignore[return-value]

    def summarize(self, doc_chunks: list[tuple[str, int, str]],
                  style: str = "esquema") -> Iterator[str] | str:
        """Map-reduce perezoso: summariza bloque a bloque concatenando."""
        if len("".join(b for *_r, b in doc_chunks)) < 12000:
            text = "\n\n".join(b for b in doc_chunks)
            return self.generate(PROMPT_SUMMARY.format(ctx=text, style=style),
                                 stream=True)
        return self._map_reduce(doc_chunks, style)

    def _map_reduce(self, doc_chunks: list[tuple[str, int, str]], style: str,
                    block_chars: int = 12000):
        """Chunk por bloques (map) y ficha final sintetizando los parciales."""
        grouped, cur, size = [], [], 0
        for *_meta, body in doc_chunks:  # orden garantizado por el motor
            cur.append(body)
            size += len(body)
            if size >= block_chars:
                grouped.append("\n\n".join(cur))
                cur, size = [], 0
        if cur:
            grouped.append("\n\n".join(cur))
        partials = [self.generate(PROMPT_MAP.format(chunk=g)).strip()  # type: ignore[union-attr]
                    for g in grouped]
        finale = "\n\n".join(partials)
        return self.generate(PROMPT_SUMMARY.format(ctx=finale, style=style), stream=True)


# ------------------------------ prompts -------------------------------------
PROMPT_ASK = """Eres un asistente de estudio y consulta para oposición/investigación.
Responde ÚNICAMENTE con información del contexto. Si no está, di que no consta
y sugiere qué término buscar. Cita el encabezado del fragmento (p.ej. «Art. 12»).

CONTEXTO:
{ctx}

PREGUNTA: {q}
RESPUESTA:"""

PROMPT_SUMMARY = """Analiza los siguientes fragmentos de un documento oficial
(ley/temario opositivo o paper académico) y genera una ficha de estudio en
Markdown, formato: {style}.
Estructura mínima: título breve, bullets de ideas clave, artículos/definiciones
citables con su encabezado, y 3 preguntas de repaso.

FRAGMENTOS:
{ctx}
"""

PROMPT_MAP = """Resume en 300 palabras máximo, mantén artículos cuyos números
aparecen, sin adiciones:

{chunk}
"""


@dataclass
class PromptKit:  # punto de extensión para "estilo" por proyecto op.
    ask: str = PROMPT_ASK
    summary: str = PROMPT_SUMMARY
    map: str = PROMPT_MAP


def probe(host: str = DEFAULT_HOST) -> bool:
    """¿Está Ollama vivo? Barato: GET /api/tags."""
    try:
        urllib.request.urlopen(f"{host}/api/tags", timeout=3).read()
        return True
    except (urllib.error.URLError, TimeoutError):
        return False
