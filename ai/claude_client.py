"""
Anthropic Claude client for JobHunter Pro.

Provides:
- Cover-letter generation
- Job-listing analysis (level, requirements, senior flag)
- Form-question answering during automated application flows

All public methods are async and include retry logic with exponential back-off.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import anthropic
from anthropic import APIConnectionError, APIStatusError, RateLimitError

from config.settings import ANTHROPIC_API_KEY, CLAUDE_MODEL

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 2.0          # seconds; doubles each retry
_CARTA_MAX_TOKENS = 512
_ANALISE_MAX_TOKENS = 512
_FORM_MAX_TOKENS = 256

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _build_client() -> anthropic.AsyncAnthropic:
    if not ANTHROPIC_API_KEY:
        raise ValueError(
            "ANTHROPIC_API_KEY is not set. "
            "Add it to your .env file or environment variables."
        )
    return anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)


# ---------------------------------------------------------------------------
# Main client class
# ---------------------------------------------------------------------------


class ClaudeClient:
    """
    Thin async wrapper around the Anthropic Messages API.

    Instantiate once at module level and reuse across the application::

        claude = ClaudeClient()
        carta = await claude.gerar_carta_apresentacao(...)
    """

    def __init__(self) -> None:
        self._client: anthropic.AsyncAnthropic = _build_client()
        self._model: str = CLAUDE_MODEL

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _call_with_retry(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int,
        temperature: float = 0.7,
    ) -> str:
        """
        Call the Messages API with automatic retry on transient errors.

        Returns the text content of the first assistant message.
        Raises on permanent failures after _MAX_RETRIES attempts.
        """
        import asyncio

        last_exc: Exception | None = None
        delay = _RETRY_BASE_DELAY

        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                response = await self._client.messages.create(
                    model=self._model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                )
                # Extract plain text from the first content block
                text_blocks = [
                    block.text
                    for block in response.content
                    if hasattr(block, "text")
                ]
                return "\n".join(text_blocks).strip()

            except RateLimitError as exc:
                logger.warning(
                    "Rate-limit hit (attempt %d/%d). Waiting %.1fs…",
                    attempt, _MAX_RETRIES, delay,
                )
                last_exc = exc
                await asyncio.sleep(delay)
                delay *= 2

            except APIConnectionError as exc:
                logger.warning(
                    "Connection error (attempt %d/%d): %s. Waiting %.1fs…",
                    attempt, _MAX_RETRIES, exc, delay,
                )
                last_exc = exc
                await asyncio.sleep(delay)
                delay *= 2

            except APIStatusError as exc:
                # 5xx → retry; 4xx (except 429) → fail immediately
                if exc.status_code >= 500:
                    logger.warning(
                        "Server error %d (attempt %d/%d). Waiting %.1fs…",
                        exc.status_code, attempt, _MAX_RETRIES, delay,
                    )
                    last_exc = exc
                    await asyncio.sleep(delay)
                    delay *= 2
                else:
                    logger.error("Anthropic API client error %d: %s", exc.status_code, exc)
                    raise

        logger.error("All %d retry attempts failed.", _MAX_RETRIES)
        raise last_exc  # type: ignore[misc]

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def gerar_carta_apresentacao(
        self,
        vaga_titulo: str,
        empresa: str,
        descricao_vaga: str,
        perfil_texto: str,
    ) -> str:
        """
        Generate a personalised cover letter for the given job.

        Parameters
        ----------
        vaga_titulo:
            Job title (e.g. "Desenvolvedor Python Júnior").
        empresa:
            Company name.
        descricao_vaga:
            Full job description / requirements text.
        perfil_texto:
            Candidate profile text (from ``Candidato.texto_completo_perfil()``).

        Returns
        -------
        str
            Cover letter in Brazilian Portuguese, ready to paste into a form.
        """
        system = (
            "Você é um especialista em recrutamento e redação profissional brasileira. "
            "Seu objetivo é escrever cartas de apresentação concisas, autênticas e persuasivas "
            "para vagas de tecnologia. Escreva sempre em português do Brasil, tom profissional "
            "mas humano. Máximo 3 parágrafos curtos."
        )

        user = (
            f"Escreva uma carta de apresentação para a vaga abaixo.\n\n"
            f"VAGA: {vaga_titulo}\n"
            f"EMPRESA: {empresa}\n\n"
            f"DESCRIÇÃO DA VAGA:\n{descricao_vaga[:1500]}\n\n"
            f"PERFIL DO CANDIDATO:\n{perfil_texto[:1500]}\n\n"
            "Instruções:\n"
            "- Máximo 3 parágrafos\n"
            "- Destaque as habilidades mais relevantes para esta vaga\n"
            "- Mencione 1-2 projetos pessoais quando pertinente\n"
            "- NÃO use saudações genéricas como 'Prezado(a) recrutador(a)'\n"
            "- Termine com uma frase de encerramento natural\n"
            "- Não inclua dados de contato (serão adicionados automaticamente)"
        )

        logger.info("Generating cover letter for '%s' at '%s'.", vaga_titulo, empresa)
        carta = await self._call_with_retry(
            system=system,
            user=user,
            max_tokens=_CARTA_MAX_TOKENS,
            temperature=0.75,
        )
        logger.debug("Cover letter generated (%d chars).", len(carta))
        return carta

    # ------------------------------------------------------------------

    async def analisar_vaga(self, descricao: str) -> dict[str, Any]:
        """
        Analyse a job description and extract structured metadata.

        Returns
        -------
        dict with keys:
            nivel (str)                   — e.g. "Júnior", "Pleno", "Sênior"
            requisitos_principais (list)  — up to 8 key requirements
            eh_senior (bool)              — True if the role targets senior engineers
        """
        system = (
            "Você é um analista de vagas de emprego especializado em tecnologia brasileira. "
            "Responda SEMPRE com um objeto JSON válido, sem texto adicional."
        )

        user = (
            "Analise a descrição de vaga abaixo e retorne um JSON com:\n"
            '- "nivel": nível da vaga (Estagiário/Trainee/Júnior/Pleno/Sênior/Não especificado)\n'
            '- "requisitos_principais": lista com até 8 requisitos técnicos principais\n'
            '- "eh_senior": true se a vaga exige perfil sênior, false caso contrário\n\n'
            f"DESCRIÇÃO:\n{descricao[:2000]}\n\n"
            "Responda APENAS com o JSON, sem markdown, sem explicações."
        )

        logger.info("Analysing job description (%d chars).", len(descricao))
        raw = await self._call_with_retry(
            system=system,
            user=user,
            max_tokens=_ANALISE_MAX_TOKENS,
            temperature=0.2,
        )

        return self._parse_json_response(
            raw,
            fallback={
                "nivel": "Não especificado",
                "requisitos_principais": [],
                "eh_senior": False,
            },
        )

    # ------------------------------------------------------------------

    async def responder_pergunta_formulario(
        self,
        pergunta: str,
        contexto_candidato: str,
    ) -> str:
        """
        Answer a form question during an automated job application.

        Parameters
        ----------
        pergunta:
            The question text as it appears in the application form.
        contexto_candidato:
            Relevant candidate context (profile summary, skills, etc.).

        Returns
        -------
        str
            A concise, natural-sounding answer in Brazilian Portuguese.
        """
        system = (
            "Você é um assistente que ajuda candidatos a responder perguntas de formulários "
            "de emprego de forma autêntica e profissional. "
            "Responda de maneira concisa (1-3 frases), sempre em português do Brasil. "
            "Use as informações do candidato fornecidas; nunca invente dados."
        )

        user = (
            f"CONTEXTO DO CANDIDATO:\n{contexto_candidato[:1000]}\n\n"
            f"PERGUNTA DO FORMULÁRIO:\n{pergunta}\n\n"
            "Forneça apenas a resposta para ser digitada no formulário. "
            "Sem explicações adicionais, sem aspas."
        )

        logger.info("Answering form question: %s", pergunta[:80])
        answer = await self._call_with_retry(
            system=system,
            user=user,
            max_tokens=_FORM_MAX_TOKENS,
            temperature=0.5,
        )
        logger.debug("Form answer: %s", answer[:120])
        return answer

    # ------------------------------------------------------------------
    # Internal utilities
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_json_response(raw: str, fallback: dict[str, Any]) -> dict[str, Any]:
        """
        Attempt to extract a JSON object from a model response.

        Falls back to *fallback* if parsing fails.
        """
        # Strip markdown fences if present
        cleaned = re.sub(r"```(?:json)?", "", raw, flags=re.IGNORECASE).strip("` \n")

        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        # Try to find a JSON object embedded in the text
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group())
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass

        logger.warning("Could not parse JSON from model response; using fallback. Raw: %s", raw[:200])
        return fallback


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

claude = ClaudeClient()

__all__ = ["ClaudeClient", "claude"]
