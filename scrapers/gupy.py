"""
Gupy scraper using the public jobs API currently used by the portal frontend.
"""

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import aiohttp

from scrapers.base import BaseScraper

logger = logging.getLogger("scraper.gupy")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
API_BASE_URL = "https://employability-portal.gupy.io/api/v1/jobs"
PAGE_LIMIT = 10
MAX_PAGES_PER_KEYWORD = 10
REQUEST_TIMEOUT = 30

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://portal.gupy.io",
    "Referer": "https://portal.gupy.io/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
}


class GupyScraper(BaseScraper):
    """Scraper for Gupy's current public jobs API."""

    PLATAFORMA = "gupy"

    def __init__(self) -> None:
        super().__init__()
        self._session: Optional[aiohttp.ClientSession] = None

    async def _get_session(self) -> aiohttp.ClientSession:
        """Return or create a shared aiohttp session."""
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(limit=5, ttl_dns_cache=300)
            timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT)
            self._session = aiohttp.ClientSession(
                headers=HEADERS,
                connector=connector,
                timeout=timeout,
            )
        return self._session

    async def _fechar_session(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    async def _buscar_pagina(self, keyword: str, offset: int = 0) -> Dict[str, Any]:
        """Fetch one result page from the live Gupy API."""
        params = {
            "jobName": keyword,
            "offset": offset,
            "limit": PAGE_LIMIT,
        }
        url = f"{API_BASE_URL}?{urlencode(params)}"

        session = await self._get_session()
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    self.logger.warning(
                        "Gupy API retornou status %d para keyword='%s' offset=%d",
                        resp.status,
                        keyword,
                        offset,
                    )
                    return {}
                return await resp.json(content_type=None)
        except asyncio.TimeoutError:
            self.logger.error(
                "Timeout ao chamar Gupy API (keyword='%s', offset=%d)", keyword, offset
            )
            return {}
        except aiohttp.ClientError as exc:
            self.logger.error("Erro de rede ao chamar Gupy API: %s", exc)
            return {}
        except Exception as exc:
            self.logger.error("Erro inesperado Gupy API: %s", exc)
            return {}

    def _parsear_vaga(self, job: Dict[str, Any]) -> Optional[Dict]:
        """Convert one live Gupy job payload to the canonical schema."""
        job_id = job.get("id")
        titulo = (job.get("name") or "").strip()
        if not job_id or not titulo:
            return None

        descricao = re.sub(r"<[^>]+>", " ", job.get("description") or "")
        descricao = re.sub(r"\s+", " ", descricao).strip()

        empresa = (job.get("careerPageName") or "").strip()
        city = (job.get("city") or "").strip()
        state = (job.get("state") or "").strip()
        localidade = ", ".join(part for part in [city, state] if part) or "Brasil"

        workplace_type = (job.get("workplaceType") or "").strip().lower()
        modalidade_map = {
            "remote": "Remoto",
            "hybrid": "Hibrido",
            "on-site": "Presencial",
        }
        modalidade = modalidade_map.get(workplace_type, workplace_type)
        if job.get("isRemoteWork") is True:
            modalidade = "Remoto"

        return self.normalizar_vaga(
            {
                "titulo": titulo,
                "empresa": empresa,
                "url": job.get("jobUrl") or f"https://portal.gupy.io/job/{job_id}",
                "descricao": descricao,
                "requisitos": "",
                "nivel": "",
                "modalidade": modalidade,
                "localidade": localidade,
                "salario": "",
            }
        )

    async def _buscar_por_keyword(self, keyword: str) -> List[Dict]:
        """Paginate through Gupy results for one keyword."""
        vagas: List[Dict] = []
        self.logger.info("Gupy | buscando keyword='%s'...", keyword)

        for page_num in range(MAX_PAGES_PER_KEYWORD):
            offset = page_num * PAGE_LIMIT
            data = await self._buscar_pagina(keyword, offset=offset)
            if not data:
                self.logger.debug(
                    "Gupy | resposta vazia na pagina %d para '%s'.",
                    page_num + 1,
                    keyword,
                )
                break

            jobs_raw: List[Dict] = data.get("data") or []
            if not jobs_raw:
                self.logger.debug(
                    "Gupy | sem mais resultados para '%s' (pagina %d).",
                    keyword,
                    page_num + 1,
                )
                break

            self.logger.debug(
                "Gupy | keyword='%s' pagina %d: %d vagas brutas recebidas.",
                keyword,
                page_num + 1,
                len(jobs_raw),
            )

            for job_raw in jobs_raw:
                vaga = self._parsear_vaga(job_raw)
                if vaga:
                    vagas.append(vaga)

            pagination = data.get("pagination") or {}
            total = int(pagination.get("total") or 0)
            limit = int(pagination.get("limit") or PAGE_LIMIT)
            current_offset = int(pagination.get("offset") or offset)
            if total and (current_offset + limit) >= total:
                self.logger.debug(
                    "Gupy | todas as %d vagas obtidas para '%s'.",
                    total,
                    keyword,
                )
                break

            await self.delay_aleatorio(1.5, 4.0)

        self.logger.info("Gupy | keyword='%s': %d vagas processadas.", keyword, len(vagas))
        return vagas

    async def buscar_vagas(self, keywords: List[str]) -> List[Dict]:
        """Search Gupy for all given keywords and return filtered jobs."""
        self.vagas_encontradas = 0
        self.vagas_novas = 0
        self.vagas_duplicadas = 0

        all_vagas: List[Dict] = []
        seen_hashes: set[str] = set()

        try:
            for idx, keyword in enumerate(keywords):
                vagas_kw = await self._buscar_por_keyword(keyword)

                for vaga in vagas_kw:
                    self.vagas_encontradas += 1
                    url_hash = vaga.get("url_hash", "")
                    if url_hash and url_hash in seen_hashes:
                        self.vagas_duplicadas += 1
                        continue

                    if url_hash:
                        seen_hashes.add(url_hash)
                    all_vagas.append(vaga)
                    self.vagas_novas += 1

                if idx < len(keywords) - 1:
                    await self.delay_aleatorio(2.0, 5.0)
        finally:
            await self._fechar_session()

        all_vagas = self.filtrar_senior(all_vagas)
        self.log_resumo()
        return all_vagas
