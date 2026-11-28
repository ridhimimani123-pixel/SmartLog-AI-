"""Sentence-BERT embeddings with lazy loading and a content-addressed cache.

The model is only imported/loaded on first use, so unit tests and API routes that
never touch Stage 2 do not pay the torch import cost. Embeddings are cached by a
SHA-256 of (model name, every input text), which makes retraining idempotent and
lets ``train.py`` / ``evaluate.py`` reuse the same vectors without re-encoding.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Sequence

import numpy as np

__all__ = ["Embedder", "DEFAULT_MODEL", "EMBEDDING_DIM", "resolve_embedder"]

DEFAULT_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIM: int = 384
_CACHE_VERSION: str = "v1"


class Embedder:
    """Thin, deterministic wrapper around ``SentenceTransformer``."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        *,
        cache_dir: str | Path | None = None,
        batch_size: int = 64,
        device: str | None = None,
    ) -> None:
        self.model_name = model_name
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.batch_size = batch_size
        self.device = device
        self._model = None

    # ------------------------------------------------------------------ model
    @property
    def model(self):
        """Load ``SentenceTransformer`` on first access (torch import is slow)."""
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @property
    def dimension(self) -> int:
        if self._model is None:
            return EMBEDDING_DIM
        return int(self._model.get_sentence_embedding_dimension())

    # ------------------------------------------------------------------- cache
    def _cache_path(self, texts: Sequence[str]) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256()
        digest.update(_CACHE_VERSION.encode())
        digest.update(self.model_name.encode("utf-8"))
        for text in texts:
            digest.update(b"\x00")
            digest.update(text.encode("utf-8"))
        return self.cache_dir / f"{digest.hexdigest()[:40]}.npy"

    # ------------------------------------------------------------------ encode
    def encode(
        self,
        texts: Sequence[str],
        *,
        normalize: bool = True,
        use_cache: bool = True,
    ) -> np.ndarray:
        """Encode texts to a float32 ``(n, dim)`` array, L2-normalized by default."""
        items = [str(text) for text in texts]
        if not items:
            return np.zeros((0, EMBEDDING_DIM), dtype=np.float32)

        cache_path = self._cache_path(items) if use_cache else None
        if cache_path is not None and cache_path.exists():
            cached = np.load(cache_path)
            if cached.shape[0] == len(items):
                return np.asarray(cached, dtype=np.float32)

        vectors = self.model.encode(
            items,
            batch_size=self.batch_size,
            convert_to_numpy=True,
            normalize_embeddings=normalize,
            show_progress_bar=False,
        )
        result = np.asarray(vectors, dtype=np.float32)
        if cache_path is not None:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.save(cache_path, result)
        return result

    def encode_one(self, text: str, *, normalize: bool = True) -> np.ndarray:
        return self.encode([text], normalize=normalize)[0]


def resolve_embedder(embedder: object | None) -> object:
    """Allow tests to inject any object exposing ``encode``/``encode_one``."""
    if embedder is None:
        return Embedder()
    return embedder
