import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Look for .env in current directory, parent directory, or system environment
_CURRENT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _CURRENT_DIR.parent
_ENV_FILE = _PROJECT_ROOT / ".env"

if _ENV_FILE.exists():
    load_dotenv(dotenv_path=_ENV_FILE)
else:
    load_dotenv()


class NirmanSettings(BaseSettings):
    """Configuration settings for Nirman Mobile Cloud Backend.
    
    Reads from environment variables (Render / Railway / Docker / Kubernetes)
    or local .env file.
    """

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE) if _ENV_FILE.exists() else None,
        extra="ignore"
    )

    supabase_url: str = os.getenv("SUPABASE_URL", "")
    supabase_service_role_key: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    groq_vision_model: str = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.6-27b")
    port: int = int(os.getenv("PORT", "8000"))


@lru_cache
def get_settings() -> NirmanSettings:
    return NirmanSettings()
