"""
Minimal end-to-end pipeline for JobHunter Pro.

This module orchestrates:
- job collection via active scrapers
- semantic scoring against the candidate profile
- optional persistence in PostgreSQL via SQLAlchemy
"""

from __future__ import annotations

import logging
from typing import Any

from config.candidato import CANDIDATO, Candidato
from config.settings import PLATAFORMAS_ATIVAS

logger = logging.getLogger(__name__)


def build_scrapers(plataformas: list[str] | None = None) -> list[Any]:
    """Instantiate active scrapers for the requested platforms."""
    nomes = plataformas or [
        nome
        for nome, ativo in PLATAFORMAS_ATIVAS.items()
        if ativo and nome in {"gupy", "indeed", "linkedin"}
    ]
    scrapers: list[Any] = []

    for nome in nomes:
        try:
            if nome == "gupy":
                from scrapers.gupy import GupyScraper

                scrapers.append(GupyScraper())
            elif nome == "indeed":
                from scrapers.indeed import IndeedScraper

                scrapers.append(IndeedScraper())
            elif nome == "linkedin":
                from scrapers.linkedin import LinkedInScraper

                scrapers.append(LinkedInScraper())
        except Exception as exc:
            logger.warning("Nao foi possivel carregar scraper '%s': %s", nome, exc)

    return scrapers


async def coletar_vagas(
    *,
    keywords: list[str],
    plataformas: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Collect jobs from all selected scrapers sequentially."""
    vagas: list[dict[str, Any]] = []

    for scraper in build_scrapers(plataformas):
        logger.info("Coletando vagas com scraper '%s'.", scraper.PLATAFORMA)
        try:
            vagas_scraper = await scraper.buscar_vagas(keywords)
            vagas.extend(vagas_scraper)
            logger.info(
                "Scraper '%s' retornou %d vaga(s).",
                scraper.PLATAFORMA,
                len(vagas_scraper),
            )
        except Exception as exc:
            logger.exception("Falha no scraper '%s': %s", scraper.PLATAFORMA, exc)

    return vagas


def avaliar_vagas(
    vagas: list[dict[str, Any]],
    *,
    candidato: Candidato = CANDIDATO,
) -> list[dict[str, Any]]:
    """Attach semantic score, status and explanation to each job dict."""
    from ai.scoring import scoring_agent

    avaliadas: list[dict[str, Any]] = []

    for vaga in vagas:
        resultado = scoring_agent.avaliar_vaga_completa(vaga, candidato)
        vaga_avaliada = dict(vaga)
        vaga_avaliada["score_fit"] = resultado["score"]
        vaga_avaliada["status"] = resultado["status"]
        vaga_avaliada["motivo_score"] = resultado["motivo"]
        vaga_avaliada["eh_senior"] = resultado["eh_senior"]
        avaliadas.append(vaga_avaliada)

    return avaliadas


async def upsert_vaga(session: Any, vaga_dict: dict[str, Any]) -> bool:
    """
    Insert or update a single job row.

    Returns True when the row was created, False when an existing row was updated.
    """
    from sqlalchemy import select

    from db.models import StatusVaga, Vaga

    stmt = select(Vaga).where(Vaga.url_hash == vaga_dict["url_hash"])
    existing = await session.scalar(stmt)

    status_str = vaga_dict.get("status", StatusVaga.nova.value)
    status = StatusVaga(status_str)

    if existing is None:
        session.add(
            Vaga(
                titulo=vaga_dict["titulo"],
                empresa=vaga_dict.get("empresa"),
                plataforma=vaga_dict["plataforma"],
                url=vaga_dict["url"],
                url_hash=vaga_dict["url_hash"],
                descricao=vaga_dict.get("descricao"),
                requisitos=vaga_dict.get("requisitos"),
                nivel=vaga_dict.get("nivel"),
                modalidade=vaga_dict.get("modalidade"),
                localidade=vaga_dict.get("localidade"),
                salario=vaga_dict.get("salario"),
                score_fit=vaga_dict.get("score_fit"),
                status=status,
            )
        )
        return True

    existing.titulo = vaga_dict["titulo"]
    existing.empresa = vaga_dict.get("empresa")
    existing.plataforma = vaga_dict["plataforma"]
    existing.url = vaga_dict["url"]
    existing.descricao = vaga_dict.get("descricao")
    existing.requisitos = vaga_dict.get("requisitos")
    existing.nivel = vaga_dict.get("nivel")
    existing.modalidade = vaga_dict.get("modalidade")
    existing.localidade = vaga_dict.get("localidade")
    existing.salario = vaga_dict.get("salario")
    existing.score_fit = vaga_dict.get("score_fit")
    existing.status = status
    return False


async def persistir_vagas(vagas: list[dict[str, Any]]) -> dict[str, int]:
    """Persist scored jobs and report how many were created or updated."""
    from db.session import AsyncSessionLocal

    criadas = 0
    atualizadas = 0

    async with AsyncSessionLocal() as session:
        for vaga in vagas:
            criada = await upsert_vaga(session, vaga)
            if criada:
                criadas += 1
            else:
                atualizadas += 1
        await session.commit()

    return {"criadas": criadas, "atualizadas": atualizadas}


async def executar_pipeline(
    *,
    keywords: list[str] | None = None,
    plataformas: list[str] | None = None,
    persistir: bool = False,
    candidato: Candidato = CANDIDATO,
) -> dict[str, Any]:
    """Run collection, scoring and optional persistence in a single call."""
    termos = keywords or candidato.keywords_busca
    vagas_brutas = await coletar_vagas(keywords=termos, plataformas=plataformas)
    vagas_avaliadas = avaliar_vagas(vagas_brutas, candidato=candidato)

    resumo: dict[str, Any] = {
        "keywords": termos,
        "plataformas": plataformas or [s.PLATAFORMA for s in build_scrapers()],
        "coletadas": len(vagas_brutas),
        "avaliadas": len(vagas_avaliadas),
        "aprovadas": sum(1 for v in vagas_avaliadas if v["status"] == "aprovada"),
        "revisao": sum(1 for v in vagas_avaliadas if v["status"] == "revisao"),
        "descartadas": sum(1 for v in vagas_avaliadas if v["status"] == "descartada"),
    }

    if persistir and vagas_avaliadas:
        try:
            resumo.update(await persistir_vagas(vagas_avaliadas))
        except Exception as exc:
            logger.warning("Persistencia indisponivel: %s", exc)
            resumo.update({"criadas": 0, "atualizadas": 0, "persistencia": "falhou"})
    else:
        resumo.update({"criadas": 0, "atualizadas": 0})

    return resumo


__all__ = [
    "avaliar_vagas",
    "build_scrapers",
    "coletar_vagas",
    "executar_pipeline",
    "persistir_vagas",
    "upsert_vaga",
]
