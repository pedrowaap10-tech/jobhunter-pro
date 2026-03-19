"""
LinkedIn Easy Apply automation agent for JobHunter Pro.

Logs in with saved session (or fresh credentials), navigates to each job,
clicks Easy Apply, fills the multi-step form using Claude for screening
questions, uploads the CV PDF and submits the application.
"""

from __future__ import annotations

import asyncio
import os
import random
from typing import Dict

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from agents.base_agent import BaseAgent

# ---------------------------------------------------------------------------
# Selectors
# ---------------------------------------------------------------------------
SEL_SIGNIN_BTN = 'button[type="submit"]'
SEL_EASY_APPLY_BTN = 'button.jobs-apply-button, button[aria-label*="Easy Apply"], button[aria-label*="Candidatura simplificada"]'
SEL_NEXT_BTN = 'button[aria-label="Continue to next step"], button[aria-label="Continuar para a próxima etapa"]'
SEL_REVIEW_BTN = 'button[aria-label="Review your application"], button[aria-label="Revisar sua candidatura"]'
SEL_SUBMIT_BTN = 'button[aria-label="Submit application"], button[aria-label="Enviar candidatura"]'
SEL_DISMISS_BTN = 'button[aria-label="Dismiss"], button[aria-label="Dispensar"]'
SEL_UPLOAD_INPUT = 'input[type="file"]'
SEL_PHONE_INPUT = 'input[id*="phoneNumber"], input[name*="phone"]'
SEL_FORM_QUESTIONS = 'div.jobs-easy-apply-form-section__grouping'
SEL_EXTERNAL_BTN = 'button.jobs-apply-button[data-job-id]'


class LinkedInAgent(BaseAgent):
    """LinkedIn Easy Apply automation agent."""

    NOME = "LinkedIn Agent"
    PLATAFORMA = "linkedin"

    async def login(self, **kwargs) -> None:
        """
        Log in to LinkedIn via Google OAuth.

        Uses saved session if available; otherwise clicks 'Sign in with Google'
        and handles the Google login flow.
        """
        if not self.page:
            await self.iniciar_browser()

        # Check if already logged in via saved session
        await self.page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=30_000)
        await asyncio.sleep(2)

        if "feed" in self.page.url or "mynetwork" in self.page.url:
            self.logger.info("Sessão LinkedIn já ativa.")
            return

        self.logger.info("Iniciando login LinkedIn via Google…")
        await self.page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded", timeout=30_000)
        await self._delay_humano(1.0, 2.5)

        # Click "Sign in with Google"
        google_clicked = await self._clicar_botao_google(self.page)
        if not google_clicked:
            # Fallback: try direct Google OAuth URL
            await self.page.goto(
                "https://www.linkedin.com/uas/login?session_redirect=https%3A%2F%2Fwww.linkedin.com%2Ffeed%2F",
                wait_until="domcontentloaded", timeout=30_000,
            )
            google_clicked = await self._clicar_botao_google(self.page)

        if not google_clicked:
            self.logger.error("Não foi possível encontrar botão Google no LinkedIn.")
            return

        # Wait for Google popup or redirect
        await asyncio.sleep(2)

        # Handle Google login in popup or same tab
        google_page = self.page
        if len(self.context.pages) > 1:
            google_page = self.context.pages[-1]
            await google_page.bring_to_front()

        ok = await self._login_google(google_page)
        if not ok:
            self.logger.error("Login Google falhou para LinkedIn.")
            return

        # Wait for redirect back to LinkedIn
        await asyncio.sleep(4)
        if len(self.context.pages) > 1:
            await self.page.bring_to_front()

        await self.page.wait_for_load_state("domcontentloaded", timeout=20_000)

        if await self.detect_captcha(self.page):
            self.logger.warning("CAPTCHA detectado durante login LinkedIn.")
            return

        if "feed" in self.page.url or "mynetwork" in self.page.url or "jobs" in self.page.url:
            self.logger.info("Login LinkedIn via Google bem-sucedido.")
            await self.save_session()
        else:
            self.logger.error("Login LinkedIn falhou. URL atual: %s", self.page.url)

    async def candidatar(self, vaga: Dict, curriculo_pdf: str) -> Dict:
        """
        Submit a LinkedIn Easy Apply application.

        Parameters
        ----------
        vaga:
            Normalised job dict with at least 'url', 'titulo', 'empresa'.
        curriculo_pdf:
            Absolute path to the candidate's CV PDF.

        Returns
        -------
        dict with keys: status, screenshot, log
        """
        if not self.can_apply():
            return self._resultado_erro("Limite de candidaturas por hora atingido.")

        vaga_url = vaga.get("url", "")
        titulo = vaga.get("titulo", "vaga")
        empresa = vaga.get("empresa", "empresa")

        if not self.page:
            await self.iniciar_browser()

        # Ensure logged in
        await self.login()

        for tentativa in range(1, 4):
            try:
                self.logger.info(
                    "LinkedIn | Tentativa %d/3 — candidatura: '%s' @ '%s'",
                    tentativa, titulo, empresa
                )
                result = await self._tentar_candidatura(vaga_url, titulo, empresa, curriculo_pdf)
                if result["status"] != "erro":
                    self._registrar_candidatura()
                return result

            except Exception as exc:
                self.logger.warning("Tentativa %d falhou: %s", tentativa, exc)
                if tentativa < 3:
                    await self.delay_aleatorio(5.0, 10.0)

        screenshot = await self.take_screenshot(self.page, vaga_url)
        return self._resultado_erro(f"Todas as 3 tentativas falharam para {vaga_url}", screenshot)

    async def _tentar_candidatura(
        self, vaga_url: str, titulo: str, empresa: str, curriculo_pdf: str
    ) -> Dict:
        """Execute one candidatura attempt."""
        # Navigate to job
        await self.page.goto(vaga_url, wait_until="domcontentloaded", timeout=30_000)
        await self.delay_aleatorio(2.0, 4.0)

        if await self.detect_captcha(self.page):
            screenshot = await self.take_screenshot(self.page, vaga_url)
            return self._resultado_captcha(vaga_url, screenshot)

        # Look for Easy Apply button
        easy_apply = None
        for sel in [
            'button.jobs-apply-button',
            'button[aria-label*="Easy Apply"]',
            'button[aria-label*="Candidatura simplificada"]',
            'button[aria-label*="Apply"]',
        ]:
            try:
                easy_apply = await self.page.wait_for_selector(sel, timeout=8_000)
                if easy_apply:
                    break
            except PlaywrightTimeoutError:
                continue

        if not easy_apply:
            # Check if external application
            try:
                ext = await self.page.query_selector('button.jobs-apply-button')
                if ext:
                    text = (await ext.inner_text() or "").lower()
                    if "apply" in text or "candidat" in text:
                        screenshot = await self.take_screenshot(self.page, vaga_url)
                        return self._resultado_manual("Candidatura externa — aplicar manualmente.", screenshot)
            except Exception:
                pass
            screenshot = await self.take_screenshot(self.page, vaga_url)
            return self._resultado_manual("Botão Easy Apply não encontrado.", screenshot)

        # Check if it's external redirect
        btn_text = (await easy_apply.inner_text() or "").lower()
        if "external" in btn_text or "site da empresa" in btn_text:
            screenshot = await self.take_screenshot(self.page, vaga_url)
            return self._resultado_manual("Candidatura redireciona para site externo.", screenshot)

        await easy_apply.click()
        await self.delay_aleatorio(1.5, 3.0)

        # Navigate the multi-step form
        max_steps = 10
        for step in range(max_steps):
            self.logger.debug("LinkedIn form | passo %d", step + 1)

            if await self.detect_captcha(self.page):
                screenshot = await self.take_screenshot(self.page, vaga_url)
                return self._resultado_captcha(vaga_url, screenshot)

            # Try to fill phone if present
            await self._preencher_telefone()

            # Answer screening questions with Claude
            await self._responder_perguntas_formulario(titulo, empresa)

            # Upload CV if file input is visible
            await self._fazer_upload_cv(curriculo_pdf)

            # Try to advance to next step
            advanced = await self._avancar_formulario()
            if advanced == "submitted":
                screenshot = await self.take_screenshot(self.page, vaga_url)
                self.logger.info("Candidatura enviada: '%s' @ '%s'", titulo, empresa)
                return self._resultado_enviada(
                    f"Candidatura enviada com sucesso para '{titulo}' @ '{empresa}'.",
                    screenshot,
                )
            elif advanced == "error":
                break
            elif advanced == "done":
                break

        screenshot = await self.take_screenshot(self.page, vaga_url)
        return self._resultado_erro("Não foi possível completar o formulário.", screenshot)

    async def _preencher_telefone(self) -> None:
        """Fill phone number if the field is visible."""
        from config.candidato import CANDIDATO
        try:
            phone_el = await self.page.query_selector(SEL_PHONE_INPUT)
            if phone_el:
                current = await phone_el.input_value()
                if not current or current.strip() == "":
                    await phone_el.fill(CANDIDATO.telefone)
        except Exception:
            pass

    async def _responder_perguntas_formulario(self, titulo: str, empresa: str) -> None:
        """Use Claude to answer visible screening questions."""
        from ai.claude_client import claude
        from config.candidato import CANDIDATO

        try:
            questions = await self.page.query_selector_all(
                'div.jobs-easy-apply-form-section__grouping label, '
                'div[class*="form-component"] label'
            )
            for q_el in questions[:5]:  # max 5 questions
                pergunta = (await q_el.inner_text() or "").strip()
                if not pergunta or len(pergunta) < 5:
                    continue

                # Find nearby input
                parent = await q_el.evaluate_handle("el => el.closest('div')")
                input_el = await parent.as_element().query_selector('input[type="text"], textarea')
                if not input_el:
                    continue

                # Check if already filled
                current = await input_el.input_value()
                if current and current.strip():
                    continue

                # Get Claude answer
                resposta = await claude.responder_pergunta_formulario(
                    pergunta,
                    CANDIDATO.texto_completo_perfil()[:800],
                )
                await input_el.fill(resposta)
                await asyncio.sleep(random.uniform(0.3, 0.8))

        except Exception as exc:
            self.logger.debug("Erro ao responder perguntas: %s", exc)

    async def _fazer_upload_cv(self, curriculo_pdf: str) -> None:
        """Upload the CV PDF if a file input is present."""
        if not curriculo_pdf:
            return
        try:
            upload_input = await self.page.query_selector(SEL_UPLOAD_INPUT)
            if upload_input:
                is_visible = await upload_input.is_visible()
                if is_visible or True:  # hidden inputs also need to be set
                    await upload_input.set_input_files(curriculo_pdf)
                    await asyncio.sleep(1.5)
                    self.logger.info("CV PDF enviado: %s", curriculo_pdf)
        except Exception as exc:
            self.logger.debug("Não foi possível fazer upload do CV: %s", exc)

    async def _avancar_formulario(self) -> str:
        """
        Try to click Submit, Review, or Next button.

        Returns:
            "submitted"  — application sent
            "advanced"   — moved to next step
            "done"       — no known button found (may be done)
            "error"      — an error occurred
        """
        # 1. Try Submit
        for submit_sel in [
            'button[aria-label="Submit application"]',
            'button[aria-label="Enviar candidatura"]',
            'button[data-easy-apply-next-button]',
        ]:
            try:
                btn = await self.page.query_selector(submit_sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(2)
                    return "submitted"
            except Exception:
                pass

        # 2. Try Review
        for review_sel in [
            'button[aria-label="Review your application"]',
            'button[aria-label="Revisar sua candidatura"]',
        ]:
            try:
                btn = await self.page.query_selector(review_sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(1.5)
                    return "advanced"
            except Exception:
                pass

        # 3. Try Next
        for next_sel in [
            'button[aria-label="Continue to next step"]',
            'button[aria-label="Continuar para a próxima etapa"]',
            'button[aria-label="Next"]',
        ]:
            try:
                btn = await self.page.query_selector(next_sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    await asyncio.sleep(1.5)
                    return "advanced"
            except Exception:
                pass

        return "done"
