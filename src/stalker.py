"""Vigía de carpeta: ingesta automática sin bucles de red ni hilo extra.

Polling mtime+size (stdlib): detecta NUEVOS PDFs y CAMBIOS (re-descarga con
contenido nuevo). El dedup por huella del motor evita duplicar el índice:
mismo contenido en otro fichero → ignora; mismo path con otro contenido → re-forja.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from .search_engine import IndexResult, SearchEngine


@dataclass
class ScanReport:
    indexed: list[str] = field(default_factory=list)
    reindexed: list[str] = field(default_factory=list)
    duplicated: list[str] = field(default_factory=list)
    errored: list[tuple[str, str]] = field(default_factory=list)  # (path, err)
    ignored: list[str] = field(default_factory=list)              # sin cambios

    @property
    def noisy(self) -> bool:
        return bool(self.indexed or self.reindexed or self.duplicated or self.errored)

    @property
    def quiet(self) -> bool:
        return not self.noisy


def scan_dir(engine: SearchEngine, folder: str | Path = "data") -> ScanReport:
    """Un pase de vigilancia: forja los nuevos/changed; reporta lo demás."""
    rep = ScanReport()
    state = {r["path"]: (r["fsize"], r["mtime"]) for r in
             engine.db.execute("SELECT path, fsize, mtime FROM documents")}
    state.update(engine.alias_state())   # alias duplicados: silencio si igual
    for pdf in sorted(Path(folder).glob("*.pdf")):
        p = str(pdf)
        try:
            st = pdf.stat()
            if p in state and (st.st_size, st.st_mtime) == state[p]:
                rep.ignored.append(p)   # snapshot idéntico: sin trabajo
                continue
            r: IndexResult = engine.index_pdf(p)
            if r.action == "duplicate":
                engine.remember_alias(p, st.st_size, st.st_mtime)
        except Exception as exc:  # PDF corrupto: vigía sigue vivo
            rep.errored.append((p, repr(exc)))
            continue
        match r.action:
            case "indexed":
                rep.indexed.append(p)
            case "reindexed":
                rep.reindexed.append(p)
            case "duplicate":
                rep.duplicated.append(p)
    return rep


def watch(folder: str | Path = "data", every: int = 20,
          on_scan=None) -> None:
    """Bucle: scan → callback(reporte) → sleep. Ctrl+C lo corta limpio."""
    engine = SearchEngine()
    while True:
        rep = scan_dir(engine, folder)
        if on_scan:
            on_scan(rep)
        elif rep.noisy:
            print(f"[vigil] +{len(rep.indexed)} nuevos ~{len(rep.reindexed)} cambios"
                  f" ={len(rep.duplicated)} dups x{len(rep.errored)} error")
        time.sleep(every)
