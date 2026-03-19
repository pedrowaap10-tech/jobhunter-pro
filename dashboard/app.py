"""
JobHunter Pro — Dashboard Streamlit (5 páginas).

Páginas:
1. 🏠 Visão Geral    — métricas, gráficos, botão "Rodar Agora"
2. 💼 Vagas          — tabela completa com filtros e ações
3. 📋 Candidaturas   — histórico, screenshots, filtros
4. ⚙️ Configurações  — keywords, thresholds, plataformas on/off
5. 📊 Logs           — execuções em tempo real, erros por agente
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

# Add project root to path
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="JobHunter Pro",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom CSS
st.markdown("""
<style>
.metric-card {
    background: #1e3a8a; color: white; padding: 16px 20px;
    border-radius: 10px; text-align: center; margin: 4px;
}
.metric-card .value { font-size: 2.2em; font-weight: 700; }
.metric-card .label { font-size: 0.9em; opacity: 0.85; margin-top: 4px; }
.stButton > button { width: 100%; }
.score-high { color: #16a34a; font-weight: bold; }
.score-mid { color: #d97706; font-weight: bold; }
.score-low { color: #dc2626; font-weight: bold; }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# DB helpers (sync wrappers)
# ---------------------------------------------------------------------------

def _run_async(coro):
    """Run an async coroutine from sync Streamlit context."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(asyncio.run, coro)
                return future.result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


@st.cache_data(ttl=30)
def get_vagas_df(status_filter=None, plataforma_filter=None, score_min=None):
    """Load jobs from DB as a DataFrame."""
    try:
        from db.session import AsyncSessionLocal
        from db.models import Vaga, StatusVaga
        from sqlalchemy import select

        async def _query():
            async with AsyncSessionLocal() as session:
                stmt = select(Vaga).order_by(Vaga.criado_em.desc()).limit(500)
                if status_filter:
                    stmt = stmt.where(Vaga.status == StatusVaga(status_filter))
                if plataforma_filter:
                    stmt = stmt.where(Vaga.plataforma == plataforma_filter)
                if score_min is not None:
                    stmt = stmt.where(Vaga.score_fit >= score_min)
                result = await session.execute(stmt)
                vagas = result.scalars().all()
                return [
                    {
                        "ID": str(v.id),
                        "Título": v.titulo,
                        "Empresa": v.empresa or "",
                        "Plataforma": v.plataforma,
                        "Score": v.score_fit,
                        "Status": v.status.value if hasattr(v.status, 'value') else str(v.status),
                        "Modalidade": v.modalidade or "",
                        "Localidade": v.localidade or "",
                        "Criado em": v.criado_em.strftime("%d/%m %H:%M") if v.criado_em else "",
                        "URL": v.url,
                    }
                    for v in vagas
                ]
        return pd.DataFrame(_run_async(_query()))
    except Exception as e:
        return pd.DataFrame()


@st.cache_data(ttl=30)
def get_candidaturas_df(status_filter=None):
    """Load applications from DB as a DataFrame."""
    try:
        from db.session import AsyncSessionLocal
        from db.models import Candidatura, StatusCandidatura
        from sqlalchemy import select

        async def _query():
            async with AsyncSessionLocal() as session:
                stmt = select(Candidatura).order_by(Candidatura.criado_em.desc()).limit(500)
                if status_filter:
                    stmt = stmt.where(Candidatura.status == StatusCandidatura(status_filter))
                result = await session.execute(stmt)
                cands = result.scalars().all()
                return [
                    {
                        "ID": str(c.id),
                        "Vaga ID": str(c.vaga_id),
                        "Status": c.status.value if hasattr(c.status, 'value') else str(c.status),
                        "Tentativas": c.tentativas,
                        "Screenshot": c.screenshot_path or "",
                        "Log Erro": c.log_erro or "",
                        "Enviado em": c.enviado_em.strftime("%d/%m %H:%M") if c.enviado_em else "",
                        "Criado em": c.criado_em.strftime("%d/%m %H:%M") if c.criado_em else "",
                    }
                    for c in cands
                ]
        return pd.DataFrame(_run_async(_query()))
    except Exception as e:
        return pd.DataFrame()


@st.cache_data(ttl=30)
def get_stats():
    """Get aggregated stats."""
    try:
        from db.session import AsyncSessionLocal
        from db.models import Vaga, Candidatura, StatusVaga, StatusCandidatura
        from sqlalchemy import select, func

        async def _query():
            async with AsyncSessionLocal() as session:
                hoje = datetime.utcnow().date()

                total_vagas = await session.scalar(select(func.count(Vaga.id))) or 0
                vagas_hoje = await session.scalar(
                    select(func.count(Vaga.id)).where(func.date(Vaga.criado_em) == hoje)
                ) or 0
                aprovadas = await session.scalar(
                    select(func.count(Vaga.id)).where(Vaga.status == StatusVaga.aprovada)
                ) or 0
                candidatadas = await session.scalar(
                    select(func.count(Vaga.id)).where(Vaga.status == StatusVaga.candidatado)
                ) or 0
                candidaturas_hoje = await session.scalar(
                    select(func.count(Candidatura.id)).where(
                        Candidatura.status == StatusCandidatura.enviada,
                        func.date(Candidatura.criado_em) == hoje,
                    )
                ) or 0
                captchas = await session.scalar(
                    select(func.count(Candidatura.id)).where(
                        Candidatura.status == StatusCandidatura.captcha_pendente
                    )
                ) or 0
                score_medio = await session.scalar(
                    select(func.avg(Vaga.score_fit)).where(Vaga.score_fit.isnot(None))
                )
                return {
                    "total_vagas": total_vagas,
                    "vagas_hoje": vagas_hoje,
                    "aprovadas": aprovadas,
                    "candidatadas": candidatadas,
                    "candidaturas_hoje": candidaturas_hoje,
                    "captchas": captchas,
                    "score_medio": round(float(score_medio), 2) if score_medio else 0,
                }
        return _run_async(_query())
    except Exception:
        return {
            "total_vagas": 0, "vagas_hoje": 0, "aprovadas": 0,
            "candidatadas": 0, "candidaturas_hoje": 0, "captchas": 0, "score_medio": 0,
        }


@st.cache_data(ttl=60)
def get_logs_df():
    """Load execution logs."""
    try:
        from db.session import AsyncSessionLocal
        from db.models import LogExecucao
        from sqlalchemy import select

        async def _query():
            async with AsyncSessionLocal() as session:
                stmt = select(LogExecucao).order_by(LogExecucao.executado_em.desc()).limit(100)
                result = await session.execute(stmt)
                logs = result.scalars().all()
                return [
                    {
                        "Agente": l.agente,
                        "Plataforma": l.plataforma or "",
                        "Vagas Encontradas": l.vagas_encontradas,
                        "Vagas Novas": l.vagas_novas,
                        "Candidaturas": l.candidaturas_enviadas,
                        "Erros": l.erros,
                        "Duração (s)": round(l.duracao_segundos or 0, 1),
                        "Executado em": l.executado_em.strftime("%d/%m/%Y %H:%M") if l.executado_em else "",
                    }
                    for l in logs
                ]
        return pd.DataFrame(_run_async(_query()))
    except Exception:
        return pd.DataFrame()


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------

PAGINAS = {
    "🏠 Visão Geral": "visao_geral",
    "💼 Vagas": "vagas",
    "📋 Candidaturas": "candidaturas",
    "⚙️ Configurações": "configuracoes",
    "📊 Logs": "logs",
}

with st.sidebar:
    st.markdown("## 🤖 JobHunter Pro")
    st.markdown("---")
    pagina = st.radio("Navegação", list(PAGINAS.keys()), label_visibility="collapsed")
    st.markdown("---")

    if st.button("🔄 Atualizar dados"):
        st.cache_data.clear()
        st.rerun()

    st.markdown("---")
    st.caption("Candidato: Pedro Lucas Ramalho")
    st.caption("Modelo: claude-haiku-4-5")


# ===========================================================================
# PÁGINA 1 — VISÃO GERAL
# ===========================================================================

if PAGINAS[pagina] == "visao_geral":
    st.title("🏠 Visão Geral")
    stats = get_stats()

    # Metrics row
    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        st.metric("📋 Vagas Hoje", stats["vagas_hoje"])
    with col2:
        st.metric("✅ Aprovadas", stats["aprovadas"])
    with col3:
        st.metric("🚀 Candidatadas", stats["candidatadas"])
    with col4:
        st.metric("📨 Enviadas Hoje", stats["candidaturas_hoje"])
    with col5:
        st.metric("🚨 CAPTCHAs", stats["captchas"], delta_color="inverse")

    st.markdown("---")

    col_left, col_right = st.columns([2, 1])

    with col_left:
        st.subheader("📈 Candidaturas nos Últimos 30 Dias")
        df = get_candidaturas_df()
        if not df.empty and "Criado em" in df.columns:
            df["Data"] = pd.to_datetime(df["Criado em"], format="%d/%m %H:%M", errors="coerce")
            df_by_day = (
                df[df["Status"] == "enviada"]
                .groupby(df["Data"].dt.date)
                .size()
                .reset_index(name="Candidaturas")
            )
            if not df_by_day.empty:
                st.bar_chart(df_by_day.set_index("Data")["Candidaturas"])
            else:
                st.info("Nenhuma candidatura enviada ainda.")
        else:
            st.info("Sem dados de candidaturas.")

    with col_right:
        st.subheader("🌐 Por Plataforma")
        df_v = get_vagas_df()
        if not df_v.empty:
            plat_counts = df_v["Plataforma"].value_counts()
            st.bar_chart(plat_counts)
        else:
            st.info("Nenhuma vaga no banco.")

        st.markdown("---")
        st.subheader("🎯 Score Médio")
        st.metric("Fit Médio", f"{stats['score_medio']:.0%}" if stats['score_medio'] else "N/A")
        st.metric("Total de Vagas", stats["total_vagas"])

    st.markdown("---")
    st.subheader("⚡ Ações Rápidas")
    col_a, col_b, col_c = st.columns(3)

    with col_a:
        if st.button("🚀 Rodar Pipeline Agora", type="primary"):
            with st.spinner("Executando pipeline..."):
                try:
                    from scheduler.pipeline import executar_pipeline
                    resumo = _run_async(executar_pipeline(persistir=True))
                    st.success(f"Pipeline executado! {resumo.get('aprovadas', 0)} vagas aprovadas.")
                    st.cache_data.clear()
                    st.json(resumo)
                except Exception as e:
                    st.error(f"Erro: {e}")

    with col_b:
        if st.button("📄 Gerar Currículo PDF"):
            with st.spinner("Gerando PDF..."):
                try:
                    from pdf.generator import gerar_curriculo_pdf
                    path = gerar_curriculo_pdf()
                    st.success(f"PDF gerado: {Path(path).name}")
                    with open(path, "rb") as f:
                        st.download_button("📥 Baixar PDF", f, file_name=Path(path).name)
                except Exception as e:
                    st.error(f"Erro ao gerar PDF: {e}")

    with col_c:
        if st.button("🗑️ Limpar Dados Antigos"):
            st.warning("Funcionalidade disponível em breve.")


# ===========================================================================
# PÁGINA 2 — VAGAS
# ===========================================================================

elif PAGINAS[pagina] == "vagas":
    st.title("💼 Vagas")

    # Filters
    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        status_opts = ["Todos", "nova", "aprovada", "revisao", "descartada", "candidatado", "erro"]
        status_sel = st.selectbox("Status", status_opts)
    with col_f2:
        plat_opts = ["Todos", "linkedin", "gupy", "indeed", "catho", "trampos", "remotar"]
        plat_sel = st.selectbox("Plataforma", plat_opts)
    with col_f3:
        score_min = st.slider("Score mínimo", 0.0, 1.0, 0.0, 0.05)

    df = get_vagas_df(
        status_filter=None if status_sel == "Todos" else status_sel,
        plataforma_filter=None if plat_sel == "Todos" else plat_sel,
        score_min=score_min if score_min > 0 else None,
    )

    if df.empty:
        st.info("Nenhuma vaga encontrada com os filtros selecionados.")
    else:
        st.caption(f"{len(df)} vagas encontradas")

        # Color score column
        def color_score(val):
            if val is None or (isinstance(val, float) and pd.isna(val)):
                return ""
            if val >= 0.72:
                return "color: #16a34a; font-weight: bold"
            elif val >= 0.55:
                return "color: #d97706; font-weight: bold"
            return "color: #dc2626"

        display_df = df[["Título", "Empresa", "Plataforma", "Score", "Status", "Modalidade", "Criado em"]].copy()

        st.dataframe(
            display_df.style.applymap(color_score, subset=["Score"]),
            use_container_width=True,
            hide_index=True,
        )

        # Actions
        st.markdown("---")
        st.subheader("Ações em lote")
        col_a1, col_a2 = st.columns(2)

        with col_a1:
            vaga_id = st.text_input("ID da vaga (para ação manual)")
            novo_status = st.selectbox("Novo status", ["aprovada", "revisao", "descartada"])
            if st.button("Atualizar Status"):
                if vaga_id:
                    try:
                        async def _update():
                            from db.session import AsyncSessionLocal
                            from db.models import Vaga, StatusVaga
                            import uuid
                            async with AsyncSessionLocal() as session:
                                v = await session.get(Vaga, uuid.UUID(vaga_id))
                                if v:
                                    v.status = StatusVaga(novo_status)
                                    await session.commit()
                                    return True
                                return False
                        ok = _run_async(_update())
                        if ok:
                            st.success("Status atualizado!")
                            st.cache_data.clear()
                        else:
                            st.error("Vaga não encontrada.")
                    except Exception as e:
                        st.error(f"Erro: {e}")


# ===========================================================================
# PÁGINA 3 — CANDIDATURAS
# ===========================================================================

elif PAGINAS[pagina] == "candidaturas":
    st.title("📋 Candidaturas")

    col_f1, col_f2 = st.columns(2)
    with col_f1:
        status_opts = ["Todos", "pendente", "enviada", "erro", "captcha_pendente", "requer_manual"]
        status_sel = st.selectbox("Filtrar por status", status_opts)

    df = get_candidaturas_df(
        status_filter=None if status_sel == "Todos" else status_sel
    )

    if df.empty:
        st.info("Nenhuma candidatura registrada.")
    else:
        st.caption(f"{len(df)} candidaturas")

        # Stats chips
        col_s = st.columns(5)
        for i, (s, label, color) in enumerate([
            ("enviada", "✅ Enviadas", "#16a34a"),
            ("pendente", "⏳ Pendentes", "#2563eb"),
            ("captcha_pendente", "🚨 CAPTCHA", "#dc2626"),
            ("requer_manual", "👤 Manual", "#d97706"),
            ("erro", "❌ Erros", "#6b7280"),
        ]):
            count = len(df[df["Status"] == s]) if not df.empty else 0
            col_s[i].metric(label, count)

        st.markdown("---")

        # Display table
        display_cols = ["Status", "Tentativas", "Enviado em", "Criado em", "Log Erro"]
        st.dataframe(df[display_cols], use_container_width=True, hide_index=True)

        # Show screenshots
        st.markdown("---")
        st.subheader("📸 Screenshots Recentes")
        screenshots = df[df["Screenshot"] != ""]["Screenshot"].tolist()[:6]

        if screenshots:
            cols = st.columns(3)
            for i, path in enumerate(screenshots):
                if Path(path).exists():
                    cols[i % 3].image(path, caption=Path(path).name, use_column_width=True)
                else:
                    cols[i % 3].caption(f"Arquivo não encontrado: {Path(path).name}")
        else:
            st.info("Nenhum screenshot disponível.")


# ===========================================================================
# PÁGINA 4 — CONFIGURAÇÕES
# ===========================================================================

elif PAGINAS[pagina] == "configuracoes":
    st.title("⚙️ Configurações")

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("🎯 Thresholds de Score")
        score_aprovado = st.slider(
            "Score mínimo para aprovação automática",
            0.5, 1.0, 0.72, 0.01,
            help="Vagas acima deste score são candidatadas automaticamente"
        )
        score_revisao = st.slider(
            "Score mínimo para revisão",
            0.3, 0.8, 0.55, 0.01,
            help="Vagas entre este valor e o anterior vão para revisão manual"
        )
        score_alerta = st.slider(
            "Score para alerta imediato por e-mail",
            0.7, 1.0, 0.85, 0.01,
        )
        st.info(f"""
        - **≥ {score_aprovado:.0%}** → Candidatura automática
        - **{score_revisao:.0%}–{score_aprovado:.0%}** → Revisão manual
        - **< {score_revisao:.0%}** → Descartada
        - **≥ {score_alerta:.0%}** → Alerta imediato por e-mail
        """)

    with col2:
        st.subheader("🌐 Plataformas Ativas")
        plataformas = {
            "LinkedIn": "LINKEDIN_ATIVO",
            "Gupy": "GUPY_ATIVO",
            "Indeed": "INDEED_ATIVO",
            "Catho": "CATHO_ATIVO",
            "Trampos": "TRAMPOS_ATIVO",
            "Remotar": "REMOTAR_ATIVO",
        }
        for nome, env_var in plataformas.items():
            current = os.getenv(env_var, "false").lower() == "true"
            st.checkbox(nome, value=current, key=f"plat_{env_var}")

    st.markdown("---")
    st.subheader("🔍 Keywords de Busca")
    from config.candidato import CANDIDATO
    keywords_text = st.text_area(
        "Keywords (uma por linha)",
        "\n".join(CANDIDATO.keywords_busca),
        height=200,
    )

    st.markdown("---")
    st.subheader("⏱️ Limites de Candidatura")
    col_l1, col_l2 = st.columns(2)
    with col_l1:
        max_hora = st.number_input(
            "Máx candidaturas/hora por plataforma",
            1, 50,
            int(os.getenv("MAX_CANDIDATURAS_POR_HORA", "10")),
        )
    with col_l2:
        interval_h = st.number_input(
            "Intervalo de busca (horas)",
            1, 24,
            int(os.getenv("SCRAPER_INTERVAL_HORAS", "2")),
        )

    if st.button("💾 Salvar Configurações", type="primary"):
        st.warning(
            "Para persistir as configurações, edite o arquivo `.env` com os novos valores. "
            "Esta interface mostra o estado atual apenas."
        )


# ===========================================================================
# PÁGINA 5 — LOGS
# ===========================================================================

elif PAGINAS[pagina] == "logs":
    st.title("📊 Logs de Execução")

    col_r, col_s = st.columns([3, 1])
    with col_s:
        if st.button("🔄 Atualizar"):
            st.cache_data.clear()
            st.rerun()

    df = get_logs_df()

    if df.empty:
        st.info("Nenhum log de execução disponível.")
        st.markdown("Execute o pipeline para ver os logs aqui.")
    else:
        # Summary cards
        st.subheader("Resumo das Últimas 24h")
        from datetime import timedelta

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Execuções", len(df))
        col2.metric("Vagas Novas Total", int(df["Vagas Novas"].sum()))
        col3.metric("Candidaturas Total", int(df["Candidaturas"].sum()))
        col4.metric("Erros Total", int(df["Erros"].sum()))

        st.markdown("---")
        st.subheader("Histórico de Execuções")
        st.dataframe(df, use_container_width=True, hide_index=True)

        # Error breakdown
        erros_df = df[df["Erros"] > 0]
        if not erros_df.empty:
            st.markdown("---")
            st.subheader("⚠️ Execuções com Erros")
            st.dataframe(
                erros_df[["Agente", "Plataforma", "Erros", "Executado em"]],
                use_container_width=True,
                hide_index=True,
            )

    # Live log viewer
    st.markdown("---")
    st.subheader("📝 Arquivo de Log")
    log_path = ROOT / "logs" / "jobhunter.log"
    if log_path.exists():
        with open(log_path) as f:
            lines = f.readlines()[-100:]
        st.code("".join(lines), language="text")
    else:
        st.info("Arquivo de log não encontrado (será criado na primeira execução).")
