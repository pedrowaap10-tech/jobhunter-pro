"""
LinkedIn Jobs scraper for JobHunter Pro.

Scrapes the publicly-accessible LinkedIn job listings page — no login
required for the search results themselves, though logging in may reveal
more detail.  The session file at sessions/linkedin_session.json is used
when available to preserve any login state.

Search URL pattern:
  https://www.linkedin.com/jobs/search/
    ?keywords={keyword}
    &location=Brasil
    &f_JT=F          (full-time)
    &f_WT=2          (remote)
    &start={offset}
"""

import asyncio
import re
from typing import Dict, List, Optional
from urllib.parse import quote_plus

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from scrapers.base import BaseScraper
from config.settings import SESSIONS_DIR, HEADLESS

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
SEARCH_URL_TEMPLATE = (
    "https://www.linkedin.com/jobs/search/"
    "?keywords={keyword}"
    "&location=Brasil"
    "&f_JT=F"
    "&f_WT=2"
    "&start={start}"
)

SESSION_FILE = str(SESSIONS_DIR / "linkedin_session.json")

MAX_PAGES_PER_KEYWORD = 5       # LinkedIn shows 25 jobs/page -> 125 max per keyword
JOBS_PER_PAGE = 25
PAGE_LOAD_TIMEOUT = 30_000      # milliseconds

# CSS selectors (verified against LinkedIn's current DOM as of 2024/2025)
SEL_JOB_CARDS = "ul.jobs-search__results-list li"
SEL_JOB_CARD_LINK = "a.base-card__full-link"
SEL_JOB_TITLE = "h3.base-search-card__title"
SEL_COMPANY = "h4.base-search-card__subtitle a"
SEL_LOCATION = "span.job-search-card__location"
SEL_DETAIL_TITLE = "h1.top-card-layout__title"
SEL_DETAIL_COMPANY = "a.topcard__org-name-link"
SEL_DETAIL_LOCATION = "span.topcard__flavor--bullet"
SEL_DETAIL_CRITERIA = "li.description__job-criteria-item"
SEL_DETAIL_DESCRIPTION = "div.description__text"
SEL_SHOW_MORE_BUTTON = "button.show-more-less-html__button"


class LinkedInScraper(BaseScraper):
    """
    Playwright-based scraper for LinkedIn Jobs public listings.

    Features:
    - No login required for search results
    - Persistent session storage (cookies) so that, if the user logs in once
      manually, subsequent runs remain authenticated
    - Anti-detection: navigator.webdriver override, random delays, UA rotation
    - Pagination via the `start` query param (25 jobs per page)
    - Expands each job's description via the "show more" button
    """

    PLATAFORMA = "linkedin"

    # ------------------------------------------------------------------
    # Browser initialisation
    # ------------------------------------------------------------------

    async def iniciar_browser(
        self,
        headless: bool = HEADLESS,
        session_path: Optional[str] = SESSION_FILE,
    ) -> None:
        """Start browser and restore LinkedIn session if available."""
        await super().iniciar_browser(headless=headless, session_path=session_path)

    # ------------------------------------------------------------------
    # Navigation helpers
    # ------------------------------------------------------------------

    async def _navegar_com_retry(self, url: str, tentativas: int = 3) -> bool:
        """
        Navigate to *url*, retrying up to *tentativas* times on timeout.
        Returns True on success, False if all attempts fail.
        """
        for attempt in range(1, tentativas + 1):
            try:
                await self.page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=PAGE_LOAD_TIMEOUT,
                )
                return True
            except PlaywrightTimeoutError:
                self.logger.warning(
                    "Timeout ao carregar %s (tentativa %d/%d)", url, attempt, tentativas
                )
                if attempt < tentativas:
                    await self.delay_aleatorio(3.0, 7.0)
            except Exception as exc:
                self.logger.error("Erro ao navegar para %s: %s", url, exc)
                return False
        return False

    async def _verificar_bloqueio(self) -> bool:
        """
        Detect LinkedIn's CAPTCHA / rate-limit pages.
        Returns True if we appear to be blocked.
        """
        if not self.page:
            return False
        url = self.page.url
        title = await self.page.title()
        if "challenge" in url or "checkpoint" in url:
            self.logger.warning("LinkedIn CAPTCHA/checkpoint detectado: %s", url)
            return True
        if "authwall" in url:
            self.logger.warning("LinkedIn authwall detectado; sessão expirada?")
            return True
        return False

    # ------------------------------------------------------------------
    # Extraction helpers
    # ------------------------------------------------------------------

    async def _extrair_cards_pagina(self) -> List[Dict]:
        """
        Extract job cards visible on the current search results page.

        Returns a list of partial dicts with titulo, empresa, localidade, url.
        """
        vagas: List[Dict] = []

        try:
            # Wait for job list to appear
            await self.page.wait_for_selector(
                SEL_JOB_CARDS, timeout=15_000
            )
        except PlaywrightTimeoutError:
            self.logger.warning("Lista de vagas não carregou; página pode estar vazia.")
            return vagas

        cards = await self.page.query_selector_all(SEL_JOB_CARDS)
        self.logger.debug("%d card(s) encontrados na página.", len(cards))

        for card in cards:
            try:
                # URL & title
                link_el = await card.query_selector(SEL_JOB_CARD_LINK)
                url = ""
                titulo = ""
                if link_el:
                    url = (await link_el.get_attribute("href") or "").split("?")[0].strip()
                    titulo = (await link_el.inner_text() or "").strip()

                if not url:
                    continue

                # Title from dedicated element (more reliable)
                title_el = await card.query_selector(SEL_JOB_TITLE)
                if title_el:
                    titulo = (await title_el.inner_text() or titulo).strip()

                # Company
                company_el = await card.query_selector(SEL_COMPANY)
                empresa = ""
                if company_el:
                    empresa = (await company_el.inner_text() or "").strip()

                # Location
                loc_el = await card.query_selector(SEL_LOCATION)
                localidade = ""
                if loc_el:
                    localidade = (await loc_el.inner_text() or "").strip()

                vagas.append(
                    {
                        "titulo": titulo,
                        "empresa": empresa,
                        "localidade": localidade,
                        "url": url,
                        "descricao": "",
                        "requisitos": "",
                        "nivel": "",
                        "modalidade": "Remoto",
                        "salario": "",
                    }
                )
            except Exception as exc:
                self.logger.debug("Erro ao parsear card: %s", exc)
                continue

        return vagas

    async def _extrair_detalhes_vaga(self, vaga: Dict) -> Dict:
        """
        Navigate to an individual job detail page and enrich *vaga* with
        the full description, seniority level, and other metadata.

        Returns the enriched dict (mutates in place and also returns it).
        """
        url = vaga.get("url", "")
        if not url:
            return vaga

        ok = await self._navegar_com_retry(url)
        if not ok:
            return vaga

        if await self._verificar_bloqueio():
            return vaga

        try:
            # Expand "show more" in description if present
            show_more = await self.page.query_selector(SEL_SHOW_MORE_BUTTON)
            if show_more:
                await show_more.click()
                await asyncio.sleep(0.8)
        except Exception:
            pass

        # Full description
        try:
            desc_el = await self.page.query_selector(SEL_DETAIL_DESCRIPTION)
            if desc_el:
                raw_desc = (await desc_el.inner_text() or "").strip()
                vaga["descricao"] = re.sub(r"\n{3,}", "\n\n", raw_desc)
        except Exception:
            pass

        # Criteria items (Seniority, Employment type, etc.)
        try:
            criteria_els = await self.page.query_selector_all(SEL_DETAIL_CRITERIA)
            for el in criteria_els:
                text = (await el.inner_text() or "").strip().lower()
                if "senior" in text or "sênior" in text or "pleno" in text or "junior" in text or "júnior" in text:
                    lines = (await el.inner_text() or "").strip().split("\n")
                    if len(lines) >= 2:
                        vaga["nivel"] = lines[-1].strip()
                if "remote" in text or "remoto" in text or "híbrido" in text or "hybrid" in text:
                    lines = (await el.inner_text() or "").strip().split("\n")
                    if len(lines) >= 2:
                        vaga["modalidade"] = lines[-1].strip()
        except Exception:
            pass

        return vaga

    # ------------------------------------------------------------------
    # Keyword search
    # ------------------------------------------------------------------

    async def _buscar_por_keyword(self, keyword: str) -> List[Dict]:
        """
        Paginate through LinkedIn job search for a single keyword.
        Collects cards first, then fetches details for each.
        """
        vagas_cards: List[Dict] = []
        kw_encoded = quote_plus(keyword)

        for page_idx in range(MAX_PAGES_PER_KEYWORD):
            start = page_idx * JOBS_PER_PAGE
            url = SEARCH_URL_TEMPLATE.format(keyword=kw_encoded, start=start)

            self.logger.info(
                "LinkedIn | keyword='%s' página %d (start=%d)...",
                keyword,
                page_idx + 1,
                start,
            )

            ok = await self._navegar_com_retry(url)
            if not ok:
                break

            if await self._verificar_bloqueio():
                self.logger.error(
                    "LinkedIn bloqueou a navegação; interrompendo scraping."
                )
                break

            cards = await self._extrair_cards_pagina()

            if not cards:
                self.logger.info(
                    "LinkedIn | nenhuma vaga na página %d para '%s'. Encerrando.",
                    page_idx + 1,
                    keyword,
                )
                break

            vagas_cards.extend(cards)
            self.logger.debug(
                "LinkedIn | keyword='%s' p.%d: +%d cards (total=%d)",
                keyword,
                page_idx + 1,
                len(cards),
                len(vagas_cards),
            )

            # Stop if we got fewer results than expected (last page)
            if len(cards) < JOBS_PER_PAGE:
                break

            await self.delay_aleatorio(3.0, 7.0)

        # Enrich each card with the full description
        vagas_detalhadas: List[Dict] = []
        for i, card in enumerate(vagas_cards, 1):
            self.logger.debug(
                "LinkedIn | obtendo detalhes %d/%d: %s",
                i,
                len(vagas_cards),
                card.get("titulo", "?"),
            )
            detalhada = await self._extrair_detalhes_vaga(card)
            vagas_detalhadas.append(self.normalizar_vaga(detalhada))
            await self.delay_aleatorio(4.0, 9.0)

        return vagas_detalhadas

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def buscar_vagas(self, keywords: List[str]) -> List[Dict]:
        """
        Search LinkedIn Jobs for all given keywords.

        Initialises the browser automatically if not already started.
        Saves the session on completion so that future runs can reuse cookies.

        Parameters
        ----------
        keywords:
            Search terms, e.g. ["python developer", "django", "fastapi"].
        """
        self.vagas_encontradas = 0
        self.vagas_novas = 0
        self.vagas_duplicadas = 0

        # Auto-start browser
        if not self.browser:
            await self.iniciar_browser(session_path=SESSION_FILE)

        all_vagas: List[Dict] = []
        seen_hashes: set = set()

        try:
            for idx, keyword in enumerate(keywords):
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

                if idx < len(keywords) - 1:
                    await self.delay_aleatorio(5.0, 12.0)

        finally:
            # Persist session for next run
            try:
                await self.salvar_sessao(SESSION_FILE)
            except Exception as exc:
                self.logger.warning("Não foi possível salvar sessão LinkedIn: %s", exc)
            await self.fechar_browser()

        all_vagas = self.filtrar_senior(all_vagas)
        self.log_resumo()
        return all_vagas
