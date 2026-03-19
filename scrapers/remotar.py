"""Remotar.com.br scraper for JobHunter Pro."""

from __future__ import annotations

from typing import Dict, List
from urllib.parse import quote_plus

from scrapers.base import BaseScraper
from config.settings import HEADLESS


class RemotarScraper(BaseScraper):
    """Playwright-based scraper for Remotar.com.br."""

    PLATAFORMA = "remotar"

    async def buscar_vagas(self, keywords: List[str]) -> List[Dict]:
        self.vagas_encontradas = 0
        self.vagas_novas = 0
        self.vagas_duplicadas = 0

        if not self.browser:
            await self.iniciar_browser(headless=HEADLESS)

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
                await self.delay_aleatorio(2.0, 5.0)
        finally:
            await self.fechar_browser()

        all_vagas = self.filtrar_senior(all_vagas)
        self.log_resumo()
        return all_vagas

    async def _buscar_por_keyword(self, keyword: str) -> List[Dict]:
        vagas: List[Dict] = []
        kw_encoded = quote_plus(keyword)
        url = f"https://remotar.com.br/search/{kw_encoded}"

        self.logger.info("Remotar | keyword='%s'", keyword)

        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            await self.delay_aleatorio(2.0, 4.0)
        except Exception as exc:
            self.logger.warning("Remotar | erro ao carregar: %s", exc)
            return vagas

        cards = await self.page.query_selector_all(
            '.job-card, article.job, div[class*="job"], li[class*="vacancy"]'
        )

        for card in cards:
            try:
                titulo = ""
                empresa = ""
                url_vaga = ""

                title_el = await card.query_selector('h2, h3, .title, [class*="title"]')
                if title_el:
                    titulo = (await title_el.inner_text() or "").strip()

                link = await card.query_selector('a[href*="remotar.com.br"], a')
                if link:
                    href = await link.get_attribute("href") or ""
                    url_vaga = href if href.startswith("http") else "https://remotar.com.br" + href

                if not titulo or not url_vaga:
                    continue

                company_el = await card.query_selector('[class*="company"], [class*="empresa"]')
                if company_el:
                    empresa = (await company_el.inner_text() or "").strip()

                vagas.append(self.normalizar_vaga({
                    "titulo": titulo,
                    "empresa": empresa,
                    "url": url_vaga,
                    "localidade": "Remoto",
                    "modalidade": "Remoto",
                    "descricao": "",
                    "requisitos": "",
                    "nivel": "",
                    "salario": "",
                }))

            except Exception as exc:
                self.logger.debug("Erro ao parsear card Remotar: %s", exc)

        return vagas
