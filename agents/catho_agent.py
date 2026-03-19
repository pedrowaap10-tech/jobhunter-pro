"""
Catho automation agent for JobHunter Pro.
"""

from __future__ import annotations

import asyncio
import os
from typing import Dict

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from agents.base_agent import BaseAgent

CATHO_EMAIL = os.getenv("CATHO_EMAIL", "")
CATHO_PASSWORD = os.getenv("CATHO_PASSWORD", "")


class CathoAgent(BaseAgent):
    """Catho candidatura automation agent."""

    NOME = "Catho Agent"
    PLATAFORMA = "catho"

    async def login(self, **kwargs) -> None:
        if not self.page:
            await self.iniciar_browser()

        if not CATHO_EMAIL or not CATHO_PASSWORD:
            raise ValueError("CATHO_EMAIL e CATHO_PASSWORD devem estar no .env")

        self.logger.info("Fazendo login Catho…")
        await self.page.goto(
            "https://login.catho.com.br/login",
            wait_until="domcontentloaded",
            timeout=30_000,
        )
        await self.delay_aleatorio(1.5, 3.0)

        try:
            await self.page.wait_for_selector('input[type="email"], input[name="email"]', timeout=10_000)
            await self._digitar_humano(self.page, 'input[type="email"], input[name="email"]', CATHO_EMAIL)
            await self.delay_aleatorio(0.5, 1.0)
            await self._digitar_humano(self.page, 'input[type="password"]', CATHO_PASSWORD)
            await self.delay_aleatorio(0.3, 0.8)
            await self.page.click('button[type="submit"]')
            await self.page.wait_for_load_state("domcontentloaded", timeout=20_000)
            await asyncio.sleep(2)
        except Exception as exc:
            self.logger.error("Erro no login Catho: %s", exc)
            return

        if await self.detect_captcha(self.page):
            self.logger.warning("CAPTCHA detectado no login Catho.")
            return

        await self.save_session()
        self.logger.info("Login Catho concluído. URL: %s", self.page.url)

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

        # Handle login wall
        if "login" in self.page.url:
            await self.login()
            await asyncio.sleep(1)
            await self.page.goto(vaga_url, wait_until="domcontentloaded", timeout=30_000)
            await asyncio.sleep(2)

        # Click Candidatar-se
        apply_clicked = False
        for sel in [
            'a[href*="candidatura"], button:has-text("Candidatar-se")',
            'a:has-text("Candidatar-se")',
            'button:has-text("Me candidatar")',
        ]:
            try:
                btn = await self.page.wait_for_selector(sel, timeout=6_000)
                if btn:
                    await btn.click()
                    apply_clicked = True
                    await asyncio.sleep(2)
                    break
            except PlaywrightTimeoutError:
                continue

        if not apply_clicked:
            screenshot = await self.take_screenshot(self.page, vaga_url)
            return self._resultado_manual("Botão candidatar-se não encontrado (Catho).", screenshot)

        # Confirm candidatura if confirmation dialog appears
        try:
            confirm = await self.page.query_selector(
                'button:has-text("Confirmar"), button:has-text("Confirmar candidatura")'
            )
            if confirm and await confirm.is_visible():
                await confirm.click()
                await asyncio.sleep(2)
        except Exception:
            pass

        screenshot = await self.take_screenshot(self.page, vaga_url)

        # Check URL for success indicators
        current_url = self.page.url
        if "sucesso" in current_url or "confirmacao" in current_url or "success" in current_url:
            return self._resultado_enviada(
                f"Candidatura Catho enviada: '{titulo}' @ '{empresa}'", screenshot
            )

        # Check page content for success
        try:
            content = await self.page.content()
            if any(kw in content.lower() for kw in ["candidatura enviada", "sucesso", "parabéns"]):
                return self._resultado_enviada(
                    f"Candidatura Catho enviada: '{titulo}' @ '{empresa}'", screenshot
                )
        except Exception:
            pass

        return self._resultado_erro("Não foi possível confirmar envio da candidatura Catho.", screenshot)
