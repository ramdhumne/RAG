"""Central configuration. All secrets and tunables come from environment
variables (loaded from a .env file in development). Nothing sensitive is
ever hard-coded."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Security ---
    # MUST be overridden in production via the SECRET_KEY env var.
    secret_key: str = "CHANGE_ME_dev_only_secret_do_not_use_in_prod"
    access_token_expire_minutes: int = 60 * 8  # 8 hours
    algorithm: str = "HS256"

    # CORS: comma-separated list of allowed origins.
    cors_origins: str = "http://localhost:8000,http://127.0.0.1:8000"

    # --- Uploads ---
    max_upload_mb: int = 50
    upload_dir: str = "./data/uploads"

    # --- Storage ---
    database_url: str = "sqlite:///./data/ragpipe.db"
    chroma_dir: str = "./data/chroma"

    # --- Chunking ---
    chunk_size: int = 800        # characters per chunk
    chunk_overlap: int = 120     # overlap between chunks
    top_k: int = 5               # chunks retrieved per query

    # --- Embeddings ---
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # --- LLM provider ---
    # "ollama" (local, free), "openai", or "anthropic".
    llm_provider: Literal["ollama", "openai", "anthropic", "gemini"] = "ollama"
    llm_model: str = "deepseek-coder:6.7b"
    ollama_base_url: str = "http://localhost:11434"
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    llm_max_tokens: int = 1024
    llm_temperature: float = 0.1

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
