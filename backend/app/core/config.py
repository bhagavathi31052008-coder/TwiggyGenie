import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "sqlite:///./twiggy_genie.db"
    jwt_secret: str = ""
    jwt_issuer: str = "twiggy-genie"
    token_ttl_seconds: int = 3600
    delivery_speed_kmh: float = 20.0
    high_value_reconfirm_inr: int = 2000
    cors_origins: str = "http://localhost:5173"
    simulator_key: str = ""
    mcp_resource_url: str = "http://localhost:8000/mcp"
    mcp_issuer_url: str = "http://localhost:8000"
    agent_mcp_url: str = "http://localhost:8000/mcp"
    agent_model: str = ""
    agent_base_url: str = "http://localhost:11434/v1"
    agent_api_key: str = ""
    public_base_url: str = ""


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be configured with at least 32 characters")
    public_base_url = settings.public_base_url.strip()
    if not public_base_url and os.getenv("VERCEL_ENV") == "production" and os.getenv("VERCEL_PROJECT_PRODUCTION_URL"):
        public_base_url = "https://" + os.environ["VERCEL_PROJECT_PRODUCTION_URL"].strip().rstrip("/")
    elif not public_base_url and os.getenv("VERCEL_URL"):
        public_base_url = "https://" + os.environ["VERCEL_URL"].strip().rstrip("/")
    if public_base_url:
        origin = public_base_url.rstrip("/")
        if settings.mcp_issuer_url == "http://localhost:8000":
            settings.mcp_issuer_url = origin
        if settings.mcp_resource_url == "http://localhost:8000/mcp":
            settings.mcp_resource_url = f"{origin}/mcp"
        if settings.agent_mcp_url == "http://localhost:8000/mcp":
            settings.agent_mcp_url = f"{origin}/mcp"
    return settings
