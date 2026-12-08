from __future__ import annotations

from typing import List, Optional, Tuple

from app.ai.ollama_client import (
    OllamaClient,
    cosine_similarity,
    sanitize_verified_skills,
)
from app.config import settings
from app.db.models import JobRecord
from app.db.repository import JobRepository
from app.pdf.builder import CVBuilder
from app.schemas.job import JobPosting, LLMMatchResult, TailoredPayload
from app.schemas.profile import MasterProfile


def apply_fast_filter(job: JobPosting, profile: MasterProfile) -> Optional[str]:
    """Deterministic pre-filter before invoking LLM. Returns rejection reason or None."""
    haystack = f"{job.title} {job.company} {job.description}".lower()
    for kw in profile.preferences.excluded_keywords:
        cleaned = kw.strip().lower()
        if cleaned and cleaned in haystack:
            return f"Excluded keyword matched: '{kw}'"
    return None


def build_demo_jobs() -> List[JobPosting]:
    """Sample jobs covering high-match UK, high-match EN, and fast-filtered cases."""
    return [
        JobPosting(
            id="demo_workua_001",
            source="work.ua",
            url="https://www.work.ua/jobs/9000001/",
            title="PHP / WordPress Developer & Integration Engineer",
            company="TechSolutions Ukraine",
            location="Віддалено (Україна)",
            salary="40 000 – 55 000 грн",
            language="uk",
            description=(
                "Шукаємо інженера для підтримки та розвитку вебпроєктів на PHP 8+, WordPress та WooCommerce.\n"
                "Задачі: кастомні плагіни, інтеграція з CRM/ERP через REST API та Webhooks, "
                "оптимізація MySQL/PostgreSQL, адміністрування Linux (Nginx, Docker)."
            ),
        ),
        JobPosting(
            id="demo_djinni_002",
            source="djinni",
            url="https://djinni.co/jobs/9000002-backend-support-engineer/",
            title="Backend & Technical Support Engineer (PHP / Linux / SQL)",
            company="CloudOps Europe",
            location="Remote (Ukraine / EU)",
            salary="$1800 – $2400",
            language="en",
            description=(
                "Looking for a hands-on engineer with PHP, REST API integrations, SQL/MySQL/PostgreSQL, "
                "Linux server administration (Ubuntu, SSH, Docker, Nginx), and networking troubleshooting (TCP/IP, VPN)."
            ),
        ),
        JobPosting(
            id="demo_dou_003",
            source="dou",
            url="https://jobs.dou.ua/companies/lucky-bet/vacancies/9000003/",
            title="PHP Backend Developer (Online Casino Platform)",
            company="LuckyBet Gambling Group",
            location="Remote",
            salary="$2500",
            language="en",
            description=(
                "High-load gambling and online casino platform looking for a PHP developer."
            ),
        ),
    ]


class JobPipelineService:
    """Orchestrates the Job Lifecycle: DISCOVERED -> FILTERED_OUT | SCORED -> TAILORED."""

    def __init__(
        self,
        repo: JobRepository,
        profile: Optional[MasterProfile] = None,
        ollama: Optional[OllamaClient] = None,
        cv_builder: Optional[CVBuilder] = None,
    ) -> None:
        self.repo = repo
        self.profile = profile or MasterProfile.from_json_file(settings.master_profile_path)
        self.ollama = ollama or OllamaClient()
        self.cv_builder = cv_builder or CVBuilder()

    def _mock_score_and_tailor(
        self,
        job: JobPosting,
    ) -> Tuple[LLMMatchResult, TailoredPayload, float]:
        verified_skills = self.profile.skill_pool.all_skills()
        desc_lower = f"{job.title} {job.description}".lower()
        matched: List[str] = []
        for skill in verified_skills:
            tokens = [t.strip("()/,") for t in skill.lower().split() if len(t.strip("()/,")) >= 3]
            if any(tok in desc_lower for tok in tokens):
                matched.append(skill)
        if not matched:
            matched = verified_skills[:5]

        score = min(95, max(55, 50 + len(matched) * 5))
        match_result = LLMMatchResult(
            match_score=score,
            should_apply=score >= settings.min_match_score,
            matched_skills=sanitize_verified_skills(matched, verified_skills),
            missing_skills=[],
            reasoning=(
                f"Знайдено {len(matched)} підтверджених збігів із пулу навичок "
                f"({', '.join(matched[:4])}). Реальний досвід кандидата відповідає задачам вакансії."
            ),
        )

        prioritized = sanitize_verified_skills(matched + verified_skills, verified_skills)[:10]
        if job.language == "en":
            summary = (
                "Hands-on engineer with verified experience in PHP 8+, WordPress/WooCommerce, "
                "REST API & CRM/ERP integrations, SQL optimization, and Linux/Docker administration. "
                "Focused on reliable production systems, clean troubleshooting, and practical delivery."
            )
            cover_letter = (
                f"Hello {job.company} team,\n\n"
                f"I am applying for the {job.title} position. My verified background covers "
                f"{', '.join(prioritized[:5])}, directly aligning with your technical requirements.\n\n"
                f"I would be glad to discuss how my practical engineering experience can help your team.\n"
                f"Best regards,\n{self.profile.immutable_history.full_name}"
            )
        else:
            summary = (
                "Інженер із підтвердженим досвідом розробки та підтримки систем на PHP 8+, WordPress/WooCommerce, "
                "інтеграцій CRM/ERP через REST API, оптимізації SQL та адміністрування Linux/Docker. "
                "Орієнтований на стабільну роботу сервісів і практичне вирішення технічних задач."
            )
            cover_letter = (
                f"Вітаю, командо {job.company}!\n\n"
                f"Мене зацікавила вакансія {job.title}. Мій підтверджений практичний досвід охоплює "
                f"{', '.join(prioritized[:5])}, що безпосередньо відповідає задачам вашої команди.\n\n"
                f"Буду радий обговорити деталі співпраці.\n"
                f"З повагою,\n{self.profile.immutable_history.full_name}"
            )

        tailored = TailoredPayload(
            target_headline=job.title,
            profile_summary=summary,
            prioritized_skills=prioritized,
            cover_letter=cover_letter,
        )
        return match_result, tailored, 0.82

    async def process_job(self, job_id: str, use_mock: bool = False) -> Optional[JobRecord]:
        record = await self.repo.get_job(job_id)
        if record is None:
            return None

        job = record.to_job_posting()

        # Step 1: Fast deterministic pre-filter
        filter_reason = apply_fast_filter(job, self.profile)
        if filter_reason:
            return await self.repo.mark_filtered_out(job.id, filter_reason)

        # Step 2: Semantic similarity + LLM Scoring
        vector_sim: Optional[float] = None
        job_embedding: Optional[List[float]] = None

        if use_mock:
            match_result, mock_tailored, vector_sim = self._mock_score_and_tailor(job)
        else:
            try:
                profile_vec = await self.ollama.embed_text(self.profile.to_embedding_text())
                job_embedding = await self.ollama.embed_text(f"{job.title}\n{job.description}")
                vector_sim = cosine_similarity(profile_vec, job_embedding)
            except Exception:
                vector_sim = None
            match_result = await self.ollama.score_vacancy(self.profile, job)
            mock_tailored = None

        record = await self.repo.save_score(
            job_id=job.id,
            match_result=match_result,
            vector_similarity=vector_sim,
            embedding=job_embedding,
        )
        if record is None:
            return None

        # Step 3: Auto-tailor if score meets threshold
        if match_result.match_score < settings.min_match_score:
            return record

        tailored = (
            mock_tailored
            if use_mock and mock_tailored is not None
            else await self.ollama.tailor_cv(self.profile, job, match_result)
        )

        settings.ensure_directories()
        pdf_path = settings.output_dir / f"cv_{job.id}.pdf"
        cover_path = settings.output_dir / f"cover_letter_{job.id}.txt"

        compiled_pdf, html_path = self.cv_builder.build_pdf(
            profile=self.profile,
            tailored=tailored,
            output_pdf_path=pdf_path,
            lang=job.language,
            save_html_copy=True,
        )
        self.cv_builder.save_cover_letter(tailored.cover_letter, cover_path)

        return await self.repo.save_tailored(
            job_id=job.id,
            tailored=tailored,
            pdf_path=compiled_pdf or pdf_path,
            html_path=html_path,
            cover_letter_path=cover_path,
        )
