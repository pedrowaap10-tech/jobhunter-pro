"""
Sentence-Transformers embeddings manager for JobHunter Pro.

Uses a singleton pattern with lazy model loading so the heavy model
download / initialisation only happens the first time an embedding is requested.
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer as _STModel

from config.settings import EMBEDDING_DIM, EMBEDDING_MODEL

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------


class EmbeddingsManager:
    """
    Lazy-loading wrapper around a SentenceTransformer model.

    The model is loaded on first use (thread-safe) and reused for the
    lifetime of the process.

    Usage::

        mgr = EmbeddingsManager.get_instance()
        vector = mgr.gerar_embedding("texto aqui")
        vectors = mgr.gerar_embedding_batch(["texto 1", "texto 2"])
    """

    _instance: "EmbeddingsManager | None" = None
    _lock: threading.Lock = threading.Lock()

    def __init__(self) -> None:
        self._model: "_STModel | None" = None
        self._model_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Singleton access
    # ------------------------------------------------------------------

    @classmethod
    def get_instance(cls) -> "EmbeddingsManager":
        """Return (or create) the process-wide singleton instance."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    # ------------------------------------------------------------------
    # Lazy model loader
    # ------------------------------------------------------------------

    @property
    def model(self) -> "_STModel":
        """Return the loaded SentenceTransformer model, loading it on first access."""
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    logger.info(
                        "Loading SentenceTransformer model '%s' — this may take a moment…",
                        EMBEDDING_MODEL,
                    )
                    try:
                        from sentence_transformers import SentenceTransformer
                        self._model = SentenceTransformer(EMBEDDING_MODEL)
                        logger.info(
                            "Model '%s' loaded successfully. "
                            "Expected embedding dim: %d.",
                            EMBEDDING_MODEL,
                            EMBEDDING_DIM,
                        )
                    except ImportError as exc:
                        raise ImportError(
                            "sentence-transformers is not installed. "
                            "Run: pip install sentence-transformers"
                        ) from exc
                    except Exception as exc:
                        logger.error("Failed to load embedding model: %s", exc)
                        raise
        return self._model  # type: ignore[return-value]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def gerar_embedding(self, texto: str) -> list[float]:
        """
        Encode a single text string into a 768-dimensional embedding vector.

        Parameters
        ----------
        texto:
            Input text to embed.

        Returns
        -------
        list[float]
            Embedding vector of length EMBEDDING_DIM (768).
        """
        if not texto or not texto.strip():
            logger.warning("gerar_embedding received empty text; returning zero vector.")
            return [0.0] * EMBEDDING_DIM

        texto_normalizado = _normalise(texto)
        embedding = self.model.encode(
            texto_normalizado,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        result: list[float] = embedding.tolist()

        if len(result) != EMBEDDING_DIM:
            logger.warning(
                "Unexpected embedding dim %d (expected %d).",
                len(result), EMBEDDING_DIM,
            )

        return result

    def gerar_embedding_batch(
        self,
        textos: list[str],
        batch_size: int = 32,
    ) -> list[list[float]]:
        """
        Encode a list of texts into embedding vectors in a single batched call.

        Parameters
        ----------
        textos:
            List of input strings.
        batch_size:
            Number of texts processed at once by the model.

        Returns
        -------
        list[list[float]]
            One 768-dimensional vector per input text (same order).
        """
        if not textos:
            return []

        normalized = [_normalise(t) if t and t.strip() else "" for t in textos]

        # Replace empty strings with a placeholder so the model doesn't choke
        safe = [t if t else " " for t in normalized]

        logger.info("Generating embeddings for %d texts (batch_size=%d).", len(safe), batch_size)

        embeddings = self.model.encode(
            safe,
            batch_size=batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=len(safe) > 50,
        )

        results: list[list[float]] = []
        for i, (original, vec) in enumerate(zip(textos, embeddings)):
            if not original or not original.strip():
                results.append([0.0] * EMBEDDING_DIM)
            else:
                results.append(vec.tolist())

        return results

    def dimensao(self) -> int:
        """Return the embedding dimension of the loaded model."""
        return int(self.model.get_sentence_embedding_dimension())

    def unload(self) -> None:
        """Release the model from memory (useful in memory-constrained environments)."""
        with self._model_lock:
            if self._model is not None:
                del self._model
                self._model = None
                logger.info("Embedding model unloaded from memory.")


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _normalise(texto: str) -> str:
    """
    Light normalisation: collapse whitespace, strip leading/trailing spaces.
    Keeps accents and special chars intact (multilingual model handles them).
    """
    import re
    return re.sub(r"\s+", " ", texto).strip()


# ---------------------------------------------------------------------------
# Module-level singleton accessor (convenience)
# ---------------------------------------------------------------------------

def get_embeddings_manager() -> EmbeddingsManager:
    """Return the global EmbeddingsManager singleton."""
    return EmbeddingsManager.get_instance()


__all__ = ["EmbeddingsManager", "get_embeddings_manager"]
