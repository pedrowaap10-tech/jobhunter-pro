"""
Base automation agent for JobHunter Pro.

All platform-specific application agents inherit from BaseAgent and implement
the candidatar() abstract method.

Features:
- Playwright browser management with persistent session storage
- Screenshot capture after every significant action
- Error handling with retry logic (max 3 attempts)
- CAPTCHA detection via page content inspection
- Rate limiting: max 10 applications per hour per platform
- Anti-detection browser fingerprint spoofing
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)

from config.settings import (
    CANDIDATURA_DELAY_MAX,
    CANDIDATURA_DELAY_MIN,
    HEADLESS,
    MAX_CANDIDATURAS_POR_HORA,
    MAX_TENTATIVAS_VAGA,
    SCREENSHOTS_DIR,
    SESSIONS_DIR,
)

# Google OAuth credentials (shared across all platforms)
import os
GOOGLE_EMAIL = os.getenv("GOOGLE_EMAIL", "")
GOOGLE_PASSWORD = os.getenv("GOOGLE_PASSWORD", "")

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# User-agent pool — rotated per session to reduce fingerprint correlation
# ---------------------------------------------------------------------------
_USER_AGENTS: List[str] = [
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36 Edg/123.0.0.0"
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) "
        "Gecko/20100101 Firefox/125.0"
    ),
]

# Keywords that indicate a CAPTCHA or bot-challenge page
_CAPTCHA_KEYWORDS = [
    "captcha",
    "recaptcha",
    "hcaptcha",
    "challenge",
    "robot",
    "verify you are human",
    "verifique que você é humano",
    "prove you're not a robot",
    "prove que não é um robô",
    "security check",
    "verificação de segurança",
    "cf-challenge",
    "turnstile",
]

# Anti-detection init script injected into every page context
_STEALTH_SCRIPT = """
    // Hide navigator.webdriver
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

    // Fake chrome runtime
    window.chrome = { runtime: {} };

    // Fake plugin array (length > 0 signals real browser)
    Object.defineProperty(navigator, 'plugins', {
        get: () => [1, 2, 3, 4, 5],
    });

    // Brazilian locale languages
    Object.defineProperty(navigator, 'languages', {
        get: () => ['pt-BR', 'pt', 'en-US', 'en'],
    });

    // Mask automation-specific properties
    Object.defineProperty(navigator, 'permissions', {
        get: () => ({
            query: (params) => Promise.resolve({ state: 'granted' }),
        }),
    });

    // Non-zero hardware concurrency (looks like a real machine)
    Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });

    // Realistic device memory value
    Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
"""


class BaseAgent(ABC):
    """
    Abstract base for all job-platform application agents.

    Subclasses must define:
    - NOME (str)  — human-readable agent name
    - PLATAFORMA (str)  — platform slug used for session paths and logging
    - candidatar(vaga, curriculo_pdf) -> dict

    Typical lifecycle::

        agent = LinkedInAgent()
        await agent.iniciar_browser()
        await agent.login()
        result = await agent.candidatar(vaga, "/path/to/cv.pdf")
        await agent.fechar_browser()
    """

    NOME: str = ""
    PLATAFORMA: str = ""

    def __init__(self) -> None:
        self._playwright: Optional[Playwright] = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None

        self.logger = logging.getLogger(
            f"agent.{self.PLATAFORMA or self.__class__.__name__}"
        )

        # Rate-limiting state
        self._candidaturas_hora: int = 0
        self._hora_inicio: datetime = datetime.now()

        # Computed session file path
        self._session_path: Path = SESSIONS_DIR / f"{self.PLATAFORMA}_session.json"

    # ------------------------------------------------------------------
    # Browser lifecycle
    # ------------------------------------------------------------------

    async def iniciar_browser(
        self,
        headless: bool = HEADLESS,
        restaurar_sessao: bool = True,
    ) -> None:
        """
        Launch Chromium with anti-detection settings.

        Parameters
        ----------
        headless:
            Run without visible window (default from settings).
        restaurar_sessao:
            If True and a saved session file exists, restore cookies/storage.
        """
        self.logger.info(
            "Iniciando browser para %s (headless=%s)…", self.PLATAFORMA, headless
        )

        self._playwright = await async_playwright().start()

        self.browser = await self._playwright.chromium.launch(
            headless=headless,
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--disable-extensions",
                "--disable-infobars",
                "--window-size=1366,768",
                "--disable-web-security",
                "--allow-running-insecure-content",
            ],
        )

        # Build context kwargs
        ctx_kwargs: Dict = {
            "user_agent": random.choice(_USER_AGENTS),
            "viewport": {"width": 1366, "height": 768},
            "locale": "pt-BR",
            "timezone_id": "America/Sao_Paulo",
            "extra_http_headers": {
                "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;"
                    "q=0.9,image/avif,image/webp,*/*;q=0.8"
                ),
            },
            "accept_downloads": True,
        }

        # Restore saved session if available
        if restaurar_sessao and self._session_path.exists():
            self.logger.info("Restaurando sessão de %s", self._session_path)
            ctx_kwargs["storage_state"] = str(self._session_path)

        self.context = await self.browser.new_context(**ctx_kwargs)

        # Inject stealth script into every page
        await self.context.add_init_script(_STEALTH_SCRIPT)

        self.page = await self.context.new_page()

        # Block images/fonts to speed up navigation while keeping JS/CSS
        await self.page.route(
            "**/*.{png,jpg,jpeg,gif,webp,svg,ico,woff,woff2,ttf,otf,eot}",
            lambda route: route.abort(),
        )

        self.logger.info("Browser iniciado com sucesso.")

    async def fechar_browser(self) -> None:
        """Gracefully close Playwright browser, context, and runtime."""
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
        except Exception as exc:
            self.logger.warning("Erro ao fechar browser: %s", exc)

    # ------------------------------------------------------------------
    # Session persistence
    # ------------------------------------------------------------------

    async def save_session(self) -> None:
        """
        Persist current browser cookies and localStorage to disk.

        Subsequent runs restore this state to skip the login step,
        as long as the session has not expired on the server side.
        """
        if not self.context:
            self.logger.warning("Contexto ausente — sessão não salva.")
            return

        self._session_path.parent.mkdir(parents=True, exist_ok=True)
        await self.context.storage_state(path=str(self._session_path))
        self.logger.info("Sessão salva em %s", self._session_path)

    async def load_session(self) -> bool:
        """
        Check whether a saved session file exists.

        Returns True if the session file is present (it was already loaded
        during browser initialisation when restaurar_sessao=True).
        """
        exists = self._session_path.exists()
        self.logger.debug(
            "Sessão %s: %s",
            self._session_path,
            "encontrada" if exists else "não encontrada",
        )
        return exists

    def _delete_session(self) -> None:
        """Remove the session file so the next run forces a fresh login."""
        if self._session_path.exists():
            self._session_path.unlink()
            self.logger.info("Arquivo de sessão removido: %s", self._session_path)

    # ------------------------------------------------------------------
    # CAPTCHA detection
    # ------------------------------------------------------------------

    async def detect_captcha(self, page: Page) -> bool:
        """
        Inspect the current page for CAPTCHA/challenge indicators.

        Checks both the page title and visible body text for known keywords.
        Returns True when a CAPTCHA is detected.
        """
        try:
            title = (await page.title()).lower()
            # Sample the page text without evaluating all JS
            body_text = await page.evaluate(
                "() => document.body ? document.body.innerText.toLowerCase().slice(0, 3000) : ''"
            )
            combined = title + " " + body_text

            for kw in _CAPTCHA_KEYWORDS:
                if kw in combined:
                    self.logger.warning(
                        "CAPTCHA detectado na página! Palavra-chave: '%s'", kw
                    )
                    return True

            # Also check for known CAPTCHA iframe sources
            iframes = await page.query_selector_all("iframe")
            for iframe in iframes:
                src = await iframe.get_attribute("src") or ""
                if any(kw in src.lower() for kw in ["captcha", "recaptcha", "hcaptcha", "turnstile"]):
                    self.logger.warning("CAPTCHA iframe detectado: %s", src[:120])
                    return True

            return False

        except Exception as exc:
            self.logger.debug("Erro ao verificar CAPTCHA: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Screenshots
    # ------------------------------------------------------------------

    async def take_screenshot(self, page: Page, vaga_url: str) -> str:
        """
        Capture a full-page screenshot and save it to the screenshots directory.

        Parameters
        ----------
        page:
            Active Playwright page.
        vaga_url:
            Job URL used to derive the filename.

        Returns
        -------
        str
            Absolute path to the saved PNG file.
        """
        try:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            # Sanitise URL to a safe filename fragment
            safe_url = (
                vaga_url.replace("https://", "")
                .replace("http://", "")
                .replace("/", "_")
                .replace("?", "_")
                .replace("&", "_")
                .replace("=", "_")
                [:80]  # keep filenames short
            )
            filename = f"{self.PLATAFORMA}_{safe_url}_{ts}.png"
            path = SCREENSHOTS_DIR / filename
            SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

            await page.screenshot(path=str(path), full_page=True)
            self.logger.info("Screenshot salvo: %s", path)
            return str(path)

        except Exception as exc:
            self.logger.warning("Falha ao salvar screenshot: %s", exc)
            return ""

    # ------------------------------------------------------------------
    # Rate limiting
    # ------------------------------------------------------------------

    def can_apply(self) -> bool:
        """
        Check whether the agent can submit another application now.

        Enforces a maximum of MAX_CANDIDATURAS_POR_HORA per rolling hour window.
        Resets the counter automatically when a full hour has elapsed.

        Returns True when the rate limit has not been reached.
        """
        agora = datetime.now()
        if agora - self._hora_inicio >= timedelta(hours=1):
            self.logger.info(
                "Janela de 1 hora reiniciada. Candidaturas na última hora: %d",
                self._candidaturas_hora,
            )
            self._candidaturas_hora = 0
            self._hora_inicio = agora

        limite = MAX_CANDIDATURAS_POR_HORA
        if self._candidaturas_hora >= limite:
            self.logger.warning(
                "Limite de %d candidaturas/hora atingido para '%s'. "
                "Próxima janela em %s.",
                limite,
                self.PLATAFORMA,
                (self._hora_inicio + timedelta(hours=1)).strftime("%H:%M:%S"),
            )
            return False

        return True

    def _registrar_candidatura(self) -> None:
        """Increment the per-hour application counter."""
        self._candidaturas_hora += 1
        self.logger.debug(
            "Candidaturas nesta hora: %d / %d",
            self._candidaturas_hora,
            MAX_CANDIDATURAS_POR_HORA,
        )

    # ------------------------------------------------------------------
    # Anti-detection helpers
    # ------------------------------------------------------------------

    async def _delay_humano(
        self,
        min_s: float = CANDIDATURA_DELAY_MIN,
        max_s: float = CANDIDATURA_DELAY_MAX,
    ) -> None:
        """Sleep a random interval to simulate human interaction pacing."""
        seconds = random.uniform(min_s, max_s)
        self.logger.debug("Aguardando %.1fs (simulação humana)…", seconds)
        await asyncio.sleep(seconds)

    async def _digitar_humano(self, page: Page, selector: str, texto: str) -> None:
        """
        Type text into a field character-by-character with variable delays,
        simulating realistic human keyboard input.
        """
        await page.click(selector)
        await asyncio.sleep(random.uniform(0.2, 0.5))
        for char in texto:
            await page.type(selector, char, delay=random.randint(40, 130))
        await asyncio.sleep(random.uniform(0.1, 0.3))

    async def _mover_mouse_aleatorio(self, page: Page) -> None:
        """Move the mouse to a random screen position to simulate browsing."""
        x = random.randint(100, 1200)
        y = random.randint(100, 700)
        await page.mouse.move(x, y, steps=random.randint(5, 15))

    async def _scroll_aleatorio(self, page: Page) -> None:
        """Perform a small random scroll to simulate reading."""
        delta = random.randint(150, 500)
        await page.mouse.wheel(0, delta)
        await asyncio.sleep(random.uniform(0.3, 0.8))

    # ------------------------------------------------------------------
    # Retry wrapper
    # ------------------------------------------------------------------

    async def _executar_com_retry(
        self,
        coro_factory,
        max_tentativas: int = MAX_TENTATIVAS_VAGA,
        delay_base: float = 3.0,
    ):
        """
        Execute an async coroutine factory with exponential-backoff retry.

        Parameters
        ----------
        coro_factory:
            Callable that returns a fresh coroutine on each call.
        max_tentativas:
            Maximum number of attempts before re-raising.
        delay_base:
            Initial wait in seconds; doubles after each failure.

        Returns
        -------
        Any
            The return value of the coroutine on success.

        Raises
        ------
        Exception
            The last exception after all attempts are exhausted.
        """
        delay = delay_base
        last_exc: Optional[Exception] = None

        for attempt in range(1, max_tentativas + 1):
            try:
                return await coro_factory()
            except Exception as exc:
                last_exc = exc
                self.logger.warning(
                    "Tentativa %d/%d falhou: %s. Aguardando %.1fs…",
                    attempt,
                    max_tentativas,
                    exc,
                    delay,
                )
                if attempt < max_tentativas:
                    await asyncio.sleep(delay)
                    delay *= 2

        self.logger.error(
            "Todas as %d tentativas esgotadas. Último erro: %s",
            max_tentativas,
            last_exc,
        )
        raise last_exc  # type: ignore[misc]

    # ------------------------------------------------------------------
    # Google OAuth login (shared across all platforms)
    # ------------------------------------------------------------------

    async def _login_google(self, page: Page, email: str = "", password: str = "") -> bool:
        """
        Handle the Google OAuth flow triggered by a 'Sign in with Google' button.

        Expects the page to already be on the Google accounts sign-in URL
        (after clicking the platform's Google login button).

        Returns True on success, False on failure.
        """
        _email = email or GOOGLE_EMAIL
        _password = password or GOOGLE_PASSWORD

        if not _email or not _password:
            self.logger.error("GOOGLE_EMAIL / GOOGLE_PASSWORD não configurados.")
            return False

        try:
            # Wait for Google's email field
            await page.wait_for_selector('input[type="email"]', timeout=15000)
            await self._digitar_humano(page, 'input[type="email"]', _email)
            await page.keyboard.press("Enter")
            await asyncio.sleep(2)

            # Wait for password field
            await page.wait_for_selector('input[type="password"]', timeout=15000)
            await self._digitar_humano(page, 'input[type="password"]', _password)
            await page.keyboard.press("Enter")
            await asyncio.sleep(3)

            # Check for 2FA / phone verification prompt
            url_atual = page.url
            if "challenge" in url_atual or "signin/v2/challenge" in url_atual:
                self.logger.warning(
                    "Google solicitou verificação adicional (2FA/telefone). "
                    "Considere desativar a verificação em 2 etapas para esta conta."
                )
                return False

            # Check for wrong password error
            erro = await page.query_selector('[data-error-code], .o6cuMc, #passwordError')
            if erro:
                self.logger.error("Google: senha incorreta ou conta bloqueada.")
                return False

            self.logger.info("Login Google concluído para %s.", _email)
            return True

        except Exception as exc:
            self.logger.error("Falha no login Google: %s", exc)
            return False

    async def _clicar_botao_google(self, page: Page, timeout: int = 10000) -> bool:
        """
        Find and click a 'Sign in with Google' button on the current page.

        Tries multiple common selectors used by different platforms.
        Returns True if the button was found and clicked.
        """
        selectors = [
            # Text-based
            "text=Entrar com Google",
            "text=Continuar com Google",
            "text=Sign in with Google",
            "text=Continue with Google",
            "text=Login com Google",
            # Attribute-based
            '[data-provider="google"]',
            'a[href*="google"][href*="oauth"]',
            'a[href*="auth/google"]',
            'button[aria-label*="Google"]',
            # Class-based (common patterns)
            '.google-login',
            '.btn-google',
            '#google-login',
            '[class*="google"]',
        ]

        for selector in selectors:
            try:
                el = await page.query_selector(selector)
                if el:
                    await el.scroll_into_view_if_needed()
                    await asyncio.sleep(0.5)
                    await el.click()
                    self.logger.info("Botão 'Entrar com Google' clicado: %s", selector)
                    return True
            except Exception:
                continue

        self.logger.warning("Botão 'Entrar com Google' não encontrado na página.")
        return False

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    @abstractmethod
    async def login(self, **kwargs) -> None:
        """
        Authenticate with the job platform.

        Must save session via save_session() upon success so subsequent
        runs skip the login step.
        """

    @abstractmethod
    async def candidatar(self, vaga: Dict, curriculo_pdf: str) -> Dict:
        """
        Submit a job application for the given vaga.

        Parameters
        ----------
        vaga:
            Normalised job dict (see BaseScraper.normalizar_vaga).
        curriculo_pdf:
            Absolute path to the candidate's CV PDF file.

        Returns
        -------
        dict with keys:
            status (str)       — "enviada" | "erro" | "captcha_pendente" | "requer_manual"
            screenshot (str)   — absolute path to the post-submission screenshot
            log (str)          — human-readable outcome message
        """

    # ------------------------------------------------------------------
    # Convenience: build a standard error result dict
    # ------------------------------------------------------------------

    @staticmethod
    def _resultado_erro(mensagem: str, screenshot: str = "") -> Dict:
        return {"status": "erro", "screenshot": screenshot, "log": mensagem}

    @staticmethod
    def _resultado_captcha(vaga_url: str, screenshot: str = "") -> Dict:
        return {
            "status": "captcha_pendente",
            "screenshot": screenshot,
            "log": f"CAPTCHA detectado em {vaga_url}. Intervenção manual necessária.",
        }

    @staticmethod
    def _resultado_manual(mensagem: str, screenshot: str = "") -> Dict:
        return {"status": "requer_manual", "screenshot": screenshot, "log": mensagem}

    @staticmethod
    def _resultado_enviada(mensagem: str, screenshot: str = "") -> Dict:
        return {"status": "enviada", "screenshot": screenshot, "log": mensagem}
