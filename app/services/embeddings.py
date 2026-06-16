"""Local embedding model. Loaded once and reused. Uses sentence-transformers
so the whole pipeline runs offline with no API costs (good fit for a
CPU-only laptop)."""

from __future__ import annotations

import threading

from ..config import get_settings

_settings = get_settings()
_model = None
_lock = threading.Lock()


def _get_model():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer(_settings.embedding_model)
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    model = _get_model()
    vectors = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
    return vectors.tolist()


def embed_query(text: str) -> list[float]:
    return embed_texts([text])[0]
