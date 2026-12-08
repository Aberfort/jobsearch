from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field


class WorkExperience(BaseModel):
    """Read-only verified work history item. Never mutated by an LLM."""

    model_config = ConfigDict(frozen=True)

    company: str
    role: str
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    location: str = ""
    verified_highlights: List[str] = Field(default_factory=list)


class Education(BaseModel):
    model_config = ConfigDict(frozen=True)

    institution: str
    degree: str
    start_year: Optional[Union[int, str]] = None
    end_year: Optional[Union[int, str]] = None


class LanguageSkill(BaseModel):
    model_config = ConfigDict(frozen=True)

    language: str
    level: str


class ImmutableHistory(BaseModel):
    """Core biographical facts that are injected directly into the CV template."""

    model_config = ConfigDict(frozen=True)

    full_name: str
    location: str
    email: str
    phone: str = ""
    links: Dict[str, str] = Field(default_factory=dict)
    work_experience: List[WorkExperience] = Field(default_factory=list)
    education: List[Education] = Field(default_factory=list)
    languages: List[LanguageSkill] = Field(default_factory=list)


class SkillPool(BaseModel):
    """Verified skills available for prioritization per vacancy."""

    backend_and_web: List[str] = Field(default_factory=list)
    infrastructure_and_networking: List[str] = Field(default_factory=list)
    operations_and_tools: List[str] = Field(default_factory=list)

    def all_skills(self) -> List[str]:
        return (
            self.backend_and_web
            + self.infrastructure_and_networking
            + self.operations_and_tools
        )


class Preferences(BaseModel):
    target_roles: List[str] = Field(default_factory=list)
    excluded_keywords: List[str] = Field(default_factory=list)
    preferred_languages: List[str] = Field(default_factory=lambda: ["uk", "en"])
    employment_preferences: List[str] = Field(default_factory=list)
    professional_positioning: List[str] = Field(default_factory=list)


class MasterProfile(BaseModel):
    immutable_history: ImmutableHistory
    skill_pool: SkillPool
    preferences: Preferences = Field(default_factory=Preferences)

    @classmethod
    def from_json_file(cls, path: Path) -> "MasterProfile":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls.model_validate(raw)

    def to_embedding_text(self) -> str:
        """Compact profile text used for semantic embedding comparison."""
        roles = ", ".join(self.preferences.target_roles)
        skills = ", ".join(self.skill_pool.all_skills())
        highlights = []
        for exp in self.immutable_history.work_experience:
            highlights.append(f"{exp.role}: " + " ".join(exp.verified_highlights))
        return (
            f"Target roles: {roles}\n"
            f"Skills: {skills}\n"
            f"Experience:\n" + "\n".join(highlights)
        )
