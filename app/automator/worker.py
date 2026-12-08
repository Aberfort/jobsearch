from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, List, Optional, Sequence
from pydantic import BaseModel, Field

from app.automator.adapters import SiteApplyAdapter, get_adapter_for_job
from app.config import settings
from app.db.models import JobRecord
from app.schemas.job import JobStatus
from app.schemas.profile import MasterProfile


class ApplyResult(BaseModel):
    job_id: str
    status: JobStatus
    dry_run: bool = True
    fields_filled: List[str] = Field(default_factory=list)
    cv_attached: bool = False
    submitted: bool = False
    screenshot_path: Optional[str] = None
    blocked_reason: Optional[str] = None
    message: str = ""


class PlaywrightApplyWorker:
    """Semi-automated Playwright worker using a persistent Chrome/Chromium profile.

    Safety rules:
    - Defaults to `dry_run=True` (fills form + attaches PDF, stops before Submit -> ASSISTED_OPEN).
    - Never bypasses CAPTCHAs or login walls; stops and reports `blocked_reason` immediately.
    """

    def __init__(
        self,
        browser_profile_dir: Optional[Path] = None,
        output_dir: Optional[Path] = None,
        navigation_timeout_ms: int = 30000,
    ) -> None:
        self.browser_profile_dir = browser_profile_dir or settings.browser_profile_dir
        self.output_dir = output_dir or settings.output_dir
        self.navigation_timeout_ms = navigation_timeout_ms

    @staticmethod
    async def _first_matching_locator(page: Any, selectors: Sequence[str]) -> Any:
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                count = await locator.count()
                if count > 0:
                    return locator
            except Exception:
                continue
        return None

    async def _detect_blocker(self, page: Any, adapter: SiteApplyAdapter) -> Optional[str]:
        captcha_loc = await self._first_matching_locator(page, adapter.captcha_selectors)
        if captcha_loc is not None:
            return "CAPTCHA / anti-bot challenge detected — complete manually in browser."

        login_loc = await self._first_matching_locator(page, adapter.login_wall_selectors)
        if login_loc is not None:
            return "Login wall detected — sign in using `python scripts/login_browser.py`."

        return None

    async def fill_form_on_page(
        self,
        page: Any,
        job: JobRecord,
        profile: MasterProfile,
        adapter: SiteApplyAdapter,
        dry_run: bool = True,
        screenshot_path: Optional[Path] = None,
    ) -> ApplyResult:
        # Step 1: Check for CAPTCHA or login gate before interacting
        blocker = await self._detect_blocker(page, adapter)
        if blocker:
            return ApplyResult(
                job_id=job.id,
                status=JobStatus.ASSISTED_OPEN,
                dry_run=dry_run,
                blocked_reason=blocker,
                message=blocker,
            )

        # Step 2: Open application form if behind an "Apply / Відгукнутися" button
        open_btn = await self._first_matching_locator(page, adapter.open_form_selectors)
        if open_btn is not None:
            try:
                await open_btn.click()
            except Exception:
                pass

        # Re-check blocker after opening form (e.g., modal login prompt)
        blocker = await self._detect_blocker(page, adapter)
        if blocker:
            return ApplyResult(
                job_id=job.id,
                status=JobStatus.ASSISTED_OPEN,
                dry_run=dry_run,
                blocked_reason=blocker,
                message=blocker,
            )

        fields_filled: List[str] = []

        # Step 3: Fill immutable contact details if form fields exist
        contact_fields = [
            ("full_name", adapter.name_selectors, profile.immutable_history.full_name),
            ("email", adapter.email_selectors, profile.immutable_history.email),
            ("phone", adapter.phone_selectors, profile.immutable_history.phone),
        ]
        for field_name, selectors, value in contact_fields:
            if not value or not selectors:
                continue
            loc = await self._first_matching_locator(page, selectors)
            if loc is not None:
                try:
                    await loc.fill(value)
                    fields_filled.append(field_name)
                except Exception:
                    pass

        # Step 4: Fill tailored Cover Letter
        if job.cover_letter:
            cl_loc = await self._first_matching_locator(page, adapter.cover_letter_selectors)
            if cl_loc is not None:
                try:
                    await cl_loc.fill(job.cover_letter)
                    fields_filled.append("cover_letter")
                except Exception:
                    pass

        # Step 5: Attach compiled PDF CV
        cv_attached = False
        if job.cv_pdf_path and Path(job.cv_pdf_path).exists():
            file_loc = await self._first_matching_locator(page, adapter.file_input_selectors)
            if file_loc is not None:
                try:
                    await file_loc.set_input_files(str(Path(job.cv_pdf_path).resolve()))
                    cv_attached = True
                except Exception:
                    pass

        # Step 6: Save verification screenshot before submission
        saved_screenshot: Optional[str] = None
        if screenshot_path is not None:
            try:
                screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                await page.screenshot(path=str(screenshot_path), full_page=False)
                saved_screenshot = str(screenshot_path)
            except Exception:
                saved_screenshot = None

        # Step 7: Respect dry_run guard
        if dry_run:
            return ApplyResult(
                job_id=job.id,
                status=JobStatus.ASSISTED_OPEN,
                dry_run=True,
                fields_filled=fields_filled,
                cv_attached=cv_attached,
                submitted=False,
                screenshot_path=saved_screenshot,
                message=(
                    f"Dry-run complete ({adapter.site_name}): filled {len(fields_filled)} field(s), "
                    f"CV attached={cv_attached}. Stopped before final submit."
                ),
            )

        submit_btn = await self._first_matching_locator(page, adapter.submit_selectors)
        if submit_btn is None:
            return ApplyResult(
                job_id=job.id,
                status=JobStatus.ASSISTED_OPEN,
                dry_run=False,
                fields_filled=fields_filled,
                cv_attached=cv_attached,
                submitted=False,
                screenshot_path=saved_screenshot,
                message="Submit button not found — left in ASSISTED_OPEN for manual completion.",
            )

        await submit_btn.click()
        return ApplyResult(
            job_id=job.id,
            status=JobStatus.APPLIED,
            dry_run=False,
            fields_filled=fields_filled,
            cv_attached=cv_attached,
            submitted=True,
            screenshot_path=saved_screenshot,
            message=f"Application submitted via {adapter.site_name} (CV attached={cv_attached}).",
        )

    async def apply_to_job(
        self,
        job: JobRecord,
        profile: Optional[MasterProfile] = None,
        dry_run: bool = True,
        headless: bool = False,
        simulate: bool = False,
        keep_open_seconds: float = 0.0,
    ) -> ApplyResult:
        resolved_profile = profile or MasterProfile.from_json_file(settings.master_profile_path)
        adapter = get_adapter_for_job(job.source, job.url)

        if simulate:
            cv_ok = bool(job.cv_pdf_path and Path(job.cv_pdf_path).exists())
            filled = ["full_name", "email"]
            if job.cover_letter:
                filled.append("cover_letter")
            status = JobStatus.ASSISTED_OPEN if dry_run else JobStatus.APPLIED
            return ApplyResult(
                job_id=job.id,
                status=status,
                dry_run=dry_run,
                fields_filled=filled,
                cv_attached=cv_ok,
                submitted=not dry_run,
                message=(
                    f"Simulated {'dry-run' if dry_run else 'auto-submit'} via {adapter.site_name} "
                    f"(CV attached={cv_ok})."
                ),
            )

        self.browser_profile_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = self.output_dir / f"apply_{job.id}.png"

        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install playwright && playwright install chromium`."
            ) from exc

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(self.browser_profile_dir),
                headless=headless,
            )
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                page.set_default_timeout(self.navigation_timeout_ms)
                await page.goto(job.url, wait_until="domcontentloaded")
                result = await self.fill_form_on_page(
                    page=page,
                    job=job,
                    profile=resolved_profile,
                    adapter=adapter,
                    dry_run=dry_run,
                    screenshot_path=screenshot_path,
                )
                if keep_open_seconds > 0 and not headless:
                    await asyncio.sleep(keep_open_seconds)
                return result
            finally:
                await context.close()
