from __future__ import annotations

import re
from typing import List, Tuple
import xml.etree.ElementTree as ET

from app.scrapers.base import BaseJobScraper, detect_language, make_job_id, strip_html
from app.schemas.job import JobPosting


class DouScraper(BaseJobScraper):
    """Scraper for jobs.dou.ua using DOU's public RSS feed."""

    source_name = "dou"
    FEED_URL = "https://jobs.dou.ua/vacancies/feeds/"

    @staticmethod
    def _split_title_company(raw_title: str) -> Tuple[str, str]:
        # Typical DOU RSS title: "PHP Developer в CompanyName, Київ" or "PHP Developer at CompanyName"
        cleaned = raw_title.strip()
        for sep in (" в ", " at ", " — "):
            if sep in cleaned:
                role_part, rest = cleaned.split(sep, 1)
                company = rest.split(",", 1)[0].strip()
                return role_part.strip(), company or "DOU Employer"
        return cleaned, "DOU Employer"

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
            location = ""
            loc_match = re.search(r",\s*([^,]+)$", raw_title)
            if loc_match:
                location = loc_match.group(1).strip()

            jobs.append(
                JobPosting(
                    id=make_job_id(cls.source_name, link),
                    source=cls.source_name,
                    url=link,
                    title=title,
                    company=company,
                    location=location,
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
        params = {"search": query}
        if location:
            params["city"] = location
        xml_text = await self._fetch_text(self.FEED_URL, params=params)
        return self.parse_rss_xml(xml_text)
