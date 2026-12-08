from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.database import DatabaseManager
from app.db.repository import JobRepository
from app.main import app
from app.schemas.job import JobPosting, JobStatus
from app.scrapers.djinni import DjinniScraper
from app.scrapers.dou import DouScraper
from app.scrapers.work_ua import WorkUaScraper
from app.services.pipeline import JobPipelineService, build_demo_jobs
import app.db.database as db_module
import app.web.routes as routes_module


SAMPLE_DOU_RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
  <title>DOU Jobs</title>
  <item>
    <title>PHP / WordPress Developer в SoftCraft, віддалено</title>
    <link>https://jobs.dou.ua/companies/softcraft/vacancies/123456/</link>
    <description>&lt;p&gt;Шукаємо розробника PHP 8+, WordPress, MySQL, Docker.&lt;/p&gt;</description>
  </item>
</channel></rss>
"""

SAMPLE_DJINNI_RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
  <title>Djinni Jobs</title>
  <item>
    <title>Backend Engineer at CloudOps</title>
    <link>https://djinni.co/jobs/654321-backend-engineer/</link>
    <description>&lt;p&gt;REST API, PostgreSQL, Linux, Docker.&lt;/p&gt;</description>
  </item>
</channel></rss>
"""

SAMPLE_WORKUA_HTML = """
<section>
  <div class="card job-link">
    <h2><a href="/jobs/7778889/">PHP / WordPress інженер</a></h2>
    <div><span class="strong-600">UkrWeb Studio</span> · 45 000 грн</div>
    <p>Розробка плагінів WordPress, інтеграції REST API, Linux та MySQL.</p>
  </div>
</section>
"""


class TestPhase2Scrapers(unittest.TestCase):
    def test_dou_rss_parser(self) -> None:
        jobs = DouScraper.parse_rss_xml(SAMPLE_DOU_RSS)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source, "dou")
        self.assertEqual(jobs[0].title, "PHP / WordPress Developer")
        self.assertEqual(jobs[0].company, "SoftCraft")
        self.assertEqual(jobs[0].language, "uk")

    def test_djinni_rss_parser(self) -> None:
        jobs = DjinniScraper.parse_rss_xml(SAMPLE_DJINNI_RSS)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source, "djinni")
        self.assertEqual(jobs[0].title, "Backend Engineer")
        self.assertEqual(jobs[0].company, "CloudOps")
        self.assertEqual(jobs[0].language, "en")

    def test_workua_html_parser(self) -> None:
        jobs = WorkUaScraper.parse_search_html(SAMPLE_WORKUA_HTML)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source, "work.ua")
        self.assertEqual(jobs[0].url, "https://www.work.ua/jobs/7778889/")
        self.assertEqual(jobs[0].company, "UkrWeb Studio")
        self.assertIn("45 000 грн", jobs[0].salary or "")


class TestPhase2DatabaseAndPipeline(unittest.TestCase):
    def test_deduplication_and_lifecycle_pipeline(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_path = Path(tmp_dir)
                db = DatabaseManager(f"sqlite+aiosqlite:///{tmp_path / 'test_jobs.db'}")
                await db.init_db()

                orig_output_dir = settings.output_dir
                settings.output_dir = tmp_path / "output"
                try:
                    async with db.session_factory() as session:
                        repo = JobRepository(session)
                        demo_jobs = build_demo_jobs()

                        # First insert creates all 3
                        for job in demo_jobs:
                            _, created = await repo.upsert_discovered(job)
                            self.assertTrue(created)

                        # Duplicate by URL hash must be skipped
                        _, created_dup_url = await repo.upsert_discovered(demo_jobs[0])
                        self.assertFalse(created_dup_url)

                        # Duplicate by normalized (company, title) with different URL must be skipped
                        dup_title_job = JobPosting(
                            id="dup_001",
                            source="dou",
                            url="https://jobs.dou.ua/different-url/",
                            title="  php / wordpress developer & integration engineer ",
                            company="techsolutions   ukraine",
                            description="Same role posted elsewhere",
                        )
                        _, created_dup_key = await repo.upsert_discovered(dup_title_job)
                        self.assertFalse(created_dup_key)

                        pipeline = JobPipelineService(repo=repo)

                        # Gambling job -> FILTERED_OUT
                        filtered = await pipeline.process_job("demo_dou_003", use_mock=True)
                        self.assertIsNotNone(filtered)
                        assert filtered is not None
                        self.assertEqual(filtered.status, JobStatus.FILTERED_OUT.value)

                        # High-match job -> SCORED -> TAILORED with PDF & Cover Letter
                        tailored = await pipeline.process_job("demo_workua_001", use_mock=True)
                        self.assertIsNotNone(tailored)
                        assert tailored is not None
                        self.assertEqual(tailored.status, JobStatus.TAILORED.value)
                        self.assertIsNotNone(tailored.cv_pdf_path)
                        assert tailored.cv_pdf_path is not None
                        pdf_file = Path(tailored.cv_pdf_path)
                        self.assertTrue(pdf_file.exists())
                        self.assertTrue(pdf_file.read_bytes().startswith(b"%PDF-"))

                        # Approve job -> APPROVED
                        approved = await repo.update_status("demo_workua_001", JobStatus.APPROVED)
                        self.assertIsNotNone(approved)
                        assert approved is not None
                        self.assertEqual(approved.status, JobStatus.APPROVED.value)
                finally:
                    settings.output_dir = orig_output_dir
                    await db.close()

        asyncio.run(_run())


class TestPhase2WebDashboard(unittest.TestCase):
    def test_dashboard_routes_and_htmx_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            test_db = DatabaseManager(f"sqlite+aiosqlite:///{tmp_path / 'web_test.db'}")
            orig_db = db_module.db_manager
            orig_routes_db = routes_module.db_manager
            orig_output_dir = settings.output_dir

            db_module.db_manager = test_db
            routes_module.db_manager = test_db
            settings.output_dir = tmp_path / "output"

            try:
                # Patch lifespan reference in app.main
                import app.main as main_module

                orig_main_db = main_module.db_manager
                main_module.db_manager = test_db
                try:
                    with TestClient(app) as client:
                        r_health = client.get("/health")
                        self.assertEqual(r_health.status_code, 200)
                        self.assertEqual(r_health.json()["status"], "ok")

                        r_home = client.get("/")
                        self.assertEqual(r_home.status_code, 200)
                        self.assertIn("Local Job Hunter", r_home.text)

                        r_seed = client.post("/jobs/seed", headers={"HX-Request": "true"})
                        self.assertEqual(r_seed.status_code, 200)
                        self.assertIn("TechSolutions Ukraine", r_seed.text)

                        r_proc = client.post(
                            "/jobs/demo_workua_001/process?mock=true",
                            headers={"HX-Request": "true"},
                        )
                        self.assertEqual(r_proc.status_code, 200)
                        self.assertIn("TAILORED", r_proc.text)
                        self.assertIn("cv_demo_workua_001.pdf", r_proc.text)

                        r_pdf = client.get("/files/cv_demo_workua_001.pdf")
                        self.assertEqual(r_pdf.status_code, 200)
                        self.assertTrue(r_pdf.content.startswith(b"%PDF-"))

                        r_approve = client.post(
                            "/jobs/demo_workua_001/approve",
                            headers={"HX-Request": "true"},
                        )
                        self.assertEqual(r_approve.status_code, 200)
                        self.assertIn("APPROVED", r_approve.text)
                finally:
                    main_module.db_manager = orig_main_db
            finally:
                db_module.db_manager = orig_db
                routes_module.db_manager = orig_routes_db
                settings.output_dir = orig_output_dir


if __name__ == "__main__":
    unittest.main()
