"""Scrapers package for JobHunter Pro."""

from importlib import import_module

__all__ = [
    "BaseScraper",
    "GupyScraper",
    "LinkedInScraper",
    "IndeedScraper",
    "CathoScraper",
    "TramposScraper",
    "RemotarScraper",
]


def __getattr__(name: str):
    mapping = {
        "BaseScraper": ("scrapers.base", "BaseScraper"),
        "GupyScraper": ("scrapers.gupy", "GupyScraper"),
        "LinkedInScraper": ("scrapers.linkedin", "LinkedInScraper"),
        "IndeedScraper": ("scrapers.indeed", "IndeedScraper"),
        "CathoScraper": ("scrapers.catho", "CathoScraper"),
        "TramposScraper": ("scrapers.trampos", "TramposScraper"),
        "RemotarScraper": ("scrapers.remotar", "RemotarScraper"),
    }
    if name in mapping:
        module_path, class_name = mapping[name]
        return getattr(import_module(module_path), class_name)
    raise AttributeError(f"module 'scrapers' has no attribute {name!r}")
