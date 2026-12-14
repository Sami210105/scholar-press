"""
Shared SentenceTransformer instance for the Research Paper Analyser.

Loads the model once on first use to avoid duplicate loads across modules.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

# Single shared instance
_model: SentenceTransformer | None = None


def get_model() -> SentenceTransformer:
    """Get the shared SentenceTransformer instance (lazy init)."""
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer("all-MiniLM-L6-v2")
    return _model


def embed_texts(texts: list[str], show_progress_bar: bool = True):
    """Embed a list of texts using the shared model."""
    return get_model().encode(texts, show_progress_bar=show_progress_bar)


def embed_query(query: str):
    """Embed a single query."""
    return get_model().encode([query])[0]