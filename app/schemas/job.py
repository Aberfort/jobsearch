from __future__ import annotations

from enum import Enum
import hashlib
import re
from typing import List, Optional, Tuple
from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    DISCOVERED = "DISCOVERED"
    FILTERED_OUT = "FILTERED_OUT"
    SCORED = "SCORED"
    TAILORED = "TAILORED"
    APPROVED = "APPROVED"
    APPLIED = "APPLIED"
    ASSISTED_OPEN = "ASSISTED_OPEN"


class JobPosting(BaseModel):
    id: str
    source: str
    url: str
    title: str
    company: str
    location: str = ""
    salary: Optional[str] = None
    description: str
    language: str = "uk"
    status: JobStatus = JobStatus.DISCOVERED

    @property
    def url_hash(self) -> str:
        normalized_url = self.url.strip().rstrip("/").lower()
        return hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()

    @property
    def dedup_key(self) -> Tuple[str, str]:
        def _norm(value: str) -> str:
            return re.sub(r"\s+", " ", value.strip().lower())

        return (_norm(self.company), _norm(self.title))


class LLMMatchResult(BaseModel):
    """Structured output schema for Ollama job-to-profile scoring."""

    match_score: int = Field(
        ...,
        ge=0,
        le=100,
        description="Overall relevance score from 0 to 100 based strictly on real skills.",
    )
    should_apply: bool = Field(
        ...,
        description="True if candidate has realistic transferable or direct overlap.",
    )
    matched_skills: List[str] = Field(
        default_factory=list,
        description="Skills from the candidate's verified skill_pool that match this vacancy.",
    )
    missing_skills: List[str] = Field(
        default_factory=list,
        description="Key requirements from the vacancy absent from the candidate's profile.",
    )
    reasoning: str = Field(
        ...,
        description="Concise 2-3 sentence rationale in Ukrainian explaining the score.",
    )


class TailoredPayload(BaseModel):
    """Structured output schema for honest CV tailoring and cover letter."""

    target_headline: str = Field(
        ...,
        description="Short CV headline reflecting the target role without fabricating past titles.",
    )
    profile_summary: str = Field(
        ...,
        description=(
            "3-4 sentences summarizing how the candidate's verified experience and "
            "technical skills solve the employer's needs. Zero fabricated facts."
        ),
    )
    prioritized_skills: List[str] = Field(
        ...,
        description=(
            "Subset of 6-12 verified skills selected strictly from skill_pool, "
            "ordered by relevance to this vacancy."
        ),
    )
    cover_letter: str = Field(
        ...,
        description=(
            "Ready-to-send cover letter in the language of the vacancy (uk or en), "
            "concise, grounded, and honest."
        ),
    )
