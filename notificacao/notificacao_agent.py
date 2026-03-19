"""
Notification agent for JobHunter Pro.

Sends emails via Gmail SMTP (App Password) for:
- Daily summary
- High-score job alerts (>= 0.85)
- CAPTCHA pending alerts
- Critical error notifications
"""

from __future__ import annotations

import logging
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, List, Optional

from config.settings import (
    EMAIL_DESTINO,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USER,
)

logger = logging.getLogger(__name__)


class NotificacaoAgent:
    """
    Email notification agent using smtplib + Gmail App Password.

    Usage::

        agente = NotificacaoAgent()
        agente.resumo_diario(stats)
        agente.alerta_vaga_alta(vaga, score=0.91)
        agente.alerta_captcha("linkedin", "https://...")
    """

    def __init__(self) -> None:
        self.smtp_host = SMTP_HOST
        self.smtp_port = SMTP_PORT
        self.smtp_user = SMTP_USER
        self.smtp_password = SMTP_PASSWORD
        self.email_destino = EMAIL_DESTINO

    def _pode_enviar(self) -> bool:
        if not self.smtp_user or not self.smtp_password:
            logger.warning("SMTP_USER ou SMTP_PASSWORD não configurados; e-mail não enviado.")
            return False
        if not self.email_destino:
            logger.warning("EMAIL_DESTINO não configurado; e-mail não enviado.")
            return False
        return True

    def enviar_email(self, assunto: str, corpo_html: str) -> bool:
        """
        Send an HTML email via SMTP with TLS.

        Returns True on success, False on failure.
        """
        if not self._pode_enviar():
            return False

        msg = MIMEMultipart("alternative")
        msg["Subject"] = assunto
        msg["From"] = self.smtp_user
        msg["To"] = self.email_destino
        msg.attach(MIMEText(corpo_html, "html", "utf-8"))

        try:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(self.smtp_user, self.smtp_password)
                server.sendmail(self.smtp_user, [self.email_destino], msg.as_string())
            logger.info("E-mail enviado: %s → %s", assunto[:60], self.email_destino)
            return True
        except smtplib.SMTPAuthenticationError:
            logger.error("SMTP: Autenticação falhou. Verifique SMTP_USER e SMTP_PASSWORD (App Password).")
            return False
        except smtplib.SMTPException as exc:
            logger.error("SMTP: Falha no envio: %s", exc)
            return False
        except Exception as exc:
            logger.error("Erro ao enviar e-mail: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Notification types
    # ------------------------------------------------------------------

    def resumo_diario(self, stats: Dict) -> bool:
        """
        Send a daily summary email.

        Expected keys in stats:
            vagas_encontradas, vagas_novas, candidaturas_enviadas,
            candidaturas_erro, candidaturas_manual, vagas_altas (list),
            por_plataforma (dict), erros (list)
        """
        hoje = datetime.now().strftime("%d/%m/%Y")
        vagas_altas: List[Dict] = stats.get("vagas_altas", [])
        por_plataforma: Dict = stats.get("por_plataforma", {})
        erros: List[str] = stats.get("erros", [])

        vagas_altas_html = ""
        if vagas_altas:
            rows = "".join(
                f"<tr><td>{v.get('titulo','')}</td>"
                f"<td>{v.get('empresa','')}</td>"
                f"<td><b>{v.get('score_fit', 0):.0%}</b></td>"
                f"<td><a href='{v.get('url','#')}'>Ver vaga</a></td></tr>"
                for v in vagas_altas[:10]
            )
            vagas_altas_html = f"""
            <h3 style="color:#2563eb;">⭐ Vagas com Score Alto (≥85%)</h3>
            <table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;width:100%;">
            <tr style="background:#dbeafe;"><th>Título</th><th>Empresa</th><th>Score</th><th>Link</th></tr>
            {rows}
            </table>
            """

        plataforma_html = ""
        if por_plataforma:
            rows = "".join(
                f"<tr><td>{p}</td><td>{d.get('encontradas',0)}</td>"
                f"<td>{d.get('candidatadas',0)}</td></tr>"
                for p, d in por_plataforma.items()
            )
            plataforma_html = f"""
            <h3>📊 Por Plataforma</h3>
            <table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;">
            <tr style="background:#f1f5f9;"><th>Plataforma</th><th>Encontradas</th><th>Candidatadas</th></tr>
            {rows}
            </table>
            """

        erros_html = ""
        if erros:
            items = "".join(f"<li>{e}</li>" for e in erros[:10])
            erros_html = f"<h3 style='color:#dc2626;'>⚠️ Erros</h3><ul>{items}</ul>"

        corpo = f"""
        <html><body style="font-family:Arial,sans-serif;max-width:800px;margin:auto;">
        <div style="background:#1e40af;color:white;padding:20px;border-radius:8px 8px 0 0;">
            <h1 style="margin:0;">🤖 JobHunter Pro — Resumo Diário</h1>
            <p style="margin:5px 0 0;">📅 {hoje}</p>
        </div>
        <div style="background:#f8fafc;padding:20px;border:1px solid #e2e8f0;">
            <div style="display:flex;gap:16px;flex-wrap:wrap;">
                <div style="background:white;border-radius:8px;padding:16px;min-width:120px;text-align:center;border:1px solid #e2e8f0;">
                    <div style="font-size:2em;font-weight:bold;color:#2563eb;">{stats.get('vagas_encontradas', 0)}</div>
                    <div style="color:#64748b;">Vagas Encontradas</div>
                </div>
                <div style="background:white;border-radius:8px;padding:16px;min-width:120px;text-align:center;border:1px solid #e2e8f0;">
                    <div style="font-size:2em;font-weight:bold;color:#16a34a;">{stats.get('candidaturas_enviadas', 0)}</div>
                    <div style="color:#64748b;">Candidaturas</div>
                </div>
                <div style="background:white;border-radius:8px;padding:16px;min-width:120px;text-align:center;border:1px solid #e2e8f0;">
                    <div style="font-size:2em;font-weight:bold;color:#d97706;">{stats.get('candidaturas_manual', 0)}</div>
                    <div style="color:#64748b;">Requer Manual</div>
                </div>
                <div style="background:white;border-radius:8px;padding:16px;min-width:120px;text-align:center;border:1px solid #e2e8f0;">
                    <div style="font-size:2em;font-weight:bold;color:#dc2626;">{stats.get('candidaturas_erro', 0)}</div>
                    <div style="color:#64748b;">Erros</div>
                </div>
            </div>
            {vagas_altas_html}
            {plataforma_html}
            {erros_html}
        </div>
        <div style="background:#f1f5f9;padding:12px;text-align:center;color:#64748b;font-size:12px;">
            JobHunter Pro 🤖 — Sistema autônomo de candidaturas
        </div>
        </body></html>
        """
        return self.enviar_email(f"[JobHunter Pro] Resumo Diário — {hoje}", corpo)

    def alerta_vaga_alta(self, vaga: Dict, score: float) -> bool:
        """Send immediate alert for high-score job (>= 0.85)."""
        titulo = vaga.get("titulo", "Vaga")
        empresa = vaga.get("empresa", "Empresa")
        url = vaga.get("url", "#")
        plataforma = vaga.get("plataforma", "")
        score_pct = f"{score:.0%}"

        corpo = f"""
        <html><body style="font-family:Arial,sans-serif;max-width:600px;margin:auto;">
        <div style="background:#16a34a;color:white;padding:20px;border-radius:8px 8px 0 0;">
            <h2 style="margin:0;">⭐ Vaga com Score Alto Encontrada!</h2>
        </div>
        <div style="background:white;padding:24px;border:1px solid #e2e8f0;">
            <table cellpadding="8" style="width:100%;">
                <tr><td><b>Cargo:</b></td><td>{titulo}</td></tr>
                <tr><td><b>Empresa:</b></td><td>{empresa}</td></tr>
                <tr><td><b>Plataforma:</b></td><td>{plataforma}</td></tr>
                <tr><td><b>Score de Fit:</b></td>
                    <td><span style="background:#dcfce7;color:#16a34a;padding:4px 8px;border-radius:4px;font-weight:bold;">{score_pct}</span></td>
                </tr>
            </table>
            <br>
            <a href="{url}" style="background:#2563eb;color:white;padding:12px 24px;border-radius:6px;text-decoration:none;display:inline-block;">
                👁️ Ver Vaga
            </a>
        </div>
        </body></html>
        """
        return self.enviar_email(f"⭐ Vaga Alta Prioridade: {titulo} @ {empresa} ({score_pct})", corpo)

    def alerta_captcha(self, plataforma: str, vaga_url: str) -> bool:
        """Alert when CAPTCHA is detected — requires manual intervention."""
        corpo = f"""
        <html><body style="font-family:Arial,sans-serif;max-width:600px;margin:auto;">
        <div style="background:#dc2626;color:white;padding:20px;border-radius:8px 8px 0 0;">
            <h2 style="margin:0;">🚨 CAPTCHA Detectado — Ação Necessária</h2>
        </div>
        <div style="background:white;padding:24px;border:1px solid #e2e8f0;">
            <p><b>Plataforma:</b> {plataforma.upper()}</p>
            <p><b>URL da vaga:</b> <a href="{vaga_url}">{vaga_url[:80]}</a></p>
            <p style="color:#dc2626;">O sistema detectou um CAPTCHA e <b>pausou as candidaturas</b> nesta plataforma.</p>
            <p>Acesse o sistema, resolva o CAPTCHA manualmente e reinicie o agente.</p>
            <a href="{vaga_url}" style="background:#dc2626;color:white;padding:12px 24px;border-radius:6px;text-decoration:none;display:inline-block;">
                🔓 Resolver CAPTCHA
            </a>
        </div>
        </body></html>
        """
        return self.enviar_email(
            f"🚨 CAPTCHA pendente — {plataforma.upper()} — JobHunter Pro", corpo
        )

    def notificar_erro_critico(self, agente: str, erro: str) -> bool:
        """Alert for critical system errors."""
        ts = datetime.now().strftime("%d/%m/%Y %H:%M")
        corpo = f"""
        <html><body style="font-family:Arial,sans-serif;max-width:600px;margin:auto;">
        <div style="background:#7c3aed;color:white;padding:20px;border-radius:8px 8px 0 0;">
            <h2 style="margin:0;">💥 Erro Crítico — JobHunter Pro</h2>
        </div>
        <div style="background:white;padding:24px;border:1px solid #e2e8f0;">
            <p><b>Agente:</b> {agente}</p>
            <p><b>Horário:</b> {ts}</p>
            <p><b>Erro:</b></p>
            <pre style="background:#fef2f2;border:1px solid #fecaca;padding:12px;border-radius:4px;overflow-x:auto;">{erro[:1000]}</pre>
        </div>
        </body></html>
        """
        return self.enviar_email(f"💥 Erro Crítico em {agente} — JobHunter Pro", corpo)


# Module-level singleton
notificacao = NotificacaoAgent()

__all__ = ["NotificacaoAgent", "notificacao"]
