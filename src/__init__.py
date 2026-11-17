"""LexiForge PDF: motor local anti-paywall para opositores e investigadores."""

from .extractor import extract_pdf
from .chunker import chunk_text
from .search_engine import SearchEngine

__all__ = ["extract_pdf", "chunk_text", "SearchEngine"]
