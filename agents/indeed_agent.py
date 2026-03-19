"""
Indeed Brasil automation agent for JobHunter Pro.
"""

from __future__ import annotations

import asyncio
import os
from typing import Dict

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from agents.base_agent import BaseAgent

INDEED_EMAIL = os.getenv("INDEED_EMAIL", "")
INDEED_PASSWORD = os.getenv("INDEED_PASSWORD", "")


class IndeedAgent(BaseAgent):
    """Indeed Brasil candidatura automation agent."""

    NOME = "Indeed Agent"
    PLATAFORMA = "indeed"

    async def login(self, **kwargs) -> None:
        if not self.page:
            await self.iniciar_browser()

        if not INDEED_EMAIL or not INDEED_PASSWORD:
            raise ValueError("INDEED_EMAIL e INDEED_PASSWORD devem estar no .env")

        self.logger.info("Fazendo login Indeed…")
        await self.page.goto(
            "https://secure.indeed.com/account/login",
            wait_until="domcontentloaded",
            timeout=30_000,
        )
        await self.delay_aleatorio(1.5, 3.0)

        try:
            # Step 1: email
            await self.page.wait_for_selector('#ifl-InputFormField-3, input[name="__email"]', timeout=10_000)
            await self._digitar_humano(
                self.page, '#ifl-InputFormField-3, input[name="__email"]', INDEED_EMAIL
            )
            await self.delay_aleatorio(0.5, 1.0)
            await self.page.click('button[type="submit"]')
            await asyncio.sleep(2)

            # Step 2: password (may be on new page)
            try:
                await self.page.wait_for_selector('input[type="password"]', timeout=8_000)
                await self._digitar_humano(self.page, 'input[type="password"]', INDEED_PASSWORD)
                await self.delay_aleatorio(0.5, 1.0)
                await self.page.click('button[type="submit"]')
                await self.page.wait_for_load_state("domcontentloaded", timeout=20_000)
                await asyncio.sleep(2)
            except PlaywrightTimeoutError:
                self.logger.warning("Campo de senha não apareceu — possível verificação extra.")

        except Exception as exc:
            self.logger.error("Erro no login Indeed: %s", exc)
            return

        if await self.detect_captcha(self.page):
            self.logger.warning("CAPTCHA detectado no login Indeed.")
            return

        await self.save_session()
        self.logger.info("Login Indeed concluído. URL: %s", self.page.url)

    async def candidatar(self, vaga: Dict, curriculo_pdf: str) -> Dict:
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

        # Handle login redirect
        if "login" in self.page.url or "account" in self.page.url:
            await self.login()
            await asyncio.sleep(1)
            await self.page.goto(vaga_url, wait_until="domcontentloaded", timeout=30_000)
            await asyncio.sleep(2)

        # Click Apply / Candidatar-se
        apply_clicked = False
        for sel in [
            'button[id="indeedApplyButton"]',
            'button:has-text("Candidatura simplificada")',
            'button:has-text("Apply now")',
            'a:has-text("Candidatar-se")',
            'span[id="applyButtonLinkContainer"] a',
        ]:
            try:
                btn = await self.page.wait_for_selector(sel, timeout=6_000)
                if btn:
                    href = await btn.get_attribute("href")
                    if href and "http" in href and "indeed.com" not in href:
                        screenshot = await self.take_screenshot(self.page, vaga_url)
                        return self._resultado_manual(
                            "Candidatura Indeed redireciona para site externo.", screenshot
                        )
                    await btn.click()
                    apply_clicked = True
                    await asyncio.sleep(2)
                    break
            except PlaywrightTimeoutError:
                continue

        if not apply_clicked:
            screenshot = await self.take_screenshot(self.page, vaga_url)
            return self._resultado_manual("Botão Apply não encontrado (Indeed).", screenshot)

        # If a new tab opened, switch to it
        pages = self.context.pages if self.context else []
        if len(pages) > 1:
            self.page = pages[-1]
            await self.page.wait_for_load_state("domcontentloaded", timeout=15_000)
            await asyncio.sleep(2)

        # Upload resume if requested
        await self._fazer_upload_cv(curriculo_pdf)

        # Fill contact fields
        await self._preencher_campos()

        # Answer screening questions
        await self._responder_perguntas(titulo, empresa)

        # Navigate and submit
        for _ in range(10):
            advanced = await self._avancar_ou_submeter()
            if advanced == "submitted":
                screenshot = await self.take_screenshot(self.page, vaga_url)
                return self._resultado_enviada(
                    f"Candidatura Indeed enviada: '{titulo}' @ '{empresa}'", screenshot
                )
            elif advanced == "done":
                break
            await asyncio.sleep(1.5)

        screenshot = await self.take_screenshot(self.page, vaga_url)
        return self._resultado_erro("Não foi possível completar candidatura Indeed.", screenshot)

    async def _fazer_upload_cv(self, curriculo_pdf: str) -> None:
        if not curriculo_pdf:
            return
        try:
            upload = await self.page.query_selector('input[type="file"]')
            if upload:
                await upload.set_input_files(curriculo_pdf)
                await asyncio.sleep(2)
        except Exception as exc:
            self.logger.debug("Upload CV Indeed falhou: %s", exc)

    async def _preencher_campos(self) -> None:
        from config.candidato import CANDIDATO
        campos = {
            'input[name="phone"]': CANDIDATO.telefone,
            'input[id*="phone"]': CANDIDATO.telefone,
        }
        for sel, val in campos.items():
            try:
                el = await self.page.query_selector(sel)
                if el and await el.is_visible():
                    cv = await el.input_value()
                    if not cv or not cv.strip():
                        await el.fill(val)
            except Exception:
                pass

    async def _responder_perguntas(self, titulo: str, empresa: str) -> None:
        from ai.claude_client import claude
        from config.candidato import CANDIDATO
        try:
            labels = await self.page.query_selector_all('label.ia-BasePage-label, label')
            for label in labels[:5]:
                pergunta = (await label.inner_text() or "").strip()
                if not pergunta or len(pergunta) < 5:
                    continue
                label_for = await label.get_attribute("for")
                if not label_for:
                    continue
                el = await self.page.query_selector(f'#{label_for}')
                if not el:
                    continue
                tag = await el.evaluate("e => e.tagName.toLowerCase()")
                if tag not in ("input", "textarea", "select"):
                    continue
                current = await el.input_value()
                if current and current.strip():
                    continue
                resposta = await claude.responder_pergunta_formulario(
                    pergunta, CANDIDATO.texto_completo_perfil()[:800]
                )
                await el.fill(resposta)
                await asyncio.sleep(0.4)
        except Exception as exc:
            self.logger.debug("Erro perguntas Indeed: %s", exc)

    async def _avancar_ou_submeter(self) -> str:
        for sel in [
            'button[aria-label="Submit your application"]',
            'button:has-text("Submit application")',
            'button:has-text("Enviar candidatura")',
            'button:has-text("Submit")',
        ]:
            try:
                btn = await self.page.query_selector(sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(2)
                    return "submitted"
            except Exception:
                pass

        for sel in [
            'button:has-text("Continue")',
            'button:has-text("Continuar")',
            'button:has-text("Next")',
            'button:has-text("Próximo")',
        ]:
            try:
                btn = await self.page.query_selector(sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(1.5)
                    return "advanced"
            except Exception:
                pass

        return "done"
