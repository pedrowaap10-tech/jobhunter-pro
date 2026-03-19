"""
FastAPI main application for JobHunter Pro.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes import vagas, candidaturas, perfil

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    logger.info("JobHunter Pro API iniciando…")
    try:
        from db.session import init_db
        await init_db()
        logger.info("Banco de dados inicializado.")
    except Exception as exc:
        logger.warning("Banco de dados indisponível no startup: %s", exc)

    yield

    logger.info("JobHunter Pro API encerrando.")


app = FastAPI(
    title="JobHunter Pro API",
    description="API de controle do sistema autônomo de candidaturas.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(vagas.router, prefix="/vagas", tags=["Vagas"])
app.include_router(candidaturas.router, prefix="/candidaturas", tags=["Candidaturas"])
app.include_router(perfil.router, prefix="/perfil", tags=["Perfil"])


@app.get("/", tags=["Status"])
async def root():
    return {"status": "online", "sistema": "JobHunter Pro", "version": "1.0.0"}


@app.get("/health", tags=["Status"])
async def health():
    from db.session import check_db_connection
    db_ok = await check_db_connection()
    return {"status": "healthy" if db_ok else "degraded", "database": db_ok}


@app.post("/pipeline/executar", tags=["Pipeline"])
async def executar_pipeline_now():
    """Trigger an immediate pipeline run (scraping + scoring + candidatura)."""
    from scheduler.pipeline import executar_pipeline
    resumo = await executar_pipeline(persistir=True)
    return {"ok": True, "resumo": resumo}
