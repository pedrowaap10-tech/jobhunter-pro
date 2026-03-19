"""Initial schema with pgvector

Revision ID: 0001
Revises:
Create Date: 2024-01-01 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Enable pgvector extension
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # vagas table
    op.create_table(
        "vagas",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("titulo", sa.String(500), nullable=False),
        sa.Column("empresa", sa.String(300), nullable=True),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("url_hash", sa.String(32), nullable=False, unique=True),
        sa.Column("plataforma", sa.String(100), nullable=False),
        sa.Column("localizacao", sa.String(300), nullable=True),
        sa.Column("salario", sa.String(200), nullable=True),
        sa.Column("modalidade", sa.String(100), nullable=True),
        sa.Column("nivel", sa.String(100), nullable=True),
        sa.Column("requisitos", sa.ARRAY(sa.Text()), nullable=True),
        sa.Column("beneficios", sa.ARRAY(sa.Text()), nullable=True),
        sa.Column("score_similaridade", sa.Float(), nullable=True),
        sa.Column("embedding", Vector(768), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="pendente"),
        sa.Column("eh_senior", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("dados_extras", sa.JSON(), nullable=True),
        sa.Column("coletado_em", sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()),
    )
    op.create_index("ix_vagas_url_hash", "vagas", ["url_hash"])
    op.create_index("ix_vagas_plataforma", "vagas", ["plataforma"])
    op.create_index("ix_vagas_status", "vagas", ["status"])

    # candidaturas table
    op.create_table(
        "candidaturas",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("vaga_id", sa.dialects.postgresql.UUID(as_uuid=True), sa.ForeignKey("vagas.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(50), nullable=False, server_default="pendente"),
        sa.Column("screenshot_path", sa.Text(), nullable=True),
        sa.Column("log_erro", sa.Text(), nullable=True),
        sa.Column("tentativas", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("enviado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()),
    )
    op.create_index("ix_candidaturas_vaga_id", "candidaturas", ["vaga_id"])
    op.create_index("ix_candidaturas_status", "candidaturas", ["status"])

    # perfis table
    op.create_table(
        "perfis",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("nome", sa.String(300), nullable=False),
        sa.Column("email", sa.String(300), nullable=False),
        sa.Column("habilidades", sa.JSON(), nullable=True),
        sa.Column("experiencias", sa.JSON(), nullable=True),
        sa.Column("formacoes", sa.JSON(), nullable=True),
        sa.Column("projetos", sa.JSON(), nullable=True),
        sa.Column("embedding", Vector(768), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()),
    )

    # log_execucoes table
    op.create_table(
        "log_execucoes",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tipo", sa.String(100), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("vagas_coletadas", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("vagas_aprovadas", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("candidaturas_enviadas", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("erros", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("detalhes", sa.JSON(), nullable=True),
        sa.Column("iniciado_em", sa.DateTime(timezone=True), nullable=True, server_default=sa.func.now()),
        sa.Column("finalizado_em", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("log_execucoes")
    op.drop_table("perfis")
    op.drop_table("candidaturas")
    op.drop_table("vagas")
    op.execute("DROP EXTENSION IF EXISTS vector")
