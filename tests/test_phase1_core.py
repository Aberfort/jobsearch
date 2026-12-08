from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from pydantic import ValidationError

from app.ai.ollama_client import cosine_similarity, sanitize_verified_skills
from app.config import settings
from app.pdf.builder import CVBuilder
from app.schemas.job import JobPosting, TailoredPayload
from app.schemas.profile import MasterProfile


class TestPhase1Core(unittest.TestCase):
    def test_master_profile_loads_and_history_is_frozen(self) -> None:
        profile = MasterProfile.from_json_file(settings.master_profile_path)
        self.assertTrue(profile.immutable_history.full_name)
        self.assertGreaterEqual(len(profile.immutable_history.work_experience), 1)
        self.assertGreaterEqual(len(profile.skill_pool.all_skills()), 5)

        # Immutable history must be read-only at runtime
        with self.assertRaises(ValidationError):
            profile.immutable_history.work_experience[0].role = "Invented CTO"  # type: ignore[misc]

    def test_sanitize_verified_skills_blocks_hallucinations(self) -> None:
        pool = ["PHP 8+", "WordPress", "Docker / Docker Compose", "REST API"]
        llm_output = ["php 8+", "Kubernetes", "REST API", "Rust", "PHP 8+"]
        cleaned = sanitize_verified_skills(llm_output, pool)
        self.assertEqual(cleaned, ["PHP 8+", "REST API"])

    def test_job_posting_dedup_keys(self) -> None:
        job_a = JobPosting(
            id="1",
            source="work.ua",
            url="https://Work.ua/jobs/123/",
            title="  PHP   Developer ",
            company="Acme   LLC",
            description="Test",
        )
        job_b = JobPosting(
            id="2",
            source="work.ua",
            url="https://work.ua/jobs/123",
            title="php developer",
            company="acme llc",
            description="Test 2",
        )
        self.assertEqual(job_a.url_hash, job_b.url_hash)
        self.assertEqual(job_a.dedup_key, job_b.dedup_key)

    def test_cosine_similarity_bounds(self) -> None:
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0)
        self.assertEqual(cosine_similarity([], []), 0.0)

    def test_cv_builder_preserves_immutable_history_and_generates_pdf(self) -> None:
        profile = MasterProfile.from_json_file(settings.master_profile_path)
        verified = profile.skill_pool.all_skills()
        tailored = TailoredPayload(
            target_headline="PHP / WordPress Engineer",
            profile_summary="Verified summary focused on PHP, WordPress, SQL, and Linux.",
            prioritized_skills=verified[:6],
            cover_letter="Hello, here is my honest application.",
        )
        builder = CVBuilder()
        with tempfile.TemporaryDirectory() as tmp_dir:
            pdf_path = Path(tmp_dir) / "cv_test.pdf"
            compiled_pdf, html_path = builder.build_pdf(
                profile=profile,
                tailored=tailored,
                output_pdf_path=pdf_path,
                lang="uk",
                save_html_copy=True,
            )

            self.assertIsNotNone(compiled_pdf)
            assert compiled_pdf is not None
            self.assertTrue(compiled_pdf.exists())
            self.assertTrue(compiled_pdf.read_bytes().startswith(b"%PDF-"))
            self.assertIsNotNone(html_path)
            assert html_path is not None
            self.assertTrue(html_path.exists())

            html = html_path.read_text(encoding="utf-8")
            # Every immutable work history role and company must appear verbatim
            for exp in profile.immutable_history.work_experience:
                self.assertIn(exp.role, html)
                self.assertIn(exp.company, html)
                if exp.start_date:
                    self.assertIn(exp.start_date, html)
            self.assertIn(tailored.profile_summary, html)


if __name__ == "__main__":
    unittest.main()
