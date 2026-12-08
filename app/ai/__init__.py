from __future__ import annotations

from app.ai.ollama_client import (
    OllamaClient,
    cosine_similarity,
    sanitize_verified_skills,
)
from app.ai.prompts import SCORING_SYSTEM_PROMPT, TAILORING_SYSTEM_PROMPT

__all__ = [
    "OllamaClient",
    "SCORING_SYSTEM_PROMPT",
    "TAILORING_SYSTEM_PROMPT",
    "cosine_similarity",
    "sanitize_verified_skills",
]
