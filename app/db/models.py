from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import List, Optional
from sqlalchemy import Boolean, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.schemas.job import JobPosting, JobStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class JobRecord(Base):
    """Persistent job lifecycle record stored in SQLite (data/jobs.db)."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_company_title_norm", "company_normalized", "title_normalized"),
        Index("ix_jobs_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    url_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)

    title: Mapped[str] = mapped_column(String(256), nullable=False)
    title_normalized: Mapped[str] = mapped_column(String(256), nullable=False)
    company: Mapped[str] = mapped_column(String(256), nullable=False)
    company_normalized: Mapped[str] = mapped_column(String(256), nullable=False)
    location: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    salary: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(8), default="uk", nullable=False)

    status: Mapped[str] = mapped_column(
        String(32), default=JobStatus.DISCOVERED.value, nullable=False
    )
    filter_reason: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)

    # Scoring & Vector similarity
    vector_similarity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    match_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    should_apply: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    matched_skills_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    missing_skills_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    reasoning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    embedding_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Tailored payload & artifacts
    target_headline: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    profile_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    prioritized_skills_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    cover_letter: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cv_pdf_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    cv_html_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    cover_letter_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    @property
    def matched_skills(self) -> List[str]:
        return json.loads(self.matched_skills_json or "[]")

    @property
    def missing_skills(self) -> List[str]:
        return json.loads(self.missing_skills_json or "[]")

    @property
    def prioritized_skills(self) -> List[str]:
        return json.loads(self.prioritized_skills_json or "[]")

    def to_job_posting(self) -> JobPosting:
        return JobPosting(
            id=self.id,
            source=self.source,
            url=self.url,
            title=self.title,
            company=self.company,
            location=self.location,
            salary=self.salary,
            description=self.description,
            language=self.language,
            status=JobStatus(self.status),
        )
