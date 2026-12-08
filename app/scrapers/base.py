from __future__ import annotations

from abc import ABC, abstractmethod
import hashlib
import html
import re
from typing import Dict, List
import httpx

from app.schemas.job import JobPosting

DEFAULT_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "uk-UA,uk;q=0.9,en-US;q=0.8,en;q=0.7",
}


def strip_html(raw: str) -> str:
    """Convert HTML fragment to clean plain text."""
    text = re.sub(r"<(br|p|li|div|h[1-6])[^>]*>", "\n", raw, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def detect_language(text: str) -> str:
    """Heuristic language detector returning 'uk' for Ukrainian/Cyrillic vacancies, else 'en'."""
    cyrillic = len(re.findall(r"[А-Яа-яЁёІіЇїЄєҐґ]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "uk" if (cyrillic >= 12 or cyrillic >= latin * 0.2) else "en"


def make_job_id(source: str, url: str) -> str:
    digest = hashlib.sha256(url.strip().rstrip("/").lower().encode("utf-8")).hexdigest()[:12]
    safe_source = re.sub(r"[^a-z0-9]+", "_", source.lower()).strip("_")
    return f"{safe_source}_{digest}"


class BaseJobScraper(ABC):
    source_name: str = "unknown"

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout

    async def _fetch_text(self, url: str, params: Dict[str, str] | None = None) -> str:
        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            return resp.text

    @abstractmethod
    async def search(
        self,
        query: str,
        location: str = "",
        max_pages: int = 1,
    ) -> List[JobPosting]:
        """Search vacancies matching query and return normalized JobPosting items."""
