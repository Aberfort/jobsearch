from __future__ import annotations

from typing import List, Tuple
import xml.etree.ElementTree as ET

from app.scrapers.base import BaseJobScraper, detect_language, make_job_id, strip_html
from app.schemas.job import JobPosting


class DjinniScraper(BaseJobScraper):
    """Scraper for djinni.co using Djinni's public RSS feed."""

    source_name = "djinni"
    FEED_URL = "https://djinni.co/jobs/rss/"

    @staticmethod
    def _split_title_company(raw_title: str) -> Tuple[str, str]:
        cleaned = raw_title.strip()
        for sep in (" at ", " @ ", " — "):
            if sep in cleaned:
                role, company = cleaned.split(sep, 1)
                return role.strip(), company.strip() or "Djinni Employer"
        return cleaned, "Djinni Employer"

    @classmethod
    def parse_rss_xml(cls, xml_text: str) -> List[JobPosting]:
        root = ET.fromstring(xml_text)
        jobs: List[JobPosting] = []
        for item in root.findall(".//item"):
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            raw_desc = item.findtext("description") or ""
            if not raw_title or not link:
                continue

            title, company = cls._split_title_company(raw_title)
            description = strip_html(raw_desc) or raw_title
            jobs.append(
                JobPosting(
                    id=make_job_id(cls.source_name, link),
                    source=cls.source_name,
                    url=link,
                    title=title,
                    company=company,
                    location="Remote / Ukraine",
                    description=description,
                    language=detect_language(f"{title}\n{description}"),
                )
            )
        return jobs

    async def search(
        self,
        query: str,
        location: str = "",
        max_pages: int = 1,
    ) -> List[JobPosting]:
        params = {"keywords": query}
        xml_text = await self._fetch_text(self.FEED_URL, params=params)
        return self.parse_rss_xml(xml_text)
