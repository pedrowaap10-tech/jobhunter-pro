"""
SQLAlchemy 2.0 async models for JobHunter Pro.
Requires: pgvector extension enabled in PostgreSQL.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from enum import Enum as PyEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

class Base(DeclarativeBase):
    """Declarative base for all ORM models."""
    pass


# ---------------------------------------------------------------------------
# Python-level Enums
# ---------------------------------------------------------------------------

class StatusVaga(str, PyEnum):
    nova = "nova"
    aprovada = "aprovada"
    revisao = "revisao"
    descartada = "descartada"
    candidatado = "candidatado"
    erro = "erro"


class StatusCandidatura(str, PyEnum):
    pendente = "pendente"
    enviada = "enviada"
    erro = "erro"
    captcha_pendente = "captcha_pendente"
    requer_manual = "requer_manual"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class Vaga(Base):
    """Represents a job listing scraped from any platform."""

    __tablename__ = "vagas"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    titulo: Mapped[str] = mapped_column(String(512), nullable=False)
    empresa: Mapped[str | None] = mapped_column(String(512), nullable=True)
    plataforma: Mapped[str] = mapped_column(String(64), nullable=False)

    url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    url_hash: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    requisitos: Mapped[str | None] = mapped_column(Text, nullable=True)
    nivel: Mapped[str | None] = mapped_column(String(64), nullable=True)
    modalidade: Mapped[str | None] = mapped_column(String(64), nullable=True)
    localidade: Mapped[str | None] = mapped_column(String(256), nullable=True)
    salario: Mapped[str | None] = mapped_column(String(128), nullable=True)

    score_fit: Mapped[float | None] = mapped_column(Float, nullable=True)

    # pgvector column — 768 dims (paraphrase-multilingual-mpnet-base-v2)
    embedding: Mapped[Any | None] = mapped_column(Vector(768), nullable=True)

    status: Mapped[StatusVaga] = mapped_column(
        Enum(
            StatusVaga,
            name="status_vaga_enum",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=StatusVaga.nova,
        server_default="nova",
    )

    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    # Relationship
    candidaturas: Mapped[list["Candidatura"]] = relationship(
        "Candidatura",
        back_populates="vaga",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_vagas_plataforma", "plataforma"),
        Index("ix_vagas_status", "status"),
        Index("ix_vagas_score_fit", "score_fit"),
        Index("ix_vagas_criado_em", "criado_em"),
    )

    def __repr__(self) -> str:
        return f"<Vaga id={self.id} titulo={self.titulo!r} empresa={self.empresa!r}>"

    @staticmethod
    def compute_url_hash(url: str) -> str:
        """Return MD5 hex digest for the given URL."""
        return hashlib.md5(url.encode("utf-8")).hexdigest()


@event.listens_for(Vaga, "before_insert")
def _vaga_before_insert(mapper: Any, connection: Any, target: Vaga) -> None:
    """Auto-compute url_hash on insert if not already set."""
    if target.url and not target.url_hash:
        target.url_hash = Vaga.compute_url_hash(target.url)


@event.listens_for(Vaga, "before_update")
def _vaga_before_update(mapper: Any, connection: Any, target: Vaga) -> None:
    """Re-compute url_hash if url changed."""
    if target.url:
        target.url_hash = Vaga.compute_url_hash(target.url)


# ---------------------------------------------------------------------------

class Candidatura(Base):
    """Tracks an individual application submitted (or attempted) for a Vaga."""

    __tablename__ = "candidaturas"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    vaga_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("vagas.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    curriculo_pdf: Mapped[str | None] = mapped_column(Text, nullable=True)
    carta_apresentacao: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[StatusCandidatura] = mapped_column(
        Enum(
            StatusCandidatura,
            name="status_candidatura_enum",
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
        default=StatusCandidatura.pendente,
        server_default="pendente",
    )

    screenshot_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    log_erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    tentativas: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    enviado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    # Relationship
    vaga: Mapped["Vaga"] = relationship("Vaga", back_populates="candidaturas")

    __table_args__ = (
        Index("ix_candidaturas_status", "status"),
        Index("ix_candidaturas_criado_em", "criado_em"),
    )

    def __repr__(self) -> str:
        return f"<Candidatura id={self.id} vaga_id={self.vaga_id} status={self.status}>"


# ---------------------------------------------------------------------------

class Perfil(Base):
    """Stores the candidate's profile, including embeddings for similarity matching."""

    __tablename__ = "perfis"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )

    nome: Mapped[str] = mapped_column(String(256), nullable=False)
    email: Mapped[str] = mapped_column(String(256), nullable=False, unique=True)
    telefone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    endereco: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cidade: Mapped[str | None] = mapped_column(String(128), nullable=True)
    estado: Mapped[str | None] = mapped_column(String(4), nullable=True)
    cep: Mapped[str | None] = mapped_column(String(10), nullable=True)
    linkedin: Mapped[str | None] = mapped_column(String(256), nullable=True)
    github: Mapped[str | None] = mapped_column(String(256), nullable=True)

    resumo_base: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Structured JSON fields
    habilidades: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    projetos: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    formacao: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    experiencia: Mapped[Any | None] = mapped_column(JSON, nullable=True)

    # pgvector column — 768 dims
    embedding_perfil: Mapped[Any | None] = mapped_column(Vector(768), nullable=True)

    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    def __repr__(self) -> str:
        return f"<Perfil id={self.id} nome={self.nome!r} email={self.email!r}>"


# ---------------------------------------------------------------------------

class LogExecucao(Base):
    """Audit log for each scheduler / agent execution cycle."""

    __tablename__ = "logs_execucao"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )

    agente: Mapped[str] = mapped_column(String(128), nullable=False)
    plataforma: Mapped[str | None] = mapped_column(String(64), nullable=True)

    vagas_encontradas: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    vagas_novas: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    candidaturas_enviadas: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    erros: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    duracao_segundos: Mapped[float | None] = mapped_column(Float, nullable=True)

    executado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    detalhes: Mapped[Any | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_logs_agente", "agente"),
        Index("ix_logs_plataforma", "plataforma"),
        Index("ix_logs_executado_em", "executado_em"),
    )

    def __repr__(self) -> str:
        return (
            f"<LogExecucao id={self.id} agente={self.agente!r} "
            f"plataforma={self.plataforma!r} executado_em={self.executado_em}>"
        )
