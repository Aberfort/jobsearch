from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.ollama_client import cosine_similarity
from app.db.models import JobRecord
from app.schemas.job import JobPosting, JobStatus, LLMMatchResult, TailoredPayload


class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_discovered(self, job: JobPosting) -> Tuple[JobRecord, bool]:
        """Insert a discovered job if not already present by url_hash or (company, title).

        Returns (record, created_bool).
        """
        company_norm, title_norm = job.dedup_key
        stmt = select(JobRecord).where(
            or_(
                JobRecord.url_hash == job.url_hash,
                (
                    (JobRecord.company_normalized == company_norm)
                    & (JobRecord.title_normalized == title_norm)
                ),
            )
        )
        existing = (await self.session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            return existing, False

        record = JobRecord(
            id=job.id,
            source=job.source,
            url=job.url,
            url_hash=job.url_hash,
            title=job.title,
            title_normalized=title_norm,
            company=job.company,
            company_normalized=company_norm,
            location=job.location,
            salary=job.salary,
            description=job.description,
            language=job.language,
            status=job.status.value,
        )
        self.session.add(record)
        await self.session.commit()
        await self.session.refresh(record)
        return record, True

    async def get_job(self, job_id: str) -> Optional[JobRecord]:
        stmt = select(JobRecord).where(JobRecord.id == job_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_jobs(
        self,
        status: Optional[JobStatus] = None,
        limit: int = 100,
    ) -> List[JobRecord]:
        stmt = select(JobRecord)
        if status is not None:
            stmt = stmt.where(JobRecord.status == status.value)
        stmt = stmt.order_by(
            JobRecord.match_score.desc().nullslast(),
            JobRecord.created_at.desc(),
        ).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def stats_by_status(self) -> Dict[str, int]:
        stmt = select(JobRecord.status, func.count(JobRecord.id)).group_by(JobRecord.status)
        rows = (await self.session.execute(stmt)).all()
        counts = {s.value: 0 for s in JobStatus}
        for status_val, count in rows:
            counts[status_val] = int(count)
        return counts

    async def mark_filtered_out(self, job_id: str, reason: str) -> Optional[JobRecord]:
        record = await self.get_job(job_id)
        if record is None:
            return None
        record.status = JobStatus.FILTERED_OUT.value
        record.filter_reason = reason
        await self.session.commit()
        await self.session.refresh(record)
        return record

    async def save_score(
        self,
        job_id: str,
        match_result: LLMMatchResult,
        vector_similarity: Optional[float] = None,
        embedding: Optional[Sequence[float]] = None,
    ) -> Optional[JobRecord]:
        record = await self.get_job(job_id)
        if record is None:
            return None
        record.status = JobStatus.SCORED.value
        record.vector_similarity = vector_similarity
        record.match_score = match_result.match_score
        record.should_apply = match_result.should_apply
        record.matched_skills_json = json.dumps(match_result.matched_skills, ensure_ascii=False)
        record.missing_skills_json = json.dumps(match_result.missing_skills, ensure_ascii=False)
        record.reasoning = match_result.reasoning
        if embedding is not None:
            record.embedding_json = json.dumps(list(embedding))
        await self.session.commit()
        await self.session.refresh(record)
        return record

    async def save_tailored(
        self,
        job_id: str,
        tailored: TailoredPayload,
        pdf_path: Path,
        html_path: Optional[Path],
        cover_letter_path: Path,
    ) -> Optional[JobRecord]:
        record = await self.get_job(job_id)
        if record is None:
            return None
        record.status = JobStatus.TAILORED.value
        record.target_headline = tailored.target_headline
        record.profile_summary = tailored.profile_summary
        record.prioritized_skills_json = json.dumps(
            tailored.prioritized_skills, ensure_ascii=False
        )
        record.cover_letter = tailored.cover_letter
        record.cv_pdf_path = str(pdf_path)
        record.cv_html_path = str(html_path) if html_path else None
        record.cover_letter_path = str(cover_letter_path)
        await self.session.commit()
        await self.session.refresh(record)
        return record

    async def update_status(self, job_id: str, status: JobStatus) -> Optional[JobRecord]:
        record = await self.get_job(job_id)
        if record is None:
            return None
        record.status = status.value
        await self.session.commit()
        await self.session.refresh(record)
        return record

    async def semantic_search(
        self,
        query_embedding: Sequence[float],
        limit: int = 10,
    ) -> List[Tuple[JobRecord, float]]:
        """Rank stored jobs with embeddings by cosine similarity (pure-Python fallback)."""
        stmt = select(JobRecord).where(JobRecord.embedding_json.is_not(None))
        records = list((await self.session.execute(stmt)).scalars().all())
        scored: List[Tuple[JobRecord, float]] = []
        for rec in records:
            vec = json.loads(rec.embedding_json or "[]")
            sim = cosine_similarity(query_embedding, vec)
            scored.append((rec, sim))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:limit]
