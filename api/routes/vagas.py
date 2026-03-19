"""FastAPI routes for job listings."""

from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_db_dependency
from db.models import Vaga, StatusVaga

router = APIRouter()


class VagaOut(BaseModel):
    id: str
    titulo: str
    empresa: Optional[str]
    plataforma: str
    url: str
    descricao: Optional[str]
    nivel: Optional[str]
    modalidade: Optional[str]
    localidade: Optional[str]
    salario: Optional[str]
    score_fit: Optional[float]
    status: str
    criado_em: str

    class Config:
        from_attributes = True


@router.get("/", response_model=List[VagaOut])
async def listar_vagas(
    status: Optional[str] = Query(None),
    plataforma: Optional[str] = Query(None),
    score_min: Optional[float] = Query(None),
    limit: int = Query(50, le=200),
    offset: int = Query(0),
    db: AsyncSession = Depends(get_db_dependency),
):
    """List jobs with optional filters."""
    stmt = select(Vaga).order_by(Vaga.criado_em.desc())

    if status:
        try:
            stmt = stmt.where(Vaga.status == StatusVaga(status))
        except ValueError:
            raise HTTPException(400, f"Status inválido: {status}")

    if plataforma:
        stmt = stmt.where(Vaga.plataforma == plataforma)

    if score_min is not None:
        stmt = stmt.where(Vaga.score_fit >= score_min)

    stmt = stmt.offset(offset).limit(limit)
    result = await db.execute(stmt)
    vagas = result.scalars().all()

    return [
        VagaOut(
            id=str(v.id),
            titulo=v.titulo,
            empresa=v.empresa,
            plataforma=v.plataforma,
            url=v.url,
            descricao=v.descricao,
            nivel=v.nivel,
            modalidade=v.modalidade,
            localidade=v.localidade,
            salario=v.salario,
            score_fit=v.score_fit,
            status=v.status.value if hasattr(v.status, 'value') else str(v.status),
            criado_em=v.criado_em.isoformat() if v.criado_em else "",
        )
        for v in vagas
    ]


@router.get("/stats")
async def estatisticas(db: AsyncSession = Depends(get_db_dependency)):
    """Return aggregated statistics about job listings."""
    total = await db.scalar(select(func.count(Vaga.id))) or 0
    por_status = {}
    for s in StatusVaga:
        count = await db.scalar(select(func.count(Vaga.id)).where(Vaga.status == s)) or 0
        por_status[s.value] = count

    score_medio = await db.scalar(
        select(func.avg(Vaga.score_fit)).where(Vaga.score_fit.isnot(None))
    )

    return {
        "total": total,
        "por_status": por_status,
        "score_medio": round(float(score_medio), 4) if score_medio else None,
    }


@router.patch("/{vaga_id}/status")
async def atualizar_status(
    vaga_id: str,
    novo_status: str,
    db: AsyncSession = Depends(get_db_dependency),
):
    """Manually update a job's status (e.g., approve/discard from dashboard)."""
    try:
        uid = uuid.UUID(vaga_id)
    except ValueError:
        raise HTTPException(400, "ID de vaga inválido.")

    try:
        status = StatusVaga(novo_status)
    except ValueError:
        raise HTTPException(400, f"Status inválido: {novo_status}")

    vaga = await db.get(Vaga, uid)
    if not vaga:
        raise HTTPException(404, "Vaga não encontrada.")

    vaga.status = status
    await db.commit()
    return {"ok": True, "id": vaga_id, "status": novo_status}


@router.delete("/{vaga_id}")
async def deletar_vaga(
    vaga_id: str,
    db: AsyncSession = Depends(get_db_dependency),
):
    try:
        uid = uuid.UUID(vaga_id)
    except ValueError:
        raise HTTPException(400, "ID de vaga inválido.")

    vaga = await db.get(Vaga, uid)
    if not vaga:
        raise HTTPException(404, "Vaga não encontrada.")

    await db.delete(vaga)
    await db.commit()
    return {"ok": True}
