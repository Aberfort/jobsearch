from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
from typing import Dict, List, Set
import unittest
from fastapi.testclient import TestClient

from app.automator.adapters import (
    DJINNI_ADAPTER,
    DOU_ADAPTER,
    GENERIC_ADAPTER,
    WORK_UA_ADAPTER,
    get_adapter_for_job,
)
from app.automator.worker import PlaywrightApplyWorker
from app.config import settings
from app.db.database import DatabaseManager
from app.db.models import JobRecord
from app.main import app
from app.schemas.job import JobStatus
from app.schemas.profile import MasterProfile
import app.db.database as db_module
import app.main as main_module
import app.web.routes as routes_module


class _FakeLocator:
    def __init__(self, page: "_FakePage", selector: str) -> None:
        self._page = page
        self._selector = selector

    @property
    def first(self) -> "_FakeLocator":
        return self

    async def count(self) -> int:
        return 1 if self._selector in self._page.present_selectors else 0

    async def click(self) -> None:
        self._page.clicked.append(self._selector)

    async def fill(self, value: str) -> None:
        self._page.filled[self._selector] = value

    async def set_input_files(self, path: str) -> None:
        self._page.uploaded[self._selector] = path


class _FakePage:
    def __init__(self, present_selectors: Set[str]) -> None:
        self.present_selectors = present_selectors
        self.clicked: List[str] = []
        self.filled: Dict[str, str] = {}
        self.uploaded: Dict[str, str] = {}
        self.screenshots: List[str] = []

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector)

    async def screenshot(self, path: str, full_page: bool = False) -> None:
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\nFAKEPNG")
        self.screenshots.append(path)


class TestPhase3Automator(unittest.TestCase):
    def test_adapter_resolution(self) -> None:
        self.assertEqual(get_adapter_for_job("djinni", "https://djinni.co/jobs/1/"), DJINNI_ADAPTER)
        self.assertEqual(get_adapter_for_job("dou", "https://jobs.dou.ua/vacancies/1/"), DOU_ADAPTER)
        self.assertEqual(get_adapter_for_job("work.ua", "https://www.work.ua/jobs/1/"), WORK_UA_ADAPTER)
        self.assertEqual(get_adapter_for_job("other", "https://example.com/jobs/1/"), GENERIC_ADAPTER)

    def test_fill_form_dry_run_and_auto_submit(self) -> None:
        async def _run() -> None:
            profile = MasterProfile.from_json_file(settings.master_profile_path)
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_path = Path(tmp_dir)
                fake_pdf = tmp_path / "cv_test.pdf"
                fake_pdf.write_bytes(b"%PDF-1.4\nfake")

                job = JobRecord(
                    id="job_work_1",
                    source="work.ua",
                    url="https://www.work.ua/jobs/123/",
                    url_hash="abc",
                    title="PHP Developer",
                    title_normalized="php developer",
                    company="Acme",
                    company_normalized="acme",
                    location="Remote",
                    description="PHP 8+",
                    language="uk",
                    status=JobStatus.APPROVED.value,
                    cover_letter="Hello from verified candidate!",
                    cv_pdf_path=str(fake_pdf),
                )

                present = {
                    "a:has-text('Відгукнутися')",
                    "input[name='name']",
                    "input[type='email']",
                    "input[type='tel']",
                    "textarea[name='comment']",
                    "input[type='file']",
                    "button[type='submit']",
                }
                worker = PlaywrightApplyWorker(output_dir=tmp_path)

                # Dry-run: fills fields + attaches CV + saves screenshot, does NOT submit
                page_dry = _FakePage(present)
                res_dry = await worker.fill_form_on_page(
                    page=page_dry,
                    job=job,
                    profile=profile,
                    adapter=WORK_UA_ADAPTER,
                    dry_run=True,
                    screenshot_path=tmp_path / "dry.png",
                )
                self.assertEqual(res_dry.status, JobStatus.ASSISTED_OPEN)
                self.assertFalse(res_dry.submitted)
                self.assertTrue(res_dry.cv_attached)
                self.assertIn("cover_letter", res_dry.fields_filled)
                self.assertIn("full_name", res_dry.fields_filled)
                self.assertNotIn("button[type='submit']", page_dry.clicked)
                self.assertTrue((tmp_path / "dry.png").exists())

                # Auto-submit: clicks submit and marks APPLIED
                page_live = _FakePage(present)
                res_live = await worker.fill_form_on_page(
                    page=page_live,
                    job=job,
                    profile=profile,
                    adapter=WORK_UA_ADAPTER,
                    dry_run=False,
                    screenshot_path=tmp_path / "live.png",
                )
                self.assertEqual(res_live.status, JobStatus.APPLIED)
                self.assertTrue(res_live.submitted)
                self.assertIn("button[type='submit']", page_live.clicked)

        asyncio.run(_run())

    def test_captcha_and_login_wall_abort_safely(self) -> None:
        async def _run() -> None:
            profile = MasterProfile.from_json_file(settings.master_profile_path)
            job = JobRecord(
                id="job_djinni_1",
                source="djinni",
                url="https://djinni.co/jobs/999/",
                url_hash="def",
                title="Senior WP Dev",
                title_normalized="senior wp dev",
                company="Corp",
                company_normalized="corp",
                location="Remote",
                description="WP",
                language="en",
                status=JobStatus.APPROVED.value,
                cover_letter="Hi",
            )
            worker = PlaywrightApplyWorker()

            captcha_page = _FakePage({"iframe[src*='recaptcha']", "button[type='submit']"})
            res_captcha = await worker.fill_form_on_page(
                page=captcha_page,
                job=job,
                profile=profile,
                adapter=DJINNI_ADAPTER,
                dry_run=False,
            )
            self.assertEqual(res_captcha.status, JobStatus.ASSISTED_OPEN)
            self.assertFalse(res_captcha.submitted)
            self.assertIn("CAPTCHA", res_captcha.blocked_reason or "")
            self.assertEqual(captcha_page.clicked, [])

            login_page = _FakePage({"form[action*='login'] input[type='password']"})
            res_login = await worker.fill_form_on_page(
                page=login_page,
                job=job,
                profile=profile,
                adapter=DJINNI_ADAPTER,
                dry_run=False,
            )
            self.assertEqual(res_login.status, JobStatus.ASSISTED_OPEN)
            self.assertIn("Login wall", res_login.blocked_reason or "")

        asyncio.run(_run())

    def test_dashboard_apply_route_simulated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            test_db = DatabaseManager(f"sqlite+aiosqlite:///{tmp_path / 'phase3_web.db'}")
            orig_db = db_module.db_manager
            orig_routes_db = routes_module.db_manager
            orig_main_db = main_module.db_manager
            orig_output_dir = settings.output_dir

            db_module.db_manager = test_db
            routes_module.db_manager = test_db
            main_module.db_manager = test_db
            settings.output_dir = tmp_path / "output"

            try:
                with TestClient(app) as client:
                    client.post("/jobs/seed", headers={"HX-Request": "true"})
                    client.post(
                        "/jobs/demo_workua_001/process?mock=true",
                        headers={"HX-Request": "true"},
                    )

                    r_dry = client.post(
                        "/jobs/demo_workua_001/apply?dry_run=true&simulate=true",
                        headers={"HX-Request": "true"},
                    )
                    self.assertEqual(r_dry.status_code, 200)
                    self.assertIn("ASSISTED_OPEN", r_dry.text)

                    r_submit = client.post(
                        "/jobs/demo_workua_001/apply?dry_run=false&simulate=true",
                        headers={"HX-Request": "true"},
                    )
                    self.assertEqual(r_submit.status_code, 200)
                    self.assertIn("APPLIED", r_submit.text)
            finally:
                db_module.db_manager = orig_db
                routes_module.db_manager = orig_routes_db
                main_module.db_manager = orig_main_db
                settings.output_dir = orig_output_dir


if __name__ == "__main__":
    unittest.main()
