"""
Scoring agent for JobHunter Pro.

Computes a semantic fit score between a job listing and the candidate profile
using cosine similarity of sentence-transformer embeddings, then classifies
the result into aprovada / revisao / descartada buckets.
"""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING, Any

from config.settings import (
    KEYWORDS_SENIOR,
    SCORE_APROVADO,
    SCORE_REVISAO_MIN,
)

if TYPE_CHECKING:
    from config.candidato import Candidato

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """
    Compute cosine similarity between two equal-length vectors.

    Both vectors are expected to be unit-norm (as produced by
    SentenceTransformer with ``normalize_embeddings=True``).
    In that case the dot product is numerically identical to cosine similarity,
    but we perform the full calculation for robustness.

    Returns a value in [-1, 1]; practically [0, 1] for semantic embeddings.
    """
    if len(vec_a) != len(vec_b):
        raise ValueError(
            f"Vector dimension mismatch: {len(vec_a)} vs {len(vec_b)}"
        )

    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    return dot / (norm_a * norm_b)


def _contains_senior_keywords(texto: str) -> bool:
    """Return True if the text contains any senior-level filter keyword."""
    texto_lower = texto.lower()
    return any(kw.lower() in texto_lower for kw in KEYWORDS_SENIOR)


# ---------------------------------------------------------------------------
# ScoringAgent
# ---------------------------------------------------------------------------


class ScoringAgent:
    """
    Calculates semantic fit scores between job listings and a candidate profile.

    Usage::

        agent = ScoringAgent()
        score = agent.calcular_score(descricao_vaga, perfil_texto)
        status = agent.classificar_score(score)
        resultado = agent.avaliar_vaga_completa(vaga_dict, candidato_obj)
    """

    def __init__(self) -> None:
        # Import lazily to avoid loading the heavy model at import time
        from ai.embeddings import get_embeddings_manager
        self._embeddings = get_embeddings_manager()

    # ------------------------------------------------------------------
    # Core scoring
    # ------------------------------------------------------------------

    def calcular_score(
        self,
        vaga_descricao: str,
        perfil_texto: str,
    ) -> float:
        """
        Compute a semantic fit score in [0, 1] between a job description
        and the candidate's profile text.

        Uses cosine similarity of 768-dim multilingual embeddings.

        Parameters
        ----------
        vaga_descricao:
            Full job listing text (title + description + requirements).
        perfil_texto:
            Candidate profile text (from ``Candidato.texto_completo_perfil()``).

        Returns
        -------
        float
            Score between 0.0 (no fit) and 1.0 (perfect fit).
        """
        if not vaga_descricao or not vaga_descricao.strip():
            logger.warning("calcular_score: empty job description; returning 0.0")
            return 0.0

        if not perfil_texto or not perfil_texto.strip():
            logger.warning("calcular_score: empty profile text; returning 0.0")
            return 0.0

        textos = [vaga_descricao, perfil_texto]
        try:
            embeddings = self._embeddings.gerar_embedding_batch(textos)
        except Exception as exc:
            logger.error("Failed to generate embeddings: %s", exc)
            return 0.0

        vec_vaga, vec_perfil = embeddings[0], embeddings[1]
        raw_score = _cosine_similarity(vec_vaga, vec_perfil)

        # Clamp to [0, 1] — cosine can theoretically be negative
        score = max(0.0, min(1.0, raw_score))
        logger.debug("Similarity score: %.4f", score)
        return round(score, 4)

    # ------------------------------------------------------------------
    # Classification
    # ------------------------------------------------------------------

    def classificar_score(self, score: float) -> str:
        """
        Map a numeric score to a status string.

        Thresholds (from settings):
            score >= SCORE_APROVADO (0.72)  → "aprovada"
            score >= SCORE_REVISAO_MIN (0.55) → "revisao"
            otherwise                        → "descartada"

        Parameters
        ----------
        score:
            Float in [0, 1] as returned by ``calcular_score``.

        Returns
        -------
        str
            One of: "aprovada", "revisao", "descartada".
        """
        if score >= SCORE_APROVADO:
            return "aprovada"
        if score >= SCORE_REVISAO_MIN:
            return "revisao"
        return "descartada"

    # ------------------------------------------------------------------
    # Full evaluation
    # ------------------------------------------------------------------

    def avaliar_vaga_completa(
        self,
        vaga: dict[str, Any],
        perfil: "Candidato",
    ) -> dict[str, Any]:
        """
        Run a full evaluation of a job listing against the candidate profile.

        This method:
        1. Builds a rich text representation of the job.
        2. Computes the semantic similarity score.
        3. Applies a senior-keyword penalty to avoid mismatched applications.
        4. Classifies the final score.
        5. Returns a structured result dict.

        Parameters
        ----------
        vaga:
            Dictionary with at least these keys (all optional except 'descricao'):
                titulo, empresa, descricao, requisitos, nivel, modalidade
        perfil:
            ``Candidato`` instance from ``config.candidato``.

        Returns
        -------
        dict with keys:
            score (float)    — final score in [0, 1]
            status (str)     — "aprovada" | "revisao" | "descartada"
            motivo (str)     — human-readable explanation
            eh_senior (bool) — True if senior keywords detected
            detalhes (dict)  — intermediate values for debugging
        """
        titulo = vaga.get("titulo", "")
        empresa = vaga.get("empresa", "")
        descricao = vaga.get("descricao", "")
        requisitos = vaga.get("requisitos", "")
        nivel_declarado = vaga.get("nivel", "")
        modalidade = vaga.get("modalidade", "")

        # Build a consolidated job text for embedding
        partes_vaga = filter(None, [titulo, empresa, nivel_declarado, modalidade, descricao, requisitos])
        texto_vaga_completo = "\n".join(partes_vaga)

        perfil_texto = perfil.texto_completo_perfil()

        # --- Semantic score ---
        score_base = self.calcular_score(texto_vaga_completo, perfil_texto)

        # --- Senior keyword check ---
        texto_para_filtro = f"{titulo} {descricao} {requisitos}".lower()
        eh_senior = _contains_senior_keywords(texto_para_filtro)

        score_final = score_base
        motivo_partes: list[str] = []

        if eh_senior:
            penalidade = 0.20
            score_final = max(0.0, score_base - penalidade)
            motivo_partes.append(
                f"Penalidade sênior aplicada (-{penalidade:.0%}): "
                "vaga parece exigir perfil sênior."
            )
            logger.info(
                "Senior penalty applied to '%s': %.4f → %.4f",
                titulo, score_base, score_final,
            )

        # --- Level consistency bonus ---
        nivel_lower = nivel_declarado.lower() if nivel_declarado else ""
        niveis_alvo_lower = [n.lower() for n in perfil.niveis]

        if any(n in nivel_lower for n in niveis_alvo_lower):
            bonus = 0.05
            score_final = min(1.0, score_final + bonus)
            motivo_partes.append(f"Bônus nível compatível (+{bonus:.0%}).")

        score_final = round(score_final, 4)
        status = self.classificar_score(score_final)

        # Build human-readable motivo
        status_descricoes = {
            "aprovada": f"Score {score_final:.0%} — vaga aprovada para candidatura automática.",
            "revisao": f"Score {score_final:.0%} — vaga requer revisão manual antes de candidatar.",
            "descartada": f"Score {score_final:.0%} — vaga descartada por baixa compatibilidade.",
        }
        motivo_partes.insert(0, status_descricoes[status])
        motivo = " ".join(motivo_partes)

        logger.info(
            "Avaliação '%s' @ '%s': score=%.4f status=%s eh_senior=%s",
            titulo, empresa, score_final, status, eh_senior,
        )

        return {
            "score": score_final,
            "status": status,
            "motivo": motivo,
            "eh_senior": eh_senior,
            "detalhes": {
                "score_base": score_base,
                "score_final": score_final,
                "penalidade_senior": 0.20 if eh_senior else 0.0,
                "nivel_declarado": nivel_declarado,
                "titulo": titulo,
                "empresa": empresa,
            },
        }


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

scoring_agent = ScoringAgent()

__all__ = ["ScoringAgent", "scoring_agent"]
