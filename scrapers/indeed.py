"""
Indeed Brasil scraper for JobHunter Pro.

Scrapes br.indeed.com for remote job listings using Playwright.

Remote filter URL:
  https://br.indeed.com/jobs?q={keyword}&l=&sc=0kf%3Aattr%28DSQF7%29%3B

The sc param encodes the "Remote" facet on the Brazilian Indeed portal.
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
    "https://br.indeed.com/jobs"
    "?q={keyword}"
    "&l="
    "&sc=0kf%3Aattr%28DSQF7%29%3B"   # Remote filter
    "&start={start}"
)

SESSION_FILE = str(SESSIONS_DIR / "indeed_session.json")

JOBS_PER_PAGE = 15          # Indeed BR shows ~15 jobs per page
MAX_PAGES_PER_KEYWORD = 5   # Up to 75 jobs per keyword

PAGE_LOAD_TIMEOUT = 30_000  # ms

# CSS selectors verified against Indeed BR DOM (2024/2025)
SEL_JOB_CARDS = "div.job_seen_beacon"
SEL_JOB_TITLE_LINK = "h2.jobTitle a"
SEL_COMPANY = "span[data-testid='company-name']"
SEL_LOCATION = "div[data-testid='text-location']"
SEL_SALARY = "div[data-testid='attribute_snippet_testid']"
SEL_NEXT_PAGE = "a[data-testid='pagination-page-next']"

# Detail page selectors
SEL_DETAIL_TITLE = "h1.jobsearch-JobInfoHeader-title"
SEL_DETAIL_COMPANY = "div[data-testid='inlineHeader-companyName'] a"
SEL_DETAIL_LOCATION_DETAIL = "div[data-testid='job-location']"
SEL_DETAIL_SALARY_DETAIL = "div[id='salaryInfoAndJobType'] span"
SEL_DETAIL_DESCRIPTION = "div#jobDescriptionText"
SEL_CLOSE_POPUP = "button[id='popover-x']"


class IndeedScraper(BaseScraper):
    """
    Playwright-based scraper for Indeed Brasil remote jobs.

    Flow per keyword:
      1. Open search results page.
      2. Extract job cards (title, company, location, salary excerpt, URL).
      3. Click each card to open the detail panel (or navigate directly).
      4. Extract the full job description.
      5. Paginate via the "Next" button or start= query param.
    """

    PLATAFORMA = "indeed"

    # ------------------------------------------------------------------
    # Browser init
    # ------------------------------------------------------------------

    async def iniciar_browser(
        self,
        headless: bool = HEADLESS,
        session_path: Optional[str] = SESSION_FILE,
    ) -> None:
        await super().iniciar_browser(headless=headless, session_path=session_path)
        if self.page:
            # Indeed uses a lot of redirect/tracking scripts; we only want
            # to block heavy media, not JS.
            await self.page.unroute("**/*.{png,jpg,jpeg,gif,svg,woff,woff2,ttf,otf}")
            await self.page.route(
                "**/*.{png,jpg,jpeg,gif,svg,woff,woff2,ttf,otf}",
                lambda route: route.abort(),
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    async def _navegar(self, url: str, tentativas: int = 3) -> bool:
        for attempt in range(1, tentativas + 1):
            try:
                await self.page.goto(
                    url, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT
                )
                return True
            except PlaywrightTimeoutError:
                self.logger.warning(
                    "Timeout (tentativa %d/%d): %s", attempt, tentativas, url
                )
                if attempt < tentativas:
                    await self.delay_aleatorio(3.0, 7.0)
            except Exception as exc:
                self.logger.error("Erro ao navegar para %s: %s", url, exc)
                return False
        return False

    async def _fechar_popup(self) -> None:
        """Close Indeed's sign-in popup / cookie consent if it appears."""
        try:
            btn = await self.page.query_selector(SEL_CLOSE_POPUP)
            if btn:
                await btn.click()
                await asyncio.sleep(0.5)
        except Exception:
            pass

        # Also handle generic modal overlays
        try:
            await self.page.keyboard.press("Escape")
        except Exception:
            pass

    async def _verificar_captcha(self) -> bool:
        """Return True if Indeed is showing a CAPTCHA or block page."""
        url = self.page.url
        title = (await self.page.title()).lower()
        if "captcha" in url or "blocked" in url:
            return True
        if "robot" in title or "captcha" in title:
            return True
        return False

    def _limpar_texto(self, texto: str) -> str:
        """Normalise whitespace in extracted text."""
        texto = re.sub(r"\s+", " ", texto or "")
        return texto.strip()

    # ------------------------------------------------------------------
    # Card extraction
    # ------------------------------------------------------------------

    async def _extrair_cards_pagina(self) -> List[Dict]:
        """Extract all job cards from the current search results page."""
        vagas: List[Dict] = []

        try:
            await self.page.wait_for_selector(SEL_JOB_CARDS, timeout=15_000)
        except PlaywrightTimeoutError:
            self.logger.warning("Indeed | nenhum card de vaga encontrado na página.")
            return vagas

        await self._fechar_popup()

        cards = await self.page.query_selector_all(SEL_JOB_CARDS)
        self.logger.debug("%d card(s) encontrados.", len(cards))

        for card in cards:
            try:
                # Title + URL
                title_link = await card.query_selector(SEL_JOB_TITLE_LINK)
                titulo = ""
                url = ""
                if title_link:
                    titulo = self._limpar_texto(await title_link.inner_text())
                    href = await title_link.get_attribute("href") or ""
                    # Indeed uses relative URLs like /rc/clk?jk=...
                    if href.startswith("/"):
                        url = "https://br.indeed.com" + href
                    else:
                        url = href

                if not titulo or not url:
                    continue

                # Company
                empresa = ""
                company_el = await card.query_selector(SEL_COMPANY)
                if company_el:
                    empresa = self._limpar_texto(await company_el.inner_text())

                # Location
                localidade = ""
                loc_el = await card.query_selector(SEL_LOCATION)
                if loc_el:
                    localidade = self._limpar_texto(await loc_el.inner_text())

                # Salary snippet
                salario = ""
                sal_el = await card.query_selector(SEL_SALARY)
                if sal_el:
                    sal_text = self._limpar_texto(await sal_el.inner_text())
                    if "R$" in sal_text or "reai" in sal_text.lower():
                        salario = sal_text

                vagas.append(
                    {
                        "titulo": titulo,
                        "empresa": empresa,
                        "localidade": localidade,
                        "salario": salario,
                        "url": url,
                        "descricao": "",
                        "requisitos": "",
                        "nivel": "",
                        "modalidade": "Remoto",
                    }
                )
            except Exception as exc:
                self.logger.debug("Erro ao parsear card Indeed: %s", exc)
                continue

        return vagas

    # ------------------------------------------------------------------
    # Detail extraction
    # ------------------------------------------------------------------

    async def _extrair_descricao(self, vaga: Dict) -> Dict:
        """
        Navigate to the job detail page and extract the full description.
        Updates and returns *vaga*.
        """
        url = vaga.get("url", "")
        if not url:
            return vaga

        ok = await self._navegar(url)
        if not ok:
            return vaga

        if await self._verificar_captcha():
            self.logger.warning(
                "Indeed CAPTCHA detectado ao acessar detalhes; pulando vaga."
            )
            return vaga

        await self._fechar_popup()

        # Title (more reliable from detail page)
        try:
            title_el = await self.page.query_selector(SEL_DETAIL_TITLE)
            if title_el:
                t = self._limpar_texto(await title_el.inner_text())
                if t:
                    vaga["titulo"] = t
        except Exception:
            pass

        # Company (more reliable from detail page)
        try:
            co_el = await self.page.query_selector(SEL_DETAIL_COMPANY)
            if co_el:
                c = self._limpar_texto(await co_el.inner_text())
                if c:
                    vaga["empresa"] = c
        except Exception:
            pass

        # Salary (detail page)
        try:
            sal_els = await self.page.query_selector_all(SEL_DETAIL_SALARY_DETAIL)
            for el in sal_els:
                t = self._limpar_texto(await el.inner_text())
                if "R$" in t:
                    vaga["salario"] = t
                    break
        except Exception:
            pass

        # Full description
        try:
            desc_el = await self.page.query_selector(SEL_DETAIL_DESCRIPTION)
            if desc_el:
                raw = self._limpar_texto(await desc_el.inner_text())
                # Split into description and requirements heuristically
                lower = raw.lower()
                req_keywords = ["requisitos", "requirements", "qualificações", "o que precisamos"]
                req_idx = len(raw)
                for kw in req_keywords:
                    pos = lower.find(kw)
                    if 0 < pos < req_idx:
                        req_idx = pos

                if req_idx < len(raw) - 50:
                    vaga["descricao"] = raw[:req_idx].strip()
                    vaga["requisitos"] = raw[req_idx:].strip()
                else:
                    vaga["descricao"] = raw
        except Exception:
            pass

        return vaga

    # ------------------------------------------------------------------
    # Keyword-level search
    # ------------------------------------------------------------------

    async def _buscar_por_keyword(self, keyword: str) -> List[Dict]:
        """Paginate through Indeed search results for one keyword."""
        all_cards: List[Dict] = []
        kw_encoded = quote_plus(keyword)

        for page_idx in range(MAX_PAGES_PER_KEYWORD):
            start = page_idx * JOBS_PER_PAGE
            url = SEARCH_URL_TEMPLATE.format(keyword=kw_encoded, start=start)

            self.logger.info(
                "Indeed | keyword='%s' página %d...", keyword, page_idx + 1
            )

            ok = await self._navegar(url)
            if not ok:
                break

            if await self._verificar_captcha():
                self.logger.error("Indeed bloqueou; interrompendo para '%s'.", keyword)
                break

            cards = await self._extrair_cards_pagina()
            if not cards:
                self.logger.info(
                    "Indeed | sem resultados na página %d para '%s'.", page_idx + 1, keyword
                )
                break

            all_cards.extend(cards)

            # Check if a "next page" link exists
            try:
                next_btn = await self.page.query_selector(SEL_NEXT_PAGE)
                if not next_btn:
                    self.logger.debug(
                        "Indeed | última página atingida para '%s'.", keyword
                    )
                    break
            except Exception:
                break

            await self.delay_aleatorio(3.0, 7.0)

        # Fetch full descriptions
        vagas_detalhadas: List[Dict] = []
        for i, card in enumerate(all_cards, 1):
            self.logger.debug(
                "Indeed | detalhes %d/%d: %s",
                i,
                len(all_cards),
                card.get("titulo", "?"),
            )
            detalhada = await self._extrair_descricao(card)
            vagas_detalhadas.append(self.normalizar_vaga(detalhada))
            await self.delay_aleatorio(4.0, 10.0)

        return vagas_detalhadas

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def buscar_vagas(self, keywords: List[str]) -> List[Dict]:
        """
        Search Indeed Brasil for remote jobs matching *keywords*.

        Parameters
        ----------
        keywords:
            List of search terms.
        """
        self.vagas_encontradas = 0
        self.vagas_novas = 0
        self.vagas_duplicadas = 0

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
            try:
                await self.salvar_sessao(SESSION_FILE)
            except Exception as exc:
                self.logger.warning("Não foi possível salvar sessão Indeed: %s", exc)
            await self.fechar_browser()

        all_vagas = self.filtrar_senior(all_vagas)
        self.log_resumo()
        return all_vagas
