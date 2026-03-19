import sys
import types


playwright_module = types.ModuleType("playwright")
async_api_module = types.ModuleType("playwright.async_api")


async def _dummy_async_playwright():
    raise RuntimeError("playwright stub should not be executed in unit tests")


class _DummyType:
    pass


async_api_module.async_playwright = _dummy_async_playwright
async_api_module.Browser = _DummyType
async_api_module.BrowserContext = _DummyType
async_api_module.Page = _DummyType
async_api_module.Playwright = _DummyType
sys.modules.setdefault("playwright", playwright_module)
sys.modules["playwright.async_api"] = async_api_module

from scrapers.base import BaseScraper


class DummyScraper(BaseScraper):
    PLATAFORMA = "dummy"

    async def buscar_vagas(self, keywords):
        return []


def test_normalizar_vaga_gera_schema_canonico():
    scraper = DummyScraper()

    vaga = scraper.normalizar_vaga(
        {
            "titulo": "Python Developer",
            "empresa": "Acme",
            "url": "https://example.com/job/1",
            "descricao": "Descricao",
            "requisitos": "Python",
            "nivel": "Junior",
            "modalidade": "Remoto",
            "localidade": "Brasil",
            "salario": "R$ 5000",
        }
    )

    assert vaga["plataforma"] == "dummy"
    assert vaga["url_hash"]
    assert vaga["titulo"] == "Python Developer"


def test_filtrar_senior_remove_vagas_senior():
    scraper = DummyScraper()

    vagas = [
        {"titulo": "Pessoa Desenvolvedora Senior", "descricao": "", "requisitos": ""},
        {"titulo": "Pessoa Desenvolvedora Junior", "descricao": "", "requisitos": ""},
    ]

    filtradas = scraper.filtrar_senior(vagas)

    assert len(filtradas) == 1
    assert filtradas[0]["titulo"] == "Pessoa Desenvolvedora Junior"
