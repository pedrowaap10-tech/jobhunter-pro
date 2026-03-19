"""Catho scraper for JobHunter Pro."""

from __future__ import annotations

import re
from typing import Dict, List
from urllib.parse import quote_plus

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from scrapers.base import BaseScraper
from config.settings import SESSIONS_DIR, HEADLESS

SESSION_FILE = str(SESSIONS_DIR / "catho_session.json")
MAX_PAGES = 5


class CathoScraper(BaseScraper):
    """Playwright-based scraper for Catho."""

    PLATAFORMA = "catho"

    async def buscar_vagas(self, keywords: List[str]) -> List[Dict]:
        self.vagas_encontradas = 0
        self.vagas_novas = 0
        self.vagas_duplicadas = 0

        if not self.browser:
            await self.iniciar_browser(headless=HEADLESS, session_path=SESSION_FILE)

        all_vagas: List[Dict] = []
        seen_hashes: set = set()

        try:
            for keyword in keywords:
                vagas_kw = await self._buscar_por_keyword(keyword)
                for vaga in vagas_kw:
                    self.vagas_encontradas += 1
                    h = vaga.get("url_hash", "")
                    if h and h in seen_hashes:
                        self.vagas_duplicadas += 1
                    else:
                        if h:
                            seen_hashes.add(h)
                        all_vagas.append(vaga)
                        self.vagas_novas += 1
                await self.delay_aleatorio(3.0, 7.0)
        finally:
            try:
                await self.salvar_sessao(SESSION_FILE)
            except Exception:
                pass
            await self.fechar_browser()

        all_vagas = self.filtrar_senior(all_vagas)
        self.log_resumo()
        return all_vagas

    async def _buscar_por_keyword(self, keyword: str) -> List[Dict]:
        vagas: List[Dict] = []
        kw_encoded = quote_plus(keyword)

        for page_num in range(MAX_PAGES):
            url = f"https://www.catho.com.br/vagas/{kw_encoded}/"
            if page_num > 0:
                url += f"?page={page_num + 1}"

            self.logger.info("Catho | keyword='%s' p.%d", keyword, page_num + 1)

            try:
                await self.page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                await self.delay_aleatorio(2.0, 4.0)
            except Exception as exc:
                self.logger.warning("Catho | erro ao carregar página: %s", exc)
                break

            # Extract job cards
            cards = await self.page.query_selector_all(
                'article[class*="job"], div[class*="job-card"], li[class*="job"]'
            )

            if not cards:
                # Try alternative selector
                cards = await self.page.query_selector_all(
                    'a[href*="/vagas/"][href*="/oportunidade-"]'
                )

            if not cards:
                break

            for card in cards:
                try:
                    titulo = ""
                    empresa = ""
                    localidade = ""
                    salario = ""
                    url_vaga = ""

                    # Title
                    title_el = await card.query_selector('h2, h3, [class*="title"], [class*="job-name"]')
                    if title_el:
                        titulo = (await title_el.inner_text() or "").strip()

                    # URL
                    link = await card.query_selector('a[href*="catho.com.br"]')
                    if not link:
                        link = card if await card.evaluate("el => el.tagName.toLowerCase() === 'a'") else None
                    if link:
                        url_vaga = await link.get_attribute("href") or ""
                        if url_vaga and not url_vaga.startswith("http"):
                            url_vaga = "https://www.catho.com.br" + url_vaga

                    if not url_vaga or not titulo:
                        continue

                    # Company
                    company_el = await card.query_selector('[class*="company"], [class*="empresa"]')
                    if company_el:
                        empresa = (await company_el.inner_text() or "").strip()

                    # Location
                    loc_el = await card.query_selector('[class*="location"], [class*="cidade"]')
                    if loc_el:
                        localidade = (await loc_el.inner_text() or "").strip()

                    # Salary
                    sal_el = await card.query_selector('[class*="salary"], [class*="salario"]')
                    if sal_el:
                        salario = (await sal_el.inner_text() or "").strip()

                    vagas.append(self.normalizar_vaga({
                        "titulo": titulo,
                        "empresa": empresa,
                        "url": url_vaga,
                        "localidade": localidade,
                        "salario": salario,
                        "modalidade": "",
                        "descricao": "",
                        "requisitos": "",
                        "nivel": "",
                    }))

                except Exception as exc:
                    self.logger.debug("Erro ao parsear card Catho: %s", exc)

            if len(cards) < 10:
                break

        return vagas
