"""FastAPI routes for job applications."""

from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_db_dependency
from db.models import Candidatura, StatusCandidatura

router = APIRouter()


class CandidaturaOut(BaseModel):
    id: str
    vaga_id: str
    status: str
    screenshot_path: Optional[str]
    log_erro: Optional[str]
    tentativas: int
    enviado_em: Optional[str]
    criado_em: str

    class Config:
        from_attributes = True


@router.get("/", response_model=List[CandidaturaOut])
async def listar_candidaturas(
    status: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db_dependency),
):
    stmt = select(Candidatura).order_by(Candidatura.criado_em.desc())

    if status:
        try:
            stmt = stmt.where(Candidatura.status == StatusCandidatura(status))
        except ValueError:
            raise HTTPException(400, f"Status inválido: {status}")

    stmt = stmt.offset(offset).limit(limit)
    result = await db.execute(stmt)
    cands = result.scalars().all()

    return [
        CandidaturaOut(
            id=str(c.id),
            vaga_id=str(c.vaga_id),
            status=c.status.value if hasattr(c.status, 'value') else str(c.status),
            screenshot_path=c.screenshot_path,
            log_erro=c.log_erro,
            tentativas=c.tentativas,
            enviado_em=c.enviado_em.isoformat() if c.enviado_em else None,
            criado_em=c.criado_em.isoformat() if c.criado_em else "",
        )
        for c in cands
    ]


@router.get("/stats")
async def estatisticas(db: AsyncSession = Depends(get_db_dependency)):
    total = await db.scalar(select(func.count(Candidatura.id))) or 0
    por_status = {}
    for s in StatusCandidatura:
        count = await db.scalar(
            select(func.count(Candidatura.id)).where(Candidatura.status == s)
        ) or 0
        por_status[s.value] = count
    return {"total": total, "por_status": por_status}
