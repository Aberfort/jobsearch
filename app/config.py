from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Ollama configuration
    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "qwen3:8b"
    ollama_embed_model: str = "bge-m3"
    ollama_timeout_seconds: float = 120.0

    # Matching & filtering thresholds
    min_vector_similarity: float = 0.55
    min_match_score: int = 65

    # Local paths
    database_url: str = f"sqlite+aiosqlite:///{BASE_DIR / 'data' / 'jobs.db'}"
    master_profile_path: Path = BASE_DIR / "data" / "master_profile.json"
    browser_profile_dir: Path = BASE_DIR / "data" / "browser_profile"
    output_dir: Path = BASE_DIR / "output"

    def ensure_directories(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.browser_profile_dir.mkdir(parents=True, exist_ok=True)
        self.master_profile_path.parent.mkdir(parents=True, exist_ok=True)


settings = Settings()
