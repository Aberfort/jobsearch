from __future__ import annotations

import re
from typing import List
from urllib.parse import quote_plus

from app.scrapers.base import BaseJobScraper, detect_language, make_job_id, strip_html
from app.schemas.job import JobPosting


class WorkUaScraper(BaseJobScraper):
    """Scraper for work.ua search listing pages (stdlib HTML parsing, no extra deps)."""

    source_name = "work.ua"
    BASE_URL = "https://www.work.ua"

    @classmethod
    def parse_search_html(cls, html_text: str) -> List[JobPosting]:
        jobs: List[JobPosting] = []
        seen_urls: set[str] = set()

        # Match Work.ua job card blocks containing /jobs/<digits>/ links
        card_pattern = re.compile(
            r'<div[^>]+class="[^"]*job-link[^"]*"[^>]*>(.*?)</div>\s*(?=<div[^>]+class="[^"]*job-link|</section|</main|$)',
            flags=re.DOTALL | re.IGNORECASE,
        )
        blocks = card_pattern.findall(html_text)
        if not blocks:
            # Fallback: split around individual /jobs/<id>/ anchors
            blocks = re.findall(
                r'(<h2[^>]*>.*?href="(/jobs/\d+/)".*?</p>)',
                html_text,
                flags=re.DOTALL | re.IGNORECASE,
            )
            blocks = [b[0] for b in blocks]

        for block in blocks:
            link_match = re.search(
                r'<a[^>]+href="(/jobs/\d+/)"[^>]*>(.*?)</a>',
                block,
                flags=re.DOTALL | re.IGNORECASE,
            )
            if not link_match:
                continue
            rel_url, raw_title = link_match.group(1), link_match.group(2)
            full_url = f"{cls.BASE_URL}{rel_url}"
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)

            title = strip_html(raw_title)
            if not title:
                continue

            company_match = re.search(
                r'<span[^>]+class="[^"]*strong-600[^"]*"[^>]*>(.*?)</span>',
                block,
                flags=re.DOTALL | re.IGNORECASE,
            )
            company = strip_html(company_match.group(1)) if company_match else "Work.ua Employer"

            salary_match = re.search(
                r"(\d[\d\s\u202f\u00a0]*(?:[–-]\s*\d[\d\s\u202f\u00a0]*)?\s*(?:грн|USD|\$))",
                strip_html(block),
            )
            salary = salary_match.group(1).strip() if salary_match else None

            snippet_match = re.search(
                r"<p[^>]*>(.*?)</p>",
                block,
                flags=re.DOTALL | re.IGNORECASE,
            )
            description = strip_html(snippet_match.group(1)) if snippet_match else strip_html(block)

            jobs.append(
                JobPosting(
                    id=make_job_id(cls.source_name, full_url),
                    source=cls.source_name,
                    url=full_url,
                    title=title,
                    company=company,
                    location="Україна",
                    salary=salary,
                    description=description or title,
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
        slug = quote_plus(query.strip()).replace("+", "-")
        results: List[JobPosting] = []
        for page in range(1, max_pages + 1):
            url = f"{self.BASE_URL}/jobs-{slug}/"
            params = {"page": str(page)} if page > 1 else None
            html_text = await self._fetch_text(url, params=params)
            page_jobs = self.parse_search_html(html_text)
            if not page_jobs:
                break
            results.extend(page_jobs)
        return results
