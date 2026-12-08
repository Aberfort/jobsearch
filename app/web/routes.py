from __future__ import annotations

from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from app.automator.worker import PlaywrightApplyWorker
from app.config import settings
from app.db.database import db_manager
from app.db.repository import JobRepository
from app.schemas.job import JobStatus
from app.scrapers import SCRAPER_REGISTRY
from app.services.pipeline import JobPipelineService, build_demo_jobs

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter()


async def get_db_session():
    async for session in db_manager.get_session():
        yield session


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request", "").lower() == "true"


async def _parse_form_body(request: Request) -> dict[str, str]:
    """Parse URL-encoded form body without requiring python-multipart."""
    raw = (await request.body()).decode("utf-8", errors="ignore")
    parsed = parse_qs(raw, keep_blank_values=True)
    return {k: v[0] for k, v in parsed.items() if v}


@router.get("/health")
async def health() -> JSONResponse:
    return JSONResponse(
        {
            "status": "ok",
            "sqlite_vec_enabled": db_manager.sqlite_vec_enabled,
            "ollama_base_url": settings.ollama_base_url,
            "ollama_chat_model": settings.ollama_chat_model,
            "ollama_embed_model": settings.ollama_embed_model,
            "min_match_score": settings.min_match_score,
        }
    )


@router.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    status: Optional[str] = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    selected_status: Optional[JobStatus] = None
    if status:
        try:
            selected_status = JobStatus(status)
        except ValueError:
            selected_status = None

    jobs = await repo.list_jobs(status=selected_status)
    stats = await repo.stats_by_status()
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "jobs": jobs,
            "stats": stats,
            "selected_status": selected_status.value if selected_status else "",
            "all_statuses": [s.value for s in JobStatus],
            "sources": list(SCRAPER_REGISTRY.keys()),
            "min_match_score": settings.min_match_score,
            "chat_model": settings.ollama_chat_model,
            "embed_model": settings.ollama_embed_model,
            "sqlite_vec_enabled": db_manager.sqlite_vec_enabled,
        },
    )


@router.get("/stats", response_class=HTMLResponse)
async def stats_partial(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    stats = await repo.stats_by_status()
    return templates.TemplateResponse(
        request,
        "partials/kpi_strip.html",
        {"stats": stats},
    )


@router.get("/nav", response_class=HTMLResponse)
async def sidebar_nav_partial(
    request: Request,
    status: Optional[str] = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    stats = await repo.stats_by_status()
    selected = status if status in {s.value for s in JobStatus} else ""
    return templates.TemplateResponse(
        request,
        "partials/sidebar_nav.html",
        {
            "stats": stats,
            "selected_status": selected,
            "all_statuses": [s.value for s in JobStatus],
        },
    )


@router.get("/jobs", response_class=HTMLResponse)
async def jobs_partial(
    request: Request,
    status: Optional[str] = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    selected_status = JobStatus(status) if status in {s.value for s in JobStatus} else None
    jobs = await repo.list_jobs(status=selected_status)
    return templates.TemplateResponse(
        request,
        "partials/job_list.html",
        {"jobs": jobs, "selected_status": selected_status.value if selected_status else ""},
    )


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
async def job_detail(
    request: Request,
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    job = await repo.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return templates.TemplateResponse(
        request,
        "partials/job_detail.html",
        {
            "job": job,
            "pdf_filename": Path(job.cv_pdf_path).name if job.cv_pdf_path else None,
            "cover_filename": Path(job.cover_letter_path).name if job.cover_letter_path else None,
            "error_message": None,
            "apply_message": None,
            "screenshot_filename": None,
        },
    )


@router.post("/jobs/seed", response_class=HTMLResponse)
async def seed_jobs(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    repo = JobRepository(session)
    created_count = 0
    for job in build_demo_jobs():
        _, created = await repo.upsert_discovered(job)
        if created:
            created_count += 1

    if not _is_htmx(request):
        return RedirectResponse(url="/", status_code=303)

    jobs = await repo.list_jobs()
    response = templates.TemplateResponse(
        request,
        "partials/job_list.html",
        {
            "jobs": jobs,
            "selected_status": "",
            "banner": f"Seeded {created_count} new demo vacancies (total: {len(jobs)}).",
        },
    )
    response.headers["HX-Trigger"] = "refreshStats"
    return response


@router.post("/jobs/scrape", response_class=HTMLResponse)
async def scrape_jobs(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
):
    form = await _parse_form_body(request)
    source = form.get("source", "dou").strip().lower()
    query = form.get("query", "PHP").strip() or "PHP"

    scraper_cls = SCRAPER_REGISTRY.get(source)
    if scraper_cls is None:
        raise HTTPException(status_code=400, detail=f"Unsupported source: {source}")

    repo = JobRepository(session)
    banner: str
    try:
        scraped = await scraper_cls().search(query=query, max_pages=1)
        created_count = 0
        for job in scraped:
            _, created = await repo.upsert_discovered(job)
            if created:
                created_count += 1
        banner = f"Scraped {len(scraped)} vacancies from {source} for '{query}' ({created_count} new)."
    except Exception as exc:
        banner = f"Scrape failed for {source} ('{query}'): {exc}"

    if not _is_htmx(request):
        return RedirectResponse(url="/", status_code=303)

    jobs = await repo.list_jobs()
    response = templates.TemplateResponse(
        request,
        "partials/job_list.html",
        {"jobs": jobs, "selected_status": "", "banner": banner},
    )
    response.headers["HX-Trigger"] = "refreshStats"
    return response


@router.post("/jobs/{job_id}/process", response_class=HTMLResponse)
async def process_job(
    request: Request,
    job_id: str,
    mock: bool = Query(default=False),
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    pipeline = JobPipelineService(repo=repo)
    error_message: Optional[str] = None
    try:
        job = await pipeline.process_job(job_id=job_id, use_mock=mock)
    except Exception as exc:
        job = await repo.get_job(job_id)
        error_message = str(exc)

    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    response = templates.TemplateResponse(
        request,
        "partials/job_detail.html",
        {
            "job": job,
            "pdf_filename": Path(job.cv_pdf_path).name if job.cv_pdf_path else None,
            "cover_filename": Path(job.cover_letter_path).name if job.cover_letter_path else None,
            "error_message": error_message,
            "apply_message": None,
            "screenshot_filename": None,
        },
    )
    response.headers["HX-Trigger"] = "refreshJobs, refreshStats"
    return response


@router.post("/jobs/{job_id}/apply", response_class=HTMLResponse)
async def apply_job(
    request: Request,
    job_id: str,
    dry_run: bool = Query(default=True),
    simulate: bool = Query(default=False),
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    job = await repo.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    worker = PlaywrightApplyWorker()
    error_message: Optional[str] = None
    apply_message: Optional[str] = None
    screenshot_filename: Optional[str] = None

    try:
        result = await worker.apply_to_job(
            job=job,
            dry_run=dry_run,
            headless=False,
            simulate=simulate,
            keep_open_seconds=15.0 if (dry_run and not simulate) else 0.0,
        )
        job = await repo.update_status(job_id, result.status) or job
        apply_message = result.message
        if result.screenshot_path:
            screenshot_filename = Path(result.screenshot_path).name
    except Exception as exc:
        error_message = f"Playwright apply failed: {exc}"

    response = templates.TemplateResponse(
        request,
        "partials/job_detail.html",
        {
            "job": job,
            "pdf_filename": Path(job.cv_pdf_path).name if job.cv_pdf_path else None,
            "cover_filename": Path(job.cover_letter_path).name if job.cover_letter_path else None,
            "error_message": error_message,
            "apply_message": apply_message,
            "screenshot_filename": screenshot_filename,
        },
    )
    response.headers["HX-Trigger"] = "refreshJobs, refreshStats"
    return response


@router.post("/jobs/{job_id}/approve", response_class=HTMLResponse)
async def approve_job(
    request: Request,
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    job = await repo.update_status(job_id, JobStatus.APPROVED)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    response = templates.TemplateResponse(
        request,
        "partials/job_detail.html",
        {
            "job": job,
            "pdf_filename": Path(job.cv_pdf_path).name if job.cv_pdf_path else None,
            "cover_filename": Path(job.cover_letter_path).name if job.cover_letter_path else None,
            "error_message": None,
        },
    )
    response.headers["HX-Trigger"] = "refreshJobs, refreshStats"
    return response


@router.post("/jobs/{job_id}/reject", response_class=HTMLResponse)
async def reject_job(
    request: Request,
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> HTMLResponse:
    repo = JobRepository(session)
    job = await repo.mark_filtered_out(job_id, "Manually rejected in dashboard")
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    response = templates.TemplateResponse(
        request,
        "partials/job_detail.html",
        {
            "job": job,
            "pdf_filename": Path(job.cv_pdf_path).name if job.cv_pdf_path else None,
            "cover_filename": Path(job.cover_letter_path).name if job.cover_letter_path else None,
            "error_message": None,
        },
    )
    response.headers["HX-Trigger"] = "refreshJobs, refreshStats"
    return response


@router.get("/files/{filename}")
async def serve_output_file(filename: str) -> FileResponse:
    # Strict path traversal protection
    safe_name = Path(filename).name
    if safe_name != filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")

    target = (settings.output_dir / safe_name).resolve()
    output_root = settings.output_dir.resolve()
    if output_root not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail="File not found")

    ext = target.suffix.lower()
    if ext == ".pdf":
        media_type = "application/pdf"
    elif ext == ".png":
        media_type = "image/png"
    else:
        media_type = "text/plain; charset=utf-8"
    return FileResponse(path=str(target), media_type=media_type, filename=safe_name)
