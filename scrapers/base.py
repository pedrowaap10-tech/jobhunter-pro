"""
Base scraper class for JobHunter Pro.

All platform-specific scrapers inherit from BaseScraper and implement
the buscar_vagas() abstract method.
"""

import hashlib
import random
import asyncio
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Optional

try:
    from playwright.async_api import (
        async_playwright,
        Browser,
        BrowserContext,
        Page,
        Playwright,
    )
except ImportError:  # pragma: no cover - depends on local environment
    async_playwright = None
    Browser = BrowserContext = Page = Playwright = object

from config.settings import (
    HEADLESS,
    KEYWORDS_SENIOR,
    SCRAPER_DELAY_MIN,
    SCRAPER_DELAY_MAX,
    SESSIONS_DIR,
)

# ---------------------------------------------------------------------------
# Rotating user-agent pool
# ---------------------------------------------------------------------------
USER_AGENTS: List[str] = [
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36 Edg/122.0.0.0"
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) "
        "Gecko/20100101 Firefox/124.0"
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.4; rv:124.0) "
        "Gecko/20100101 Firefox/124.0"
    ),
]


class BaseScraper(ABC):
    """
    Abstract base class for all job-board scrapers.

    Concrete scrapers must:
    - Set the class attribute PLATAFORMA to the platform slug (e.g. "gupy").
    - Implement buscar_vagas(keywords) which returns a list of normalised dicts.

    Lifecycle example::

        scraper = GupyScraper()
        await scraper.iniciar_browser()
        vagas = await scraper.buscar_vagas(["python", "django"])
        await scraper.fechar_browser()
    """

    PLATAFORMA: str = ""

    def __init__(self) -> None:
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._playwright: Optional[Playwright] = None

        self.logger = logging.getLogger(f"scraper.{self.__class__.__name__}")

        # Counters reset on each run
        self.vagas_encontradas: int = 0
        self.vagas_novas: int = 0
        self.vagas_duplicadas: int = 0

    # ------------------------------------------------------------------
    # Utility helpers
    # ------------------------------------------------------------------

    @staticmethod
    def gerar_hash_url(url: str) -> str:
        """Return MD5 hex-digest of the given URL string (used as dedup key)."""
        return hashlib.md5(url.strip().encode("utf-8")).hexdigest()

    async def delay_aleatorio(
        self,
        min_s: float = SCRAPER_DELAY_MIN,
        max_s: float = SCRAPER_DELAY_MAX,
    ) -> None:
        """Sleep a random amount of seconds between min_s and max_s."""
        seconds = random.uniform(min_s, max_s)
        self.logger.debug("Aguardando %.1f segundos...", seconds)
        await asyncio.sleep(seconds)

    def _user_agent_aleatorio(self) -> str:
        """Pick a random user-agent string from the pool."""
        return random.choice(USER_AGENTS)

    # ------------------------------------------------------------------
    # Browser lifecycle
    # ------------------------------------------------------------------

    async def iniciar_browser(
        self,
        headless: bool = HEADLESS,
        session_path: Optional[str] = None,
    ) -> None:
        """
        Launch a Chromium browser via Playwright.

        Parameters
        ----------
        headless:
            Run without a visible window (default from settings).
        session_path:
            Path to a Playwright storage-state JSON file.  When provided,
            cookies / localStorage from a previous session are restored,
            which allows authenticated scraping without re-logging in.
        """
        self.logger.info(
            "Iniciando browser (headless=%s, session=%s)...",
            headless,
            session_path or "none",
        )

        if async_playwright is None:
            raise RuntimeError(
                "playwright nao esta instalado. Instale as dependencias do projeto "
                "antes de usar scrapers baseados em navegador."
            )

        self._playwright = await async_playwright().start()

        # We use Chromium because it has the best CDP support.
        self.browser = await self._playwright.chromium.launch(
            headless=headless,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-infobars",
                "--window-size=1366,768",
            ],
        )

        # Build context kwargs
        context_kwargs: Dict = {
            "user_agent": self._user_agent_aleatorio(),
            "viewport": {"width": 1366, "height": 768},
            "locale": "pt-BR",
            "timezone_id": "America/Sao_Paulo",
            "extra_http_headers": {
                "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
            },
        }

        # Restore saved session state when a path is supplied
        if session_path:
            sp = Path(session_path)
            if sp.exists():
                self.logger.info("Restaurando sessão de %s", sp)
                context_kwargs["storage_state"] = str(sp)
            else:
                self.logger.warning(
                    "Arquivo de sessão não encontrado: %s; iniciando sessão limpa.", sp
                )

        self.context = await self.browser.new_context(**context_kwargs)

        # Inject navigator.webdriver = false to reduce bot detection
        await self.context.add_init_script(
            """
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined,
            });
            window.chrome = { runtime: {} };
            Object.defineProperty(navigator, 'plugins', {
                get: () => [1, 2, 3, 4, 5],
            });
            Object.defineProperty(navigator, 'languages', {
                get: () => ['pt-BR', 'pt', 'en-US', 'en'],
            });
            """
        )

        self.page = await self.context.new_page()

        # Intercept and abort obviously trackable/heavy resources to speed
        # things up and reduce fingerprint surface.
        await self.page.route(
            "**/*.{png,jpg,jpeg,gif,svg,woff,woff2,ttf,otf}",
            lambda route: route.abort(),
        )

        self.logger.info("Browser iniciado com sucesso.")

    async def fechar_browser(self) -> None:
        """Gracefully close the Playwright browser and context."""
        try:
            if self.context:
                await self.context.close()
                self.context = None
                self.page = None
            if self.browser:
                await self.browser.close()
                self.browser = None
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None
            self.logger.info("Browser fechado.")
        except Exception as exc:  # pragma: no cover
            self.logger.warning("Erro ao fechar browser: %s", exc)

    async def salvar_sessao(self, session_path: str) -> None:
        """
        Persist current browser cookies / storage state to disk so that
        a future run can restore the session and skip login.
        """
        if not self.context:
            self.logger.warning("Contexto não disponível; sessão não salva.")
            return
        sp = Path(session_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        await self.context.storage_state(path=str(sp))
        self.logger.info("Sessão salva em %s", sp)

    async def screenshot(self, nome: str = "debug") -> None:
        """Save a screenshot of the current page for debugging purposes."""
        from config.settings import SCREENSHOTS_DIR  # local import to avoid circular

        if not self.page:
            return
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = SCREENSHOTS_DIR / f"{nome}_{ts}.png"
        await self.page.screenshot(path=str(path), full_page=True)
        self.logger.debug("Screenshot salvo: %s", path)

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    @abstractmethod
    async def buscar_vagas(self, keywords: List[str]) -> List[Dict]:
        """
        Search for jobs matching *keywords* and return a list of normalised
        job dictionaries (see normalizar_vaga for the expected schema).

        Must be implemented by every concrete scraper.
        """

    # ------------------------------------------------------------------
    # Filtering helpers
    # ------------------------------------------------------------------

    def filtrar_senior(self, vagas: List[Dict]) -> List[Dict]:
        """
        Remove from *vagas* any entry whose title or description
        contains a senior-level keyword (case-insensitive).

        Returns the filtered list and logs how many were removed.
        """
        kws_lower = [kw.lower() for kw in KEYWORDS_SENIOR]
        filtradas: List[Dict] = []
        removidas = 0

        for vaga in vagas:
            texto = (
                vaga.get("titulo", "")
                + " "
                + vaga.get("descricao", "")
                + " "
                + vaga.get("requisitos", "")
            ).lower()

            if any(kw in texto for kw in kws_lower):
                self.logger.debug(
                    "Vaga filtrada (sênior): %s | %s",
                    vaga.get("titulo", "?"),
                    vaga.get("empresa", "?"),
                )
                removidas += 1
            else:
                filtradas.append(vaga)

        if removidas:
            self.logger.info(
                "%d vaga(s) removida(s) por conter keywords sênior.", removidas
            )

        return filtradas

    # ------------------------------------------------------------------
    # Normalisation
    # ------------------------------------------------------------------

    def normalizar_vaga(self, raw: Dict) -> Dict:
        """
        Map a raw scraper-specific dict to the canonical job schema used
        throughout the application.

        All fields are coerced to strings and stripped; missing keys default
        to empty string.
        """
        url = raw.get("url", "").strip()
        return {
            "titulo": raw.get("titulo", "").strip(),
            "empresa": raw.get("empresa", "").strip(),
            "plataforma": self.PLATAFORMA,
            "url": url,
            "url_hash": self.gerar_hash_url(url) if url else "",
            "descricao": raw.get("descricao", "").strip(),
            "requisitos": raw.get("requisitos", "").strip(),
            "nivel": raw.get("nivel", "").strip(),
            "modalidade": raw.get("modalidade", "").strip(),
            "localidade": raw.get("localidade", "").strip(),
            "salario": raw.get("salario", "").strip(),
            "criado_em": datetime.now(timezone.utc).isoformat(),
        }

    # ------------------------------------------------------------------
    # Logging summary
    # ------------------------------------------------------------------

    def log_resumo(self) -> None:
        """Log a concise summary of the last scraping run."""
        self.logger.info(
            "[%s] Resumo | encontradas: %d | novas: %d | duplicadas: %d",
            self.PLATAFORMA or self.__class__.__name__,
            self.vagas_encontradas,
            self.vagas_novas,
            self.vagas_duplicadas,
        )
