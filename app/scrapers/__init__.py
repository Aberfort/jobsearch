from __future__ import annotations

from typing import Dict, Type

from app.scrapers.base import BaseJobScraper
from app.scrapers.djinni import DjinniScraper
from app.scrapers.dou import DouScraper
from app.scrapers.work_ua import WorkUaScraper

SCRAPER_REGISTRY: Dict[str, Type[BaseJobScraper]] = {
    "work.ua": WorkUaScraper,
    "dou": DouScraper,
    "djinni": DjinniScraper,
}

__all__ = [
    "BaseJobScraper",
    "DjinniScraper",
    "DouScraper",
    "SCRAPER_REGISTRY",
    "WorkUaScraper",
]
