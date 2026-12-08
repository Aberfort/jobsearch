from __future__ import annotations

import json
import math
import re
from typing import List, Sequence, Type, TypeVar
import httpx
from pydantic import BaseModel

from app.ai.prompts import SCORING_SYSTEM_PROMPT, TAILORING_SYSTEM_PROMPT
from app.config import settings
from app.schemas.job import JobPosting, LLMMatchResult, TailoredPayload
from app.schemas.profile import MasterProfile

T = TypeVar("T", bound=BaseModel)


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def sanitize_verified_skills(
    candidate_skills: Sequence[str],
    verified_pool: Sequence[str],
    fallback_limit: int = 0,
) -> List[str]:
    """Enforce strict anti-hallucination guardrail: keep only canonical skills from verified_pool."""
    allowed_map = {s.strip().lower(): s for s in verified_pool}
    filtered: List[str] = []
    for skill in candidate_skills:
        canonical = allowed_map.get(skill.strip().lower())
        if canonical and canonical not in filtered:
            filtered.append(canonical)
    if not filtered and fallback_limit > 0:
        return list(verified_pool[:fallback_limit])
    return filtered


def _clean_json_content(raw_content: str) -> str:
    """Strip optional <think> blocks or markdown fences if returned by a local model."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


class OllamaClient:
    def __init__(
        self,
        base_url: str | None = None,
        chat_model: str | None = None,
        embed_model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.chat_model = chat_model or settings.ollama_chat_model
        self.embed_model = embed_model or settings.ollama_embed_model
        self.timeout = timeout or settings.ollama_timeout_seconds

    async def health_check(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def list_models(self) -> List[str]:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{self.base_url}/api/tags")
            resp.raise_for_status()
            data = resp.json()
        return [m.get("name", "") for m in data.get("models", []) if m.get("name")]

    async def embed_text(self, text: str) -> List[float]:
        payload = {
            "model": self.embed_model,
            "input": text,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(f"{self.base_url}/api/embed", json=payload)
            resp.raise_for_status()
            data = resp.json()
        embeddings = data.get("embeddings") or []
        if not embeddings:
            raise ValueError(f"Ollama returned empty embeddings for model {self.embed_model}")
        return embeddings[0]

    async def chat_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
        temperature: float = 0.1,
    ) -> T:
        payload = {
            "model": self.chat_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "format": response_model.model_json_schema(),
            "options": {
                "temperature": temperature,
            },
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(f"{self.base_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()

        raw_content = data.get("message", {}).get("content", "")
        cleaned = _clean_json_content(raw_content)
        if not cleaned:
            raise ValueError("Ollama returned empty structured response")
        return response_model.model_validate_json(cleaned)

    async def score_vacancy(
        self,
        profile: MasterProfile,
        job: JobPosting,
    ) -> LLMMatchResult:
        verified_skills = profile.skill_pool.all_skills()
        user_prompt = json.dumps(
            {
                "candidate_profile": {
                    "target_roles": profile.preferences.target_roles,
                    "verified_skill_pool": verified_skills,
                    "work_experience": [
                        exp.model_dump()
                        for exp in profile.immutable_history.work_experience
                    ],
                },
                "vacancy": {
                    "title": job.title,
                    "company": job.company,
                    "location": job.location,
                    "description": job.description,
                },
            },
            ensure_ascii=False,
        )
        result = await self.chat_structured(
            system_prompt=SCORING_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=LLMMatchResult,
            temperature=0.0,
        )
        result.matched_skills = sanitize_verified_skills(
            result.matched_skills, verified_skills, fallback_limit=0
        )
        return result

    async def tailor_cv(
        self,
        profile: MasterProfile,
        job: JobPosting,
        match_result: LLMMatchResult,
    ) -> TailoredPayload:
        verified_skills = profile.skill_pool.all_skills()
        user_prompt = json.dumps(
            {
                "verified_skill_pool": verified_skills,
                "immutable_work_experience": [
                    exp.model_dump()
                    for exp in profile.immutable_history.work_experience
                ],
                "vacancy": {
                    "title": job.title,
                    "company": job.company,
                    "location": job.location,
                    "language": job.language,
                    "description": job.description,
                },
                "match_analysis": match_result.model_dump(),
            },
            ensure_ascii=False,
        )
        tailored = await self.chat_structured(
            system_prompt=TAILORING_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=TailoredPayload,
            temperature=0.2,
        )
        tailored.prioritized_skills = sanitize_verified_skills(
            tailored.prioritized_skills, verified_skills, fallback_limit=8
        )
        return tailored
