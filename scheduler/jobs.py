"""
APScheduler job definitions for JobHunter Pro.

Runs the full scraping + scoring + candidatura pipeline every 2 hours.
Also sends a daily summary email at 20:00.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


async def _executar_ciclo_completo() -> None:
    """
    Full pipeline cycle:
    1. Scrape new jobs from all active platforms
    2. Score against candidate profile
    3. Persist to database
    4. Submit applications for approved jobs
    5. Send high-score alerts
    """
    from config.candidato import CANDIDATO
    from scheduler.pipeline import executar_pipeline
    from notificacao.notificacao_agent import notificacao

    inicio = datetime.now()
    logger.info("=" * 60)
    logger.info("Iniciando ciclo de busca — %s", inicio.strftime("%d/%m/%Y %H:%M"))

    try:
        resumo = await executar_pipeline(persistir=True)
        logger.info("Pipeline concluído: %s", resumo)

        # Trigger applications for approved jobs
        await _processar_candidaturas_aprovadas()

    except Exception as exc:
        logger.exception("Erro crítico no ciclo de busca: %s", exc)
        notificacao.notificar_erro_critico("CicloCompleto", str(exc))

    duracao = (datetime.now() - inicio).total_seconds()
    logger.info("Ciclo concluído em %.1fs", duracao)
    logger.info("=" * 60)


async def _processar_candidaturas_aprovadas() -> None:
    """Apply to all jobs with status='aprovada' that haven't been applied yet."""
    from db.session import AsyncSessionLocal
    from db.models import Vaga, Candidatura, StatusVaga, StatusCandidatura
    from sqlalchemy import select
    from pdf.generator import get_or_create_curriculo_pdf
    from notificacao.notificacao_agent import notificacao
    import uuid
    from datetime import timezone

    curriculo_pdf = get_or_create_curriculo_pdf()

    async with AsyncSessionLocal() as session:
        # Get approved jobs not yet applied
        stmt = (
            select(Vaga)
            .where(Vaga.status == StatusVaga.aprovada)
            .limit(50)
        )
        result = await session.execute(stmt)
        vagas = result.scalars().all()

        if not vagas:
            logger.info("Nenhuma vaga aprovada para candidatar.")
            return

        logger.info("Processando %d candidatura(s) aprovada(s)…", len(vagas))

    # Process per platform to share browser sessions
    from collections import defaultdict
    vagas_por_plataforma = defaultdict(list)
    for v in vagas:
        vagas_por_plataforma[v.plataforma].append(v)

    for plataforma, vagas_plat in vagas_por_plataforma.items():
        await _candidatar_plataforma(plataforma, vagas_plat, curriculo_pdf)


async def _candidatar_plataforma(plataforma: str, vagas, curriculo_pdf: str) -> None:
    """Run candidatura agent for a specific platform."""
    from db.session import AsyncSessionLocal
    from db.models import Vaga, Candidatura, StatusVaga, StatusCandidatura
    from notificacao.notificacao_agent import notificacao
    import uuid
    from datetime import timezone

    agent = _get_agent(plataforma)
    if not agent:
        logger.warning("Agente não disponível para plataforma: %s", plataforma)
        return

    try:
        await agent.iniciar_browser()
        await agent.login()

        for vaga in vagas:
            if not agent.can_apply():
                logger.warning("Limite de candidaturas atingido para %s", plataforma)
                break

            vaga_dict = {
                "url": vaga.url,
                "titulo": vaga.titulo,
                "empresa": vaga.empresa or "",
                "descricao": vaga.descricao or "",
                "plataforma": vaga.plataforma,
            }

            resultado = await agent.candidatar(vaga_dict, curriculo_pdf)

            # Persist result
            async with AsyncSessionLocal() as session:
                candidatura = Candidatura(
                    id=uuid.uuid4(),
                    vaga_id=vaga.id,
                    curriculo_pdf=curriculo_pdf,
                    status=StatusCandidatura(resultado["status"])
                    if resultado["status"] in [e.value for e in StatusCandidatura]
                    else StatusCandidatura.erro,
                    screenshot_path=resultado.get("screenshot"),
                    log_erro=resultado.get("log") if resultado["status"] == "erro" else None,
                    tentativas=1,
                    enviado_em=datetime.now(timezone.utc)
                    if resultado["status"] == "enviada"
                    else None,
                )
                session.add(candidatura)

                # Update vaga status
                vaga_obj = await session.get(Vaga, vaga.id)
                if vaga_obj:
                    if resultado["status"] == "enviada":
                        vaga_obj.status = StatusVaga.candidatado
                    elif resultado["status"] == "captcha_pendente":
                        vaga_obj.status = StatusVaga.erro
                        notificacao.alerta_captcha(plataforma, vaga.url)
                    elif resultado["status"] == "requer_manual":
                        vaga_obj.status = StatusVaga.revisao
                    elif resultado["status"] == "erro":
                        vaga_obj.status = StatusVaga.erro

                await session.commit()

            logger.info(
                "[%s] %s @ %s → %s",
                plataforma.upper(), vaga.titulo, vaga.empresa, resultado["status"]
            )

            await asyncio.sleep(5)  # brief pause between applications

    except Exception as exc:
        logger.exception("Erro no agente %s: %s", plataforma, exc)
    finally:
        try:
            await agent.fechar_browser()
        except Exception:
            pass


def _get_agent(plataforma: str):
    """Instantiate the correct agent for the given platform."""
    try:
        if plataforma == "linkedin":
            from agents.linkedin_agent import LinkedInAgent
            return LinkedInAgent()
        elif plataforma == "gupy":
            from agents.gupy_agent import GupyAgent
            return GupyAgent()
        elif plataforma == "catho":
            from agents.catho_agent import CathoAgent
            return CathoAgent()
        elif plataforma == "indeed":
            from agents.indeed_agent import IndeedAgent
            return IndeedAgent()
    except Exception as exc:
        logger.warning("Erro ao instanciar agente %s: %s", plataforma, exc)
    return None


async def _enviar_resumo_diario() -> None:
    """Compile and send the daily summary email."""
    from db.session import AsyncSessionLocal
    from db.models import Vaga, Candidatura, StatusVaga, StatusCandidatura
    from notificacao.notificacao_agent import notificacao
    from sqlalchemy import select, func
    from datetime import date, timezone

    hoje = datetime.now(timezone.utc).date()

    async with AsyncSessionLocal() as session:
        # Vagas encontradas hoje
        r = await session.execute(
            select(func.count()).where(
                func.date(Vaga.criado_em) == hoje
            )
        )
        vagas_hoje = r.scalar() or 0

        # Candidaturas hoje
        r2 = await session.execute(
            select(func.count()).where(
                Candidatura.status == StatusCandidatura.enviada,
                func.date(Candidatura.criado_em) == hoje,
            )
        )
        candidaturas_enviadas = r2.scalar() or 0

        r3 = await session.execute(
            select(func.count()).where(
                Candidatura.status == StatusCandidatura.erro,
                func.date(Candidatura.criado_em) == hoje,
            )
        )
        erros = r3.scalar() or 0

        r4 = await session.execute(
            select(func.count()).where(
                Candidatura.status == StatusCandidatura.requer_manual,
                func.date(Candidatura.criado_em) == hoje,
            )
        )
        manuais = r4.scalar() or 0

        # High-score vagas today
        r5 = await session.execute(
            select(Vaga).where(
                Vaga.score_fit >= 0.85,
                func.date(Vaga.criado_em) == hoje,
            ).limit(10)
        )
        vagas_altas = [
            {"titulo": v.titulo, "empresa": v.empresa, "score_fit": v.score_fit, "url": v.url}
            for v in r5.scalars().all()
        ]

    stats = {
        "vagas_encontradas": vagas_hoje,
        "candidaturas_enviadas": candidaturas_enviadas,
        "candidaturas_erro": erros,
        "candidaturas_manual": manuais,
        "vagas_altas": vagas_altas,
        "por_plataforma": {},
        "erros": [],
    }

    notificacao.resumo_diario(stats)


def setup_scheduler():
    """
    Configure and start APScheduler with all job definitions.

    Returns the running scheduler instance.
    """
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger
    from config.settings import SCRAPER_INTERVAL_HORAS

    scheduler = AsyncIOScheduler(timezone="America/Sao_Paulo")

    # Main pipeline: every N hours
    scheduler.add_job(
        _executar_ciclo_completo,
        trigger=IntervalTrigger(hours=SCRAPER_INTERVAL_HORAS),
        id="ciclo_principal",
        name="Ciclo Principal (Scraping + Scoring + Candidatura)",
        replace_existing=True,
        misfire_grace_time=300,
    )

    # Daily summary: every day at 20:00 (Brasilia)
    scheduler.add_job(
        _enviar_resumo_diario,
        trigger=CronTrigger(hour=20, minute=0),
        id="resumo_diario",
        name="Resumo Diário por E-mail",
        replace_existing=True,
    )

    logger.info(
        "Scheduler configurado: ciclo a cada %dh, resumo às 20:00",
        SCRAPER_INTERVAL_HORAS,
    )
    return scheduler
