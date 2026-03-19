"""
Gupy automation agent for JobHunter Pro.

Handles login, form filling and CV upload on jobs.gupy.io portals.
"""

from __future__ import annotations

import asyncio
import os
from typing import Dict

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from agents.base_agent import BaseAgent

GUPY_EMAIL = os.getenv("GUPY_EMAIL", "")
GUPY_PASSWORD = os.getenv("GUPY_PASSWORD", "")


class GupyAgent(BaseAgent):
    """Gupy candidatura automation agent."""

    NOME = "Gupy Agent"
    PLATAFORMA = "gupy"

    async def login(self, login_url: str = "https://portal.gupy.io/login") -> None:
        """Log in to Gupy portal."""
        if not self.page:
            await self.iniciar_browser()

        if not GUPY_EMAIL or not GUPY_PASSWORD:
            raise ValueError("GUPY_EMAIL e GUPY_PASSWORD devem estar no .env")

        self.logger.info("Fazendo login Gupy…")
        await self.page.goto(login_url, wait_until="domcontentloaded", timeout=30_000)
        await self.delay_aleatorio(1.5, 3.0)

        # Fill email
        try:
            await self.page.wait_for_selector('input[type="email"]', timeout=10_000)
            await self._digitar_humano(self.page, 'input[type="email"]', GUPY_EMAIL)
            await self.delay_aleatorio(0.5, 1.0)
        except PlaywrightTimeoutError:
            self.logger.warning("Campo de email não encontrado.")
            return

        # Fill password
        try:
            await self._digitar_humano(self.page, 'input[type="password"]', GUPY_PASSWORD)
            await self.delay_aleatorio(0.5, 1.0)
        except Exception:
            self.logger.warning("Campo de senha não encontrado.")
            return

        # Submit
        try:
            await self.page.click('button[type="submit"]')
            await self.page.wait_for_load_state("domcontentloaded", timeout=20_000)
            await asyncio.sleep(2)
        except Exception as exc:
            self.logger.error("Erro ao submeter login Gupy: %s", exc)
            return

        if await self.detect_captcha(self.page):
            self.logger.warning("CAPTCHA detectado no login Gupy.")
            return

        await self.save_session()
        self.logger.info("Login Gupy concluído. URL: %s", self.page.url)

    async def candidatar(self, vaga: Dict, curriculo_pdf: str) -> Dict:
        """Submit a Gupy job application."""
        if not self.can_apply():
            return self._resultado_erro("Limite de candidaturas por hora atingido.")

        vaga_url = vaga.get("url", "")
        titulo = vaga.get("titulo", "vaga")
        empresa = vaga.get("empresa", "empresa")

        if not self.page:
            await self.iniciar_browser()

        for tentativa in range(1, 4):
            try:
                result = await self._tentar_candidatura(vaga_url, titulo, empresa, curriculo_pdf)
                if result["status"] != "erro":
                    self._registrar_candidatura()
                return result
            except Exception as exc:
                self.logger.warning("Tentativa %d falhou: %s", tentativa, exc)
                if tentativa < 3:
                    await self.delay_aleatorio(5.0, 10.0)

        screenshot = await self.take_screenshot(self.page, vaga_url)
        return self._resultado_erro(f"Todas tentativas falharam: {vaga_url}", screenshot)

    async def _tentar_candidatura(
        self, vaga_url: str, titulo: str, empresa: str, curriculo_pdf: str
    ) -> Dict:
        await self.page.goto(vaga_url, wait_until="domcontentloaded", timeout=30_000)
        await self.delay_aleatorio(2.0, 4.0)

        if await self.detect_captcha(self.page):
            screenshot = await self.take_screenshot(self.page, vaga_url)
            return self._resultado_captcha(vaga_url, screenshot)

        # Click Apply button
        apply_clicked = False
        for sel in [
            'button[data-testid="job-apply-button"]',
            'button:has-text("Candidatar-se")',
            'a:has-text("Candidatar-se")',
            'button:has-text("Apply")',
        ]:
            try:
                btn = await self.page.wait_for_selector(sel, timeout=8_000)
                if btn:
                    await btn.click()
                    apply_clicked = True
                    await asyncio.sleep(2)
                    break
            except PlaywrightTimeoutError:
                continue

        if not apply_clicked:
            screenshot = await self.take_screenshot(self.page, vaga_url)
            return self._resultado_manual("Botão candidatar-se não encontrado.", screenshot)

        # Handle login if redirected
        if "login" in self.page.url or "signin" in self.page.url:
            await self.login(self.page.url)
            await asyncio.sleep(2)
            await self.page.goto(vaga_url, wait_until="domcontentloaded", timeout=30_000)
            await asyncio.sleep(2)

        # Fill form fields
        await self._preencher_campos_basicos()

        # Upload CV
        await self._fazer_upload_cv(curriculo_pdf)

        # Answer questions
        await self._responder_perguntas(titulo, empresa)

        # Submit
        submitted = await self._submeter_formulario()

        screenshot = await self.take_screenshot(self.page, vaga_url)

        if submitted:
            return self._resultado_enviada(
                f"Candidatura Gupy enviada: '{titulo}' @ '{empresa}'", screenshot
            )
        return self._resultado_erro("Não foi possível submeter o formulário Gupy.", screenshot)

    async def _preencher_campos_basicos(self) -> None:
        """Fill basic contact fields."""
        from config.candidato import CANDIDATO
        campos = {
            'input[name="name"], input[placeholder*="nome"], input[placeholder*="Name"]': CANDIDATO.nome,
            'input[name="email"], input[type="email"]': CANDIDATO.email,
            'input[name="phone"], input[placeholder*="telefone"], input[placeholder*="celular"]': CANDIDATO.telefone,
        }
        for selector, valor in campos.items():
            try:
                el = await self.page.query_selector(selector)
                if el and await el.is_visible():
                    current = await el.input_value()
                    if not current or not current.strip():
                        await el.fill(valor)
                        await asyncio.sleep(0.3)
            except Exception:
                pass

    async def _fazer_upload_cv(self, curriculo_pdf: str) -> None:
        if not curriculo_pdf:
            return
        try:
            upload_input = await self.page.query_selector('input[type="file"]')
            if upload_input:
                await upload_input.set_input_files(curriculo_pdf)
                await asyncio.sleep(2)
                self.logger.info("CV PDF enviado no Gupy.")
        except Exception as exc:
            self.logger.debug("Upload CV falhou: %s", exc)

    async def _responder_perguntas(self, titulo: str, empresa: str) -> None:
        from ai.claude_client import claude
        from config.candidato import CANDIDATO
        try:
            labels = await self.page.query_selector_all('label')
            for label in labels[:6]:
                pergunta = (await label.inner_text() or "").strip()
                if not pergunta or len(pergunta) < 5:
                    continue
                label_for = await label.get_attribute("for")
                if not label_for:
                    continue
                input_el = await self.page.query_selector(f'#{label_for}')
                if not input_el:
                    continue
                tag = await input_el.evaluate("el => el.tagName.toLowerCase()")
                if tag not in ("input", "textarea"):
                    continue
                current = await input_el.input_value()
                if current and current.strip():
                    continue
                resposta = await claude.responder_pergunta_formulario(
                    pergunta, CANDIDATO.texto_completo_perfil()[:800]
                )
                await input_el.fill(resposta)
                await asyncio.sleep(0.4)
        except Exception as exc:
            self.logger.debug("Erro ao responder perguntas Gupy: %s", exc)

    async def _submeter_formulario(self) -> bool:
        for sel in [
            'button[type="submit"]',
            'button:has-text("Enviar candidatura")',
            'button:has-text("Submit")',
            'button:has-text("Finalizar")',
        ]:
            try:
                btn = await self.page.query_selector(sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(3)
                    return True
            except Exception:
                pass
        return False
