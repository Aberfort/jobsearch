#!/usr/bin/env python3
"""Phase 1 end-to-end smoke test: Vacancy -> Scoring & Tailoring -> PDF CV + Cover Letter."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.ai.ollama_client import (
    OllamaClient,
    cosine_similarity,
    sanitize_verified_skills,
)
from app.config import settings
from app.pdf.builder import CVBuilder
from app.schemas.job import JobPosting, JobStatus, LLMMatchResult, TailoredPayload
from app.schemas.profile import MasterProfile


SAMPLE_JOB = JobPosting(
    id="sample_001",
    source="work.ua",
    url="https://www.work.ua/jobs/sample-001/",
    title="PHP / WordPress Developer & Integration Engineer",
    company="TechSolutions Ukraine",
    location="Віддалено (Україна)",
    salary="35 000 – 50 000 грн",
    language="uk",
    description=(
        "Шукаємо інженера для підтримки та розвитку вебпроєктів на PHP 8+ та WordPress/WooCommerce.\n"
        "Основні задачі:\n"
        "- Розробка кастомних плагінів і тем WordPress, інтеграція з CRM/ERP через REST API та Webhooks.\n"
        "- Оптимізація SQL-запитів (MySQL/PostgreSQL), робота з CSV/Excel-вивантаженнями.\n"
        "- Адміністрування Linux-серверів (Ubuntu, Nginx, Docker), базова мережева діагностика.\n"
        "- Ведення технічної документації та взаємодія з командою підтримки.\n"
    ),
)


def _build_mock_outputs(profile: MasterProfile) -> tuple[LLMMatchResult, TailoredPayload]:
    verified_skills = profile.skill_pool.all_skills()
    match_result = LLMMatchResult(
        match_score=88,
        should_apply=True,
        matched_skills=sanitize_verified_skills(
            [
                "PHP 8+",
                "WordPress",
                "WooCommerce",
                "REST API",
                "SQL / MySQL / PostgreSQL / MariaDB",
                "Інтеграція CRM / ERP систем",
                "Linux (Ubuntu/Debian, CLI, SSH)",
                "Docker / Docker Compose",
                "Nginx / Apache",
                "Kubernetes Enterprise Architect",  # Deliberately unverified — must be stripped
            ],
            verified_skills,
        ),
        missing_skills=[],
        reasoning=(
            "Кандидат має прямий досвід у PHP 8+, WordPress/WooCommerce, інтеграціях CRM/ERP через REST API "
            "та адмініструванні Linux/Docker, що безпосередньо відповідає вимогам вакансії."
        ),
    )

    raw_prioritized = [
        "PHP 8+",
        "WordPress",
        "WooCommerce",
        "REST API",
        "SQL / MySQL / PostgreSQL / MariaDB",
        "Інтеграція CRM / ERP систем",
        "Linux (Ubuntu/Debian, CLI, SSH)",
        "Docker / Docker Compose",
        "Nginx / Apache",
        "Excel / Google Sheets / CSV",
        "Fake Unverified Skill",  # Deliberately unverified — must be stripped
    ]
    tailored = TailoredPayload(
        target_headline="PHP / WordPress Developer & Integration Engineer",
        profile_summary=(
            "Інженер із практичним досвідом розробки та підтримки вебпроєктів на PHP 8+, WordPress і WooCommerce. "
            "Маю підтверджений досвід інтеграції зовнішніх сервісів, CRM/ERP та платіжних шлюзів через REST API і Webhooks, "
            "а також оптимізації SQL-запитів та адміністрування Linux-серверів (Nginx, Docker). "
            "Орієнтований на надійну роботу продакшн-систем, чітку технічну документацію та оперативне вирішення інженерних задач."
        ),
        prioritized_skills=sanitize_verified_skills(
            raw_prioritized, verified_skills, fallback_limit=8
        ),
        cover_letter=(
            "Вітаю, командо TechSolutions Ukraine!\n\n"
            "Мене зацікавила вакансія PHP / WordPress Developer & Integration Engineer. "
            "У моєму реальному досвіді — повний цикл розробки та підтримки проєктів на PHP 8+ та WordPress/WooCommerce "
            "(кастомні теми й плагіни), побудова інтеграцій із CRM/ERP і платіжними шлюзами через REST API та Webhooks, "
            "оптимізація SQL-запитів, а також адміністрування Linux-серверів із Nginx та Docker.\n\n"
            "Буду радий обговорити, як мій технічний досвід може допомогти у розвитку ваших проєктів.\n"
            "З повагою,\n"
            f"{profile.immutable_history.full_name}"
        ),
    )
    return match_result, tailored


async def run_pipeline(use_mock: bool) -> int:
    settings.ensure_directories()
    profile = MasterProfile.from_json_file(settings.master_profile_path)
    job = SAMPLE_JOB.model_copy(deep=True)

    print(f"[1/4] Loaded MasterProfile: {profile.immutable_history.full_name}")
    print(f"      Verified skills in pool: {len(profile.skill_pool.all_skills())}")
    print(f"      Sample vacancy: {job.title} @ {job.company} (hash={job.url_hash[:12]}...)")

    if use_mock:
        print("[2/4] Running in --mock mode (skipping live Ollama calls)...")
        match_result, tailored = _build_mock_outputs(profile)
        job.status = JobStatus.TAILORED
    else:
        client = OllamaClient()
        healthy = await client.health_check()
        if not healthy:
            print(
                f"ERROR: Ollama is not reachable at {client.base_url}. "
                "Start it with `ollama serve` or run `python scripts/test_phase1.py --mock`.",
                file=sys.stderr,
            )
            return 1

        installed_models = await client.list_models()
        needed = [client.embed_model, client.chat_model]
        missing = [
            m
            for m in needed
            if not any(inst == m or inst.startswith(f"{m}:") for inst in installed_models)
        ]
        if missing:
            print(
                "ERROR: Required Ollama models are not installed locally:\n"
                + "\n".join(f"  ollama pull {m}" for m in missing)
                + "\nOr run with `--mock` to test schemas and PDF generation without models.",
                file=sys.stderr,
            )
            return 1

        print(f"[2/4] Computing embeddings via {client.embed_model}...")
        profile_vec = await client.embed_text(profile.to_embedding_text())
        job_vec = await client.embed_text(f"{job.title}\n{job.description}")
        similarity = cosine_similarity(profile_vec, job_vec)
        print(f"      Cosine similarity: {similarity:.4f} (threshold={settings.min_vector_similarity})")

        print(f"[3/4] Scoring & tailoring via {client.chat_model} (Structured Outputs)...")
        match_result = await client.score_vacancy(profile, job)
        job.status = JobStatus.SCORED
        print(
            f"      Score: {match_result.match_score}/100 | should_apply={match_result.should_apply}"
        )
        print(f"      Reasoning: {match_result.reasoning}")

        if match_result.match_score < settings.min_match_score:
            print(
                f"      Score below threshold ({settings.min_match_score}); stopping before tailoring."
            )
            return 0

        tailored = await client.tailor_cv(profile, job, match_result)
        job.status = JobStatus.TAILORED

    print(f"[4/4] Building ATS-friendly PDF & Cover Letter (status={job.status.value})...")
    builder = CVBuilder()
    pdf_path = settings.output_dir / f"cv_{job.id}.pdf"
    cover_path = settings.output_dir / f"cover_letter_{job.id}.txt"

    compiled_pdf, html_path = builder.build_pdf(
        profile=profile,
        tailored=tailored,
        output_pdf_path=pdf_path,
        lang=job.language,
        save_html_copy=True,
    )
    builder.save_cover_letter(tailored.cover_letter, cover_path)

    assert compiled_pdf is not None and compiled_pdf.exists()
    pdf_bytes = compiled_pdf.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-"), "Generated file does not have a valid PDF header"

    print("\n=== PHASE 1 PIPELINE COMPLETE ===")
    print(f"Match score:        {match_result.match_score}/100")
    print(f"Matched skills:     {', '.join(match_result.matched_skills)}")
    print(f"Prioritized skills: {', '.join(tailored.prioritized_skills)}")
    print(f"PDF output:         {compiled_pdf} ({len(pdf_bytes):,} bytes)")
    if html_path:
        print(f"HTML preview:       {html_path}")
    print(f"Cover letter:       {cover_path}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 1 MVP Core end-to-end test.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use deterministic mock LLM outputs instead of calling live Ollama.",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run_pipeline(use_mock=args.mock)))


if __name__ == "__main__":
    main()
