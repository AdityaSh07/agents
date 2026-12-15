from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class NotConfigured(RuntimeError):
    """A setting needed for this feature is missing from .env."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str
    jwt_secret: str = Field(min_length=32)
    jwt_expire_minutes: int = 480
    cookie_secure: bool = True
    demo_mode: bool = False
    app_timezone: str = "Asia/Kolkata"

    # Chosen by testing the hosted models on this app's own prompts: docs/decisions.md, D-49
    nvidia_api_key: str = ""
    nvidia_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_vision_model: str = "qwen/qwen3.8-27b"
    llm_timeout_seconds: float = 15

    pinecone_api_key: str = ""
    pinecone_index: str = ""
    pinecone_namespace: str = "acme"
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    pinecone_embed_model: str = "llama-text-embed-v2"
    pinecone_rerank_model: str = "bge-reranker-v2-m3"

    langsmith_api_key: str = ""
    langsmith_project: str = ""
    langsmith_tracing: bool = False

    resend_api_key: str = ""
    email_sender: str = ""
    email_to: str = ""  # the only address that ever gets an email

    use_mcp: bool = True
    agent_max_steps: int = 8
    multi_query_n: int = 3
    max_support_retries: int = 2
    max_rewrite_retries: int = 2
    rag_time_budget_seconds: float = 15

    @field_validator("database_url")
    @classmethod
    def use_psycopg3(cls, url: str) -> str:
        """Plain postgres URLs would make SQLAlchemy look for psycopg2."""
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
