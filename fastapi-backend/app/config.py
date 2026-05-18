from functools import lru_cache
from typing import List, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Open WebUI Compatible API"
    DEBUG: bool = False

    # API
    API_V1_PREFIX: str = "/api/v1"
    # Optional: require this Bearer token for protected routes (empty = no check in dev)
    API_BEARER_TOKEN: str = ""

    # Open WebUI compat sign-in (/api/v1/auths/signin). Empty password = accept any (dev only).
    WEBUI_LOGIN_EMAIL: str = ""
    WEBUI_LOGIN_PASSWORD: str = ""

    # CORS — use comma-separated origins in .env, e.g. http://localhost:5173,https://app.example.com
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:8080,http://127.0.0.1:5173"
    # Optional: regex for dev (LAN / Tailscale). Matches e.g. http://10.111.7.145:5173 with credentials.
    # Example: ^https?://[\w.-]+:(5173|5174|8080)$
    CORS_ORIGIN_REGEX: str = ""

    # Database
    DATABASE_URL: str = "sqlite:///./data/app.db"

    # --- LLM: DashScope (Alibaba) + generic OpenAI-compatible fallback ---
    # auto | dashscope_compatible | dashscope_native | openai_compatible
    LLM_PROVIDER: Literal["auto", "dashscope_compatible", "dashscope_native", "openai_compatible"] = "auto"
    DASHSCOPE_API_KEY: str = ""
    DASHSCOPE_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    # Generic OpenAI-compatible gateway (used when LLM_PROVIDER=openai_compatible or auto without DashScope key)
    QWEN_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    QWEN_API_KEY: str = ""
    QWEN_MODEL: str = "qwen-plus"
    # If True, upstream chat always uses QWEN_MODEL (ignore client model id). Use for a single fixed gateway.
    LLM_LOCK_MODEL: bool = False

    # HTTP / resilience
    LLM_HTTP_TIMEOUT: float = 120.0
    LLM_MAX_RETRIES: int = 4
    LLM_RETRY_BASE_DELAY: float = 0.6
    LLM_RETRY_MAX_DELAY: float = 8.0
    LLM_RETRY_STATUS_CODES: List[int] = Field(default_factory=lambda: [429, 502, 503, 504])

    # In-process limits (per worker). Use Redis in multi-node setups.
    RATE_LIMIT_RPM: int = 60
    RATE_LIMIT_TPM: int = 200_000

    # Static (Open WebUI frontend build)
    STATIC_DIR: str = "app/static"

    # Uploads
    UPLOAD_DIR: str = "data/uploads"
    MAX_UPLOAD_MB: int = 50
    # Max characters stored per file after parsing (context size guard)
    MAX_PARSED_CHARS_PER_FILE: int = 400_000

    # Chunked uploads (staging)
    CHUNK_UPLOAD_STAGING_DIR: str = "data/chunk_uploads"
    CHUNK_UPLOAD_MAX_PART_MB: int = 32
    CHUNK_UPLOAD_SESSION_TTL_MIN: int = 120

    # RAG chunking / embeddings
    RAG_CHUNK_SIZE: int = 800
    RAG_CHUNK_OVERLAP: int = 120
    EMBEDDING_ENABLED: bool = False
    EMBEDDING_API_URL: str = ""
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_MODEL: str = "text-embedding-v3"
    EMBEDDING_BATCH_SIZE: int = 16

    # Sandboxed Python (subprocess; Unix rlimits optional)
    CODE_EXEC_ENABLED: bool = True
    CODE_EXEC_TIMEOUT_SEC: int = 45
    CODE_EXEC_CPU_SEC: int = 20
    CODE_EXEC_MAX_MEMORY_MB: int = 512

    @property
    def cors_origin_list(self) -> List[str]:
        raw = self.CORS_ORIGINS.strip()
        if not raw or raw == "*":
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
