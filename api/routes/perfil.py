"""FastAPI routes for candidate profile."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class PerfilOut(BaseModel):
    nome: str
    email: str
    telefone: str
    cidade: str
    estado: str
    linkedin: str
    github: str
    resumo: str
    habilidades: list
    tipos_vaga: list
    modalidades: list
    niveis: list


@router.get("/", response_model=PerfilOut)
async def obter_perfil():
    """Return the candidate profile."""
    from config.candidato import CANDIDATO
    return PerfilOut(
        nome=CANDIDATO.nome,
        email=CANDIDATO.email,
        telefone=CANDIDATO.telefone,
        cidade=CANDIDATO.cidade,
        estado=CANDIDATO.estado,
        linkedin=CANDIDATO.linkedin,
        github=CANDIDATO.github,
        resumo=CANDIDATO.resumo,
        habilidades=CANDIDATO.habilidades,
        tipos_vaga=CANDIDATO.tipos_vaga,
        modalidades=CANDIDATO.modalidades,
        niveis=CANDIDATO.niveis,
    )
